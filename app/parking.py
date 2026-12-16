"""Excluded folders: their drawings are parked, not deleted.

When a folder is excluded, everything the index knows about its files (the file rows, their drawings and layers,
AI descriptions, your tags, ✓/✕ answers and AI checks, picture-likeness vectors) is moved into parked_* tables, and
their cached pictures into thumbs/parked/. Nothing else in the app reads those, so the drawings are gone from search,
AI work and character finding. Including the folder again moves it all back in seconds, instead of reading and
describing the files again for hours. A parked file that changed meanwhile is read again as usual (its description
is only redone if the picture itself changed); one that was deleted meanwhile is dropped.
"""
from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

from .config import settings
from .db import db

log = logging.getLogger("parking")

# tables that hang off an item id (besides items itself)
_ITEM_TABLES = ("char_checks", "image_emb", "blank_refreshed")
_CHUNK = 400


def _parked_dir() -> Path:
    return settings.thumbs_dir / "parked"


def _cache_names(item_id: int) -> list[str]:
    return [f"{item_id}_t.webp", f"{item_id}_p.jpg", f"{item_id}_v.webp"]


def _exists(table: str) -> bool:
    return db.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)) is not None


def _cols(table: str) -> list[str]:
    return [r["name"] for r in db.q(f"PRAGMA table_info({table})")]


def _ensure(table: str) -> None:
    """parked_<table> with every column <table> has (new columns are added when the app gains them)."""
    if not _exists(table):
        return
    p = "parked_" + table
    if not _exists(p):
        db.x(f"CREATE TABLE {p} AS SELECT * FROM {table} WHERE 0")
    have = set(_cols(p))
    for c in _cols(table):
        if c not in have:
            db.x(f"ALTER TABLE {p} ADD COLUMN {c}")


def _common(a: str, b: str) -> str:
    have = set(_cols(b))
    return ", ".join(c for c in _cols(a) if c in have)


def _chunks(ids: list[int]):
    for i in range(0, len(ids), _CHUNK):
        yield ids[i:i + _CHUNK]


def parked_count(folder: str | None = None) -> int:
    if not _exists("parked_files"):
        return 0
    if folder is None:
        return db.one("SELECT COUNT(*) n FROM parked_files")["n"]
    return db.one("SELECT COUNT(*) n FROM parked_files WHERE dir=? OR dir LIKE ?", (folder, folder + "/%"))["n"]


def park(file_ids: list[int]) -> int:
    """Move these files (and all that hangs off them) out of the index. Returns how many."""
    if not file_ids:
        return 0
    for t in ("files", "items", *_ITEM_TABLES):
        _ensure(t)
    item_ids: list[int] = []
    for ch in _chunks(file_ids):
        q = ",".join("?" * len(ch))
        item_ids += [r["id"] for r in db.q(f"SELECT id FROM items WHERE file_id IN ({q})", ch)]
    with db.tx() as c:
        for ch in _chunks(item_ids):
            q = ",".join("?" * len(ch))
            for t in _ITEM_TABLES:
                if _exists(t):
                    c.execute(f"INSERT INTO parked_{t} ({_common(t, 'parked_' + t)}) "
                              f"SELECT {_common(t, 'parked_' + t)} FROM {t} WHERE item_id IN ({q})", ch)
                    c.execute(f"DELETE FROM {t} WHERE item_id IN ({q})", ch)
            if _exists("char_check_queue"):
                c.execute(f"DELETE FROM char_check_queue WHERE item_id IN ({q})", ch)
            c.execute(f"DELETE FROM items_fts WHERE rowid IN ({q})", ch)
        cols_i, cols_f = _common("items", "parked_items"), _common("files", "parked_files")
        for ch in _chunks(file_ids):
            q = ",".join("?" * len(ch))
            c.execute(f"INSERT INTO parked_items ({cols_i}) SELECT {cols_i} FROM items WHERE file_id IN ({q})", ch)
            c.execute(f"DELETE FROM items WHERE file_id IN ({q})", ch)
            c.execute(f"INSERT INTO parked_files ({cols_f}) SELECT {cols_f} FROM files WHERE id IN ({q})", ch)
            c.execute(f"DELETE FROM files WHERE id IN ({q})", ch)
    # the cached pictures go along (thumbnails, AI previews, bigger previews)
    pd = _parked_dir()
    pd.mkdir(parents=True, exist_ok=True)
    from . import imaging
    for iid in item_ids:
        imaging.llm_images.drop(iid)
        for n in _cache_names(iid):
            src = settings.thumbs_dir / n
            if src.exists():
                shutil.move(str(src), str(pd / n))
    log.info("parked %d files (%d drawings and layers) of excluded folders", len(file_ids), len(item_ids))
    return len(file_ids)


