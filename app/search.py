"""Text search (keywords + embeddings + your OC names) and image search (screenshot -> file)."""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from . import imaging, ollama
from concurrent.futures import ThreadPoolExecutor
from .config import settings
from .db import db
from .indexer import get_llm_image, state

log = logging.getLogger("search")

LAYERED = {".psd", ".psb", ".clip", ".lip", ".kra", ".ora", ".procreate", ".sai", ".sai2", ".xcf"}
UNREADABLE_SOURCES = (".sai", ".sai2")
STOP = {
    "a", "an", "the", "of", "with", "and", "or", "in", "on", "at", "to", "my", "me", "is", "are",
    "for", "by", "from", "that", "this", "where", "show", "find", "picture", "drawing", "image",
    "art", "some", "any", "her", "his", "their", "its", "who", "which",
}


# ============================================================================ shared helpers
def _popcount64(a: np.ndarray) -> np.ndarray:
    return np.bitwise_count(a) if hasattr(np, "bitwise_count") else np.unpackbits(a.view(np.uint8)).reshape(-1, 64).sum(1)


def _u64(v: int) -> np.uint64:
    return np.uint64(v & 0xFFFFFFFFFFFFFFFF)


class _Cache:
    """In-memory arrays rebuilt lazily when the index version changes."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.version = -1
        self.ids = np.zeros(0, dtype=np.int64)
        self.pos: dict[int, int] = {}
        self.dh = np.zeros(0, dtype=np.uint64)
        self.ph = np.zeros(0, dtype=np.uint64)
        self.color = np.zeros((0, 128), dtype=np.float32)
        self.orb_des = np.zeros((0, 32), dtype=np.uint8)
        self.orb_owner = np.zeros(0, dtype=np.int32)
        self.orb_slices: dict[int, tuple[int, int]] = {}
        self.orb_xy = np.zeros((0, 2), dtype=np.float32)
        self.emb_ids = np.zeros(0, dtype=np.int64)
        self.emb = np.zeros((0, 1), dtype=np.float32)
        # big libraries: a lighter copy (the strongest points of each drawing) for a quick first pass
        self.quick_des: np.ndarray | None = None
        self.quick_owner = np.zeros(0, dtype=np.int32)
        self.emb_pos: dict[int, int] = {}
        self.built_at = 0.0
        self.build_seconds = 0.0
        self._starts = np.zeros(0, dtype=np.int64)
        self._counts = np.zeros(0, dtype=np.int64)

    def load(self) -> None:
        """Read everything from the database (slow on a big library: it runs in the background).
        Arrays are sized up front and filled row by row with as little Python work as possible, and other
        requests get the processor every few hundred rows, so the Library and searches stay quick meanwhile."""
        t0 = time.time()
        tot = db.one("SELECT COUNT(*) n, COALESCE(SUM(CASE WHEN orb IS NOT NULL AND orb_count > 0 THEN orb_count END), 0) p "
                     "FROM items")
        n_cap, p_cap = max(int(tot["n"]), 1), max(int(tot["p"]), 1)
        ids = np.zeros(n_cap, np.int64)
        dh = np.zeros(n_cap, np.uint64)
        ph = np.zeros(n_cap, np.uint64)
        color = np.zeros((n_cap, 128), np.float32)
        counts = np.zeros(n_cap, np.int64)
        scale = np.ones((n_cap, 2), np.float32)              # keeps each drawing's proportions (see _aspect)
        des = np.empty((p_cap, 32), np.uint8)
        xy = np.empty((p_cap, 2), np.float32)
        emb_ids, embs = [], []
        mask = 0xFFFFFFFFFFFFFFFF
        k = start = 0
        for r in db.iter("SELECT id, width, height, dhash, phash, color, orb, orb_count, embedding, "
                         "embed_model FROM items ORDER BY id"):
            if k >= n_cap:                                   # drawings added while reading
                n_cap *= 2
                ids, dh, ph, counts = (np.resize(a, n_cap) for a in (ids, dh, ph, counts))
                color = np.resize(color, (n_cap, 128)); scale = np.resize(scale, (n_cap, 2))
            ids[k] = r["id"]
            dh[k] = (r["dhash"] or 0) & mask
            ph[k] = (r["phash"] or 0) & mask
            if r["color"]:
                color[k] = np.frombuffer(r["color"], dtype=np.float32)
            else:
                color[k] = 0.0
            c = r["orb_count"] or 0
            blob = r["orb"]
            if c and blob:
                if start + c > p_cap:
                    p_cap = max(p_cap * 2, start + c)
                    des = np.resize(des, (p_cap, 32)); xy = np.resize(xy, (p_cap, 2))
                xy[start:start + c] = np.frombuffer(blob, dtype=np.float32, count=c * 2).reshape(c, 2)
                des[start:start + c] = np.frombuffer(blob, dtype=np.uint8, count=c * 32, offset=c * 8).reshape(c, 32)
                w, h = max(r["width"] or 1, 1), max(r["height"] or 1, 1)
                m = float(max(w, h))
                scale[k] = (w / m, h / m)
                counts[k] = c
                start += c
            else:
                counts[k] = 0
            if r["embedding"] and r["embed_model"] == settings.embed_model:
                emb_ids.append(r["id"])
                embs.append(np.frombuffer(r["embedding"], dtype=np.float32).copy())
            k += 1
            if k % 400 == 0:
                time.sleep(0)                                # let waiting requests run
        n = k
        counts = counts[:n]
        self.ids = ids[:n].copy()
        self.pos = {int(i): j for j, i in enumerate(self.ids)}
        self.dh = dh[:n].copy()
        self.ph = ph[:n].copy()
        self.color = color[:n].copy() if n else np.zeros((0, 128), np.float32)
        del color, dh, ph, ids
        owner = np.repeat(np.arange(n, dtype=np.int32), counts)
        self.orb_owner = owner
        self.orb_des = des[:start] if start < len(des) else des
        if start < len(des):
            self.orb_des = self.orb_des.copy()
        del des
        # points scaled by the longest side (as _aspect does), half precision: plenty
        self.orb_xy = (xy[:start] * scale[:n][owner]).astype(np.float16)
        del xy, scale
        starts = np.concatenate([[0], np.cumsum(counts)[:-1]]) if n else np.zeros(0, np.int64)
        has = np.nonzero(counts)[0]
        self.orb_slices = {int(j): (int(starts[j]), int(starts[j] + counts[j])) for j in has}
        self._starts, self._counts = starts, counts
        self.emb_ids = np.array(emb_ids, dtype=np.int64)
        self.emb = np.stack(embs) if embs else np.zeros((0, 1), np.float32)
        del embs
        self.emb_pos = {int(i): j for j, i in enumerate(self.emb_ids)}
        self._build_quick()
        self.built_at = time.time()
        self.build_seconds = self.built_at - t0
        log.info("search cache rebuilt in %.1fs: %d items, %d orb descriptors, %d embeddings%s",
                 self.build_seconds, n, len(self.orb_des), len(self.emb_ids),
                 ", two-pass picture search" if self.quick_des is not None else "")

    def with_texts(self, ids: set) -> "_Cache":
        """A copy with the embeddings of these drawings refreshed (after the AI described them)."""
        import copy
        rows = []
        idl = list(ids)
        for a in range(0, len(idl), 500):
            part = idl[a:a + 500]
            rows += db.q(f"SELECT id, embedding, embed_model FROM items WHERE id IN ({','.join('?' * len(part))})",
                         tuple(part))
        new = copy.copy(self)
        emb, emb_ids, pos = new.emb, new.emb_ids, dict(new.emb_pos)
        add_ids, add_vecs = [], []
        changed = False
        for r in rows:
            ok = r["embedding"] and r["embed_model"] == settings.embed_model
            v = np.frombuffer(r["embedding"], dtype=np.float32) if ok else None
            k = pos.get(int(r["id"]))
            if v is not None and emb.shape[0] and v.shape[0] != emb.shape[1]:
                continue                                   # a different embedding model: wait for a rebuild
            if k is not None and v is not None:
                if not changed:
                    emb, changed = emb.copy(), True
                emb[k] = v
            elif k is None and v is not None:
                add_ids.append(int(r["id"]))
                add_vecs.append(v)
        if add_ids:
            emb = np.vstack([emb, np.stack(add_vecs)]) if emb.shape[0] else np.stack(add_vecs)
            emb_ids = np.concatenate([emb_ids, np.array(add_ids, dtype=np.int64)])
            for i in add_ids:
                pos[i] = len(pos)
        new.emb, new.emb_ids, new.emb_pos = emb, emb_ids, pos
        return new

    def _build_quick(self) -> None:
        if len(self.orb_des) < QUICK_FROM:
            self.quick_des = None
            self.quick_owner = np.zeros(0, dtype=np.int32)
            return
        # points are stored grouped by scale (fine details first); take them evenly across all scales, so the
        # quick pass still finds a drawing that the screenshot shows bigger or smaller than it is stored.
        # Same picks as _spread() for every drawing, worked out for all of them at once.
        counts = self._counts
        has = counts > 0
        a, c = self._starts[has], counts[has]
        k = np.minimum(c, QUICK_PER_ITEM)
        first = np.concatenate([[0], np.cumsum(k)[:-1]])
        j = np.arange(int(k.sum())) - np.repeat(first, k)        # 0..k-1 within each drawing
        a_r, c_r, k_r = np.repeat(a, k), np.repeat(c, k), np.repeat(k, k)
        step = np.where(k_r > 1, (c_r - 1) / np.maximum(k_r - 1, 1), 0.0)
        idx = np.where(c_r <= QUICK_PER_ITEM, a_r + j, (j * step + a_r).astype(np.int64))
        self.quick_des = self.orb_des[idx]
        self.quick_owner = self.orb_owner[idx]


class _CacheHolder:
    """Gives searches the current in-memory search data without making them wait for the database.

    - new descriptions/embeddings (the AI at work): only those drawings are read and patched in;
    - new, changed or removed drawings: the whole cache is reloaded in the background, and searches use the
      previous version until it's ready;
    - at startup the first load runs in the background too: the Library, drawing details and word search
      don't wait for it (word search uses words only until then); picture search waits, it needs the data.
    Each search gets one consistent snapshot, which is swapped as a whole."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.snap: _Cache | None = None
        self.picture_version = -1
        self.building = False
        self.during_build: set[int] = set()
        self.ready = threading.Event()
        self.first_started = False
        self.empty = _Cache()

    def start(self) -> None:
        """Begin the first load in the background (called at app start)."""
        with self.lock:
            if self.first_started or self.snap is not None:
                return
            self.first_started = True
        threading.Thread(target=self._first, daemon=True, name="search-cache-first").start()

    def _first(self) -> None:
        try:
            v = state.picture_version
            new = _Cache()
            new.load()
            state.take_text_changes()
            with self.lock:
                if self.snap is None:
                    self.snap, self.picture_version = new, v
        except Exception:  # noqa: BLE001
            log.exception("search cache first load failed")
        finally:
            self.ready.set()

    def _build(self, version: int) -> None:
        try:
            new = _Cache()
            new.load()
            with self.lock:
                late, self.during_build = self.during_build, set()
                if late:                      # described while it was loading
                    new = new.with_texts(late)
                self.snap = new
                self.picture_version = version
        except Exception:  # noqa: BLE001
            log.exception("search cache rebuild failed")
        finally:
            self.building = False

    def loading(self) -> bool:
        return self.snap is None

    def get(self, wait: bool = True) -> _Cache:
        if self.snap is None:
            self.start()
            if not wait:
                return self.empty
            self.ready.wait()
            if self.snap is None:                  # the background load failed: try once more, here
                with self.lock:
                    if self.snap is None:
                        v = state.picture_version
                        new = _Cache()
                        new.load()
                        state.take_text_changes()
                        self.snap, self.picture_version = new, v
        snap = self.snap
        if (self.picture_version != state.picture_version and not self.building
                and time.time() - snap.built_at >= max(60.0, 3 * snap.build_seconds)):
            self.building = True
            threading.Thread(target=self._build, args=(state.picture_version,), daemon=True, name="search-cache").start()
        changed = state.take_text_changes()
        if changed:
            with self.lock:
                if self.building:
                    self.during_build |= changed
                self.snap = self.snap.with_texts(changed)
                snap = self.snap
        return snap


