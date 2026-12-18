"""Background workers.

* Indexer thread: walks the (read-only) drawings folder, fingerprints new/changed files,
  writes thumbnails + previews into the cache folder.
* AI thread: sends cached previews to Ollama for captions/tags/characters and embeds them.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from . import imaging, ollama
from .reader import quick_hash, read_file
from .config import posix, settings
from .db import db, path_to_words

log = logging.getLogger("indexer")


class State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.version = 0              # bumps whenever searchable data changes
        self.picture_version = 0      # bumps when drawings are added, changed or removed
        self.changed_texts: set[int] = set()   # drawings with new descriptions, for the search cache
        self.scanning = False
        self.indexing_file: str | None = None
        self.indexing_count = 0
        self.indexing_alone = False
        self.captioning_item: int | None = None
        self.last_scan: float | None = None
        self.last_scan_seconds: float | None = None
        self.describe_now = False     # 'Describe all now' was pressed: run until nothing is left
        self.ai_error: str | None = None
        self.scan_requested = threading.Event()
        self.ai_wakeup = threading.Event()

    def bump(self) -> None:
        with self.lock:
            self.version += 1

    def bump_pictures(self) -> None:
        """drawings were added, changed or removed: the search cache's picture data must be reloaded"""
        with self.lock:
            self.version += 1
            self.picture_version += 1

    def text_changed(self, item_ids) -> None:
        """only descriptions / embeddings changed: the search cache patches just these"""
        with self.lock:
            self.version += 1
            self.changed_texts.update(int(i) for i in item_ids)

    def take_text_changes(self) -> set:
        with self.lock:
            out, self.changed_texts = self.changed_texts, set()
            return out


state = State()


# ----------------------------------------------------------------------------- helpers
def thumb_path(item_id: int) -> Path:
    return settings.thumbs_dir / f"{item_id}_t.webp"


def preview_path(item_id: int) -> Path:
    return settings.thumbs_dir / f"{item_id}_p.jpg"


def view_path(item_id: int) -> Path:
    """The bigger picture the viewer shows for layered files (Settings → Library)."""
    return settings.thumbs_dir / f"{item_id}_v.webp"


def start_view_build(size: int) -> int:
    """Settings → Library → "Apply and build previews": re-read every file the browser can't show itself, so it gets
    (or loses) its bigger preview. Descriptions and character finds stay: the picture itself doesn't change.
    Returns how many files will be read."""
    import json
    from .reader import BROWSER_VIEWABLE
    marks = ",".join("?" * len(BROWSER_VIEWABLE))
    with db.tx() as c:
        c.execute(f"UPDATE files SET status='refresh' WHERE status='ok' AND ext NOT IN ({marks})", BROWSER_VIEWABLE)
        n = c.execute(f"SELECT COUNT(*) FROM files WHERE status='refresh' AND ext NOT IN ({marks})",
                      BROWSER_VIEWABLE).fetchone()[0]
        c.execute("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('view_job', ?)",
                  (json.dumps({"total": n, "size": int(size), "started": time.time()}),))
    state.scan_requested.set()
    return n


def _view_job() -> dict[str, Any] | None:
    """Progress of the preview build, or None when there's none (finished jobs are cleared here)."""
    import json
    r = db.one("SELECT value FROM app_settings WHERE key='view_job'")
    if r is None:
        return None
    job = json.loads(r["value"])
    from .reader import BROWSER_VIEWABLE
    marks = ",".join("?" * len(BROWSER_VIEWABLE))
    left = db.one(f"SELECT COUNT(*) n FROM files WHERE status='refresh' AND ext NOT IN ({marks})", BROWSER_VIEWABLE)["n"]
    if left == 0:
        db.x("DELETE FROM app_settings WHERE key='view_job'")
        log.info("previews for layered files are ready (%s px, %d files)", job.get("size"), job.get("total"))
        return None
    total = max(job.get("total", 0), left)
    return {"total": total, "done": total - left, "left": left, "size": job.get("size")}


_auto_peak = 0


def _auto_checks() -> dict[str, int] | None:
    """Automatic character checks of new and changed drawings still waiting (Settings → My characters), as
    {"left", "total"}; "total" is the most that waited since the queue was last empty, so a bar can show progress."""
    global _auto_peak
    try:
        from . import prefs
        if not prefs.get("auto_check_new"):
            return None
        left = db.one("SELECT COUNT(*) n FROM char_check_queue")["n"]
    except Exception:  # noqa: BLE001
        return None
    if not left:
        _auto_peak = 0
        return None
    _auto_peak = max(_auto_peak, left)
    return {"left": left, "total": _auto_peak, "done": _auto_peak - left}


def _view_size() -> int:
    try:
        from . import prefs
        return int(prefs.get("view_size") or 0)
    except Exception:  # noqa: BLE001
        return 0


