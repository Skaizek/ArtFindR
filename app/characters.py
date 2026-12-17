"""Your characters (OCs): reference images + an AI-built appearance profile.

Reference images are uploaded through the web UI and stored (downscaled) in the cache folder:
<cache>/characters/<character id>/<ref id>.jpg. Nothing is written to the drawings folder.
"""
from __future__ import annotations

import io
import logging
import re
import shutil
import time
from pathlib import Path
from typing import Any

from . import imaging, ollama
from .config import settings
from .db import db

log = logging.getLogger("characters")

REF_SIZE = 1024          # character sheets hold several small views, so keep a bit more detail
MAX_MANUAL_REFS = 40     # sanity cap; automatic ones are limited by the Settings page

db.x("""CREATE TABLE IF NOT EXISTS character_refs (
    id       INTEGER PRIMARY KEY,
    char_id  INTEGER NOT NULL,
    created  REAL NOT NULL
)""")
for _col in ("kind TEXT NOT NULL DEFAULT 'manual'",   # manual | auto | excluded (an auto pick you removed)
             "item_id INTEGER",                       # drawing it came from (NULL = uploaded file)
             "is_main INTEGER NOT NULL DEFAULT 0"):   # the one used for side-by-side checks
    try:
        db.x(f"ALTER TABLE character_refs ADD COLUMN {_col}")
    except Exception:
        pass


def refs_dir(char_id: int) -> Path:
    return settings.cache_dir / "characters" / str(int(char_id))


def ref_path(char_id: int, ref_id: int) -> Path:
    return refs_dir(char_id) / f"{int(ref_id)}.jpg"


def get(char_id: int) -> dict[str, Any] | None:
    r = db.one("SELECT id, name, aliases, description FROM characters WHERE id=?", (char_id,))
    return dict(r) if r else None


def refs(char_id: int) -> list[dict[str, Any]]:
    """Main reference first, then yours, then automatic picks."""
    rows = db.q("""SELECT id, kind, item_id, is_main FROM character_refs
                   WHERE char_id=? AND kind<>'excluded'
                   ORDER BY is_main DESC, kind='auto', id""", (char_id,))
    out = [{"id": r["id"], "url": f"/api/characters/refs/{r['id']}", "kind": r["kind"],
            "item_id": r["item_id"], "main": False} for r in rows]
    if out:
        out[0]["main"] = True
    return out


def list_all() -> list[dict[str, Any]]:
    """Everything the My characters page shows, in a few quick queries (they use the items_chars index, so the
    big picture data of 100 000+ drawings and layers is never read)."""
    chars = [dict(r) for r in db.q("SELECT id, name, aliases, description, ai_features FROM characters ORDER BY name COLLATE NOCASE")]
    if not chars:
        return []
    tagged = db.q("""SELECT characters, user_characters FROM items INDEXED BY items_chars
                     WHERE layer_name IS NULL AND (characters <> '' OR user_characters <> '')""")
    total = db.one("SELECT COUNT(*) n FROM items INDEXED BY items_chars WHERE layer_name IS NULL")["n"]
    stats = {r["char_id"]: r for r in db.q(
        """SELECT char_id, SUM(source='ai' AND same=1) ai_yes, SUM(source='ai' AND same=0) ai_no,
                  SUM(source='user' AND same=1) user_yes, SUM(source='user' AND same=0) user_no, COUNT(*) checked
           FROM char_checks GROUP BY char_id""")}
    yes = {}
    for r in db.q("SELECT char_id, COUNT(*) n FROM char_checks WHERE same=1 GROUP BY char_id"):
        yes[r["char_id"]] = r["n"]
    out = []
    for c in chars:
        low = c["name"].lower()
        n = sum(1 for t in tagged if low in (t["characters"] or "").lower() or low in (t["user_characters"] or "").lower())
        r = stats.get(c["id"])
        st = {k: int((r[k] if r else 0) or 0) for k in ("ai_yes", "ai_no", "user_yes", "user_no", "checked")}
        st["unchecked"], st["total"] = max(0, total - st["checked"]), total
        out.append({**c, "count": n, "refs": refs(c["id"]), "scan": scans.get(c["id"]), "checks": st,
                    # a quick upper estimate is enough for the card ("Fill from found drawings" hint)
                    "auto_candidates": max(n, yes.get(c["id"], 0))})
    return out


def save(name: str, aliases: str = "", description: str = "", char_id: int | None = None) -> int:
    name = name.strip()
    if not name:
        raise ValueError("A name is required")
    clash = db.one("SELECT id FROM characters WHERE name=? COLLATE NOCASE", (name,))
    if char_id:
        if clash and clash["id"] != char_id:
            raise ValueError(f"Another character is already called {name}")
        db.x("UPDATE characters SET name=?, aliases=?, description=? WHERE id=?",
             (name, aliases.strip(), description.strip(), char_id))
        return char_id
    if clash:  # same name -> update it
        db.x("UPDATE characters SET aliases=?, description=? WHERE id=?",
             (aliases.strip(), description.strip(), clash["id"]))
        return clash["id"]
    return db.x("INSERT INTO characters(name, aliases, description) VALUES (?,?,?)",
                (name, aliases.strip(), description.strip()))


def ensure(name: str) -> int:
    """Character id for this name, creating an empty character if it doesn't exist yet."""
    name = name.strip()
    r = db.one("SELECT id FROM characters WHERE name=? COLLATE NOCASE", (name,))
    if r:
        return r["id"]
    for c in db.q("SELECT id, aliases FROM characters"):
        if name.lower() in [a.strip().lower() for a in (c["aliases"] or "").split(",")]:
            return c["id"]
    return save(name)