cache = _CacheHolder()
# Big libraries (above ~3000 drawings/layers): a quick first pass compares the screenshot's points with 120 points
# of every drawing (taken evenly over all scales), then the best 400 drawings are compared in full.
QUICK_FROM = int(os.getenv("FAST_PICTURE_SEARCH_FROM", "1000000"))
QUICK_PER_ITEM = 120
# the quick pass compares this many of the screenshot's points (spread over all sizes); tested on a library of 92,000
# drawings and layers: 150-300 find the right drawing as often as all ~600 points, and 250 is over twice as fast
QUICK_QUERY = int(os.getenv("PICTURE_SEARCH_QUICK_POINTS", "250"))
SHORTLIST = 400
_THREADS = max(1, min(8, os.cpu_count() or 1))
_pool = ThreadPoolExecutor(_THREADS, thread_name_prefix="match")


def _spread(a: int, b: int, k: int) -> np.ndarray:
    """k indexes spread evenly over a..b-1 (all of them if there are fewer)."""
    if b - a <= k:
        return np.arange(a, b)
    return np.linspace(a, b - 1, k).astype(np.int64)


def _knn_votes(q_des: np.ndarray, des: np.ndarray, owner: np.ndarray, n: int) -> np.ndarray:
    """For every point of the screenshot, its 8 nearest points in the library vote for their drawing."""
    votes = np.zeros(n, dtype=np.float32)
    if not len(des) or not len(q_des):
        return votes
    CH = 200_000  # OpenCV limit per train block is 2^18 rows; blocks run in parallel (OpenCV releases the GIL)

    def block(s: int) -> list[list[tuple[float, int]]]:
        part = des[s:s + CH]
        bf = cv2.BFMatcher(cv2.NORM_HAMMING)
        return [[(m.distance, int(owner[s + m.trainIdx])) for m in ms]
                for ms in bf.knnMatch(q_des, part, k=min(6, len(part)))]

    best: list[list[tuple[float, int]]] = [[] for _ in range(len(q_des))]
    for res in _pool.map(block, range(0, len(des), CH)):
        for qi, lst in enumerate(res):
            best[qi].extend(lst)
    for lst in best:
        seen = set()
        for dist, o in sorted(lst)[:8]:
            if dist <= 48 and o not in seen:
                votes[o] += 1.0 - dist / 64.0
                seen.add(o)
    return votes


