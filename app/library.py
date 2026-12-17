"""The drawings folders ArtFindR indexes.

Docker / TrueNAS: one folder, /drawings (DRAWINGS_ROOT), with your folders mounted inside it (unchanged).
Desktop app (ARTFINDR_DESKTOP=1): any number of folders on this computer, added under Settings → Library →
Add folders and stored in the cache database. They are only ever read, never changed.

Paths are kept with forward slashes everywhere (D:/Art/OCs/mira.psd): Windows accepts them, and the rest of the
app compares and splits paths on "/". They are shown with backslashes (settings.to_host_path).
"""
from __future__ import annotations

import json
import logging
import os

from .config import posix, settings
from .db import db

log = logging.getLogger("library")
KEY = "library_folders"
_cached: list[str] | None = None          # the saved list, read once (folders() is called for every path)


def _norm(path: str) -> str:
    p = posix(os.path.abspath(os.path.expanduser(path.strip().strip('"'))))
    if len(p) > 3 or not (len(p) >= 2 and p[1] == ":"):
        p = p.rstrip("/") or "/"
    elif len(p) == 2:                 # "D:" -> "D:/" (the drive, not the current folder on D:)
        p += "/"
    return p


def under(path: str, root: str) -> bool:
    """path is root or inside it (paths with forward slashes; case-insensitive on Windows)."""
    r = root.rstrip("/")
    if os.name == "nt":
        path, r = path.lower(), r.lower()
    return path == r or path.startswith(r + "/")


def folders() -> list[str]:
    """Every configured folder, also ones that are offline right now (an unplugged drive, a sleeping NAS)."""
    if not settings.desktop:
        return [posix(str(settings.drawings_root))]
    global _cached
    if _cached is None:
        r = db.one("SELECT value FROM app_settings WHERE key=?", (KEY,))
        try:
            _cached = [p for p in json.loads(r["value"]) if isinstance(p, str)] if r else []
        except ValueError:
            _cached = []
    return list(_cached)


def configured() -> bool:
    """A folder list was saved (it may be empty again after removing every folder)."""
    return not settings.desktop or db.one("SELECT 1 FROM app_settings WHERE key=?", (KEY,)) is not None


def online(root: str) -> bool:
    try:
        return os.path.isdir(root)
    except OSError:
        return False


def root_of(path: str) -> str | None:
    """The library folder a path belongs to (the deepest one, if folders were nested)."""
    best = None
    for r in folders():
        if under(path, r) and (best is None or len(r) > len(best)):
            best = r
    return best


def inside(path: str) -> bool:
    return root_of(path) is not None


def _save(paths: list[str]) -> None:
    global _cached
    _cached = list(paths)
    db.x("INSERT INTO app_settings(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
         (KEY, json.dumps(paths)))


def add(paths: list[str]) -> dict:
    """Add folders. A folder inside one that's already in the library is skipped; a folder that holds library
    folders replaces them (their drawings keep everything: same paths)."""
    if not settings.desktop:
        raise ValueError("Folders are set in docker-compose.yml / the TrueNAS app (mounted under /drawings)")
    cur = folders()
    added, skipped = [], []
    for raw in paths:
        if not isinstance(raw, str) or not raw.strip():
            continue
        p = _norm(raw)
        if not os.path.isdir(p):
            skipped.append({"path": settings.to_host_path(p), "why": "not a folder (or not reachable)"})
            continue
        if any(under(p, r) for r in cur):
            skipped.append({"path": settings.to_host_path(p), "why": "already in the library"})
            continue
        inner = [r for r in cur if under(r, p)]
        cur = [r for r in cur if r not in inner] + [p]
        added.append(p)
        log.info("library: added %s%s", settings.to_host_path(p),
                 f" (replaces {len(inner)} folder{'s' if len(inner) != 1 else ''} inside it)" if inner else "")
    cur.sort(key=str.lower)
    _save(cur)
    return {"added": [settings.to_host_path(p) for p in added], "skipped": skipped}


def remove(path: str) -> int:
    """Take a folder out of the library. Its drawings leave the index at the next scan (started right away);
    returns how many files that is."""
    if not settings.desktop:
        raise ValueError("Folders are set in docker-compose.yml / the TrueNAS app")
    p = _norm(path)
    cur = folders()
    keep = [r for r in cur if r.lower() != p.lower()] if os.name == "nt" else [r for r in cur if r != p]
    if len(keep) == len(cur):
        return 0
    _save(keep)
    gone = [r for r in cur if r not in keep][0]
    n = sum(1 for r in db.q("SELECT path FROM files") if under(r["path"], gone) and not any(under(r["path"], k) for k in keep))
    log.info("library: removed %s (%d files leave the index)", settings.to_host_path(gone), n)
    return n


def view(counts: bool = True) -> list[dict]:
    """The folders for the Settings page (with file counts) and the Index page."""
    out = []
    rows = db.q("SELECT path FROM files") if settings.desktop and counts else []
    for r in folders():
        n = sum(1 for x in rows if under(x["path"], r)) if settings.desktop and counts else None
        out.append({"path": r, "host": settings.to_host_path(r), "online": online(r), "files": n})
    return out