def delete(char_id: int) -> None:
    db.x("DELETE FROM character_refs WHERE char_id=?", (char_id,))
    db.x("DELETE FROM char_checks WHERE char_id=?", (char_id,))
    db.x("DELETE FROM characters WHERE id=?", (char_id,))
    shutil.rmtree(refs_dir(char_id), ignore_errors=True)


def _store_ref(char_id: int, img: "Image.Image", kind: str, item_id: int | None) -> int:
    ref_id = db.x("INSERT INTO character_refs(char_id, created, kind, item_id) VALUES (?,?,?,?)",
                  (char_id, time.time(), kind, item_id))
    refs_dir(char_id).mkdir(parents=True, exist_ok=True)
    ref_path(char_id, ref_id).write_bytes(imaging.encode_jpeg(img, REF_SIZE, quality=90))
    return ref_id


def add_ref(char_id: int, data: bytes) -> dict[str, Any]:
    """An uploaded image (always a manual reference)."""
    if get(char_id) is None:
        raise KeyError("character not found")
    n = db.one("SELECT COUNT(*) n FROM character_refs WHERE char_id=? AND kind='manual'", (char_id,))["n"]
    if n >= MAX_MANUAL_REFS:
        raise ValueError(f"At most {MAX_MANUAL_REFS} reference images per character")
    img = imaging.load_query_image(data)          # validates + flattens transparency onto white
    ref_id = _store_ref(char_id, img, "manual", None)
    forget_ai_checks(char_id)
    trim_auto_refs(char_id)
    return {"id": ref_id, "url": f"/api/characters/refs/{ref_id}"}


def _item_image(item_id: int) -> "Image.Image | None":
    """Best-quality copy of an indexed drawing: re-read the original (read-only), else the cached preview."""
    import io
    from PIL import Image
    r = db.one("SELECT f.path, i.layer_index FROM items i JOIN files f ON f.id=i.file_id WHERE i.id=?", (item_id,))
    if r is None:
        return None
    try:
        for pic in imaging.open_drawing(Path(r["path"])):
            if pic.layer_index == r["layer_index"]:
                return pic.image
    except Exception as e:  # noqa: BLE001
        log.info("could not re-read %s (%s); using the cached preview", r["path"], e)
    from .indexer import preview_path
    p = preview_path(item_id)
    return Image.open(io.BytesIO(p.read_bytes())).convert("RGB") if p.exists() else None


def add_ref_from_item(char_id: int, item_id: int, kind: str = "manual") -> dict[str, Any]:
    """'Use as reference' on a drawing (manual), or an automatic pick."""
    if get(char_id) is None:
        raise KeyError("character not found")
    old = db.one("SELECT id, kind FROM character_refs WHERE char_id=? AND item_id=?", (char_id, item_id))
    if old and old["kind"] != "excluded":
        if kind == "manual" and old["kind"] == "auto":
            db.x("UPDATE character_refs SET kind='manual' WHERE id=?", (old["id"],))
            trim_auto_refs(char_id)
        return {"id": old["id"], "url": f"/api/characters/refs/{old['id']}"}
    if old:  # an automatic pick you removed earlier: choosing it by hand brings it back
        db.x("DELETE FROM character_refs WHERE id=?", (old["id"],))
    img = _item_image(item_id)
    if img is None:
        raise ValueError("That drawing can't be read")
    ref_id = _store_ref(char_id, img, kind, item_id)
    if kind == "manual":
        forget_ai_checks(char_id)
        trim_auto_refs(char_id)
    return {"id": ref_id, "url": f"/api/characters/refs/{ref_id}"}


def ref_file(ref_id: int) -> Path | None:
    r = db.one("SELECT char_id FROM character_refs WHERE id=?", (ref_id,))
    return ref_path(r["char_id"], ref_id) if r else None


def forget_ai_checks(char_id: int) -> None:
    db.x("DELETE FROM char_checks WHERE char_id=? AND source='ai' AND same=0", (char_id,))


def delete_ref(ref_id: int) -> None:
    r = db.one("SELECT char_id, kind FROM character_refs WHERE id=?", (ref_id,))
    if r is None:
        return
    forget_ai_checks(r["char_id"])
    p = ref_file(ref_id)
    if r["kind"] == "auto":   # remember you removed it, so "Fill" won't pick it again
        db.x("UPDATE character_refs SET kind='excluded', is_main=0 WHERE id=?", (ref_id,))
    else:
        db.x("DELETE FROM character_refs WHERE id=?", (ref_id,))
    if p:
        p.unlink(missing_ok=True)


def remove_item_ref(char_id: int, item_id: int) -> int:
    """Stop using this drawing as a reference (an automatic pick also won't be picked again)."""
    rows = db.q("SELECT id FROM character_refs WHERE char_id=? AND item_id=? AND kind<>'excluded'", (char_id, item_id))
    for r in rows:
        delete_ref(r["id"])
    return len(rows)


def set_main(ref_id: int) -> None:
    r = db.one("SELECT char_id FROM character_refs WHERE id=?", (ref_id,))
    if r is None:
        raise KeyError("reference not found")
    db.x("UPDATE character_refs SET is_main=0 WHERE char_id=?", (r["char_id"],))
    db.x("UPDATE character_refs SET is_main=1 WHERE id=?", (ref_id,))
    forget_ai_checks(r["char_id"])