def _vote(q_des: np.ndarray, c: _Cache, positions: np.ndarray | None) -> np.ndarray:
    """Exact matching of the screenshot against the given drawings (None = all). Returns votes per item."""
    if positions is None:
        return _knn_votes(q_des, c.orb_des, c.orb_owner, len(c.ids))
    sl = [c.orb_slices[k] for k in positions.tolist() if k in c.orb_slices]
    if not sl:
        return np.zeros(len(c.ids), dtype=np.float32)
    idx = np.concatenate([np.arange(a, b) for a, b in sl])
    return _knn_votes(q_des, c.orb_des[idx], c.orb_owner[idx], len(c.ids))




def _related(item: dict[str, Any], c: _Cache) -> list[dict[str, Any]]:
    """Other files holding the same drawing: same name (e.g. exported JPG) or near-identical pixels."""
    out: dict[str, dict[str, Any]] = {}
    for r in db.q("SELECT id, path, ext FROM files WHERE stem=? AND id<>?", (item["stem"], item["file_id"])):
        if len(item["stem"]) >= 3:
            out[r["path"]] = {"path": r["path"], "host_path": settings.to_host_path(r["path"]),
                              "ext": r["ext"], "why": "same name"}
    # unreadable source files sitting next to an export (e.g. dragon.sai beside dragon.png)
    src = Path(item["path"])
    for ext in [e for e in UNREADABLE_SOURCES if e not in settings.extensions]:
        for cand in (src.with_suffix(ext), src.with_suffix(ext.upper())):
            try:
                if cand.is_file():
                    cp = str(cand).replace("\\", "/")
                    out[cp] = {"path": cp, "host_path": settings.to_host_path(cp),
                                      "ext": ext, "why": "source (not indexable)"}
                    break
            except OSError:
                pass
    k = c.pos.get(item["item_id"])
    if k is not None and len(c.dh):
        d = np.minimum(_popcount64(c.dh ^ c.dh[k]), _popcount64(c.ph ^ c.ph[k]))
        near = np.where(d <= 6)[0]
        if len(near) <= 50:
            ids = [int(c.ids[j]) for j in near if j != k]
            if ids:
                for r in db.q(
                    f"SELECT f.path, f.ext, i.layer_name FROM items i JOIN files f ON f.id=i.file_id "
                    f"WHERE i.id IN ({','.join('?'*len(ids))}) AND f.id<>?", (*ids, item["file_id"])):
                    why = f"same image, in layer “{r['layer_name']}”" if r["layer_name"] else "same image"
                    out.setdefault(r["path"], {"path": r["path"], "host_path": settings.to_host_path(r["path"]),
                                               "ext": r["ext"], "why": why})
    rel = list(out.values())
    rel.sort(key=lambda x: (x["ext"] not in LAYERED, x["path"]))
    return rel[:10]


def _lift_layers(scored: list[tuple[int, float, dict[str, Any]]]) -> list[tuple[int, float, dict[str, Any]]]:
    """Layers are never shown on their own: a hit on a layer becomes a hit on its whole file,
    with a note saying which layer matched. Keeps the first (best) position of each file."""
    if not scored:
        return scored
    ids = [s[0] for s in scored]
    info = {}
    for a in range(0, len(ids), 5000):      # SQLite limits how many values one query may take
        part = ids[a:a + 5000]
        info.update({r["id"]: r for r in db.q(
            f"""SELECT i.id, i.layer_name, (SELECT w.id FROM items w WHERE w.file_id=i.file_id AND w.layer_name IS NULL) whole
                FROM items i WHERE i.id IN ({','.join('?'*len(part))})""", tuple(part))})
    out: list[tuple[int, float, dict[str, Any]]] = []
    pos: dict[int, int] = {}
    for iid, score, extra in scored:
        r = info.get(iid)
        if r is None:
            continue
        target, extra = iid, dict(extra)
        if r["layer_name"]:
            if not r["whole"]:
                continue
            target = r["whole"]
            extra.update(matched_layer=r["layer_name"], matched_layer_item=iid)
        if target in pos:
            prev = out[pos[target]]
            if "matched_layer" not in prev[2] and "matched_layer" in extra:   # add the layer note to an earlier hit
                prev[2].update(matched_layer=extra["matched_layer"], matched_layer_item=extra["matched_layer_item"])
            continue
        pos[target] = len(out)
        out.append((target, score, extra))
    return out


