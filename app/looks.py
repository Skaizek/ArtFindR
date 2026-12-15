"""Picture likeness for finding characters.

Every drawing's preview (the same 640 px picture the AI sees) is turned into one vector by a small picture
embedding model in Ollama (IMAGE_EMBED_MODEL), once. Each character's reference images get vectors too. How
alike a drawing and a character look is then just maths: comparing a character with 20 000 drawings takes
milliseconds instead of 20 000 AI requests.

It measures "looks alike", not "is the same character" (someone else's black-and-blue dragon also looks alike),
so it is used to *choose* which drawings the AI checks, never to tag a drawing on its own:
  - Find more and Build everything check the drawings that look most like the character first,
  - drawings that look least like the character (the bottom `likeness_skip` %, Settings) are not sent to the AI
    at all.

Sketches and lineart: a grey drawing looks quite different from a coloured reference sheet to a picture model.
So for them every reference is also compared in black and white (the better of the two counts; coloured
drawings are compared in colour only, or a blue and a red dragon of the same shape would look alike), they are never skipped, and for them the description score counts as much as the picture score.

Vectors live in their own small tables (never in the big `items` table) and are stored as float16.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

import numpy as np

from . import ollama
from .config import settings
from .db import db

log = logging.getLogger("looks")

db.x("""CREATE TABLE IF NOT EXISTS image_emb (
    item_id INTEGER PRIMARY KEY,
    model   TEXT NOT NULL,
    vec     BLOB NOT NULL
)""")
db.x("CREATE INDEX IF NOT EXISTS image_emb_model ON image_emb(model)")
_cols = {r["name"] for r in db.q("PRAGMA table_info(image_emb)")}
if "colour" not in _cols:
    db.x("ALTER TABLE image_emb ADD COLUMN colour REAL")      # how colourful the preview is (sketch detection)
if "blank" not in _cols:
    db.x("ALTER TABLE image_emb ADD COLUMN blank INTEGER")    # 1 = the preview is (almost) empty
db.x("CREATE INDEX IF NOT EXISTS image_emb_blank ON image_emb(blank)")
db.x("CREATE TABLE IF NOT EXISTS blank_refreshed (item_id INTEGER PRIMARY KEY)")
# new or changed drawings waiting for the automatic character check (see characters.check_new_drawings)
db.x("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
db.x("CREATE TABLE IF NOT EXISTS char_check_queue (item_id INTEGER PRIMARY KEY, added REAL NOT NULL)")
if db.one("SELECT 1 FROM app_settings WHERE key='auto_check_since'") is None:
    # only drawings read from now on count as new (not the whole library when the picture model changes)
    db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('auto_check_since', ?)", (str(time.time()),))
db.x("DROP TABLE IF EXISTS ref_emb")                          # replaced by ref_vectors (colour + black-and-white)
db.x("""CREATE TABLE IF NOT EXISTS ref_vectors (
    ref_id  INTEGER NOT NULL,
    model   TEXT NOT NULL,
    variant TEXT NOT NULL,           -- 'colour' or 'gray'
    mtime   REAL NOT NULL,
    vec     BLOB NOT NULL,
    PRIMARY KEY (ref_id, model, variant)
)""")

BATCH = 8            # previews per request
LOW_COLOUR = 18.0    # colourfulness below this = sketch, lineart, pencil or greyscale drawing


def is_blank(jpeg: bytes) -> bool:
    """The preview shows (almost) nothing: an empty page, or a picture that vanished on its background.
    Such drawings can't show a character, so they're never checked and never become references."""
    import io
    from PIL import Image
    g = Image.open(io.BytesIO(jpeg)).convert("L")
    g.thumbnail((160, 160))
    a = np.asarray(g, dtype=np.float32)
    ink = np.abs(a - np.median(a)) > 30
    return float(ink.mean()) < 0.004


def colourfulness(jpeg: bytes) -> float:
    """Hasler & Süsstrunk colourfulness of a small copy: ~0 for grey/pencil/lineart (also on tinted paper),
    15-30 for muted colours, 40+ for normal coloured drawings."""
    import io
    from PIL import Image
    im = Image.open(io.BytesIO(jpeg)).convert("RGB")
    im.thumbnail((128, 128))
    a = np.asarray(im, dtype=np.float32)
    rg = a[..., 0] - a[..., 1]
    yb = 0.5 * (a[..., 0] + a[..., 1]) - a[..., 2]
    return float(np.hypot(rg.std(), yb.std()) + 0.15 * np.hypot(rg.mean(), yb.mean()))   # paper tint counts little


def enabled() -> bool:
    return bool(settings.image_embed_model)


# --------------------------------------------------------------------------- drawings
class _Vectors:
    """All drawing vectors of the current model in memory (20 000 × 768 float16 ≈ 30 MB)."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.model: str | None = None
        self.ids = np.zeros(0, np.int64)
        self.mat = np.zeros((0, 1), np.float16)
        self._mat32: np.ndarray | None = None
        self._mat32_version = -1
        self.pos: dict[int, int] = {}
        self.low: set[int] = set()        # drawings with almost no colour (sketches, lineart)
        self.blank: set[int] = set()      # drawings whose preview is (almost) empty
        self.version = 0
        self._pending: list[tuple[int, np.ndarray]] = []
        self._removed: set[int] = set()

    def _load(self) -> None:
        ids, vecs = [], []
        self.low = set()
        self.blank = set()
        for r in db.iter("SELECT item_id, vec, colour, blank FROM image_emb WHERE model=? ORDER BY item_id", (settings.image_embed_model,)):
            if not r["vec"]:
                continue                     # drawing without a preview: nothing to compare
            if r["blank"]:
                self.blank.add(r["item_id"])
            if r["colour"] is not None and r["colour"] < LOW_COLOUR:
                self.low.add(r["item_id"])
            ids.append(r["item_id"])
            vecs.append(np.frombuffer(r["vec"], dtype=np.float16))
        self.ids = np.array(ids, dtype=np.int64)
        self.mat = np.stack(vecs) if vecs else np.zeros((0, 1), np.float16)
        self.pos = {int(i): k for k, i in enumerate(self.ids)}
        self.model = settings.image_embed_model
        self._pending.clear()
        self._removed.clear()
        self.version += 1

    def get(self) -> "_Vectors":
        with self.lock:
            if self.model != settings.image_embed_model:
                self._load()
            if self._removed:
                self.low -= self._removed
                self.blank -= self._removed
                keep = np.array([int(i) not in self._removed for i in self.ids], dtype=bool)
                self.ids, self.mat = self.ids[keep], self.mat[keep]
                self.pos = {int(i): k for k, i in enumerate(self.ids)}
                self._removed.clear()
                self.version += 1
            if self._pending:
                new = {}
                for i, v, col, blank in self._pending:
                    new[i] = v
                    if col < LOW_COLOUR:
                        self.low.add(i)
                    else:
                        self.low.discard(i)
                    if blank:
                        self.blank.add(i)
                    else:
                        self.blank.discard(i)
                self._pending.clear()
                for i, v in list(new.items()):     # changed drawings: overwrite in place
                    k = self.pos.get(i)
                    if k is not None and self.mat.shape[1] == len(v):
                        self.mat[k] = v
                        del new[i]
                if new:
                    add_ids = np.array(list(new), dtype=np.int64)
                    add = np.stack(list(new.values())).astype(np.float16)
                    self.mat = add if not len(self.ids) else np.concatenate([self.mat, add])
                    self.ids = np.concatenate([self.ids, add_ids])
                    self.pos = {int(i): k for k, i in enumerate(self.ids)}
                self.version += 1
            return self

    def mat32(self) -> np.ndarray:
        """float32 copy for fast maths, made once per change (not once per character)."""
        with self.lock:
            if self._mat32 is None or self._mat32_version != self.version:
                self._mat32 = self.mat.astype(np.float32)
                self._mat32_version = self.version
            return self._mat32

    def mark_blank(self, item_ids) -> None:
        with self.lock:
            self.blank.update(int(i) for i in item_ids)
            self.version += 1

    def added(self, pairs: list[tuple[int, np.ndarray, float, bool]]) -> None:
        with self.lock:
            self._pending.extend(pairs)

    def removed(self, item_ids) -> None:
        with self.lock:
            self._removed.update(int(i) for i in item_ids)


