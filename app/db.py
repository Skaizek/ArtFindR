"""SQLite storage that lives entirely in the cache folder."""
from __future__ import annotations

import re
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterator

from .config import settings

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS files (
    id          INTEGER PRIMARY KEY,
    path        TEXT NOT NULL UNIQUE,      -- container path, e.g. /drawings/oc/fly.psd
    dir         TEXT NOT NULL,
    stem        TEXT NOT NULL,             -- lowercase filename without extension
    ext         TEXT NOT NULL,
    size        INTEGER NOT NULL,
    mtime       REAL NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',  -- pending | ok | error | missing
    error       TEXT,
    indexed_at  REAL
);
CREATE INDEX IF NOT EXISTS files_stem ON files(stem);
CREATE INDEX IF NOT EXISTS files_dir ON files(dir);
CREATE INDEX IF NOT EXISTS files_mtime ON files(mtime);

CREATE TABLE IF NOT EXISTS items (
    id              INTEGER PRIMARY KEY,
    file_id         INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    layer_name      TEXT,                  -- NULL = whole image / PSD composite
    layer_index     INTEGER,
    width           INTEGER,
    height          INTEGER,
    dhash           INTEGER,
    phash           INTEGER,
    color           BLOB,
    orb             BLOB,
    orb_count       INTEGER DEFAULT 0,
    thumb           TEXT,
    caption         TEXT,
    tags            TEXT,
    characters      TEXT,
    user_tags       TEXT,
    user_characters TEXT,
    caption_model   TEXT,
    captioned_at    REAL,
    caption_error   TEXT,
    embedding       BLOB,
    embed_model     TEXT
);
CREATE INDEX IF NOT EXISTS items_file ON items(file_id);
CREATE INDEX IF NOT EXISTS items_layer ON items(layer_name);
CREATE INDEX IF NOT EXISTS items_status ON items(layer_name, captioned_at, caption_error, embed_model);
CREATE INDEX IF NOT EXISTS items_chars ON items(layer_name, characters, user_characters);

CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
    caption, tags, characters, path_text,
    tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS characters (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    aliases     TEXT DEFAULT '',
    description TEXT DEFAULT ''
);
"""


class DB:
    def __init__(self) -> None:
        settings.cache_dir.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(settings.db_path, check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        self._lock = threading.RLock()
        self._local = threading.local()

    # Writes go through one connection, one at a time. Reads use a connection of their own per thread: with
    # SQLite's WAL mode they run alongside writes and each other, so a slow read (rebuilding the search cache,
    # the status counts) never makes the rest of the app wait, and the web page keeps responding.
    def _reader(self) -> sqlite3.Connection:
        if getattr(self._local, "depth", 0) > 0:
            return self._conn                     # inside a write: see its own changes
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(settings.db_path, check_same_thread=False, timeout=30)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA query_only=ON")
            self._local.conn = c
        return c

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._local.depth = getattr(self._local, "depth", 0) + 1
            try:
                yield self._conn
                if self._local.depth == 1:
                    self._conn.commit()
            except Exception:
                if self._local.depth == 1:
                    self._conn.rollback()
                raise
            finally:
                self._local.depth -= 1

    def q(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        c = self._reader()
        if c is self._conn:
            with self._lock:
                return c.execute(sql, params).fetchall()
        return c.execute(sql, params).fetchall()

    def iter(self, sql: str, params: tuple | dict = (), chunk: int = 2000):
        """Rows a few thousand at a time (for reading big tables without holding them all in memory)."""
        c = self._reader()
        if c is self._conn:
            yield from self.q(sql, params)
            return
        cur = c.execute(sql, params)
        while True:
            rows = cur.fetchmany(chunk)
            if not rows:
                return
            yield from rows

    def one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        c = self._reader()
        if c is self._conn:
            with self._lock:
                return c.execute(sql, params).fetchone()
        return c.execute(sql, params).fetchone()

    def x(self, sql: str, params: tuple | dict = ()) -> int:
        with self.tx() as c:
            cur = c.execute(sql, params)
            return cur.lastrowid

    # ---------- full-text index ----------
    def refresh_fts(self, item_id: int) -> None:
        row = self.one(
            """SELECT i.caption, i.tags, i.characters, i.user_tags, i.user_characters,
                      i.layer_name, f.path
               FROM items i JOIN files f ON f.id = i.file_id WHERE i.id=?""",
            (item_id,),
        )
        with self.tx() as c:
            c.execute("DELETE FROM items_fts WHERE rowid=?", (item_id,))
            if row is None:
                return
            path_text = path_to_words(row["path"]) + " " + (row["layer_name"] or "")
            c.execute(
                "INSERT INTO items_fts(rowid, caption, tags, characters, path_text) VALUES (?,?,?,?,?)",
                (
                    item_id,
                    row["caption"] or "",
                    " ".join(filter(None, [row["tags"], row["user_tags"]])),
                    " ".join(filter(None, [row["characters"], row["user_characters"]])),
                    path_text,
                ),
            )

    def delete_items_for_file(self, file_id: int) -> list[str]:
        rows = self.q("SELECT id, thumb FROM items WHERE file_id=?", (file_id,))
        with self.tx() as c:
            for r in rows:
                c.execute("DELETE FROM items_fts WHERE rowid=?", (r["id"],))
            c.execute("DELETE FROM items WHERE file_id=?", (file_id,))
        return [r["thumb"] for r in rows if r["thumb"]]


def path_to_words(path: str) -> str:
    """'/drawings/OCs/Mira_flying-v2.psd' -> 'OCs Mira flying v2 psd' (searchable)."""
    rel = path
    if settings.desktop:
        # the library folder itself (D:/Art) isn't part of the words, only what's inside it
        from .library import root_of
        try:
            best = root_of(rel)
        except sqlite3.Error:
            best = None
        if best:
            rel = rel[len(best.rstrip("/")):]
    else:
        root = str(settings.drawings_root)
        if rel.startswith(root):
            rel = rel[len(root):]
    words = re.split(r"[\\/_\-.\s]+", rel)
    # split CamelCase too: MyOC -> My OC MyOC
    out: list[str] = []
    for w in words:
        if not w:
            continue
        out.append(w)
        parts = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", w)
        if len(parts) > 1:
            out.extend(parts)
    return " ".join(out)


def row_to_dict(r: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(r) if r is not None else None


db = DB()