def _hydrate(scored: list[tuple[int, float, dict[str, Any]]], c: _Cache) -> list[dict[str, Any]]:
    if not scored:
        return []
    ids = [s[0] for s in scored]
    rows = {r["id"]: r for r in db.q(
        f"""SELECT i.id, i.file_id, i.layer_name, i.width, i.height, i.caption, i.tags, i.user_tags,
                   i.characters, i.user_characters, i.captioned_at, f.path, f.ext, f.stem, f.mtime, f.size, f.indexed_at
            FROM items i JOIN files f ON f.id=i.file_id WHERE i.id IN ({','.join('?'*len(ids))})""",
        tuple(ids))}
    out = []
    for iid, score, extra in scored:
        r = rows.get(iid)
        if r is None:
            continue
        item = {
            "item_id": iid, "file_id": r["file_id"], "path": r["path"],
            "host_path": settings.to_host_path(r["path"]),
            "name": Path(r["path"]).name, "folder": settings.to_host_path(str(Path(r["path"]).parent)),
            "ext": r["ext"], "stem": r["stem"], "layer_name": r["layer_name"],
            "width": r["width"], "height": r["height"], "mtime": r["mtime"], "size": r["size"],
            "caption": r["caption"], "captioned": r["captioned_at"] is not None,
            "tags": ", ".join(filter(None, [r["tags"], r["user_tags"]])),
            "characters": ", ".join(filter(None, [r["characters"], r["user_characters"]])),
            # ?v= changes every time the file is read again, so browsers never show an old saved thumbnail
            "v": int(r["indexed_at"] or 0),
            "thumb": f"/api/thumb/{iid}?v={int(r['indexed_at'] or 0)}",
            "preview": f"/api/preview/{iid}?v={int(r['indexed_at'] or 0)}",
            "score": round(float(score), 4), **extra,
        }
        item["related"] = _related(item, c)
        out.append(item)
    return out


# ============================================================================ text search
def _name_pattern(name: str) -> str:
    """'MyOC' also matches 'my oc', 'My_OC', 'my-oc'."""
    parts = [p for w in re.split(r"[\s_\-]+", name) for p in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|[^\W\d_]+", w)] or [name]
    return r"(?<!\w)" + r"[\s_\-]*".join(re.escape(p) for p in parts) + r"(?!\w)"


def _characters_in(query: str) -> list[dict[str, str]]:
    found = []
    for r in db.q("SELECT id, name, aliases, description FROM characters"):
        names = [r["name"]] + [a.strip() for a in (r["aliases"] or "").split(",") if a.strip()]
        for n in names:
            if re.search(_name_pattern(n), query, re.I):
                found.append(dict(r))
                break
    return found


def _fts_query(text: str) -> str:
    toks = [t for t in re.findall(r"\w+", text.lower()) if t not in STOP and len(t) > 1]
    if not toks:
        return ""
    parts = []
    for t in dict.fromkeys(toks):
        parts.append(f'"{t}"*' if len(t) >= 3 else f'"{t}"')
        if len(t) > 4 and t.endswith("ing"):      # flying -> fly*, holding -> hold*
            parts.append(f'"{t[:-3]}"*')
        elif len(t) > 3 and t.endswith("s"):
            parts.append(f'"{t[:-1]}"*')
    return " OR ".join(parts)


# the full, ordered result list of the last few searches, so scrolling to the next page is instant and the
# order doesn't shift while you scroll (kept for 10 minutes)
_recent_searches: dict[tuple, tuple[float, list, list, list, bool, str]] = {}


def _sorted(lifted: list, sort: str, order: str) -> list:
    """Results in another order than best match: by name, date modified or date created (whole files)."""
    if sort not in ("name", "modified", "created") or not lifted:
        return lifted
    ids = [t[0] for t in lifted]
    attrs: dict[int, Any] = {}
    for i in range(0, len(ids), 500):
        ch = ids[i:i + 500]
        for r in db.q(f"""SELECT i.id, f.stem || f.ext AS name, f.mtime, MIN(COALESCE(f.created, f.mtime), COALESCE(f.mtime, f.created)) AS created
                          FROM items i JOIN files f ON f.id=i.file_id WHERE i.id IN ({",".join("?" * len(ch))})""", ch):
            attrs[r["id"]] = r["name"] if sort == "name" else r["mtime"] if sort == "modified" else r["created"]
    blank = "" if sort == "name" else 0.0
    return sorted(lifted, key=lambda t: (attrs.get(t[0], blank), t[0]), reverse=(order != "asc"))


# ---------------------------------------------------------------- group by (Library and word search)
GROUP_MODES = ("year", "month", "character")
_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                "November", "December")
NO_DATE, NO_CHARACTER = "Unknown date", "No character"


def group_results(lifted: list, mode: str) -> tuple[list, list]:
    """Put results into sections: by the year or month the drawing was created (newest first), or by character
    (A-Z; a drawing tagged with two characters is in both sections; untagged last). Inside a section the chosen
    sort order stays. Returns the results, each with extra["group"], and [(section, count), ...]."""
    if mode not in GROUP_MODES or not lifted:
        return lifted, []
    ids = list({t[0] for t in lifted})
    info: dict[int, Any] = {}
    for i in range(0, len(ids), 500):
        ch = ids[i:i + 500]
        for r in db.q(f"""SELECT i.id, MIN(COALESCE(f.created, f.mtime), COALESCE(f.mtime, f.created)) AS created, i.characters, i.user_characters
                          FROM items i JOIN files f ON f.id=i.file_id WHERE i.id IN ({",".join("?" * len(ch))})""", ch):
            info[r["id"]] = r
    out: list = []
    if mode in ("year", "month"):
        def section(iid: int) -> tuple[int, str]:
            ts = info[iid]["created"] if iid in info else None
            if not ts:
                return -1, NO_DATE
            t = time.localtime(ts)
            if mode == "year":
                return t.tm_year * 100, str(t.tm_year)
            return t.tm_year * 100 + t.tm_mon, f"{_MONTH_NAMES[t.tm_mon - 1]} {t.tm_year}"
        tagged = [(t, *section(t[0])) for t in lifted]
        tagged.sort(key=lambda x: -x[1])                  # stable: the chosen order stays inside a section
        out = [(t[0], t[1], {**t[2], "group": label}) for t, _n, label in tagged]
    else:
        for t in lifted:
            r = info.get(t[0])
            names: dict[str, str] = {}
            if r:
                for n in re.split(r"[,;\n]", f"{r['characters'] or ''},{r['user_characters'] or ''}"):
                    n = n.strip()
                    if n and n.lower() not in names:
                        names[n.lower()] = n
            for n in (names.values() or [NO_CHARACTER]):
                out.append((t[0], t[1], {**t[2], "group": n}))
        out.sort(key=lambda x: (x[2]["group"] == NO_CHARACTER, x[2]["group"].casefold()))
    counts: list = []
    for t in out:
        if counts and counts[-1][0] == t[2]["group"]:
            counts[-1][1] += 1
        else:
            counts.append([t[2]["group"], 1])
    return out, [{"label": g, "count": n} for g, n in counts]