def get_llm_image(item_id: int) -> bytes | None:
    """Downscaled JPEG for the LLM: RAM first, then the cache folder."""
    b = imaging.llm_images.get(item_id)
    if b is not None:
        return b
    p = preview_path(item_id)
    if p.exists():
        b = p.read_bytes()
        imaging.llm_images.put(item_id, b)
        return b
    return None


def _remove_cache_files(item_ids: list[int]) -> None:
    for iid in item_ids:
        imaging.llm_images.drop(iid)
        for p in (thumb_path(iid), preview_path(iid), view_path(iid)):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass


def characters() -> list[dict[str, str]]:
    return [dict(r) for r in db.q("SELECT name, aliases, description FROM characters ORDER BY name")]


def embed_text_for(row: Any) -> str:
    parts = [
        row["caption"] or "",
        "Tags: " + ", ".join(filter(None, [row["tags"], row["user_tags"]])),
        "Characters: " + ", ".join(filter(None, [row["characters"], row["user_characters"]])),
    ]
    return "\n".join(p for p in parts if p.strip(": "))


# ----------------------------------------------------------------------------- scanning
def excluded_folders() -> list[str]:
    """Folders ticked in "Exclude folders" (paths inside the container), exactly as ticked: a folder inside an
    excluded one is kept in the list too, so it stays excluded if you untick its parent later."""
    import json
    r = db.one("SELECT value FROM app_settings WHERE key='excluded_folders'")
    try:
        return [p for p in json.loads(r["value"]) if isinstance(p, str)] if r else []
    except ValueError:
        return []


def set_excluded_folders(paths: list[str]) -> list[str]:
    import json
    from . import library
    roots = [r.rstrip("/") for r in library.folders()]
    clean = sorted({p.rstrip("/") for p in paths if isinstance(p, str)
                    and any(library.under(p.rstrip("/"), r) and p.rstrip("/") != r for r in roots)})
    db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('excluded_folders', ?)", (json.dumps(clean),))
    return clean


def is_excluded(path: str, folders: list[str] | None = None) -> bool:
    folders = excluded_folders() if folders is None else folders
    return any(path == f or path.startswith(f + "/") for f in folders)


def _walk(roots: list[str]) -> dict[str, tuple[int, float]]:
    found: dict[str, tuple[int, float]] = {}
    exts = set(settings.extensions)
    excl = set(settings.exclude_dirs) | {"System Volume Information"}
    try:                                   # ArtFindR's own cache, if someone put it inside a drawings folder
        own_cache = str(settings.cache_dir.resolve())
    except OSError:
        own_cache = str(settings.cache_dir)
    # folders excluded in "Exclude folders": not entered at all, so their files count as gone and are removed
    # from the index (search, AI descriptions, character finding)
    skip = set(excluded_folders())
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dirpath = posix(dirpath).rstrip("/")       # stored with forward slashes, also on Windows
            dirnames[:] = [d for d in dirnames if d not in excl and not d.startswith(".")
                           and f"{dirpath}/{d}" not in skip
                           and str(Path(dirpath, d).resolve()) != own_cache]
            for fn in filenames:
                if fn.startswith("._") or fn.startswith("."):
                    continue
                if os.path.splitext(fn)[1].lower() not in exts:
                    continue
                full = f"{dirpath}/{fn}"
                if full in found:          # nested library folders: each file once
                    continue
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                found[full] = (st.st_size, st.st_mtime)
    return found


try:
    db.x("ALTER TABLE files ADD COLUMN qhash TEXT")
except Exception:
    pass
try:
    db.x("ALTER TABLE files ADD COLUMN created REAL")     # creation ("birth") time, for sorting by date created
except Exception:
    pass


def _created(path: str, mtime: float) -> float:
    """When the file was created; the date modified if the file system doesn't record it."""
    from .fileinfo import birth_time
    try:
        return birth_time(path) or mtime
    except OSError:
        return mtime


