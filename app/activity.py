"""Readable logs: what the app is doing, without the noise.

- The web server's own request lines (hundreds of "GET /api/status 200 OK") are hidden. Instead every request that
  *does* something (saving tags, adding a reference, starting a run…), every search, every failed request and
  every slow one gets one plain line. LOG_REQUESTS=all brings the raw request lines back.
- Changes are logged when they happen: Ollama connected / unreachable / model missing, indexing started and
  finished, AI describing started and finished, picture likeness started and finished.
- While something long is running, one progress line every PROGRESS_MINUTES (default 5) minutes.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from typing import Any

log = logging.getLogger("activity")

PROGRESS_MINUTES = float(os.getenv("PROGRESS_MINUTES", "5"))
SLOW_SECONDS = float(os.getenv("SLOW_REQUEST_SECONDS", "3"))


# --------------------------------------------------------------------------- request lines
class _QuietAccess(logging.Filter):
    """Drop uvicorn's per-request lines (our middleware writes better ones)."""
    def filter(self, record: logging.LogRecord) -> bool:
        return False


def quiet_access_log() -> None:
    if os.getenv("LOG_REQUESTS", "").lower() == "all":
        return
    logging.getLogger("uvicorn.access").addFilter(_QuietAccess())


_NAMES = [
    (re.compile(r"^/api/item/(\d+)/tags$"), "saved tags / characters of {item}"),
    (re.compile(r"^/api/item/(\d+)/reference$"), "made {item} a character reference"),
    (re.compile(r"^/api/item/(\d+)/reference/remove$"), "removed {item} from a character's references"),
    (re.compile(r"^/api/item/(\d+)/recaption$"), "asked the AI to describe {item} again"),
    (re.compile(r"^/api/item/(\d+)/character$"), "✓/✕ answer for {item}"),
    (re.compile(r"^/api/characters$"), "saved a character"),
    (re.compile(r"^/api/characters/(\d+)$"), "deleted character {char}"),
    (re.compile(r"^/api/characters/(\d+)/refs$"), "uploaded reference images for {char}"),
    (re.compile(r"^/api/characters/refs/(\d+)/main$"), "changed the main reference"),
    (re.compile(r"^/api/characters/(\d+)/refs/auto$"), "filled references of {char} from found drawings"),
    (re.compile(r"^/api/characters/refs/(\d+)$"), "removed a reference"),
    (re.compile(r"^/api/characters/(\d+)/scan$"), "Find more for {char}"),
    (re.compile(r"^/api/characters/(\d+)/scan/reset$"), "Check again for {char} (AI answers forgotten)"),
    (re.compile(r"^/api/characters/(\d+)/scan/stop$"), "stopped Find more for {char}"),
    (re.compile(r"^/api/characters/(\d+)/forget-ai-finds$"), "Forget AI finds for {char}"),
    (re.compile(r"^/api/characters/(\d+)/profile$"), "AI describes {char} from its references"),
    (re.compile(r"^/api/rescan$"), "rescan requested"),
    (re.compile(r"^/api/ai/([\w-]+)$"), "AI: {arg}"),
    (re.compile(r"^/api/build$"), "Build everything requested"),
    (re.compile(r"^/api/build/stop$"), "Build everything: stop requested"),
    (re.compile(r"^/api/settings$"), "settings changed"),
    (re.compile(r"^/api/files/unreadable/retry$"), "retry unreadable files"),
]


def _item_name(item_id: str) -> str:
    from .db import db
    try:
        r = db.one("SELECT f.path FROM items i JOIN files f ON f.id=i.file_id WHERE i.id=?", (int(item_id),))
        return r["path"].rsplit("/", 1)[-1] if r else f"drawing {item_id}"
    except Exception:  # noqa: BLE001
        return f"drawing {item_id}"


def _char_name(char_id: str) -> str:
    from .db import db
    try:
        r = db.one("SELECT name FROM characters WHERE id=?", (int(char_id),))
        return r["name"] if r else f"character {char_id}"
    except Exception:  # noqa: BLE001
        return f"character {char_id}"


def describe_request(method: str, path: str) -> str | None:
    if method == "GET":
        return None
    for rx, text in _NAMES:
        m = rx.match(path)
        if m:
            arg = m.group(1) if m.groups() else ""
            return text.format(item=_item_name(arg) if "{item}" in text else "",
                               char=_char_name(arg) if "{char}" in text and arg else "", arg=arg)
    return f"{method} {path}"


def request_done(method: str, path: str, query: str, status: int, seconds: float, client: str) -> None:
    """One line per request worth knowing about."""
    what = describe_request(method, path)
    if status >= 500:
        log.error("request failed (%d): %s %s%s  [%.1fs, from %s]", status, method, path, f"?{query}" if query else "", seconds, client)
    elif status >= 400 and status != 404:
        log.warning("request refused (%d): %s %s  [from %s]", status, method, path, client)
    elif what:
        log.info("%s  [%.1fs]", what, seconds)
    elif seconds >= SLOW_SECONDS and not path.startswith("/api/original"):
        log.warning("slow request: %s %s%s took %.1fs", method, path, f"?{query}" if query else "", seconds)