LAYERED_EXTS = ('.psd', '.psb', '.clip', '.lip', '.kra', '.ora', '.procreate', '.sai', '.sai2', '.xcf')
NAME_MATCH_LIMIT = 200


def name_matches(query: str, only_layered: bool, sort: str, order: str, c: "_Cache") -> tuple[list, int]:
    """Files whose name contains the search text exactly as typed (any case), e.g. "06-02-24" or "06-02-24.png":
    the "Files that contain …" section above the results. Word search splits such text into pieces."""
    text = query.strip().lower()
    if not text:
        return [], 0
    sql = """SELECT i.id FROM items i JOIN files f ON f.id=i.file_id
             WHERE i.layer_name IS NULL AND instr(lower(f.stem || f.ext), ?) > 0"""
    if only_layered:
        sql += f" AND f.ext IN ({','.join('?' * len(LAYERED_EXTS))})"
    ids = [r["id"] for r in db.q(sql, (text, *LAYERED_EXTS) if only_layered else (text,))]
    if not ids:
        return [], 0
    found = [(i, 1.0, {"match": "name"}) for i in ids]
    # best match makes no sense here: by name (A→Z), or in the order chosen for the results
    found = _sorted(found, "name", "asc") if sort not in ("name", "modified", "created") else _sorted(found, sort, order)
    return _hydrate(found[:NAME_MATCH_LIMIT], c), len(found)


# Word search asks Ollama for the meaning of the words. While Ollama is busy describing or checking drawings that
# request can wait in its queue for a long time, so the search waits this long at most and then uses words only.
QUERY_EMBED_WAIT = float(os.getenv("SEARCH_OLLAMA_WAIT", "6"))
_query_vectors: "dict[tuple[str, str], np.ndarray]" = {}


def _query_vector(text: str) -> "np.ndarray | None":
    """The meaning vector of a search (remembered, so paging and re-sorting don't ask Ollama again)."""
    key = (text, settings.embed_model)
    if key in _query_vectors:
        return _query_vectors[key]
    v = ollama.embed([text], timeout=QUERY_EMBED_WAIT)
    if v is not None:
        _query_vectors[key] = v
        while len(_query_vectors) > 200:
            _query_vectors.pop(next(iter(_query_vectors)))
    return v


def text_search(query: str, limit: int = 60, rerank: bool = False,
                only_layered: bool = False, offset: int = 0, sort: str = "relevance",
                order: str = "desc", group: str = "off") -> dict[str, Any]:
    c = cache.get(wait=False)
    key = (query.strip().lower(), rerank, only_layered, sort, order, group)
    hit = _recent_searches.get(key)
    if offset > 0 and hit and time.time() - hit[0] < 600:
        _, lifted, others_l, chars_found, sem_used, q, groups = hit
    else:
        lifted, others_l, chars_found, sem_used, q = _rank_all(query, rerank, only_layered, c)
        lifted = _sorted(lifted, sort, order)
        lifted, groups = group_results(lifted, group)
        _recent_searches[key] = (time.time(), lifted, others_l, chars_found, sem_used, q, groups)
        while len(_recent_searches) > 8:
            _recent_searches.pop(next(iter(_recent_searches)))
    page = lifted[offset:offset + limit]
    last = offset + limit >= len(lifted)
    names, names_total = name_matches(query, only_layered, sort, order, c) if offset == 0 else ([], 0)
    why = None
    if not sem_used and settings.embed_model and ollama.enabled():
        why = "loading" if cache.loading() else "busy" if len(c.emb_ids) else None
    return {
        "words_only_reason": why,
        "name_matches": names, "name_matches_total": names_total,
        "query": query, "count": len(page), "total": len(lifted), "offset": offset, "has_more": not last,
        "groups": groups,
        "results": _hydrate(page, c),
        "others": _hydrate(others_l, c) if last else [],     # the "maybe" section comes after the last page
        "characters_detected": chars_found,
        "semantic": sem_used, "keyword_query": q,
    }


def _tagged_with(name: str) -> set[int]:
    """Whole drawings tagged with this character, by you or the AI (the exact name: "Mira" is not "Miranda")."""
    want = name.strip().lower()
    out = set()
    for r in db.q("SELECT id, characters, user_characters FROM items INDEXED BY items_chars WHERE layer_name IS NULL "
                  "AND (characters LIKE ? OR user_characters LIKE ?)", (f"%{name}%", f"%{name}%")):
        names = re.split(r"[,;\n]", f"{r['characters'] or ''},{r['user_characters'] or ''}")
        if any(n.strip().lower() == want for n in names):
            out.add(r["id"])
    return out