# ---------------------------------------------------------------- automatic references
def _auto_limit(char_id: int) -> int:
    from . import prefs
    manual = db.one("SELECT COUNT(*) n FROM character_refs WHERE char_id=? AND kind='manual'", (char_id,))["n"]
    return max(0, int(prefs.get("auto_ref_limit")) - manual)


def trim_auto_refs(char_id: int) -> None:
    """Your own references take the places of automatic ones (limit = Settings value minus yours)."""
    autos = db.q("SELECT id FROM character_refs WHERE char_id=? AND kind='auto' ORDER BY id", (char_id,))
    for r in autos[_auto_limit(char_id):]:
        p = ref_file(r["id"])
        db.x("DELETE FROM character_refs WHERE id=?", (r["id"],))
        if p:
            p.unlink(missing_ok=True)


def _confirmed_items(char_id: int, name: str) -> list[int]:
    """Drawings known to show the character, best first: your ✓, then AI ✓ (most confident), then tags."""
    ids: list[int] = []
    for r in db.q("""SELECT item_id FROM char_checks WHERE char_id=? AND same=1
                     ORDER BY source='user' DESC, confidence DESC, checked_at""", (char_id,)):
        ids.append(r["item_id"])
    like = f"%{name}%"
    for r in db.q("SELECT id FROM items INDEXED BY items_chars WHERE layer_name IS NULL AND (user_characters LIKE ? OR characters LIKE ?) ORDER BY id", (like, like)):
        if r["id"] not in ids:
            ids.append(r["id"])
    no = {r["item_id"] for r in db.q("SELECT item_id FROM char_checks WHERE char_id=? AND same=0 AND source='user'", (char_id,))}
    return [i for i in ids if i not in no]


def fill_auto_refs(char_id: int) -> dict[str, Any]:
    """Copy confirmed drawings into the references, up to the limit, skipping near-identical copies
    (e.g. a PSD and its JPG export) so the references show the character in different drawings."""
    import numpy as np
    c = get(char_id)
    if c is None:
        raise KeyError("character not found")
    trim_auto_refs(char_id)
    want = _auto_limit(char_id) - db.one("SELECT COUNT(*) n FROM character_refs WHERE char_id=? AND kind='auto'", (char_id,))["n"]
    taken = {r["item_id"] for r in db.q("SELECT item_id FROM character_refs WHERE char_id=? AND item_id IS NOT NULL", (char_id,))}

    def h(iid: int) -> int | None:
        r = db.one("SELECT dhash FROM items WHERE id=?", (iid,))
        return (r["dhash"] or 0) & 0xFFFFFFFFFFFFFFFF if r else None

    used_hashes = [x for x in (h(i) for i in taken) if x is not None]
    added = 0
    for iid in _confirmed_items(char_id, c["name"]):
        if added >= want:
            break
        if iid in taken:
            continue
        hv = h(iid)
        if hv is None or any(bin(hv ^ u).count("1") <= 10 for u in used_hashes):
            continue  # the same picture is already a reference (other file format / copy)
        try:
            add_ref_from_item(char_id, iid, "auto")
        except Exception as e:  # noqa: BLE001
            log.info("auto reference %s skipped: %s", iid, e)
            continue
        used_hashes.append(hv)
        added += 1
    return {"added": added, "refs": refs(char_id), "limit": _auto_limit(char_id)}


def build_profile(char_id: int, notes: str = "") -> dict[str, Any]:
    """Let the vision model study each reference image, then merge into one description.

    One image per call keeps it within what a small model on a 4 GB GPU handles well.
    Returns a suggestion only; the user reviews it and saves it.
    """
    c = get(char_id)
    if c is None:
        raise KeyError("character not found")
    images = [ref_path(char_id, r["id"]) for r in refs(char_id)]
    images = [p for p in images if p.exists()]
    if not images:
        raise ValueError("Upload at least one reference image first")
    per_image: list[list[str]] = []
    for p in images:
        feats = ollama.describe_character_ref(p.read_bytes(), c["name"], notes)
        if feats:
            per_image.append(feats)
    if not per_image:
        raise ollama.OllamaError("The model returned nothing useful. Try again or use clearer images.")
    description = ollama.merge_character_profile(c["name"], per_image, notes)
    return {"description": description, "per_image": per_image}


# =============================================================================== recognition
# A small model guesses characters while describing drawings and is too generous ("a dragon -> Mira").
# For characters that have reference images we double-check with one side-by-side picture
# (reference | drawing), and remember every answer so nothing is checked twice.
import threading

import numpy as np
from PIL import Image, ImageDraw

_conf_cache = [8, 0.0]


def check_size() -> int:
    """Settings → 'Picture size for character checks' (pixels per side)."""
    from . import prefs
    try:
        return max(256, min(1024, int(prefs.get("check_size"))))
    except Exception:  # noqa: BLE001
        return 512


def min_confidence() -> int:
    """Settings → 'AI confidence needed for a yes' (re-read every few seconds)."""
    now = time.time()
    if now - _conf_cache[1] > 5:
        from . import prefs
        _conf_cache[0] = max(1, min(10, int(prefs.get("min_confidence"))))
        _conf_cache[1] = now
    return _conf_cache[0]