# --------------------------------------------------------------------------- state changes + progress
class _Watcher:
    def __init__(self) -> None:
        self.prev: dict[str, Any] = {}
        self.last_progress = 0.0
        self.counts_at_progress: dict[str, int] = {}

    def _changed(self, key: str, value: Any) -> bool:
        old = self.prev.get(key, "__unset__")
        self.prev[key] = value
        return old != "__unset__" and old != value

    def tick(self) -> None:
        from . import batch, characters, indexer, ollama
        st = ollama.status()
        i = indexer.stats()

        # Ollama
        if st.get("disabled"):
            conn = "off"
        elif not st.get("reachable"):
            conn = "unreachable"
        elif not st.get("vision_model_ready"):
            conn = "vision model missing"
        else:
            conn = "ok"
        first = "ollama" not in self.prev
        if self._changed("ollama", conn) or first:
            if conn == "off":
                log.info("AI features are off (Settings → Ollama and AI): picture search, file names, tags and "
                         "characters work; earlier AI descriptions and answers are kept and still searched")
            elif conn == "ok":
                log.info("Ollama connected at %s (vision model %s ready)", st.get("url"), st.get("vision_model"))
            elif conn == "unreachable":
                log.warning("Ollama is not reachable at %s — AI work waits until it is back", st.get("url"))
            else:
                log.warning("Ollama has no model '%s' — run on the Ollama computer: ollama pull %s",
                            st.get("vision_model"), st.get("vision_model"))
        lk = i.get("likeness") or {}
        if lk.get("model") and st.get("reachable"):
            ready = bool(st.get("image_embed_model_ready"))
            if self._changed("pic_model", ready) and not ready:
                log.warning("picture model '%s' missing — run on the Ollama computer: ollama pull %s",
                            lk["model"], lk["model"])
            elif first and not ready:
                log.warning("picture model '%s' missing — run on the Ollama computer: ollama pull %s",
                            lk["model"], lk["model"])
            self.prev.setdefault("pic_model", ready)

        # indexing
        busy = bool(i["files_pending"] or i["files_refresh"] or i["indexing_file"])
        if self._changed("indexing", busy):
            if busy:
                log.info("indexing started: %d new/changed files, %d to refresh", i["files_pending"], i["files_refresh"])
            else:
                log.info("indexing finished: %d files readable, %d unreadable, %d layers indexed",
                         i["files_ok"], i["files_error"], i["layers"])
        else:
            self.prev["indexing"] = busy

        # describing
        describing = bool(i["describe_now"] or (i["auto_describe"] and i["describe_pending"])) and conn == "ok"
        if self._changed("describing", describing):
            if describing:
                log.info("AI describing started: %d drawings without a description", i["describe_pending"])
            else:
                log.info("AI describing finished: %d of %d drawings described (%d failed)",
                         i["captioned"], i["items"], i["caption_errors"])

        # picture likeness
        if lk.get("model"):
            left = (lk.get("pictures_total") or 0) - (lk.get("pictures_embedded") or 0)
            if self._changed("likeness_busy", left > 0):
                if left > 0:
                    log.info("picture likeness started: %d drawings to compare", left)
                else:
                    log.info("picture likeness finished: %d drawings ready for character finding", lk.get("pictures_embedded"))
            if lk.get("error") and self._changed("likeness_err", lk["error"]):
                log.warning("picture likeness problem: %s", lk["error"])
            elif not lk.get("error"):
                self.prev["likeness_err"] = None

        # progress line while something long runs
        now = time.time()
        b = batch.status
        scans = {cid: s for cid, s in characters.scans.items() if s.get("state") == "running"}
        long_running = busy or describing or (lk.get("model") and left > 0) or b.get("state") == "running" or scans
        if long_running and now - self.last_progress >= PROGRESS_MINUTES * 60:
            if self.last_progress:
                parts = []
                if busy:
                    parts.append(f"files {i['files_ok']}/{i['files'] - i['files_error']}")
                if describing:
                    parts.append(f"described {i['captioned']}/{i['items']}")
                if lk.get("model") and left > 0:
                    parts.append(f"picture likeness {lk['pictures_embedded']}/{lk['pictures_total']}")
                if b.get("state") == "running":
                    eta = b.get("eta_seconds")
                    eta_s = "" if eta is None else f", ~{eta/3600:.1f} h left" if eta >= 5400 else f", ~{eta//60} min left"
                    found = ", ".join(f"{k} {v}" for k, v in (b.get("found") or {}).items())
                    parts.append(f"Build everything ({b.get('mode')}) {b.get('phase')} {b.get('done')}/{b.get('total')}"
                                 f"{eta_s}, {b.get('checks', 0)} checks" + (f", found: {found}" if found else ""))
                for cid, s in scans.items():
                    parts.append(f"Find more {_char_name(str(cid))} {s.get('done', 0)}/{s.get('total', 0)}, found {s.get('found', 0)}")
                if parts:
                    log.info("progress: %s", " · ".join(parts))
            self.last_progress = now
        elif not long_running:
            self.last_progress = 0.0


_watcher = _Watcher()


def _loop() -> None:
    time.sleep(5)
    while True:
        try:
            _watcher.tick()
        except Exception:  # noqa: BLE001
            log.debug("activity watcher error", exc_info=True)
        time.sleep(20)


def start() -> None:
    from . import ollama
    from . import library
    from .config import settings
    folders = (", ".join(r["host"] for r in library.view(counts=False)) or "none yet (Settings → Library)"
               if settings.desktop else settings.to_host_path(str(settings.drawings_root)))
    log.info("ArtFindR %s starting · drawings: %s (read-only) · cache: %s · Ollama: %s · vision model: %s · "
             "text embeddings: %s · picture model: %s · AI requests at once: %d",
             os.getenv("APP_VERSION", "dev"), folders, settings.cache_dir,
             settings.ollama_url if ollama.enabled() else "AI features off", settings.vision_model, settings.embed_model or "off",
             settings.image_embed_model or "off", ollama.parallel())
    threading.Thread(target=_loop, name="activity", daemon=True).start()