def _rank_all(query: str, rerank: bool, only_layered: bool, c: "_Cache") -> tuple[list, list, list, bool, str]:
    chars = _characters_in(query)
    ranks: dict[int, float] = {}

    def fuse(ids: list[int], weight: float = 1.0) -> None:
        for rank, iid in enumerate(ids):
            ranks[iid] = ranks.get(iid, 0.0) + weight / (60 + rank)

    # 1) keywords (captions, tags, character names, folder + file names)
    q = _fts_query(query)
    kw_ids: list[int] = []
    if q:
        try:
            kw_ids = [r[0] for r in db.q(
                "SELECT rowid FROM items_fts WHERE items_fts MATCH ? ORDER BY bm25(items_fts, 1.0, 2.0, 4.0, 1.5) LIMIT 3000",
                (q,))]
        except Exception as e:
            log.info("fts query failed (%s): %s", q, e)
    fuse(kw_ids, 1.0)

    # 2) meaning (embeddings) - OC names are swapped for their descriptions so the model "knows" them
    sem_used = False
    if len(c.emb_ids):
        expanded = query
        for ch in chars:
            if ch.get("description"):
                expanded += f". {ch['name']} is {ch['description']}"
        try:
            qv = _query_vector(expanded)
            if qv is not None and qv.shape[1] == c.emb.shape[1]:
                sims = c.emb @ qv[0]
                order = np.argsort(-sims)[:1000]
                fuse([int(c.emb_ids[j]) for j in order if sims[j] > 0.2], 1.0)
                sem_used = True
        except ollama.OllamaError as e:
            log.info("query embedding failed (searching by words only): %s", e)

    # 3) a character was named: drawings that LOOK like it count too (picture likeness, if set up), so a drawing
    #    with a thin or wrong description still shows up among the "maybe"s
    if chars:
        from . import looks
        for ch in chars:
            res = looks.character_scores(ch["id"]) if ch.get("id") else None
            if res is None:
                continue
            top = np.argsort(-res["rank"])[:1000]          # empty previews have rank 0: never here
            fuse([int(res["ids"][j]) for j in top], 1.0)

    # 4) OC boost: drawings tagged with the named character float to the top
    tagged: dict[str, set[int]] = {ch["name"]: _tagged_with(ch["name"]) for ch in chars}
    for ids in tagged.values():
        for iid in ids:
            ranks[iid] = ranks.get(iid, 0.0) + 0.02

    layered_ids = {r["id"] for r in db.q(
        f"SELECT i.id FROM items i JOIN files f ON f.id=i.file_id WHERE f.ext IN ({','.join('?' * len(LAYERED_EXTS))})", LAYERED_EXTS)}
    # equally good hits: the editable source (PSD...) comes before its JPG/PNG export
    ordered = sorted(ranks.items(), key=lambda t: (-round(t[1], 4), t[0] not in layered_ids))
    if only_layered:
        ordered = [t for t in ordered if t[0] in layered_ids]

    # 5) a character was named: drawings that really are that character (tagged by you or confirmed by the AI)
    #    are the results; the rest is only "maybe". A file merely NAMED like the character is not proof: it
    #    shows in "Files that contain …" above the results instead.
    others: list[tuple[int, float]] = []
    unsure_conf: dict[int, int] = {}
    if chars:
        # characters are judged on whole files (their previews) only, never on layers
        layer_ids = {r["id"] for r in db.q("SELECT id FROM items WHERE layer_name IS NOT NULL")}
        ranks = {k: v for k, v in ranks.items() if k not in layer_ids}
        sure = set()
        for ch in chars:
            sure |= tagged[ch["name"]]
            sure -= {r["item_id"] for r in db.q(
                "SELECT item_id FROM char_checks WHERE char_id=(SELECT id FROM characters WHERE name=? COLLATE NOCASE) AND same=0 AND source='user'",
                (ch["name"],))}
        for iid in sure:          # every confirmed drawing is listed, even if the words matched it weakly
            if iid not in layer_ids:
                ranks.setdefault(iid, 1e-6)
        all_ordered = sorted(ranks.items(), key=lambda t: (-round(t[1], 4), t[0] not in layered_ids))
        if only_layered:
            all_ordered = [t for t in all_ordered if t[0] in layered_ids]
        ordered = [t for t in all_ordered if t[0] in sure]
        # "maybe" = still open questions: leave out drawings already answered "no" (by you or the AI) for
        # every character named in the search
        rejected: set[int] | None = None
        unsure: dict[int, int] = {}         # the AI leaned "same" but less sure than Settings asks: shown first (%)
        for ch in chars:
            no = set()
            for r in db.q("SELECT item_id, unsure, confidence, prob, source FROM char_checks "
                          "WHERE char_id=(SELECT id FROM characters WHERE name=? COLLATE NOCASE) AND same=0", (ch["name"],)):
                if r["unsure"] and r["source"] == "ai":
                    pct = int(round(r["prob"] * 100)) if r["prob"] is not None else (r["confidence"] or 0) * 10
                    unsure[r["item_id"]] = max(unsure.get(r["item_id"], 0), pct)
                else:
                    no.add(r["item_id"])
            rejected = no if rejected is None else rejected & no
        rejected = rejected or set()
        unsure = {k: v for k, v in unsure.items() if k not in sure and k not in layer_ids}
        blank: set[int] = set()
        try:
            from . import looks
            blank = set(looks.vectors.get().blank)
        except Exception:  # noqa: BLE001
            pass
        rest = [t for t in all_ordered if t[0] not in sure and t[0] not in rejected and t[0] not in blank
                and t[0] not in unsure][:72]
        first = sorted(((i, ranks.get(i, 0.0)) for i in unsure if i not in blank),
                       key=lambda t: (-unsure[t[0]], -t[1]))[:48]
        others = first + rest
        unsure_conf = {i: unsure[i] for i, _ in first}

    lifted = _lift_layers([(iid, s, {"match": "text"}) for iid, s in ordered])

    # optional: let the vision model double-check the best hits (whole files only, never layers)
    if rerank and lifted:
        rescored = []
        for iid, sc, extra in lifted[:12]:
            img = get_llm_image(iid)
            try:
                j = ollama.judge_match(img, query) if img else 0
            except ollama.OllamaError:
                j = 5
            rescored.append((iid, sc + j * 0.01, extra))
        rescored.sort(key=lambda t: -t[1])
        lifted = rescored + lifted[12:]
    seen = {t[0] for t in lifted}
    uc = unsure_conf
    others_l = [t for t in _lift_layers([(iid, s, {"match": "maybe", **({"ai_confidence": uc[iid]} if iid in uc else {})})
                                         for iid, s in others]) if t[0] not in seen][:24 + len(uc)]
    return lifted, others_l, [ch["name"] for ch in chars], sem_used, q


# ============================================================================ image search
def _aspect(xy: np.ndarray, w: int | None, h: int | None) -> np.ndarray:
    """0..1 coords -> coords scaled by the longest side, so shapes keep their proportions."""
    w, h = max(w or 1, 1), max(h or 1, 1)
    m = float(max(w, h))
    return (xy * np.array([w / m, h / m], dtype=np.float32)).astype(np.float32)


def _verify(q_xy: np.ndarray, q_des: np.ndarray, c: _Cache, k: int, want_m: bool = False):
    """Per-image matching with ratio test + RANSAC. Returns (good_matches, inliers) [+ the transform]."""
    g, i, m = _verify_m(q_xy, q_des, c, k)
    return (g, i, m) if want_m else (g, i)


def _verify_m(q_xy: np.ndarray, q_des: np.ndarray, c: _Cache, k: int):
    a, b = c.orb_slices[k]
    t_des, t_xy = c.orb_des[a:b], c.orb_xy[a:b]
    if len(t_des) < 2 or len(q_des) < 2:
        return 0, 0, None
    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    good = []
    for m in bf.knnMatch(q_des, t_des, k=2):
        if len(m) == 2 and m[0].distance < 0.8 * m[1].distance and m[0].distance < 64:
            good.append(m[0])
    if len(good) < 6:
        return len(good), 0, None
    src = np.float32([q_xy[m.queryIdx] for m in good]).reshape(-1, 1, 2)
    dst = np.float32([t_xy[m.trainIdx] for m in good]).reshape(-1, 1, 2)
    # rotation + uniform scale + shift: what a crop / resize / screenshot does to a drawing
    M, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=0.012,
                                         maxIters=3000, confidence=0.995)
    if M is None or inl is None:
        return len(good), 0, None
    scale = float(np.hypot(M[0, 0], M[1, 0]))
    if not (0.02 < scale < 50):
        return len(good), 0, None
    return len(good), int(inl.sum()), M