db.x("CREATE INDEX IF NOT EXISTS items_chars ON items(layer_name, characters, user_characters)")
db.x("""CREATE TABLE IF NOT EXISTS char_checks (
    item_id    INTEGER NOT NULL,
    char_id    INTEGER NOT NULL,
    same       INTEGER NOT NULL,      -- 1 = it is the character, 0 = it is not
    confidence INTEGER,
    source     TEXT NOT NULL,         -- 'ai' or 'user'
    checked_at REAL NOT NULL,
    PRIMARY KEY (item_id, char_id)
)""")
db.x("CREATE INDEX IF NOT EXISTS char_checks_char ON char_checks(char_id, same)")
_kc = {r["name"] for r in db.q("PRAGMA table_info(char_checks)")}
if "v" not in _kc:
    # which version of the AI check gave the answer, so answers from a faulty version can be redone
    db.x("ALTER TABLE char_checks ADD COLUMN v INTEGER NOT NULL DEFAULT 1")
CHECK_VERSION = 7          # 7: drawings with a description get the short question (no describing first)
db.x("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
if db.one("SELECT 1 FROM app_settings WHERE key='migr_strict_check_v1'") is None:
    # the previous check ("different colours = different character, answer false") made the AI say "different"
    # to almost everything: forget the AI's plain "no" answers of the last 12 hours, so they're checked again
    n = db.one("SELECT COUNT(*) n FROM char_checks WHERE source='ai' AND same=0 AND checked_at > ?",
               (time.time() - 12 * 3600,))["n"]
    db.x("DELETE FROM char_checks WHERE source='ai' AND same=0 AND checked_at > ?", (time.time() - 12 * 3600,))
    db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('migr_strict_check_v1', 'true')")
    if n:
        log.info("forgot %d AI 'no' answers from the too-strict check, they will be checked again", n)
if "prob" not in _kc:
    db.x("ALTER TABLE char_checks ADD COLUMN prob REAL")     # the model's real probability (0..1), from version 6
_cc = {r["name"] for r in db.q("PRAGMA table_info(characters)")}
if "ai_features" not in _cc:
    db.x("ALTER TABLE characters ADD COLUMN ai_features TEXT")
    db.x("ALTER TABLE characters ADD COLUMN ai_features_key TEXT")
if "unsure" not in _kc:
    # 1 = the AI said "same character" but less sure than Settings asks: counts as no, shown under "Maybe"
    db.x("ALTER TABLE char_checks ADD COLUMN unsure INTEGER NOT NULL DEFAULT 0")


def by_name(name: str) -> dict[str, Any] | None:
    r = db.one("SELECT id, name, aliases, description FROM characters WHERE name=? COLLATE NOCASE", (name.strip(),))
    return dict(r) if r else None


def _panel(img: Image.Image, size: int, label: str) -> Image.Image:
    panel = Image.new("RGB", (size, size + 28), (255, 255, 255))
    im = img.copy()
    im.thumbnail((size - 8, size - 8), Image.Resampling.LANCZOS)
    panel.paste(im, ((size - im.width) // 2, 28 + (size - im.height) // 2))
    ImageDraw.Draw(panel).text((8, 8), label, fill=(0, 0, 0))
    return panel


def side_by_side(char_id: int, drawing_jpeg: bytes, size: int = 384) -> bytes | None:
    import io
    files = [ref_path(char_id, r["id"]) for r in refs(char_id)]   # main reference is first
    files = [p for p in files if p.exists()]
    if not files:
        return None
    ref = Image.open(files[0]).convert("RGB")
    drawing = Image.open(io.BytesIO(drawing_jpeg)).convert("RGB")
    out = Image.new("RGB", (size * 2 + 12, size + 28), (40, 40, 40))
    out.paste(_panel(ref, size, "REFERENCE"), (0, 0))
    out.paste(_panel(drawing, size, "DRAWING"), (size + 12, 0))
    return imaging.encode_jpeg(out, size * 2 + 12, quality=88)


CHECK_REFS = 3          # references per check (test 6: 3 beat 1, 2 and 4)
_ref_cache: dict[int, tuple[str, list[bytes]]] = {}
_ref_lock = threading.Lock()


def _refs_key(char_id: int) -> str:
    parts = [ollama.check_model(), str(check_size())]
    for r in refs(char_id)[:CHECK_REFS]:
        p = ref_path(char_id, r["id"])
        parts.append(f"{r['id']}:{p.stat().st_mtime if p.exists() else 0}")
    return "|".join(parts)


def check_refs(char_id: int) -> list[bytes]:
    """The ★ main reference and the next two, each as its own picture (kept in memory while they don't change)."""
    key = _refs_key(char_id)
    with _ref_lock:
        hit = _ref_cache.get(char_id)
        if hit and hit[0] == key:
            return hit[1]
    out = []
    size = check_size()
    for r in refs(char_id)[:CHECK_REFS]:
        p = ref_path(char_id, r["id"])
        if p.exists():
            im = Image.open(p).convert("RGB")
            im.thumbnail((size, size), Image.Resampling.LANCZOS)
            out.append(imaging.encode_jpeg(im, size, quality=88))
    with _ref_lock:
        _ref_cache[char_id] = (key, out)
    return out


def features(char: dict[str, Any]) -> str:
    """What the AI sees in the character's references, written once (remade when the references or the check
    model change) and used in every check."""
    key = _refs_key(char["id"])
    r = db.one("SELECT ai_features, ai_features_key FROM characters WHERE id=?", (char["id"],))
    if r and r["ai_features"] and r["ai_features_key"] == key:
        return r["ai_features"]
    imgs = check_refs(char["id"])
    if not imgs:
        return ""
    text = ollama.character_features(imgs, char["name"], char.get("description") or "")
    db.x("UPDATE characters SET ai_features=?, ai_features_key=? WHERE id=?", (text, key, char["id"]))
    log.info("what the AI sees in %s's references: %s", char["name"], text[:200])
    return text


_found_cache = [0.9, 0.0]


def found_probability() -> float:
    """Settings → 'Probability needed for found' (0.5..0.99). Between 50 % and this: unsure (shown in Maybe)."""
    now = time.time()
    if now - _found_cache[1] > 5:
        from . import prefs
        _found_cache[0] = max(50, min(99, int(prefs.get("found_probability")))) / 100
        _found_cache[1] = now
    return _found_cache[0]


def check(char: dict[str, Any], item_id: int, force: bool = False) -> bool | None:
    """True/False = is/isn't this character. None = can't check (no references / no preview).

    Two levels: probability ≥ the Settings value (default 90 %) = found; 50 % up to that = unsure (counts as not
    found, shown first under "Maybe …?" for your ✓/✕); below 50 % = no."""
    if not force:
        r = db.one("SELECT same FROM char_checks WHERE item_id=? AND char_id=?", (item_id, char["id"]))
        if r is not None:
            return bool(r["same"])
    from . import looks
    if looks.blank_item(item_id):
        return False      # empty preview: nothing to recognise (and nothing stored, so nothing to undo later)
    from .indexer import get_llm_image
    img = get_llm_image(item_id)
    if img is None:
        return None
    ref_imgs = check_refs(char["id"])
    if not ref_imgs:
        return None
    im = Image.open(io.BytesIO(img)).convert("RGB")
    im.thumbnail((check_size(), check_size()), Image.Resampling.LANCZOS)
    drawing = imaging.encode_jpeg(im, check_size(), quality=88)
    cap = db.one("SELECT caption FROM items WHERE id=?", (item_id,))
    same, prob, saw = ollama.verify_character(ref_imgs, drawing, char["name"], features(char),
                                              cap["caption"] if cap else None)
    ok = prob >= found_probability()
    unsure = int(not ok and prob >= 0.5)
    r = db.one("SELECT f.path FROM items i JOIN files f ON f.id=i.file_id WHERE i.id=?", (item_id,))
    log.info("check %s · %s: %s (%.0f%%)%s", char["name"], r["path"].rsplit("/", 1)[-1] if r else f"drawing {item_id}",
             "YES" if ok else "unsure" if unsure else "no", prob * 100, f" · saw: {saw}" if saw else "")
    db.x("""INSERT INTO char_checks(item_id, char_id, same, confidence, source, checked_at, unsure, v, prob) VALUES (?,?,?,?, 'ai', ?, ?, ?, ?)
            ON CONFLICT(item_id, char_id) DO UPDATE SET same=excluded.same, confidence=excluded.confidence,
            source='ai', checked_at=excluded.checked_at, unsure=excluded.unsure, v=excluded.v, prob=excluded.prob
            WHERE char_checks.source <> 'user'""",
         (item_id, char["id"], int(ok), int(round(prob * 10)), time.time(), unsure, CHECK_VERSION, prob))
    r = db.one("SELECT same FROM char_checks WHERE item_id=? AND char_id=?", (item_id, char["id"]))
    return bool(r["same"])


AUTO_TOP = 2          # characters checked per new drawing (the ones it looks most like)
AUTO_MIN_RANK = 0.80  # ... and only if the drawing is in that character's top 20 % by likeness (sketches: top 50 %)


def check_new_drawings(limit: int = 4) -> int:
    """New and changed drawings: find which of your characters each one most likely shows (picture likeness,
    so no AI request is spent on unlikely ones), then ask the AI about those, neutrally (it isn't told which one
    is expected: in tests, hinting made the model say yes too easily). Results land like any other check: found,
    unsure (in Maybe) or no. Returns how many drawings were handled."""
    from . import looks, prefs
    if not prefs.get("auto_check_new"):
        return 0
    rows = db.q("SELECT item_id FROM char_check_queue ORDER BY added LIMIT ?", (limit,))
    if not rows:
        return 0
    chars = [dict(c) for c in db.q("SELECT id, name, aliases, description FROM characters") if refs(c["id"])]
    for r in rows:
        iid = r["item_id"]
        db.x("DELETE FROM char_check_queue WHERE item_id=?", (iid,))
        if not chars or looks.blank_item(iid):
            continue
        scored = []
        for c in chars:
            res = looks.character_scores(c["id"])
            if res is None:
                continue
            rank = looks.percentile(res, iid)
            if rank is None:
                continue
            need = 0.5 if looks.is_sketch(res, iid) else AUTO_MIN_RANK
            if rank >= need:
                scored.append((rank, c))
        scored.sort(key=lambda t: -t[0])
        name = db.one("SELECT f.path FROM items i JOIN files f ON f.id=i.file_id WHERE i.id=?", (iid,))
        fname = name["path"].rsplit("/", 1)[-1] if name else f"drawing {iid}"
        if not scored:
            log.info("new drawing %s: doesn't look like any of your characters, not checked", fname)
            continue
        found = []
        for rank, c in scored[:AUTO_TOP]:
            if check(c, iid):
                _set_ai_tag(iid, c["name"], True)
                found.append(c["name"])
        log.info("new drawing %s: checked %s -> %s", fname, ", ".join(c["name"] for _, c in scored[:AUTO_TOP]),
                 ", ".join(found) or "none found (unsure ones are in Maybe)")
    return len(rows)


def filter_claimed(item_id: int, names: list[str]) -> list[str]:
    """Used while describing a drawing: keep only characters that pass the side-by-side check."""
    keep = []
    from . import looks
    if names and looks.blank_item(item_id):
        log.info("drawing %s: the AI named %s, but its preview is empty -> not checked", item_id, ", ".join(names))
        return []
    for n in names:
        c = by_name(n)
        if c is None:
            continue
        if looks.too_different(looks.character_scores(c["id"]), item_id):
            log.info("check %s · drawing %s: the AI named it, but it looks too different -> not checked", c["name"], item_id)
            continue
        try:
            verdict = check(c, item_id)
        except ollama.OllamaError:
            verdict = None
        if verdict is None and refs(c["id"]):
            continue  # couldn't verify although we could have: leave it out rather than guess
        if verdict is not False:
            keep.append(c["name"])
    return keep


def _set_ai_tag(item_id: int, name: str, present: bool) -> None:
    r = db.one("SELECT characters FROM items WHERE id=?", (item_id,))
    if r is None:
        return
    cur = [x.strip() for x in (r["characters"] or "").split(",") if x.strip()]
    cur = [x for x in cur if x.lower() != name.lower()]
    if present:
        cur.append(name)
    db.x("UPDATE items SET characters=? WHERE id=?", (", ".join(cur), item_id))
    db.refresh_fts(item_id)


# Work that follows your yes/no (new automatic references, the drawing's search text) runs here, one job at a time,
# so the page gets its answer at once and two quick answers can't add the same reference twice.
from concurrent.futures import ThreadPoolExecutor as _Pool
_later = _Pool(max_workers=1, thread_name_prefix="after-verdict")


def _quietly(fn, *args) -> None:
    try:
        fn(*args)
    except Exception as e:  # noqa: BLE001
        log.info("after your answer: %s failed: %s", getattr(fn, "__name__", fn), e)


def later(fn, *args) -> None:
    """Run fn(*args) after the current answer, in the background."""
    _later.submit(_quietly, fn, *args)


def user_verdict(item_id: int, name: str, same: bool) -> None:
    """You said 'this is / isn't X'. Stored as the final answer; the AI never overrides it."""
    c = by_name(name)
    if c is None:
        raise KeyError("character not found")
    db.x("""INSERT INTO char_checks(item_id, char_id, same, confidence, source, checked_at, unsure) VALUES (?,?,?,10,'user',?,0)
            ON CONFLICT(item_id, char_id) DO UPDATE SET same=excluded.same, confidence=10, source='user',
            checked_at=excluded.checked_at, unsure=0""", (item_id, c["id"], int(same), time.time()))
    _set_ai_tag(item_id, c["name"], same)
    if same:
        # topping up the automatic references can read the drawing from disk: not while you wait
        _later.submit(_quietly, after_found, c["id"], True)
    if not same:  # also drop it from your own tags
        r = db.one("SELECT user_characters FROM items WHERE id=?", (item_id,))
        keep = [x.strip() for x in (r["user_characters"] or "").split(",") if x.strip() and x.strip().lower() != c["name"].lower()]
        db.x("UPDATE items SET user_characters=? WHERE id=?", (", ".join(keep), item_id))
        db.refresh_fts(item_id)


_COLOUR = (r"(?:(?:light|dark|pale|bright|deep|pastel|neon|golden|silver)[ -])?"
           r"(?:red|crimson|scarlet|maroon|orange|yellow|gold|golden|green|teal|turquoise|cyan|blue|navy|azure|purple|"
           r"violet|lilac|magenta|pink|rose|brown|tan|beige|cream|ivory|black|white|grey|gray|silver|ginger|amber)"
           r"(?:ish)?(?:-(?:coloured|colored|tinted))?")
_COLOUR_RUN = re.compile(rf"\b{_COLOUR}(?:\s*(?:,|and|/|-|&)\s*{_COLOUR})*\b", re.I)


def shape_text(text: str) -> str:
    """The description without colour words, to compare with sketches and lineart (which have no colours):
    "black and white striped fur, blue eyes" -> "striped fur, eyes"."""
    t = _COLOUR_RUN.sub("", text or "")
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s+([,.;])", r"\1", t)
    t = re.sub(r"([,;])\s*(?=[,;])", "", t)
    return t.strip(" ,;")


# ------------------------------------------------------------------------------- scanning
scans: dict[int, dict[str, Any]] = {}
_scan_lock = threading.Lock()


def candidates(char_id: int, limit: int) -> list[int]:
    """Drawings most likely to show the character, not checked yet: similar description + colours."""
    from .search import cache
    c = cache.get()
    char = get(char_id)
    if char is None or not len(c.ids):
        return []
    score = np.zeros(len(c.ids), dtype=np.float32)
    # colour palette similarity to the reference images
    hists = []
    for p in [ref_path(char_id, r["id"]) for r in refs(char_id)]:
        if p.exists():
            hists.append(np.frombuffer(imaging.color_hist(Image.open(p).convert("RGB")), dtype=np.float32))
    if hists:
        score += np.max(np.stack([np.minimum(c.color, h).sum(axis=1) for h in hists]), axis=0)
    # description similarity (text embedding of what the AI saw in each drawing). Sketches are compared with the
    # description without its colour words, since a pencil drawing's description has no colours to match.
    shape_score = np.zeros(len(c.ids), dtype=np.float32)
    if len(c.emb_ids) and char.get("description"):
        try:
            texts = [char["description"], shape_text(char["description"]) or char["description"]]
            qv = ollama.embed(texts)
            if qv is not None and qv.shape[1] == c.emb.shape[1]:
                sims, shape_sims = c.emb @ qv[0], c.emb @ qv[1]
                for j, iid in enumerate(c.emb_ids):
                    k = c.pos.get(int(iid))
                    if k is not None:
                        score[k] += float(sims[j]) * 1.5
                        shape_score[k] = float(shape_sims[j])
        except ollama.OllamaError:
            pass
    # picture likeness (if the picture model is set up): by far the best guide. Rank by it first, with the
    # colour + description score as a small tie-breaker; skip the drawings that look least like the character.
    from . import looks
    res = looks.character_scores(char_id)
    skip = None
    if res is not None and len(score):
        order = np.argsort(score)
        old_pct = np.empty(len(score), np.float32)
        old_pct[order] = np.arange(len(score), dtype=np.float32) / max(1, len(score) - 1)
        img_pct = np.full(len(score), 0.5, np.float32)      # no vector yet: neutral
        rank = res["rank"]
        # sketches are ranked by description against the other sketches only: next to coloured drawings their
        # grey palette always scores low, which buried them
        sk = np.array(sorted(k for k in (c.pos.get(int(i)) for i in res["low"] if int(i) not in res.get("blank", ()))
                             if k is not None), dtype=np.int64)
        if len(sk):
            o = np.argsort(shape_score[sk])
            old_pct[sk[o]] = np.arange(len(sk), dtype=np.float32) / max(1, len(sk) - 1)
        skip = np.zeros(len(score), bool)
        for j, iid in enumerate(res["ids"]):
            k = c.pos.get(int(iid))
            if k is not None:
                if int(iid) in res.get("blank", ()):
                    img_pct[k] = 0.0
                    skip[k] = True          # empty preview: never checked
                elif int(iid) in res["low"]:
                    # sketch / lineart: ranked by the look like everything else, with the description (without its
                    # colour words, ranked among sketches) as a tie-breaker; never skipped. Test 8 on a real library:
                    # "the better of look or description" put fewer of the confirmed sketches in the top 300 (14 of 45)
                    # than letting the look lead (15-19), once SAI 1 files had full-size pictures.
                    img_pct[k] = rank[j]
                else:
                    img_pct[k] = rank[j]
                    skip[k] = rank[j] < looks.skip_share()
        score = img_pct * 2.0 + old_pct * 0.5
    done = {r["item_id"] for r in db.q("SELECT item_id FROM char_checks WHERE char_id=?", (char_id,))}
    done |= {r["id"] for r in db.q("SELECT id FROM items WHERE layer_name IS NOT NULL")}   # layers: never
    out = []
    for k in np.argsort(-score):
        if skip is not None and skip[k]:
            continue         # looks too different from the character: not worth an AI check
        iid = int(c.ids[k])
        if iid not in done:
            out.append(iid)
        if len(out) >= limit:
            break
    return out


def _scan(char_id: int, limit: int) -> None:
    st = scans[char_id]
    try:
        char = get(char_id)
        ids = candidates(char_id, limit)
        st.update(total=len(ids), done=0, found=0)
        log.info("Find more %s: checking the %d most likely drawings", char["name"], len(ids))
        from .indexer import state
        st["skipped"] = 0
        fails = 0
        for iid, verdict, err in ollama.run_parallel(lambda i: check(char, i), ids, lambda: bool(st.get("stop"))):
            if err is not None:
                # one drawing failing shouldn't end the scan; it isn't stored, so the next run retries it
                st["skipped"] += 1
                fails += 1
                st["last_error"] = str(err)
                if fails >= 4 * ollama.parallel():
                    raise ollama.OllamaError("Ollama failed 4 times in a row: " + str(err))
                time.sleep(5)
                continue
            fails = 0
            st["done"] += 1
            if verdict:
                st["found"] += 1
                _set_ai_tag(iid, char["name"], True)
                state.bump()
        if st["found"]:
            st["phase"] = "references"
            res = after_found(char_id, background_profile=False)
            st.update(refs_added=res["refs_added"], profile_written=res["profile_written"])
        st["state"] = "stopped" if st.get("stop") else "done"
        log.info("Find more %s %s: %d of %d checked, %d found%s%s", char["name"],
                 "stopped" if st.get("stop") else "finished", st["done"], st["total"], st["found"],
                 f", {st['refs_added']} references added" if st.get("refs_added") else "",
                 f", {st['skipped']} failed (last: {st.get('last_error')})" if st.get("skipped") else "")
    except Exception as e:  # noqa: BLE001
        log.exception("character scan failed")
        st.update(state="error", error=str(e))
    finally:
        st["finished"] = time.time()


def start_scan(char_id: int, limit: int = 150) -> dict[str, Any]:
    if not refs(char_id):
        raise ValueError("Add at least one reference image first")
    from . import batch
    if batch.running():
        raise ValueError("“Build everything” is running and already checks all characters.")
    with _scan_lock:
        cur = scans.get(char_id)
        if cur and cur.get("state") == "running":
            return cur
        if any(s.get("state") == "running" for s in scans.values()):
            raise ValueError("Another character is being scanned. Wait for it to finish.")
        scans[char_id] = {"state": "running", "total": 0, "done": 0, "found": 0, "started": time.time()}
        threading.Thread(target=_scan, args=(char_id, limit), daemon=True, name=f"scan-{char_id}").start()
        return scans[char_id]


def stop_scan(char_id: int) -> None:
    if char_id in scans:
        scans[char_id]["stop"] = True


def check_stats(char_id: int) -> dict[str, int]:
    """What has been decided about this character so far (shown on the card)."""
    r = db.one("""SELECT SUM(source='ai' AND same=1) ai_yes, SUM(source='ai' AND same=0) ai_no,
                         SUM(source='ai' AND same=0 AND unsure=1) ai_unsure,
                         SUM(source='user' AND same=1) user_yes, SUM(source='user' AND same=0) user_no,
                         COUNT(*) checked FROM char_checks WHERE char_id=?""", (char_id,))
    total = db.one("SELECT COUNT(*) n FROM items WHERE layer_name IS NULL")["n"]
    out = {k: int(r[k] or 0) for k in ("ai_yes", "ai_no", "ai_unsure", "user_yes", "user_no", "checked")}
    out["unchecked"] = max(0, total - out["checked"])
    out["total"] = total
    return out


def forget_ai_finds(char_id: int) -> dict[str, int]:
    """Take back everything the AI decided was this character: its "yes" answers, the character tag it put
    on drawings (also from descriptions) and automatic references made from those drawings. Kept: your own ✓/✕,
    your tags, references you added yourself, and drawings with the name in the file or folder name."""
    c = get(char_id)
    if c is None:
        raise KeyError("character not found")
    yes = {r["item_id"] for r in db.q("SELECT item_id FROM char_checks WHERE char_id=? AND source='ai' AND same=1", (char_id,))}
    mine = {r["item_id"] for r in db.q("SELECT item_id FROM char_checks WHERE char_id=? AND source='user' AND same=1", (char_id,))}
    db.x("DELETE FROM char_checks WHERE char_id=? AND source='ai' AND same=1", (char_id,))
    like = f"%{c['name']}%"
    untagged = 0
    for r in db.q("SELECT id, characters FROM items INDEXED BY items_chars WHERE layer_name IS NULL AND characters LIKE ?", (like,)):
        names = [x.strip().lower() for x in (r["characters"] or "").split(",")]
        if c["name"].lower() in names and r["id"] not in mine:
            _set_ai_tag(r["id"], c["name"], False)
            untagged += 1
    keep = mine | {r["id"] for r in db.q("SELECT id FROM items INDEXED BY items_chars WHERE layer_name IS NULL AND user_characters LIKE ?", (like,))}
    try:      # the name in the file / folder name also counts as confirmed
        keep |= {r[0] for r in db.q("SELECT rowid FROM items_fts WHERE items_fts MATCH ?", (f'path_text:"{c["name"].lower()}"*',))}
    except Exception:  # noqa: BLE001
        pass
    removed_refs = 0
    for r in db.q("SELECT id, item_id FROM character_refs WHERE char_id=? AND kind='auto'", (char_id,)):
        if r["item_id"] not in keep:
            p = ref_file(r["id"])
            db.x("DELETE FROM character_refs WHERE id=?", (r["id"],))
            if p:
                p.unlink(missing_ok=True)
            removed_refs += 1
    log.info("Forget AI finds for %s: %d AI answers, %d AI tags and %d automatic references removed",
             c["name"], len(yes), untagged, removed_refs)
    return {"answers": len(yes), "tags": untagged, "refs": removed_refs}


def reset_ai_checks(char_id: int) -> int:
    """Forget the AI's "no" answers (and unsure ones) for this character, so those drawings can be checked again
    by Find more / Build everything. The AI's "yes" answers and all of yours are kept (to take back AI yeses,
    use Forget AI finds). Nothing is started."""
    n = db.one("SELECT COUNT(*) n FROM char_checks WHERE char_id=? AND source='ai' AND same=0", (char_id,))["n"]
    db.x("DELETE FROM char_checks WHERE char_id=? AND source='ai' AND same=0", (char_id,))
    c = get(char_id)
    log.info("Check again for %s: forgot %d AI 'no' answers", c["name"] if c else char_id, n)
    return n


# ------------------------------------------------------------------------------- automatic follow-up
_profile_busy: set[int] = set()


def write_missing_profile(char_id: int) -> bool:
    """Write a description for a character that has references but no description (uses the AI)."""
    c = get(char_id)
    if c is None or (c.get("description") or "").strip() or not refs(char_id) or char_id in _profile_busy:
        return False
    _profile_busy.add(char_id)
    try:
        prof = build_profile(char_id)
        cur = get(char_id)
        if cur and not (cur.get("description") or "").strip():   # you may have typed one meanwhile
            save(cur["name"], cur.get("aliases") or "", prof["description"], char_id)
            log.info("wrote a description for %s from %d references", cur["name"], len(prof["per_image"]))
            return True
    except Exception as e:  # noqa: BLE001
        log.info("could not write a description for %s: %s", c["name"], e)
    finally:
        _profile_busy.discard(char_id)
    return False


def after_found(char_id: int, background_profile: bool = True) -> dict[str, Any]:
    """New drawings of this character were confirmed: top up its automatic references and, if it has
    no description yet, write one. Both follow the switches on the Settings page."""
    from . import prefs
    out = {"refs_added": 0, "profile_written": False}
    if prefs.get("auto_fill_refs"):
        try:
            out["refs_added"] = fill_auto_refs(char_id)["added"]
        except Exception as e:  # noqa: BLE001
            log.info("automatic references failed: %s", e)
    if prefs.get("auto_profile") and ollama.enabled():
        if background_profile:
            threading.Thread(target=write_missing_profile, args=(char_id,), daemon=True).start()
        else:
            out["profile_written"] = write_missing_profile(char_id)
    return out