vectors = _Vectors()


def forget(item_ids) -> None:
    """A drawing's picture changed or it was deleted: its vector is made again (or dropped)."""
    ids = [int(i) for i in item_ids]
    if not ids:
        return
    db.x(f"DELETE FROM image_emb WHERE item_id IN ({','.join('?' * len(ids))})", tuple(ids))
    vectors.removed(ids)


def counts() -> dict[str, int]:
    total = db.one("SELECT COUNT(*) n FROM items INDEXED BY items_status WHERE layer_name IS NULL")["n"]
    done = db.one("SELECT COUNT(*) n FROM image_emb WHERE model=?", (settings.image_embed_model,))["n"] if enabled() else 0
    return {"pictures_total": total, "pictures_embedded": min(done, total)}


def missing(limit: int) -> list[int]:
    """Drawings (never layers) without a vector of the current model, newest first."""
    if not enabled():
        return []
    return [r["id"] for r in db.q(
        """SELECT i.id FROM items i INDEXED BY items_status
           WHERE i.layer_name IS NULL
             AND NOT EXISTS (SELECT 1 FROM image_emb e WHERE e.item_id=i.id AND e.model=?)
           ORDER BY i.id DESC LIMIT ?""", (settings.image_embed_model, limit))]


def embed_drawings(item_ids: list[int]) -> int:
    """Vectors for these drawings' previews. Returns how many were stored."""
    from .indexer import get_llm_image
    pics = [(i, get_llm_image(i)) for i in item_ids]
    no_preview = [i for i, b in pics if not b]
    if no_preview:   # file gone / unreadable: remember that, so it isn't asked for again and again
        with db.tx() as c:
            c.executemany("INSERT OR REPLACE INTO image_emb(item_id, model, vec) VALUES (?,?,?)",
                          [(i, settings.image_embed_model, b"") for i in no_preview])
    pics = [(i, b) for i, b in pics if b]
    if not pics:
        return 0
    vecs = ollama.embed_images([b for _, b in pics])
    cols = [colourfulness(b) for _, b in pics]
    blanks = [is_blank(b) for _, b in pics]
    rows = [(i, settings.image_embed_model, v.astype(np.float16).tobytes(), col, int(bl))
            for (i, _), v, col, bl in zip(pics, vecs, cols, blanks)]
    with db.tx() as c:
        c.executemany("INSERT OR REPLACE INTO image_emb(item_id, model, vec, colour, blank) VALUES (?,?,?,?,?)", rows)
    vectors.added([(i, v.astype(np.float16), col, bl) for (i, _), v, col, bl in zip(pics, vecs, cols, blanks)])
    found = [i for (i, _), bl in zip(pics, blanks) if bl]
    if found:
        handle_blank(found)
    _queue_new([i for (i, _), bl in zip(pics, blanks) if not bl])
    return len(rows)