def _ink(gray_img: np.ndarray) -> np.ndarray:
    """Where lines are drawn (0/1), whatever the paper or screen colour; big dark areas (a photo's border, a
    dark background) only count with their edges, so they can't make two pictures look alike."""
    g = gray_img.astype(np.float32)
    paper = imaging.paper_level(g)
    ink = 1.0 - np.clip(g / np.maximum(paper, 1.0), 0.0, 1.0)
    lines = ink - cv2.GaussianBlur(ink, (0, 0), 4.0)          # keep thin things, drop flat areas
    strong = float(np.percentile(lines, 99.5))                 # faint pencil and bold ink alike
    return (lines > max(0.02, 0.3 * strong)).astype(np.uint8)


def _overlap(q_ink: np.ndarray, q_size: tuple[int, int], M: np.ndarray, item_id: int) -> float:
    """Second opinion on a match: lay the screenshot over the drawing with the transform the point matching
    found, and check that the lines really coincide: 0..1, the share of lines on both sides that have a line
    of the other nearby. Repeating patterns such as straight strokes can fool point matching, not this."""
    from .indexer import preview_path
    t = cv2.imread(str(preview_path(item_id)), cv2.IMREAD_GRAYSCALE)
    if t is None or M is None:
        return 1.0                      # can't check: trust the point matching
    t_ink = _ink(t)
    th, tw = t_ink.shape
    qh, qw = q_ink.shape
    mq, mt = float(max(q_size)), float(max(tw, th))
    # query pixel -> query coords (longest side = 1) -> drawing coords -> drawing preview pixel
    A = (np.diag([mt, mt, 1.0]) @ np.vstack([M, [0, 0, 1]])
         @ np.diag([q_size[0] / (mq * qw), q_size[1] / (mq * qh), 1.0]))[:2]
    warped = cv2.warpAffine(q_ink, A, (tw, th), flags=cv2.INTER_NEAREST, borderValue=0)
    inside = cv2.warpAffine(np.ones_like(q_ink), A, (tw, th), flags=cv2.INTER_NEAREST, borderValue=0)
    inside = cv2.erode(inside, np.ones((7, 7), np.uint8))   # ignore the screenshot's own edge
    k = np.ones((7, 7), np.uint8)
    if inside.sum() < 0.02 * tw * th:
        return 0.0                      # the screenshot would cover a speck of this drawing: not credible
    q_l = (warped > 0) & (inside > 0)
    t_l = (t_ink > 0) & (inside > 0)
    nq, nt = int(q_l.sum()), int(t_l.sum())
    if nq < 30 or nt < 30:
        return 0.0
    q_near = cv2.dilate(q_l.astype(np.uint8), k) > 0
    t_near = cv2.dilate(t_l.astype(np.uint8), k) > 0
    precision = float((q_l & t_near).sum()) / nq      # screenshot lines that are on the drawing
    recall = float((t_l & q_near).sum()) / nt         # drawing lines (under the screenshot) it shows
    return 2 * precision * recall / max(precision + recall, 1e-6)


# the overall-look fingerprint counts only between pictures with real detail (see image_search)
HASH_MIN_DETAIL = 8.0          # spread of grey levels of the picture shrunk to 32x32 (a blank page is ~0)
HASH_MIN_POINTS = 40           # feature points of the drawing/layer (blank or blob layers have few or none)
LOOKALIKE_MIN_INLIERS = 6      # a lookalike needs this many points that line up...
LOOKALIKE_MAX_HASH = 12        # ...or this close a fingerprint (64 bits; unrelated pictures are ~14-32 apart)