def scan() -> dict[str, int]:
    t0 = time.time()
    state.scanning = True
    try:
        from . import library
        roots = library.folders()
        if not roots and not library.configured():
            # nothing chosen yet: keep whatever the index holds (e.g. a cache copied over from the Docker app,
            # whose drawings are recognised as moved once their folder is added)
            log.info("scan: no drawings folders yet (Settings → Library → Add folders)")
            return {"new": 0, "changed": 0, "removed": 0}
        up = [r for r in roots if library.online(r)]
        offline = [r for r in roots if r not in up]
        for r in offline:
            log.warning("drawings folder %s is not reachable: its drawings stay in the index until it's back",
                        settings.to_host_path(r))
        if roots and not up:
            return {"new": 0, "changed": 0, "removed": 0}
        # folders that are no longer excluded: their parked drawings come back first (descriptions and all), so
        # the scan below sees them as known files instead of new ones
        from . import parking
        if parking.unpark(lambda p: is_excluded(p)):
            state.bump_pictures()
        found = _walk(up)
        known = {r["path"]: r for r in db.q("SELECT id, path, size, mtime, qhash, status FROM files")}
        # files in a folder that's offline right now (unplugged drive, NAS asleep) aren't gone: leave them alone
        if offline:
            known = {p: k for p, k in known.items() if not any(library.under(p, r) for r in offline)}
        new = changed = removed = touched = 0
        # same size, new date: often a copy of the same file (e.g. copied over again) -> compare contents first
        same_content: set[str] = set()
        for path, (size, mtime) in found.items():
            k = known.get(path)
            if k and k["size"] == size and abs(k["mtime"] - mtime) > 1e-3 and k["qhash"] and k["status"] in ("ok", "refresh"):
                if quick_hash(path, size) == k["qhash"]:
                    same_content.add(path)
        # moved or renamed files (or a folder mounted at a new place): same size + same content fingerprint as a
        # file that disappeared -> keep its entry (AI description, tags, ✓/✕ answers, references) under the new path
        gone = {}
        excluded = excluded_folders()
        for path, k in known.items():
            # a file in an excluded folder hasn't moved anywhere: it's just left out
            if path not in found and k["qhash"] and k["status"] in ("ok", "refresh") and not is_excluded(path, excluded):
                gone.setdefault((k["size"], k["qhash"]), []).append(path)
        moved: dict[str, str] = {}   # new path -> old path
        if gone:
            sizes = {sz for sz, _ in gone}
            for path, (size, mtime) in found.items():
                if path not in known and size in sizes:
                    qh = quick_hash(path, size)
                    olds = gone.get((size, qh))
                    if olds:
                        moved[path] = olds.pop()
        with db.tx() as c:
            for new_path, old_path in moved.items():
                p = Path(new_path)
                c.execute("UPDATE files SET path=?, dir=?, stem=?, ext=?, mtime=? WHERE id=?",
                          (new_path, posix(str(p.parent)), p.stem.lower(), p.suffix.lower(), found[new_path][1], known[old_path]["id"]))
                known[new_path] = known.pop(old_path)
        if moved:
            for new_path in moved:
                fid = known[new_path]["id"]
                for r in db.q("SELECT id FROM items WHERE file_id=?", (fid,)):
                    db.refresh_fts(r["id"])
            log.info("scan: %d files were moved or renamed (kept their descriptions and tags)", len(moved))
        with db.tx() as c:
            for path, (size, mtime) in found.items():
                k = known.get(path)
                p = Path(path)
                if k is None:
                    c.execute(
                        "INSERT INTO files(path, dir, stem, ext, size, mtime, status, created) VALUES (?,?,?,?,?,?, 'pending', ?)",
                        (path, posix(str(p.parent)), p.stem.lower(), p.suffix.lower(), size, mtime, _created(path, mtime)),
                    )
                    new += 1
                elif path in same_content:
                    c.execute("UPDATE files SET mtime=? WHERE id=?", (mtime, k["id"]))   # unchanged content: keep everything
                    touched += 1
                elif k["size"] != size or abs(k["mtime"] - mtime) > 1e-3:
                    c.execute("UPDATE files SET size=?, mtime=?, status='pending', error=NULL WHERE id=?",
                              (size, mtime, k["id"]))
                    changed += 1
        # creation dates for files indexed before they were recorded (once)
        missing = db.q("SELECT id, path, mtime FROM files WHERE created IS NULL")
        if missing:
            with db.tx() as c:
                for r in missing:
                    if r["path"] in found:
                        c.execute("UPDATE files SET created=? WHERE id=?", (_created(r["path"], r["mtime"]), r["id"]))
            log.info("scan: recorded the creation date of %d files", len(missing))
        # fingerprints for files indexed before fingerprints existed (once, unchanged files only)
        for path, (size, mtime) in found.items():
            k = known.get(path)
            if k and not k["qhash"] and k["status"] in ("ok", "refresh") and k["size"] == size and abs(k["mtime"] - mtime) <= 1e-3:
                qh = quick_hash(path, size)
                if qh:
                    db.x("UPDATE files SET qhash=? WHERE id=?", (qh, k["id"]))
        # files of excluded folders are parked (kept aside, see parking.py), not deleted
        to_park = [k["id"] for path, k in known.items() if path not in found and is_excluded(path, excluded)]
        if to_park:
            from . import parking
            parking.park(to_park)
            removed += len(to_park)
        for path, k in known.items():
            if path not in found and not is_excluded(path, excluded):
                ids = [r["id"] for r in db.q("SELECT id FROM items WHERE file_id=?", (k["id"],))]
                db.delete_items_for_file(k["id"])
                _remove_cache_files(ids)
                from . import looks
                looks.forget(ids)
                db.x("DELETE FROM files WHERE id=?", (k["id"],))
                removed += 1
        if removed:
            state.bump_pictures()
        if moved:
            state.bump_pictures()
        log.info("scan: %d files, %d new, %d changed, %d removed, %d moved, %d with a new date but the same content",
                 len(found), new, changed, removed, len(moved), touched)
        return {"new": new, "changed": changed, "removed": removed, "moved": len(moved), "same_content": touched}
    finally:
        state.scanning = False
        state.last_scan = time.time()
        state.last_scan_seconds = round(time.time() - t0, 2)


