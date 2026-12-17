"""Starts the ArtFindR server for the desktop app (started by main.js, not by hand).

The same FastAPI app as the Docker image, run by the Python that ships with the app. It listens on 127.0.0.1 only,
so nothing on the network can reach it. It stops when the app asks it to (POST /api/desktop/quit with the app's
token), and also by itself when the app's process is gone (e.g. the app crashed), so no server is left running.

Note: it must not read stdin to notice that the app closed. On Windows, a thread waiting on a pipe blocks
starting other processes (and parts of loading the app) until the pipe closes.
"""
from __future__ import annotations

import multiprocessing
import os
import sys
import threading
import time


def _check_sqlite() -> None:
    import sqlite3
    try:
        c = sqlite3.connect(":memory:")
        c.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        c.close()
    except sqlite3.Error as e:   # the text index needs FTS5; Python's own SQLite for Windows has it
        print(f"WARNING: this Python's SQLite has no FTS5 ({e}); text search will fail", flush=True)


def _wait_for_process(pid: int) -> None:
    """Returns when the process `pid` has ended."""
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        SYNCHRONIZE, INFINITE = 0x00100000, 0xFFFFFFFF
        h = k32.OpenProcess(SYNCHRONIZE, False, pid)
        if h:
            k32.WaitForSingleObject(h, INFINITE)        # a kernel wait: blocks nothing else
            k32.CloseHandle(h)
            return
    while True:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(2)


def main() -> None:
    t0 = time.time()
    backend = os.environ.get("ARTFINDR_BACKEND") or os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, backend)           # the folder that holds app/
    port = int(os.environ.get("ARTFINDR_PORT", "47800"))
    token = os.environ.get("ARTFINDR_TOKEN", "")
    _check_sqlite()

    import uvicorn
    from fastapi import HTTPException, Request

    from app.main import app as api
    print(f"desktop: app loaded in {time.time() - t0:.1f} s", flush=True)

    config = uvicorn.Config(api, host="127.0.0.1", port=port, workers=1,
                            log_level=os.environ.get("LOG_LEVEL", "info").lower())
    server = uvicorn.Server(config)

    def stop(why: str) -> None:
        print(f"desktop: {why}: stopping", flush=True)
        server.should_exit = True
        # indexing workers and a stuck AI request must not keep the process alive
        threading.Timer(8, lambda: os._exit(0)).start()

    @api.post("/api/desktop/quit", include_in_schema=False)
    def _quit(request: Request) -> dict:
        if not token or request.headers.get("x-artfindr-token") != token:
            raise HTTPException(403)
        stop("the app is closing")
        return {"ok": True}

    parent = int(os.environ.get("ARTFINDR_PARENT_PID", "0") or 0)
    if parent:
        def watch() -> None:
            _wait_for_process(parent)
            stop("the app is gone")
        threading.Thread(target=watch, name="parent-watch", daemon=True).start()

    server.run()
    os._exit(0)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