def _queue_new(item_ids: list[int]) -> None:
    """Drawings whose file was (re)read after the automatic check was introduced get a character check."""
    if not item_ids:
        return
    r = db.one("SELECT value FROM app_settings WHERE key='auto_check_since'")
    since = float(r["value"]) if r else time.time()
    marks = ",".join("?" * len(item_ids))
    new = [x["id"] for x in db.q(f"""SELECT i.id FROM items i JOIN files f ON f.id=i.file_id
                                     WHERE i.id IN ({marks}) AND i.layer_name IS NULL AND f.indexed_at > ?""",
                                 (*item_ids, since))]
    if new:
        with db.tx() as c:
            c.executemany("INSERT OR REPLACE INTO char_check_queue(item_id, added) VALUES (?, ?)",
                          [(i, time.time()) for i in new])


def embed_missing(should_stop=lambda: False, progress=None) -> int:
    """Make every missing drawing vector (used by Build everything before it ranks). Several batches run at
    once when 'AI requests at the same time' is above 1."""
    done = 0
    while not should_stop():
        ids = missing(BATCH * ollama.parallel() * 4)
        if not ids:
            break
        batches = [ids[k:k + BATCH] for k in range(0, len(ids), BATCH)]
        failed = 0
        for b, n, err in ollama.run_parallel(embed_drawings, batches, should_stop):
            if err is not None:
                failed += 1
                log.warning("picture vectors failed: %s", err)
                continue
            done += n or 0
            if progress:
                progress(done)
        if failed == len(batches):
            raise ollama.OllamaError("picture vectors failed for every batch")
    return done


# --------------------------------------------------------------------------- characters
_char_cache: dict[int, tuple[Any, ...]] = {}
_char_lock = threading.Lock()


VARIANTS = ("colour", "gray")


def _ref_vectors(char_id: int) -> tuple[np.ndarray, list[str]] | None:
    """Two vectors per reference image: as it is, and in black and white (so sketches and lineart match).
    Made once, remade when the picture file changes. Returns (vectors, variant of each)."""
    from . import characters
    out = []
    kinds: list[str] = []
    todo = []
    for r in characters.refs(char_id):
        p = characters.ref_path(char_id, r["id"])
        if not p.exists():
            continue
        mt = p.stat().st_mtime
        for variant in VARIANTS:
            row = db.one("SELECT mtime, vec FROM ref_vectors WHERE ref_id=? AND model=? AND variant=?",
                         (r["id"], settings.image_embed_model, variant))
            if row is not None and abs(row["mtime"] - mt) < 1e-3:
                out.append(np.frombuffer(row["vec"], dtype=np.float16).astype(np.float32))
                kinds.append(variant)
            else:
                todo.append((r["id"], p, mt, variant))
    for k in range(0, len(todo), BATCH):
        part = todo[k:k + BATCH]
        vecs = ollama.embed_images([_ref_jpeg(p, variant) for _, p, _, variant in part])
        for (rid, _, mt, variant), v in zip(part, vecs):
            db.x("INSERT OR REPLACE INTO ref_vectors(ref_id, model, variant, mtime, vec) VALUES (?,?,?,?,?)",
                 (rid, settings.image_embed_model, variant, mt, v.astype(np.float16).tobytes()))
            out.append(v.astype(np.float32))
            kinds.append(variant)
    return (np.stack(out), kinds) if out else None


