"""FastAPI web server: WebUI + JSON API."""
from __future__ import annotations

import logging
import mimetypes
import os
import threading
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import parking, activity, batch, characters, indexer, library, ollama, prefs, search
from .config import posix, settings
from .db import db

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
activity.quiet_access_log()
log = logging.getLogger("api")

app = FastAPI(title="ArtFindR")
STATIC = Path(__file__).parent / "static"


@app.middleware("http")
async def _log_requests(request, call_next):
    """One readable line for requests that do something, fail or are slow (see activity.py)."""
    import time as _t
    from starlette.concurrency import run_in_threadpool
    t0 = _t.time()
    status = 500
    try:
        resp = await call_next(request)
        status = resp.status_code
        return resp
    finally:
        try:
            client = request.client.host if request.client else "?"
            await run_in_threadpool(activity.request_done, request.method, request.url.path, request.url.query,
                                    status, _t.time() - t0, client)
        except Exception:  # noqa: BLE001
            pass


@app.on_event("startup")
def _startup() -> None:
    activity.start()
    search.cache.start()            # search data loads in the background: the page is usable at once
    indexer.start()


# ----------------------------------------------------------------------------- UI
def _static_version() -> str:
    """Changes whenever app.js or style.css change, so browsers never keep an old copy after an update."""
    return str(int(max((STATIC / n).stat().st_mtime for n in ("app.js", "style.css"))))


@app.get("/")
def index():
    from fastapi.responses import HTMLResponse
    v = _static_version()
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    html = html.replace('/static/app.js"', f'/static/app.js?v={v}"').replace('/static/style.css"', f'/static/style.css?v={v}"')
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ----------------------------------------------------------------------------- status
def _why_unreadable(ext: str, size: int, err: str) -> str:
    e = (err or "").lower()
    if not size:
        return "Empty file (0 bytes)"
    if "crashed the reader" in e:
        return "Reading it crashed the reader (very big or damaged file)"
    if "took too long" in e or "timeout" in e:
        return "Took too long to read"
    if "permission" in e or "errno 13" in e:
        return "No permission to read it (give the apps user read access)"
    if ext in (".sai", ".sai2"):
        return "Damaged SAI file, or a SAI version that can't be read"
    if ext in (".clip", ".lip"):
        return "Damaged Clip Studio file, or one without a stored preview"
    if ext in (".psd", ".psb"):
        return "Damaged PSD, or a PSD feature that can't be read"
    if ext == ".xcf":
        return "Damaged GIMP file, or one with no visible pixels"
    if "cannot identify image file" in e or "truncated" in e:
        return "Damaged file, or not really a picture"
    return "Could not be read"


@app.get("/api/files/unreadable")
def unreadable_files() -> dict:
    rows = db.q("SELECT id, path, ext, size, error, indexed_at FROM files WHERE status='error' ORDER BY path")
    return {"files": [{"id": r["id"], "path": settings.to_host_path(r["path"]), "ext": r["ext"], "size": r["size"],
                       "error": _why_unreadable(r["ext"], r["size"], r["error"]), "detail": r["error"] or "",
                       "when": r["indexed_at"]} for r in rows]}


@app.post("/api/files/unreadable/retry")
def retry_unreadable() -> dict:
    n = db.one("SELECT COUNT(*) n FROM files WHERE status='error'")["n"]
    db.x("UPDATE files SET status='pending', error=NULL WHERE status='error'")
    indexer.state.bump()
    return {"retrying": n}


@app.get("/api/status")
def status() -> dict:
    return {
        "version": os.getenv("APP_VERSION", "dev"),
        "index": indexer.stats(),
        "ollama": ollama.status(),
        "config": {
            "vision_model": settings.vision_model, "embed_model": settings.embed_model,
            "llm_image_size": settings.llm_image_size, "index_psd_layers": prefs.get("index_layers"),
            "extensions": settings.extensions, "rescan_minutes": settings.rescan_minutes,
        },
    }