def unpark(is_excluded) -> int:
    """Bring back every parked file that's no longer in an excluded folder. Returns how many came back."""
    if not _exists("parked_files"):
        return 0
    rows = [dict(r) for r in db.q("SELECT * FROM parked_files")]
    back = [r for r in rows if not is_excluded(r["path"])]
    if not back:
        return 0
    gone = [r for r in back if not os.path.exists(r["path"])]
    back = [r for r in back if os.path.exists(r["path"])]
    if gone:
        _drop([r["id"] for r in gone])
    if not back:
        return 0
    for t in ("files", "items", *_ITEM_TABLES):
        _ensure(t)
    cols_f = [c for c in _cols("files") if c in set(_cols("parked_files"))]
    cols_i = [c for c in _cols("items") if c in set(_cols("parked_items"))]
    restored_items: list[int] = []
    renamed: dict[int, int] = {}          # old item id -> new item id (only if the old one was taken meanwhile)
    with db.tx() as c:
        for f in back:
            fid = f["id"]
            # a file with the same path may have been added again meanwhile: the parked one is older, keep the new
            if c.execute("SELECT 1 FROM files WHERE path=?", (f["path"],)).fetchone():
                continue
            if c.execute("SELECT 1 FROM files WHERE id=?", (fid,)).fetchone():
                vals = {k: f[k] for k in cols_f if k != "id"}
                new_fid = c.execute(f"INSERT INTO files ({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})",
                                    list(vals.values())).lastrowid
            else:
                c.execute(f"INSERT INTO files ({', '.join(cols_f)}) SELECT {', '.join(cols_f)} FROM parked_files WHERE id=?",
                          (fid,))
                new_fid = fid
            for it in [dict(r) for r in c.execute("SELECT * FROM parked_items WHERE file_id=?", (fid,)).fetchall()]:
                iid = it["id"]
                it["file_id"] = new_fid
                if c.execute("SELECT 1 FROM items WHERE id=?", (iid,)).fetchone():
                    vals = {k: it[k] for k in cols_i if k != "id"}
                    new_iid = c.execute(f"INSERT INTO items ({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})",
                                        list(vals.values())).lastrowid
                    renamed[iid] = new_iid
                else:
                    vals = {k: it[k] for k in cols_i}
                    c.execute(f"INSERT INTO items ({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})",
                              list(vals.values()))
                    new_iid = iid
                restored_items.append(new_iid)
                for t in _ITEM_TABLES:
                    if not _exists(t):
                        continue
                    cols = _common(t, "parked_" + t)
                    for r in [dict(x) for x in c.execute(f"SELECT {cols} FROM parked_{t} WHERE item_id=?", (iid,)).fetchall()]:
                        r["item_id"] = new_iid
                        c.execute(f"INSERT OR REPLACE INTO {t} ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})",
                                  list(r.values()))
                    c.execute(f"DELETE FROM parked_{t} WHERE item_id=?", (iid,))
                if new_iid != iid:
                    c.execute("UPDATE character_refs SET item_id=? WHERE item_id=?", (new_iid, iid)) if _exists("character_refs") else None
            c.execute("DELETE FROM parked_items WHERE file_id=?", (fid,))
            c.execute("DELETE FROM parked_files WHERE id=?", (fid,))
    for iid in restored_items:
        db.refresh_fts(iid)
    # cached pictures back (under the new id if it had to change)
    pd = _parked_dir()
    rev = {v: k for k, v in renamed.items()}
    for iid in restored_items:
        old = rev.get(iid, iid)
        for o, n in zip(_cache_names(old), _cache_names(iid)):
            src = pd / o
            if src.exists():
                shutil.move(str(src), str(settings.thumbs_dir / n))
    log.info("brought back %d files (%d drawings and layers) from folders that are no longer excluded",
             len(back), len(restored_items))
    return len(back)


def _drop(file_ids: list[int]) -> None:
    """Parked files that were deleted from disk meanwhile: forget them for good."""
    pd = _parked_dir()
    with db.tx() as c:
        for ch in _chunks(file_ids):
            q = ",".join("?" * len(ch))
            iids = [r[0] for r in c.execute(f"SELECT id FROM parked_items WHERE file_id IN ({q})", ch).fetchall()]
            for ich in _chunks(iids):
                qi = ",".join("?" * len(ich))
                for t in _ITEM_TABLES:
                    if _exists("parked_" + t):
                        c.execute(f"DELETE FROM parked_{t} WHERE item_id IN ({qi})", ich)
            for iid in iids:
                for n in _cache_names(iid):
                    (pd / n).unlink(missing_ok=True)
            c.execute(f"DELETE FROM parked_items WHERE file_id IN ({q})", ch)
            c.execute(f"DELETE FROM parked_files WHERE id IN ({q})", ch)
    log.info("forgot %d parked files that were deleted", len(file_ids))