def _ref_jpeg(p, variant: str = "colour") -> bytes:
    from PIL import Image, ImageOps
    from . import imaging
    im = Image.open(p).convert("RGB")
    if variant == "gray":
        im = ImageOps.autocontrast(im.convert("L"), cutoff=1).convert("RGB")
    return imaging.encode_jpeg(im, settings.llm_image_size, quality=88)


def character_scores(char_id: int) -> dict[str, Any] | None:
    """How much every drawing looks like the character: {'ids', 'sim', 'sorted'} or None when not possible
    (no picture model, Ollama away, no references or no drawing vectors yet). Cached until the references or
    the drawing vectors change."""
    if not enabled():
        return None
    v = vectors.get()
    if not len(v.ids):
        return None
    from . import characters
    key_refs = tuple((r["id"],) for r in characters.refs(char_id))
    with _char_lock:
        hit = _char_cache.get(char_id)
        if hit and hit[0] == v.version and hit[1] == key_refs:
            return hit[2]
    try:
        got = _ref_vectors(char_id)
    except ollama.OllamaError as e:
        log.info("picture likeness unavailable for character %s: %s", char_id, e)
        return None
    if got is None or got[0].shape[1] != v.mat.shape[1]:
        return None
    refs, kinds = got
    colour_cols = [k for k, kind in enumerate(kinds) if kind == "colour"] or list(range(len(kinds)))
    sims_all = v.mat32() @ refs.T                            # drawings × reference vectors

    def combine(s: np.ndarray) -> np.ndarray:
        # look-alike of the closest reference, nudged by the second closest (a match usually resembles several)
        if s.shape[1] > 1:
            part = np.sort(s, axis=1)
            return 0.75 * part[:, -1] + 0.25 * part[:, -2]
        return s[:, 0]

    # coloured drawings are compared with the references as they are: in black and white a blue and a red
    # dragon of the same shape look alike. Sketches / lineart (no colour to compare) also get the grey versions.
    sim = combine(sims_all[:, colour_cols])
    if v.low and len(colour_cols) < len(kinds):
        low_rows = np.array([int(i) in v.low for i in v.ids], dtype=bool)
        if low_rows.any():
            sim = sim.copy()
            sim[low_rows] = np.maximum(sim[low_rows], combine(sims_all[low_rows]))
    srt = np.sort(sim)
    rank = np.searchsorted(srt, sim, side="left") / max(1, len(srt) - 1)    # 0..1 per drawing
    blank_rows = np.array([int(i) in v.blank for i in v.ids], dtype=bool) if v.blank else None
    if blank_rows is not None:
        rank = rank.copy()
        rank[blank_rows] = 0.0                # empty previews: least likely of all, always skipped
    res = {"ids": v.ids, "pos": v.pos, "sim": sim, "sorted": srt, "rank": rank, "low": v.low, "blank": v.blank}
    with _char_lock:
        _char_cache[char_id] = (v.version, key_refs, res)
    return res


def percentile(res: dict[str, Any], item_id: int) -> float | None:
    """0..1: how high this drawing ranks among all drawings for the character (1 = looks most alike)."""
    k = res["pos"].get(int(item_id))
    if k is None:
        return None
    return float(res["rank"][k])


def is_sketch(res: dict[str, Any] | None, item_id: int) -> bool:
    """Almost no colour: pencil, lineart, greyscale (and not an empty page)."""
    return res is not None and int(item_id) in res["low"] and int(item_id) not in res.get("blank", ())


def blank_item(item_id: int) -> bool:
    """Is this drawing's preview (almost) empty? Known from its picture vector, else checked on the spot."""
    r = db.one("SELECT blank FROM image_emb WHERE item_id=?", (int(item_id),))
    if r is not None and r["blank"] is not None:
        return bool(r["blank"])
    from .indexer import get_llm_image
    b = get_llm_image(int(item_id))
    return bool(b) and is_blank(b)