def save_file(file_id: int, path: str, res: dict) -> None:
    """Store what read_file computed (main process only: one writer for the database)."""
    if "error" in res:
        log.warning("cannot open %s: %s", path, res["error"])
        db.x("UPDATE files SET status='error', error=?, indexed_at=? WHERE id=?", (res["error"], time.time(), file_id))
        return
    # Layers are rebuilt every time. The whole-file entry is KEPT and updated, so your tags, ✓/✕ answers and the
    # AI description survive edits (a sketchbook you keep adding to, a setting change...).
    whole = db.one("SELECT id, dhash, phash FROM items WHERE file_id=? AND layer_name IS NULL", (file_id,))
    layer_ids = [r["id"] for r in db.q("SELECT id FROM items WHERE file_id=? AND layer_name IS NOT NULL", (file_id,))]
    with db.tx() as c:
        for iid in layer_ids:
            c.execute("DELETE FROM items_fts WHERE rowid=?", (iid,))
        c.execute("DELETE FROM items WHERE file_id=? AND layer_name IS NOT NULL", (file_id,))
    _remove_cache_files(layer_ids)

    settings.thumbs_dir.mkdir(parents=True, exist_ok=True)
    for pic in res["pics"]:
        dh, ph = pic["dhash"], pic["phash"]
        if pic["layer_name"] is None and whole is not None:
            item_id = whole["id"]
            looks_changed = min(bin((dh ^ whole["dhash"]) & 0xFFFFFFFFFFFFFFFF).count("1"),
                                bin((ph ^ whole["phash"]) & 0xFFFFFFFFFFFFFFFF).count("1")) > 6
            db.x("""UPDATE items SET width=?, height=?, dhash=?, phash=?, color=?, orb=?, orb_count=? WHERE id=?""",
                 (pic["width"], pic["height"], dh, ph, pic["color"], pic["orb"], pic["orb_n"], item_id))
            if looks_changed:
                # the picture itself changed: describe it again (old text stays searchable until then),
                # and let the AI re-check characters; your own answers are kept
                db.x("UPDATE items SET captioned_at=NULL, caption_error=NULL WHERE id=?", (item_id,))
                db.x("DELETE FROM char_checks WHERE item_id=? AND source='ai'", (item_id,))
                from . import looks
                looks.forget([item_id])      # its picture vector is made again
            imaging.llm_images.drop(item_id)
        else:
            item_id = db.x(
                """INSERT INTO items(file_id, layer_name, layer_index, width, height, dhash, phash, color, orb, orb_count)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (file_id, pic["layer_name"], pic["layer_index"], pic["width"], pic["height"],
                 dh, ph, pic["color"], pic["orb"], pic["orb_n"]),
            )
        thumb_path(item_id).write_bytes(pic["thumb"])
        preview_path(item_id).write_bytes(pic["preview"])
        if pic.get("view"):
            view_path(item_id).write_bytes(pic["view"])
        else:
            view_path(item_id).unlink(missing_ok=True)
        if pic["layer_name"] is None:
            imaging.llm_images.put(item_id, pic["preview"])
        db.x("UPDATE items SET thumb=? WHERE id=?", (thumb_path(item_id).name, item_id))
        db.refresh_fts(item_id)
    db.x("UPDATE files SET status='ok', error=NULL, indexed_at=?, qhash=? WHERE id=?",
         (time.time(), res["qhash"], file_id))
    state.bump_pictures()
    state.ai_wakeup.set()


def index_file(file_id: int, path: str) -> None:
    """Index one file right here (used by tests and tools; the app uses the parallel loop below)."""
    state.indexing_file = path
    try:
        res = read_file(path, imaging._index_layers(), _view_size())
    finally:
        state.indexing_file = None
    save_file(file_id, path, res)


def _workers() -> int:
    n = settings.index_workers
    return n if n > 0 else max(1, min(4, (os.cpu_count() or 2) - 1))


def _indexer_loop() -> None:
    import multiprocessing as mp
    from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
    from concurrent.futures.process import BrokenProcessPool

    import shutil
    shutil.rmtree(settings.cache_dir / "tmp", ignore_errors=True)   # leftovers of a crash or restart
    if settings.scan_on_start:
        state.scan_requested.set()
    next_auto = time.time() + settings.rescan_minutes * 60
    n = _workers()
    log.info("indexing with %d worker process%s", n, "es" if n > 1 else "")
    ctx = mp.get_context("spawn")     # fresh processes: no copied threads or database handles
    pool = ProcessPoolExecutor(n, mp_context=ctx)
    pool_setup = (n, settings.llm_image_size)
    running: dict = {}                # future -> (file_id, path)
    solo: set[int] = set()            # files read alone: very big, or crashed while others were being read
    started_at: dict[int, float] = {}  # file_id -> when reading started (for the log)
    big_bytes = settings.big_file_mb * 1024 * 1024
    while True:
        try:
            if not running and (_workers(), settings.llm_image_size) != pool_setup:
                # Settings page changed the number of workers or the preview size: new processes pick it up
                pool.shutdown(wait=True)
                n = _workers()
                pool = ProcessPoolExecutor(n, mp_context=ctx)
                pool_setup = (n, settings.llm_image_size)
                log.info("indexing now with %d worker process%s, previews %d px", n, "es" if n > 1 else "",
                         settings.llm_image_size)
            scan_due = state.scan_requested.is_set() or (settings.rescan_minutes > 0 and time.time() >= next_auto)
            if not running and scan_due:
                state.scan_requested.clear()
                scan()
                next_auto = time.time() + settings.rescan_minutes * 60
                scan_due = False
            busy = {fid for fid, _ in running.values()}
            solo_running = any(fid in solo for fid in busy)
            # a scan is waiting (e.g. folders were just excluded): start no new files, so the ones being read
            # finish and the scan runs within moments, even during a long re-read
            if len(running) < n and not solo_running and not scan_due:
                layers = imaging._index_layers()
                # new/changed files first; then, in the background, files whose search data is out of date
                todo = db.q("SELECT id, path, size FROM files WHERE status='pending' ORDER BY mtime DESC LIMIT ?",
                            (n + len(running),))
                if len(todo) < n:
                    todo += db.q("SELECT id, path, size FROM files WHERE status='refresh' ORDER BY mtime DESC LIMIT ?",
                                 (n + len(running),))
                for row in todo:
                    if len(running) >= n or row["id"] in busy:
                        continue
                    big = row["id"] in solo or (row["size"] or 0) >= big_bytes
                    if big:
                        # huge project (or one that crashed while sharing the memory): read it alone,
                        # with all the memory; the other workers wait until it's done
                        if running:
                            break                    # let the current files finish first
                        solo.add(row["id"])
                    started_at[row["id"]] = time.time()
                    running[pool.submit(read_file, row["path"], layers, _view_size())] = (row["id"], row["path"])
                    busy.add(row["id"])
                    if big:
                        break
            state.indexing_file = next(iter(running.values()))[1] if running else None
            state.indexing_count = len(running)
            state.indexing_alone = any(fid in solo for fid, _ in running.values())
            if not running:
                state.scan_requested.wait(timeout=5)
                continue
            done, _ = wait(list(running), timeout=5, return_when=FIRST_COMPLETED)
            for fut in done:
                fid, path = running[fut]
                try:
                    res = fut.result()
                except BrokenProcessPool:
                    raise                     # handled below; the file stays in `running` so it's accounted for
                except Exception as e:
                    res = {"error": str(e)[:500] or type(e).__name__}
                running.pop(fut)
                solo_was = {fid} if fid in solo else set()
                solo.discard(fid)
                cur = db.one("SELECT status FROM files WHERE id=?", (fid,))
                if cur and cur["status"] == "refresh" and "error" in res:
                    # it was readable before: keep what we had instead of losing it
                    log.warning("could not re-read %s (keeping its old data): %s", path, res["error"])
                    db.x("UPDATE files SET status='ok' WHERE id=?", (fid,))
                elif cur and cur["status"] in ("pending", "refresh"):
                    save_file(fid, path, res)
                    if "error" not in res:
                        n_layers = sum(1 for p in res.get("pics", []) if p.get("layer_name") is not None)
                        log.info("read %s%s in %.1fs%s", settings.to_host_path(path),
                                 f" ({n_layers} layers)" if n_layers else "",
                                 time.time() - started_at.pop(fid, time.time()),
                                 " (alone: big file)" if fid in solo_was else "")
                started_at.pop(fid, None)
        except BrokenProcessPool:
            # a worker died (out of memory, or a decoder crashed on a broken file): restart the workers;
            # a file that keeps crashing them is marked as unreadable so it can't block indexing
            log.warning("an indexing worker stopped unexpectedly (usually: out of memory); restarting the workers")
            alone = len(running) == 1
            for fid, path in running.values():
                if alone and fid in solo:
                    # it crashed even with all the memory to itself: give up on this file
                    log.warning("skipping %s: reading it alone crashed too", path)
                    solo.discard(fid)
                    db.x("UPDATE files SET status=CASE WHEN status='refresh' THEN 'ok' ELSE 'error' END, error=?, "
                         "indexed_at=? WHERE id=?",
                         ("reading this file crashed the reader, even alone (not enough memory for it, or damaged)",
                          time.time(), fid))
                else:
                    solo.add(fid)        # try again alone, with all the memory
            running.clear()
            pool.shutdown(wait=False, cancel_futures=True)
            pool = ProcessPoolExecutor(n, mp_context=ctx)
            time.sleep(1)
        except Exception:
            log.exception("indexer loop error")
            time.sleep(3)


# ----------------------------------------------------------------------------- AI captions
def caption_item(item_id: int) -> None:
    row = db.one(
        "SELECT i.id, f.path, i.layer_name FROM items i JOIN files f ON f.id=i.file_id WHERE i.id=?",
        (item_id,),
    )
    if row is None or row["layer_name"]:
        return  # layers are only used for picture search, never described
    img = get_llm_image(item_id)
    if img is None:
        db.x("UPDATE items SET caption_error='no cached preview' WHERE id=?", (item_id,))
        return
    hint = Path(row["path"]).name + (f" / layer: {row['layer_name']}" if row["layer_name"] else "")
    state.captioning_item = item_id
    try:
        from . import looks
        try:
            sketch = looks.colourfulness(img) < looks.LOW_COLOUR
        except Exception:
            sketch = False
        # the character list is not sent (see ollama.caption_image); characters come from the checks:
        # your own "yes / no" answers first, then the AI checks that found the character
        cap = ollama.caption_image(img, None, hint, sketch=sketch)
        claimed: list[str] = []
        decided: set[str] = set()
        for r in db.q("""SELECT c.name, k.same, k.source FROM char_checks k JOIN characters c ON c.id=k.char_id
                         WHERE k.item_id=? ORDER BY k.source='user' DESC""", (item_id,)):
            if r["name"].lower() in decided:
                continue
            decided.add(r["name"].lower())
            if r["same"]:
                claimed.append(r["name"])
        cap["characters"] = claimed
    finally:
        state.captioning_item = None
    db.x(
        """UPDATE items SET caption=?, tags=?, characters=?, caption_model=?, captioned_at=?,
           caption_error=NULL, embedding=NULL, embed_model=NULL WHERE id=?""",
        (cap["description"], ", ".join(cap["tags"]), ", ".join(cap["characters"]),
         settings.vision_model, time.time(), item_id),
    )
    db.refresh_fts(item_id)
    embed_items([item_id])
    state.text_changed([item_id])
    log.info("described %s: %s%s", Path(row["path"]).name, (cap["description"] or "")[:90],
             f" · characters: {', '.join(cap['characters'])}" if cap["characters"] else "")


def embed_items(item_ids: list[int]) -> None:
    if not settings.embed_model or not item_ids or not ollama.enabled():
        return
    rows = db.q(
        f"SELECT id, caption, tags, user_tags, characters, user_characters FROM items WHERE id IN ({','.join('?'*len(item_ids))})",
        tuple(item_ids),
    )
    rows = [r for r in rows if r["caption"] or r["tags"] or r["user_tags"]]
    if not rows:
        return
    try:
        vecs = ollama.embed([embed_text_for(r) for r in rows])
    except ollama.OllamaError as e:
        log.warning("embedding failed (search will use keywords only): %s", e)
        return
    if vecs is None:
        return
    with db.tx() as c:
        for r, v in zip(rows, vecs):
            c.execute("UPDATE items SET embedding=?, embed_model=? WHERE id=?",
                      (v.astype(np.float32).tobytes(), settings.embed_model, r["id"]))
    state.text_changed([r["id"] for r in rows])


def pending_descriptions() -> int:
    return db.one("SELECT COUNT(*) n FROM items INDEXED BY items_status "
                  "WHERE layer_name IS NULL AND captioned_at IS NULL AND caption_error IS NULL")["n"]


def _auto() -> bool:
    from . import prefs
    return bool(prefs.get("auto_describe"))


def describing_enabled() -> bool:
    from . import batch, prefs
    if batch.running():          # "Build everything" describes drawings itself
        return False
    if not ollama.enabled():
        return False
    return state.describe_now or bool(prefs.get("auto_describe"))


def _ai_loop() -> None:
    while True:
        try:
            # empty previews among drawings compared before this was checked (no AI needed)
            from . import looks
            if looks.enabled() and looks.backfill_blank():
                continue
            if not ollama.enabled():
                # AI features off: nothing to do here (earlier AI results stay as they are)
                state.ai_error = None
                state.ai_wakeup.wait(timeout=30)
                state.ai_wakeup.clear()
                continue
            st = ollama.status()
            if not st.get("reachable") or not st.get("vision_model_ready"):
                state.ai_error = st.get("error") or f"Model '{settings.vision_model}' not found in Ollama. Run: ollama pull {settings.vision_model}"
                state.ai_wakeup.wait(timeout=10)
                state.ai_wakeup.clear()
                continue
            state.ai_error = None
            if describing_enabled():
                n = ollama.parallel()
                rows = db.q("SELECT id FROM items INDEXED BY items_status "
                            "WHERE layer_name IS NULL AND captioned_at IS NULL AND caption_error IS NULL "
                            "ORDER BY id DESC LIMIT ?", (n * 4,))
                if rows:
                    ollama_down = False
                    for iid, _res, err in ollama.run_parallel(caption_item, [r["id"] for r in rows],
                                                             lambda: ollama_down or not describing_enabled()):
                        if isinstance(err, ollama.OllamaError):
                            state.ai_error = str(err)
                            ollama_down = True
                        elif err is not None:
                            log.error("caption failed for item %s: %s", iid, err)
                            db.x("UPDATE items SET caption_error=? WHERE id=?", (str(err)[:300], iid))
                    if ollama_down:
                        time.sleep(10)
                    continue
                state.describe_now = False   # a manual "describe all" run is finished
            # backfill embeddings (cheap, CPU) e.g. after changing EMBED_MODEL or editing tags
            if settings.embed_model and st.get("embed_model_ready"):
                rows = db.q(
                    "SELECT id FROM items INDEXED BY items_status WHERE layer_name IS NULL AND captioned_at IS NOT NULL "
                    "AND (embed_model IS NULL OR embed_model IS NOT ?) LIMIT 32",
                    (settings.embed_model,),
                )
                if rows:
                    embed_items([r["id"] for r in rows])
                    continue
            # picture likeness vectors for character finding (one quick request per few drawings)
            from . import looks
            if looks.enabled() and st.get("image_embed_model_ready"):
                try:
                    if looks.background_step():
                        looks.set_error(None)
                        continue
                except ollama.OllamaError as e:
                    looks.set_error(str(e))
                    log.warning("picture likeness: %s", e)
                    state.ai_wakeup.wait(timeout=60)
                    state.ai_wakeup.clear()
                    continue
            elif looks.enabled() and st.get("reachable"):
                looks.set_error(f"Model '{settings.image_embed_model}' not found in Ollama. "
                                f"Run: ollama pull {settings.image_embed_model}")
            # new / changed drawings: check them for the characters they look most like
            if st.get("check_model_ready") and not (batch_running()):
                try:
                    from . import characters
                    if characters.check_new_drawings():
                        continue
                except ollama.OllamaError as e:
                    log.warning("checking new drawings: %s", e)
            state.ai_wakeup.wait(timeout=15)
            state.ai_wakeup.clear()
        except Exception:
            log.exception("AI loop error")
            time.sleep(5)


def _migrations() -> None:
    done = {r["key"] for r in db.q("SELECT key FROM app_settings")}
    if "migr_sai_reader_v2" not in done:
        # SAI 2 files can now give their full-size picture and layers; SAI 1 reads layers differently
        db.x("UPDATE files SET status='pending' WHERE ext IN ('.sai','.sai2')")
        db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('migr_sai_reader_v2', 'true')")
    if "migr_sai1_rebuild_v1" not in done:
        # SAI 1 files: their picture is now rebuilt from the layers instead of SAI's ~150 px thumbnail. Read them
        # again ('refresh' keeps them searchable meanwhile); a changed picture gets a new description and checks.
        db.x("UPDATE files SET status='refresh' WHERE ext='.sai' AND status='ok'")
        db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('migr_sai1_rebuild_v1', 'true')")
    if "migr_negative_tags_v1" not in done:
        # tags about what ISN'T in a drawing ("none", "no wings", "no clothing") made searches for those words find
        # exactly the drawings without them: remove them, refresh search data (text vectors are remade in the
        # background); descriptions are kept
        changed = []
        for r in db.q("SELECT id, tags FROM items WHERE tags IS NOT NULL AND tags <> ''"):
            parts = [t.strip() for t in r["tags"].split(",") if t.strip()]
            keep = [t for t in parts if not ollama.is_negative_tag(t)]
            if len(keep) != len(parts):
                changed.append((", ".join(keep), r["id"]))
        if changed:
            with db.tx() as c:
                c.executemany("UPDATE items SET tags=?, embed_model=NULL WHERE id=?", changed)
            for _, iid in changed:
                db.refresh_fts(iid)
            log.info("removed 'none' / 'no ...' tags from %d drawings", len(changed))
        db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('migr_negative_tags_v1', 'true')")
    if "migr_embed_flag_v1" not in done:
        # "has a text embedding" is now read from embed_model (indexed) instead of the embedding itself
        db.x("UPDATE items SET embed_model=NULL WHERE embedding IS NULL AND embed_model IS NOT NULL")
        db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('migr_embed_flag_v1', 'true')")
    if "migr_clip_reader_v2" not in done:
        # Clip Studio files that couldn't be read get another try with the low-memory reader
        db.x("UPDATE files SET status='pending', error=NULL WHERE status='error' AND ext='.clip'")
        db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('migr_clip_reader_v2', 'true')")
    if "migr_xcf_v1" not in done:
        # GIMP files are supported now: scan for them (they weren't picked up before)
        state.scan_requested.set()
        db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('migr_xcf_v1', 'true')")
    if "migr_psd_reader_v3" not in done:
        # PSD/PSB files that couldn't be read get another try with the low-memory reader
        db.x("UPDATE files SET status='pending', error=NULL WHERE status='error' AND ext IN ('.psd','.psb')")
        db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('migr_psd_reader_v3', 'true')")
    if "migr_retry_crashed_v1" not in done:
        # big files that crashed when several were read at once get another chance, read alone
        db.x("UPDATE files SET status='pending', error=NULL WHERE status='error' AND error LIKE '%crashed the reader%'")
        db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('migr_retry_crashed_v1', 'true')")
    if f"migr_features_v{imaging.FEATURES_VERSION}" not in done:
        # picture search reads drawings differently now (better for sketches, lineart and photos of screens):
        # refresh every file in the background; search keeps working meanwhile, tags and descriptions are kept
        db.x("UPDATE files SET status='refresh' WHERE status='ok'")
        db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES (?, 'true')",
             (f"migr_features_v{imaging.FEATURES_VERSION}",))
    if "migr_psd_layers_v2" not in done:
        # PSD layers inside groups, hidden and low-opacity layers are now indexed too
        db.x("UPDATE files SET status='refresh' WHERE ext IN ('.psd','.psb') AND status='ok'")
        db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('migr_psd_layers_v2', 'true')")
    if "migr_clip_layers_v1" not in done:
        # Clip Studio layers can now be indexed
        db.x("UPDATE files SET status='pending' WHERE ext='.clip'")
        db.x("INSERT OR REPLACE INTO app_settings(key, value) VALUES ('migr_clip_layers_v1', 'true')")


def start() -> None:
    from . import prefs  # noqa: F401  (creates the settings table)
    _migrations()
    threading.Thread(target=_indexer_loop, name="indexer", daemon=True).start()
    threading.Thread(target=_ai_loop, name="ai", daemon=True).start()


def batch_running() -> bool:
    try:
        from . import batch
        return batch.running()
    except Exception:  # noqa: BLE001
        return False


def _looks_status() -> dict[str, Any]:
    from . import looks
    return looks.status()


def stats() -> dict[str, Any]:
    f = db.one("""SELECT COUNT(*) n,
                  SUM(status IN ('ok','refresh')) ok, SUM(status='pending') pending, SUM(status='error') err,
                  SUM(status='refresh') refresh
                  FROM files""")
    # these only read the small items_status index, never the big picture data
    i = db.one("""SELECT COUNT(*) n, SUM(captioned_at IS NOT NULL) captioned,
                  SUM(caption_error IS NOT NULL) cap_err, SUM(embed_model IS NOT NULL) embedded
                  FROM items INDEXED BY items_status WHERE layer_name IS NULL""")
    layers = db.one("SELECT COUNT(*) n FROM items INDEXED BY items_status WHERE layer_name IS NOT NULL")["n"]
    cur = None
    if state.captioning_item:
        r = db.one("SELECT f.path FROM items i JOIN files f ON f.id=i.file_id WHERE i.id=?", (state.captioning_item,))
        cur = r["path"] if r else None
    return {
        "files": f["n"] or 0, "files_ok": f["ok"] or 0, "files_pending": f["pending"] or 0, "files_refresh": f["refresh"] or 0,
        "files_error": f["err"] or 0,
        "items": i["n"] or 0, "captioned": i["captioned"] or 0, "caption_errors": i["cap_err"] or 0,
        "embedded": i["embedded"] or 0, "layers": layers,
        "scanning": state.scanning, "indexing_file": state.indexing_file, "indexing_count": state.indexing_count, "indexing_alone": state.indexing_alone, "captioning_file": cur,
        "auto_describe": _auto(),
        "describe_now": state.describe_now,
        "describe_pending": pending_descriptions(), "ai_error": state.ai_error,
        "likeness": _looks_status(),
        "views": _view_job(),
        "auto_checks": _auto_checks(),
        "last_scan": state.last_scan, "last_scan_seconds": state.last_scan_seconds,
        "drawings_root": str(settings.drawings_root),
        "drawings_root_host": settings.to_host_path(str(settings.drawings_root)),
        "desktop": settings.desktop,
        "ai_enabled": ollama.enabled(),
        "library": _library_view(),
    }


def _library_view() -> list[dict]:
    from . import library
    return library.view(counts=False) if settings.desktop else []


__all__ = ["state", "start", "scan", "stats", "caption_item", "embed_items", "get_llm_image",
           "thumb_path", "preview_path", "path_to_words"]