def image_search(data: bytes, limit: int = 40, describe: bool = False) -> dict[str, Any]:
    c = cache.get()
    img = imaging.load_query_image(data)
    n = len(c.ids)
    if n == 0:
        return {"count": 0, "results": [], "note": "Index is empty."}

    # cheap global similarity (works for full images / exports)
    qd, qp = _u64(imaging.dhash(img)), _u64(imaging.phash(img))
    hd = np.minimum(_popcount64(c.dh ^ qd), _popcount64(c.ph ^ qp)).astype(np.float32)
    # That fingerprint only means something when BOTH pictures have visible structure when shrunk to a few
    # pixels: blank, solid-colour and blurry-blob layers, and faint sketches (thin lines on lots of white), all
    # shrink to nearly flat grey and get nearly identical fingerprints. Then it says nothing: leave it out.
    q_detail = float(np.asarray(img.convert("L").resize((32, 32), Image.BILINEAR), np.float32).std())
    cand_pts = c._counts if len(c._counts) == n else np.full(n, HASH_MIN_POINTS, np.int64)
    if q_detail < HASH_MIN_DETAIL:
        hd[:] = 64.0
    else:
        hd[cand_pts < HASH_MIN_POINTS] = 64.0
    qc = np.frombuffer(imaging.color_hist(img), dtype=np.float32)
    col = np.minimum(c.color, qc).sum(axis=1)  # histogram intersection 0..1

    # local features (works for crops, screenshots with UI around, resized images)
    blob, qn = imaging.orb_features(img, max(settings.orb_features, 600))
    votes = np.zeros(n, dtype=np.float32)
    prescore = votes            # used to pick which layers of a file to check
    q_xy = q_des = None
    if qn and len(c.orb_des):
        q_xy, q_des = imaging.unpack_orb(blob, qn)
        q_xy = _aspect(q_xy, *img.size)
        if c.quick_des is not None:
            # big library: quick first pass on the strongest points, then compare the shortlist in full
            # all of the screenshot's points (spread over every scale), against each drawing's points spread
            # the same way: much more reliable when the screenshot is bigger or smaller than the drawing
            q_quick = q_des[_spread(0, len(q_des), QUICK_QUERY)] if len(q_des) > QUICK_QUERY else q_des
            prescore = _knn_votes(q_quick, c.quick_des, c.quick_owner, n)
            short = np.argsort(-prescore)[:SHORTLIST]
            short = short[prescore[short] > 0]
            short = np.union1d(short, np.argsort(hd)[:15])
            votes = _vote(q_des, c, short)
        else:
            votes = prescore = _vote(q_des, c, None)

    # pick candidates from both signals and verify geometrically
    cand = set(np.argsort(-votes)[:40].tolist()) | set(np.argsort(hd)[:15].tolist())
    scored = []
    q_small = imaging._shrink(img.convert("RGB"), 640)
    q_ink = _ink(np.asarray(q_small.convert("L")))
    for k in cand:
        good = inl = 0
        ov = None
        if q_des is not None and k in c.orb_slices:
            good, inl, M = _verify(q_xy, q_des, c, k, want_m=True)
            if inl >= 12:
                ov = _overlap(q_ink, img.size, M, int(c.ids[k]))
        ratio = inl / good if good else 0.0
        h = float(hd[k])
        hash_sim = max(0.0, 1.0 - h / 24.0)
        geo = min(1.0, inl / 40.0)
        score = max(geo, hash_sim) * 0.85 + float(col[k]) * 0.15
        if ov is not None and ov < 0.1 and h > 5:
            # the points matched, but laid over each other the lines don't coincide: a lookalike
            kind = "similar"
            score = min(score, 0.3)
        elif (inl >= 25 and ratio >= 0.35) or h <= 5:
            kind = "exact"
        elif (inl >= 12 and ratio >= 0.25) or h <= 10:
            kind = "likely"
        else:
            kind = "similar"
        if kind == "similar" and (score < 0.25 or (inl < LOOKALIKE_MIN_INLIERS and h > LOOKALIKE_MAX_HASH)):
            continue                     # no real evidence: chance-level fingerprint, no points that line up
        scored.append((int(c.ids[k]), score, {"match": kind, "inliers": inl, "hash_distance": int(h),
                                               "overlap": None if ov is None else round(ov, 3)}))

    # source files (PSD...) first when equally good
    ext_of = {r["id"]: r["ext"] for r in db.q(
        f"SELECT i.id, f.ext FROM items i JOIN files f ON f.id=i.file_id WHERE i.id IN ({','.join('?'*len(scored)) or 'NULL'})",
        tuple(s[0] for s in scored))}
    rank_kind = {"exact": 0, "likely": 1, "similar": 2}
    scored.sort(key=lambda s: (rank_kind[s[2]["match"]], ext_of.get(s[0]) not in LAYERED, -s[1]))
    scored = _lift_layers(scored)[:limit]

    # which layers of the top files contain the picture? (shown in the viewer, with a preview of each layer)
    if q_des is not None:
        for iid, _sc, extra in scored[:10]:
            rows = db.q("""SELECT l.id, l.layer_name FROM items l
                           WHERE l.file_id=(SELECT file_id FROM items WHERE id=?) AND l.layer_name IS NOT NULL""", (iid,))
            if not rows:
                continue
            ranked = sorted((r for r in rows if c.pos.get(r["id"]) is not None),
                            key=lambda r: -prescore[c.pos[r["id"]]])[:20]
            if c.quick_des is not None:   # exact votes for this file's most likely layers
                lv = _vote(q_des, c, np.array([c.pos[r["id"]] for r in ranked]))
                for r in ranked:
                    votes[c.pos[r["id"]]] = max(votes[c.pos[r["id"]]], lv[c.pos[r["id"]]])
            ranked = sorted(ranked, key=lambda r: -votes[c.pos[r["id"]]])[:5]
            hits = []
            for r in ranked:
                k = c.pos[r["id"]]
                if votes[k] <= 0 or k not in c.orb_slices:
                    continue
                good, inl, M = _verify(q_xy, q_des, c, k, want_m=True)
                if inl >= 8 and good and inl / good >= 0.2 and _overlap(q_ink, img.size, M, r["id"]) >= 0.1:
                    hits.append({"item_id": r["id"], "name": r["layer_name"], "inliers": inl})
            hits.sort(key=lambda h: -h["inliers"])
            if extra.get("matched_layer_item") and all(h["item_id"] != extra["matched_layer_item"] for h in hits):
                hits.insert(0, {"item_id": extra["matched_layer_item"], "name": extra["matched_layer"], "inliers": extra.get("inliers", 0)})
            if hits:
                extra["layer_hits"] = hits[:3]
                if not extra.get("matched_layer"):
                    extra.update(matched_layer=hits[0]["name"], matched_layer_item=hits[0]["item_id"])
    results = _hydrate(scored, c)

    # optional: describe the screenshot and also find drawings with similar content
    similar_content: list[dict[str, Any]] = []
    caption = None
    if describe:
        try:
            cap = ollama.caption_image(imaging.encode_jpeg(img, settings.llm_image_size))
            caption = cap
            q = cap["description"] + " " + " ".join(cap["tags"]) + " " + " ".join(cap["characters"])
            seen = {r["item_id"] for r in results}
            similar_content = [r for r in text_search(q, limit=24)["results"] if r["item_id"] not in seen]
        except ollama.OllamaError as e:
            caption = {"error": str(e)}
    return {"count": len(results), "results": results, "query_caption": caption,
            "similar_content": similar_content}


def item_detail(item_id: int) -> dict[str, Any] | None:
    c = cache.get(wait=False)
    res = _hydrate([(item_id, 0.0, {})], c)
    if not res:
        return None
    d = res[0]
    row = db.one("""SELECT i.tags, i.user_tags, i.characters, i.user_characters, i.caption_model,
                           i.caption_error, f.status, f.error FROM items i JOIN files f ON f.id=i.file_id
                    WHERE i.id=?""", (item_id,))
    d.update({k: row[k] for k in row.keys()})
    d["layers"] = [{"item_id": r["id"], "name": r["layer_name"]} for r in db.q(
        "SELECT id, layer_name FROM items WHERE file_id=? AND layer_name IS NOT NULL ORDER BY layer_index, id", (d["file_id"],))]
    d["layer_count"] = len(d["layers"])
    # the bigger picture of a layered file (Settings → Library), if one was made
    from .indexer import view_path
    d["view"] = f"/api/view/{item_id}?v={d['v']}" if view_path(item_id).exists() else None
    # characters this drawing is already a reference of
    try:
        d["reference_of"] = [r["name"] for r in db.q(
            """SELECT c.name FROM character_refs r JOIN characters c ON c.id=r.char_id
               WHERE r.item_id=? AND r.kind<>'excluded'""", (item_id,))]
    except Exception:
        d["reference_of"] = []
    return d