def handle_blank(item_ids: list[int]) -> None:
    """Drawings found to have an empty preview:
    - the AI's "yes, this is X" answers and tags on them are taken back (yours stay), and automatic references
      made from them are removed: an empty page can't show a character;
    - each is read once more from its file, because a white drawing on transparency used to be put on white
      paper and vanished; it is now put on dark grey."""
    from . import characters
    ids = [int(i) for i in item_ids]
    if not ids:
        return
    marks = ",".join("?" * len(ids))
    wrong = db.q(f"""SELECT k.item_id, c.id char_id, c.name FROM char_checks k JOIN characters c ON c.id=k.char_id
                     WHERE k.source='ai' AND k.same=1 AND k.item_id IN ({marks})""", tuple(ids))
    for r in wrong:
        db.x("DELETE FROM char_checks WHERE item_id=? AND char_id=? AND source='ai'", (r["item_id"], r["char_id"]))
        user_tagged = db.one("SELECT 1 FROM items WHERE id=? AND user_characters LIKE ?", (r["item_id"], f"%{r['name']}%"))
        if not user_tagged:
            characters._set_ai_tag(r["item_id"], r["name"], False)
    refs = db.q(f"SELECT id FROM character_refs WHERE kind='auto' AND item_id IN ({marks})", tuple(ids))
    for r in refs:
        p = characters.ref_file(r["id"])
        db.x("DELETE FROM character_refs WHERE id=?", (r["id"],))
        if p:
            p.unlink(missing_ok=True)
    fresh = [i for i in ids if db.one("SELECT 1 FROM blank_refreshed WHERE item_id=?", (i,)) is None]
    for i in fresh:
        db.x("INSERT OR IGNORE INTO blank_refreshed(item_id) VALUES (?)", (i,))
        db.x("UPDATE files SET status='refresh' WHERE status='ok' AND id=(SELECT file_id FROM items WHERE id=?)", (i,))
    if wrong or refs:
        log.info("empty previews: took back %d AI character answers and removed %d automatic references",
                 len(wrong), len(refs))
    if fresh:
        from .indexer import state
        state.scan_requested.set()


def backfill_blank(limit: int = 400) -> int:
    """Drawings that got their picture vector before empty pages were detected: check their previews
    (no AI needed, just the cached preview files)."""
    from .indexer import get_llm_image
    rows = db.q("SELECT item_id FROM image_emb WHERE blank IS NULL AND vec<>x'' LIMIT ?", (limit,))
    if not rows:
        return 0
    found = []
    for r in rows:
        b = get_llm_image(r["item_id"])
        bl = bool(b) and is_blank(b)
        db.x("UPDATE image_emb SET blank=?, colour=COALESCE(colour, ?) WHERE item_id=?",
             (int(bl), colourfulness(b) if b else None, r["item_id"]))
        if bl:
            found.append(r["item_id"])
    if found:
        vectors.mark_blank(found)
        handle_blank(found)
    return len(rows)


_skip_cache = [0.5, 0.0]


def skip_share() -> float:
    """The Settings value as a share (0.5 = bottom half). Re-read every few seconds, not on every call:
    it's asked hundreds of thousands of times during an estimate or a Build everything run."""
    now = time.time()
    if now - _skip_cache[1] > 5:
        from . import prefs
        _skip_cache[0] = max(0, min(90, int(prefs.get("likeness_skip")))) / 100.0
        _skip_cache[1] = now
    return _skip_cache[0]


def too_different(res: dict[str, Any] | None, item_id: int) -> bool:
    """True when the drawing is among the ones that look least like the character (not worth an AI check)."""
    if res is None:
        return False
    if int(item_id) in res.get("blank", ()):
        return True          # empty preview: nothing to check
    if is_sketch(res, item_id):
        return False         # sketches and lineart are never skipped
    p = percentile(res, item_id)
    return p is not None and p < skip_share()


# --------------------------------------------------------------------------- background
def background_step() -> bool:
    """One small piece of background work for the AI loop. True when something was done."""
    ids = missing(BATCH * ollama.parallel())
    if not ids:
        return False
    batches = [ids[k:k + BATCH] for k in range(0, len(ids), BATCH)]
    for _b, _n, err in ollama.run_parallel(embed_drawings, batches):
        if err is not None:
            raise err
    return True


_status = {"error": None, "since": 0.0}


def set_error(msg: str | None) -> None:
    _status["error"] = msg
    _status["since"] = time.time()


def status() -> dict[str, Any]:
    out = {"model": settings.image_embed_model or None, "error": _status["error"]}
    if enabled():
        out.update(counts())
    return out