@app.post("/api/rescan")
def rescan() -> dict:
    indexer.state.scan_requested.set()
    return {"ok": True}


def _need_ai() -> None:
    """Endpoints that start AI work: a clear answer when AI features are off."""
    if not ollama.enabled():
        raise HTTPException(409, ollama.OFF_MESSAGE)


@app.post("/api/ai/{action}")
def ai_control(action: str) -> dict:
    st = indexer.state
    if action not in ("stop", "pause"):
        _need_ai()
    if action in ("describe-all", "resume"):       # describe every drawing that has no AI description yet
        st.describe_now = True
    elif action in ("stop", "pause"):
        st.describe_now = False
    elif action == "retry-errors":
        db.x("UPDATE items SET caption_error=NULL WHERE caption_error IS NOT NULL")
        st.describe_now = True
    elif action == "recaption-all":
        db.x("UPDATE items SET captioned_at=NULL, caption_error=NULL WHERE layer_name IS NULL")
        st.describe_now = True
    else:
        raise HTTPException(404)
    st.ai_wakeup.set()
    return {"ok": True, "describe_now": st.describe_now}


class BuildRequest(BaseModel):
    mode: str = "normal"          # best | quick | normal | thorough
    fill_refs: bool = True
    per_char: int = 300           # best: drawings per character


@app.get("/api/build")
def build_status(mode: str = "normal", n: int = 300) -> dict:
    """Progress of "Build everything", plus an estimate of how much work a new run would be."""
    # while a run is going the page only shows its progress: don't spend time estimating a new one
    m = mode if mode in batch.MODES else "normal"
    n = max(10, min(5000, n))
    est = None if batch.running() else batch.estimate(m, n)
    if est is None and not batch.running():      # the run ended just now
        est = batch.estimate(m, n)
    return {"status": batch.status, "estimate": est, "modes": batch.MODES}


@app.post("/api/build")
def build_start(body: BuildRequest) -> dict:
    _need_ai()
    if body.mode not in batch.MODES:
        raise HTTPException(400, "unknown mode")
    try:
        return batch.start(body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/build/stop")
def build_stop() -> dict:
    batch.stop()
    return {"ok": True}


@app.get("/api/settings")
def get_settings() -> dict:
    return prefs.all_prefs()


@app.post("/api/settings")
def set_settings(values: dict) -> dict:
    old = prefs.all_prefs()
    before = prefs.get("index_layers")
    out = prefs.update(values)
    if "index_layers" in values and bool(values["index_layers"]) != bool(before):
        # re-read layered files; their whole-file entries (descriptions, tags) are kept
        db.x("UPDATE files SET status='pending' WHERE ext IN ('.psd','.psb','.sai','.sai2','.clip','.xcf')")
        indexer.state.scan_requested.set()
    if "ai_enabled" in values:
        ollama.forget()
    indexer.state.ai_wakeup.set()
    changed = {k: (old.get(k), v) for k, v in out.items() if old.get(k) != v}

    if "embed_model" in changed:
        # text search vectors of the new model are made in the background; reload the search data meanwhile
        indexer.state.bump_pictures()
    if changed:
        log.info("settings: %s", ", ".join(f"{k} {a} → {b}" for k, (a, b) in changed.items()))
    return out


# ----------------------------------------------------------------------------- search
@app.get("/api/search")
def text_search(q: str, limit: int = 50, offset: int = 0, rerank: bool = False, layered: bool = False,
                sort: str = "relevance", order: str = "desc", group: str = "off") -> dict:
    q = q.strip()
    if not q:
        raise HTTPException(400, "empty query")
    import time as _t
    t0 = _t.time()
    rerank = rerank and ollama.enabled()          # the AI double-check needs Ollama
    res = search.text_search(q, limit=max(1, min(limit, 200)), rerank=rerank, only_layered=layered,
                             offset=max(0, offset), sort=sort, order=order, group=group)
    if not offset:   # infinite scroll asks for more pages; log the search once
        log.info("text search %r: %s results%s%s in %.1fs", q, res.get("total", res.get("count")),
                 f", characters: {', '.join(res['characters_detected'])}" if res.get("characters_detected") else "",
                 ", AI double-check" if rerank else "", _t.time() - t0)
    return res


@app.post("/api/search/image")
async def image_search(file: UploadFile = File(...), describe: bool = Form(False)) -> dict:
    data = await file.read()
    if not data:
        raise HTTPException(400, "empty image")
    if len(data) > 60 * 1024 * 1024:
        raise HTTPException(413, "image too large")
    from starlette.concurrency import run_in_threadpool
    import time as _t
    t0 = _t.time()
    try:
        res = await run_in_threadpool(search.image_search, data, 40, describe and ollama.enabled())
    except OSError as e:
        log.warning("picture search: cannot read the pasted image (%s)", e)
        raise HTTPException(400, f"cannot read image: {e}")
    top = res.get("results") or []
    best = f", best: {top[0].get('name')} ({top[0].get('match')}{', layer ' + repr(top[0]['matched_layer']) if top[0].get('matched_layer') else ''})" if top else ""
    log.info("picture search: %d results%s in %.1fs", res.get("count", len(top)), best, _t.time() - t0)
    return res


# "Date created" = the earlier of created and modified: a file copied to the NAS (or another disk) gets the copy's
# date as its creation date but keeps its modification date, and a drawing can't be changed before it was made
_SORT_SQL = {"modified": "f.mtime", "created": "MIN(COALESCE(f.created, f.mtime), COALESCE(f.mtime, f.created))", "name": "f.stem || f.ext"}


_grouped_library: dict = {}


@app.get("/api/recent")
def recent(limit: int = 50, offset: int = 0, sort: str = "modified", order: str = "desc", group: str = "off") -> dict:
    """The Library: every drawing, sorted by date modified (default), date created or name, optionally in
    sections (group by year/month created or character)."""
    limit, offset = max(1, min(limit, 200)), max(0, offset)
    col = _SORT_SQL.get(sort, _SORT_SQL["modified"])
    d = "ASC" if order == "asc" else "DESC"
    if group in search.GROUP_MODES:
        key = (sort, order, group)
        hit = _grouped_library.get(key)
        if offset == 0 or not hit or time.time() - hit[0] > 600:
            rows = db.q(f"""SELECT i.id FROM items i JOIN files f ON f.id=i.file_id
                            WHERE i.layer_name IS NULL ORDER BY {col} {d}, i.id {d}""")
            listed, groups = search.group_results([(r["id"], 0.0, {"match": "recent"}) for r in rows], group)
            _grouped_library.clear()
            _grouped_library[key] = hit = (time.time(), listed, groups)
        _t, listed, groups = hit
        page = listed[offset:offset + limit]
        c = search.cache.get(wait=False)
        return {"results": search._hydrate(page, c), "total": len(listed), "offset": offset,
                "has_more": offset + len(page) < len(listed), "groups": groups}
    rows = db.q(
        f"""SELECT i.id FROM items i JOIN files f ON f.id=i.file_id
            WHERE i.layer_name IS NULL ORDER BY {col} {d}, i.id {d} LIMIT ? OFFSET ?""",
        (limit, offset))
    total = db.one("SELECT COUNT(*) n FROM items WHERE layer_name IS NULL")["n"]
    c = search.cache.get(wait=False)                 # listing drawings never waits for the search data
    return {"results": search._hydrate([(r["id"], 0.0, {"match": "recent"}) for r in rows], c),
            "total": total, "offset": offset, "has_more": offset + len(rows) < total}


# ----------------------------------------------------------------------------- items
@app.get("/api/item/{item_id}")
def item(item_id: int) -> dict:
    d = search.item_detail(item_id)
    if d is None:
        raise HTTPException(404)
    return d


def _cache_file(p: Path, media: str) -> FileResponse:
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type=media, headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/thumb/{item_id}")
def thumb(item_id: int) -> FileResponse:
    return _cache_file(indexer.thumb_path(item_id), "image/webp")


@app.get("/api/preview/{item_id}")
def preview(item_id: int) -> FileResponse:
    return _cache_file(indexer.preview_path(item_id), "image/jpeg")


# ---------------------------------------------------------------- one layer at full size (layer viewer)
_full_locks: dict[int, threading.Lock] = {}
FULL_CACHE_BYTES = int(os.getenv("FULL_LAYER_CACHE_MB", "1000")) * 1024 * 1024


def _trim_full_cache(folder: Path, keep: Path) -> None:
    """Full-size layers are kept for re-opening, up to FULL_LAYER_CACHE_MB; the oldest go first."""
    files = sorted((p for p in folder.glob("*.png")), key=lambda p: p.stat().st_mtime, reverse=True)
    total = 0
    for p in files:
        try:
            total += p.stat().st_size
            if p != keep and total > FULL_CACHE_BYTES:
                p.unlink()
        except OSError:
            pass


@app.get("/api/layer/{item_id}/full")
def layer_full(item_id: int) -> FileResponse:
    """A layer at its real size, read from the drawing on demand (PNG with transparency). The previews used for
    searching and for characters are not touched."""
    from . import imaging
    from PIL import Image
    r = db.one("""SELECT i.layer_index, i.layer_name, f.path, f.mtime, f.size FROM items i JOIN files f ON f.id=i.file_id
                  WHERE i.id=?""", (item_id,))
    if not r or r["layer_name"] is None or r["layer_index"] is None:
        raise HTTPException(404, "not a layer")
    folder = settings.cache_dir / "full_layers"
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{item_id}_{int(r['mtime'])}_{r['size']}.png"
    with _full_locks.setdefault(item_id, threading.Lock()):
        if not out.exists():
            for old in folder.glob(f"{item_id}_*.png"):     # an older version of this file
                old.unlink(missing_ok=True)
            t0 = time.time()
            try:
                img = imaging.full_layer(Path(r["path"]), int(r["layer_index"]))
            except imaging.FolderLayer as e:
                raise HTTPException(409, str(e)[:1].upper() + str(e)[1:])
            except Exception as e:  # noqa: BLE001
                log.info("full-size layer %s of %s failed: %s", item_id, r["path"], e)
                raise HTTPException(422, f"Couldn't read this layer at full size: {e}")
            tmp = out.with_suffix(".tmp")
            img.save(tmp, "PNG", compress_level=1)
            os.replace(tmp, out)
            log.info("full-size layer %r of %s: %dx%d in %.1fs", r["layer_name"], Path(r["path"]).name, img.width,
                     img.height, time.time() - t0)
            del img
            _trim_full_cache(folder, out)
    with Image.open(out) as im:
        w, h = im.size
    return FileResponse(out, media_type="image/png",
                        headers={"Cache-Control": "no-cache", "X-Layer-Size": f"{w}x{h}",
                                 "Access-Control-Expose-Headers": "X-Layer-Size"})


# ---------------------------------------------------------------- excluded folders
def _inside_root(path: str) -> Path:
    if settings.desktop:
        if not library.inside(posix(path)):
            raise HTTPException(404)
        return Path(path)
    p = Path(path)
    root = settings.drawings_root.resolve()
    rp = p.resolve()
    if rp != root and root not in rp.parents:
        raise HTTPException(404)
    return p


@app.get("/api/folders/roots")
def folder_roots() -> dict:
    """The sections of "Exclude folders": one per mapped folder (HOST_PATH_MAP_...), or the drawings folder.
    Desktop app: one per library folder."""
    if settings.desktop:
        return {"roots": [{"path": r["path"].rstrip("/") or r["path"], "host": r["host"]}
                          for r in library.view(counts=False) if r["online"]]}
    root = str(settings.drawings_root).rstrip("/")
    out = [{"path": c, "host": h} for c, h in settings.host_path_map
           if (c == root or c.startswith(root + "/")) and Path(c).is_dir()]
    if not out:
        out = [{"path": root, "host": settings.to_host_path(root)}]
    return {"roots": out}


@app.get("/api/folders")
def folders(path: str) -> dict:
    """Subfolders of one folder, read from disk (read-only), for the tree in "Exclude folders"."""
    p = _inside_root(path)
    out = []
    try:
        entries = sorted((e for e in os.scandir(p) if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")),
                         key=lambda e: e.name.lower())
    except OSError:
        entries = []
    for e in entries:
        epath = posix(e.path)
        has_children = False
        try:
            with os.scandir(e.path) as it:
                has_children = any(c.is_dir(follow_symlinks=False) and not c.name.startswith(".") for c in it)
        except OSError:
            pass
        n = db.one("SELECT COUNT(*) n FROM files WHERE dir=? OR dir LIKE ?", (epath, epath + "/%"))["n"]
        n += parking.parked_count(epath)
        out.append({"name": e.name, "path": epath, "host": settings.to_host_path(epath),
                    "has_children": has_children, "files": n})
    return {"folders": out}


def _excluded_view() -> dict:
    paths = indexer.excluded_folders()
    # the list in Settings shows only the top excluded folders, not every folder inside them
    top = [p for p in paths if not any(p != q and p.startswith(q + "/") for q in paths)]
    return {"paths": paths, "top": [{"path": p, "host": settings.to_host_path(p), "parked": parking.parked_count(p)}
                                    for p in top]}


@app.get("/api/excluded")
def get_excluded() -> dict:
    return _excluded_view()


class Excluded(BaseModel):
    paths: list[str] = []


@app.post("/api/excluded")
def save_excluded(body: Excluded) -> dict:
    """Save the ticked folders; the next scan (started now) leaves them out and parks their drawings
    (parking.py); folders that are no longer ticked get theirs back."""
    before = set(indexer.excluded_folders())
    after = indexer.set_excluded_folders(body.paths)
    added = [p for p in after if p not in before]
    removing = sum(db.one("SELECT COUNT(*) n FROM files WHERE dir=? OR dir LIKE ?", (p, p + "/%"))["n"] for p in added
                   if not any(p != q and p.startswith(q + "/") for q in after))
    log.info("excluded folders: %d (%d new, %d files to remove)", len(after), len(added), removing)
    indexer.state.scan_requested.set()
    return {**_excluded_view(), "removing": removing}


# ---------------------------------------------------------------- drawings folders (desktop app)
@app.get("/api/library")
def get_library() -> dict:
    """Settings → Library: the drawings folders (desktop app), or the mounted folder (Docker)."""
    return {"desktop": settings.desktop, "folders": library.view()}


class LibraryAdd(BaseModel):
    paths: list[str] = []


@app.post("/api/library/add")
def add_library(body: LibraryAdd) -> dict:
    try:
        r = library.add(body.paths)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if r["added"]:
        indexer.state.scan_requested.set()
    return {**r, "folders": library.view()}


class LibraryRemove(BaseModel):
    path: str


@app.post("/api/library/remove")
def remove_library(body: LibraryRemove) -> dict:
    try:
        n = library.remove(body.path)
    except ValueError as e:
        raise HTTPException(400, str(e))
    # excluded folders inside it are forgotten too
    keep = [p for p in indexer.excluded_folders() if library.inside(p)]
    indexer.set_excluded_folders(keep)
    indexer.state.scan_requested.set()
    return {"removing": n, "folders": library.view()}


class ViewBuild(BaseModel):
    size: int = 0


@app.post("/api/views/build")
def build_views(body: ViewBuild) -> dict:
    """Settings → Library → "Apply and build previews": save the size, then re-read the layered files."""
    size = prefs.update({"view_size": body.size})["view_size"]
    n = indexer.start_view_build(size)
    log.info("building %s previews for %d layered files", f"{size} px" if size else "no", n)
    return {"size": size, "files": n}


@app.get("/api/view/{item_id}")
def view(item_id: int) -> FileResponse:
    """The bigger picture of a layered file (Settings → Library), if one was made."""
    return _cache_file(indexer.view_path(item_id), "image/webp")


@app.get("/api/original/{item_id}")
def original(item_id: int, inline: bool = False) -> FileResponse:
    """Streams the original file (read-only) so you can download/open it from the browser."""
    r = db.one("SELECT f.path FROM items i JOIN files f ON f.id=i.file_id WHERE i.id=?", (item_id,))
    if r is None:
        raise HTTPException(404)
    p = Path(r["path"]).resolve()
    if settings.desktop:
        if not library.inside(r["path"]) or not p.is_file():
            raise HTTPException(404)
    elif settings.drawings_root.resolve() not in p.parents or not p.is_file():
        raise HTTPException(404)
    media = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    return FileResponse(p, media_type=media, filename=p.name,
                        content_disposition_type="inline" if inline else "attachment")


class TagEdit(BaseModel):
    user_tags: str = ""
    user_characters: str = ""


@app.post("/api/item/{item_id}/tags")
def edit_tags(item_id: int, body: TagEdit) -> dict:
    if db.one("SELECT 1 FROM items WHERE id=?", (item_id,)) is None:
        raise HTTPException(404)
    clean = lambda s: ", ".join(dict.fromkeys(t.strip() for t in s.split(",") if t.strip()))
    db.x("UPDATE items SET user_tags=?, user_characters=? WHERE id=?",
         (clean(body.user_tags), clean(body.user_characters), item_id))
    db.refresh_fts(item_id)
    # names typed here become characters on "My characters" (if new) and count as a confirmed "yes"
    created = []
    for name in [t.strip() for t in body.user_characters.split(",") if t.strip()]:
        if characters.by_name(name) is None:
            created.append(name)
        cid = characters.ensure(name)
        characters.user_verdict(item_id, characters.get(cid)["name"], True)
    indexer.state.bump()
    characters.later(indexer.embed_items, [item_id])     # Ollama may be busy: don't make the page wait
    return {"ok": True, "created_characters": created}


class RefRequest(BaseModel):
    name: str


@app.post("/api/item/{item_id}/reference")
def use_as_reference(item_id: int, body: RefRequest) -> dict:
    """'Use as reference': copies this drawing into the character's references (yours, no limit)."""
    if db.one("SELECT 1 FROM items WHERE id=?", (item_id,)) is None:
        raise HTTPException(404)
    cid = characters.ensure(body.name)
    try:
        ref = characters.add_ref_from_item(cid, item_id, "manual")
    except ValueError as e:
        raise HTTPException(400, str(e))
    characters.user_verdict(item_id, characters.get(cid)["name"], True)
    indexer.state.bump()
    return {"ok": True, "ref": ref, "character": characters.get(cid)}


@app.post("/api/item/{item_id}/reference/remove")
def remove_reference(item_id: int, body: RefRequest) -> dict:
    c = characters.by_name(body.name)
    if c is None:
        raise HTTPException(404, "character not found")
    return {"removed": characters.remove_item_ref(c["id"], item_id)}


@app.post("/api/item/{item_id}/recaption")
def recaption(item_id: int) -> dict:
    _need_ai()
    try:
        indexer.caption_item(item_id)
    except ollama.OllamaError as e:
        raise HTTPException(502, str(e))
    return search.item_detail(item_id) or {}


# ----------------------------------------------------------------------------- characters (OCs)
class Character(BaseModel):
    id: int | None = None
    name: str
    aliases: str = ""
    description: str = ""


@app.get("/api/characters")
def list_characters() -> list[dict]:
    return characters.list_all()


@app.post("/api/characters")
def upsert_character(c: Character) -> dict:
    try:
        cid = characters.save(c.name, c.aliases, c.description, c.id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "id": cid}


@app.delete("/api/characters/{char_id}")
def delete_character(char_id: int) -> dict:
    characters.delete(char_id)
    return {"ok": True}


@app.post("/api/characters/{char_id}/refs")
async def upload_refs(char_id: int, files: list[UploadFile] = File(...)) -> dict:
    from starlette.concurrency import run_in_threadpool
    added, errors = [], []
    for f in files:
        data = await f.read()
        if len(data) > 60 * 1024 * 1024:
            errors.append(f"{f.filename}: too large"); continue
        try:
            added.append(await run_in_threadpool(characters.add_ref, char_id, data))
        except KeyError:
            raise HTTPException(404, "character not found")
        except ValueError as e:
            errors.append(str(e)); break
        except OSError:
            errors.append(f"{f.filename}: not an image")
    return {"added": added, "errors": errors, "refs": characters.refs(char_id)}


@app.get("/api/characters/refs/{ref_id}")
def ref_image(ref_id: int) -> FileResponse:
    p = characters.ref_file(ref_id)
    if p is None or not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@app.post("/api/characters/refs/{ref_id}/main")
def main_ref(ref_id: int) -> dict:
    """Make this the main reference (the one drawings are compared against side by side)."""
    try:
        characters.set_main(ref_id)
    except KeyError:
        raise HTTPException(404)
    return {"ok": True}


@app.post("/api/characters/{char_id}/refs/auto")
def auto_refs(char_id: int) -> dict:
    """Fill the references with confirmed drawings, up to the limit on the Settings page."""
    try:
        return characters.fill_auto_refs(char_id)
    except KeyError:
        raise HTTPException(404, "character not found")


@app.delete("/api/characters/refs/{ref_id}")
def delete_ref(ref_id: int) -> dict:
    characters.delete_ref(ref_id)
    return {"ok": True}


class ScanRequest(BaseModel):
    limit: int = 150


@app.post("/api/characters/{char_id}/scan")
def scan_character(char_id: int, body: ScanRequest | None = None) -> dict:
    """Check the most likely drawings against the reference images (side by side) and tag matches."""
    _need_ai()
    try:
        return characters.start_scan(char_id, max(10, min((body.limit if body else 150), 2000)))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/characters/{char_id}/scan/reset")
def reset_scan(char_id: int) -> dict:
    """Forget the AI's earlier yes/no answers for this character (your own answers are kept)."""
    return {"forgotten": characters.reset_ai_checks(char_id)}


@app.post("/api/characters/{char_id}/forget-ai-finds")
def forget_ai_finds(char_id: int) -> dict:
    """Take back what the AI decided was this character (your own answers, tags and references stay)."""
    try:
        out = characters.forget_ai_finds(char_id)
    except KeyError:
        raise HTTPException(404, "character not found")
    indexer.state.bump()
    return out


@app.post("/api/characters/{char_id}/scan/stop")
def stop_scan(char_id: int) -> dict:
    characters.stop_scan(char_id)
    return {"ok": True}


class Verdict(BaseModel):
    name: str
    same: bool


@app.post("/api/item/{item_id}/character")
def character_verdict(item_id: int, v: Verdict) -> dict:
    """'This is / isn't <character>' from the viewer. Final: the AI never overrides it."""
    try:
        characters.user_verdict(item_id, v.name, v.same)
    except KeyError:
        raise HTTPException(404, "character not found")
    indexer.state.bump()
    # the drawing's search text now names the character: Ollama makes its new embedding in the background
    # (it can take seconds while Ollama is busy describing)
    characters.later(indexer.embed_items, [item_id])
    return {"ok": True}


class ProfileRequest(BaseModel):
    notes: str = ""


@app.post("/api/characters/{char_id}/profile")
def build_profile(char_id: int, body: ProfileRequest | None = None) -> dict:
    """AI looks at the reference images and suggests a description (not saved automatically)."""
    _need_ai()
    try:
        return characters.build_profile(char_id, body.notes if body else "")
    except KeyError:
        raise HTTPException(404, "character not found")
    except ValueError as e:
        raise HTTPException(400, str(e))
    except ollama.OllamaError as e:
        raise HTTPException(502, str(e))


@app.exception_handler(Exception)
async def _err(_, exc: Exception) -> JSONResponse:
    logging.getLogger("api").exception("unhandled error")
    return JSONResponse({"detail": str(exc)}, status_code=500)
