"""Reading drawings for the index. Runs in separate worker processes, so it imports nothing that opens the
database; it only reads the drawing and returns small pictures and numbers."""
from __future__ import annotations

import os
from pathlib import Path

from . import imaging
from .config import settings

_CRASH_TEST = os.getenv("ARTFINDR_TEST_CRASH", "")


def quick_hash(path: str, size: int) -> str | None:
    """Cheap content fingerprint: size + 3 samples (start, middle, end). Read-only."""
    import hashlib
    try:
        h = hashlib.sha1(str(size).encode())
        with open(path, "rb") as f:
            for off in sorted({0, max(0, size // 2 - 131072), max(0, size - 262144)}):
                f.seek(off)
                h.update(f.read(262144))
        return h.hexdigest()
    except OSError:
        return None


# formats the browser shows itself: the viewer uses the original file, no bigger preview needed
BROWSER_VIEWABLE = (".jpg", ".jpeg", ".png", ".webp", ".gif")


def read_file(path: str, index_layers: bool, view_size: int = 0) -> dict:
    """The slow part of indexing: open the drawing and compute everything search needs.
    Runs in worker processes (one file per CPU core), touches no database and never writes to the drawing.
    view_size > 0: the whole picture is also returned at that size ("view"), for the viewer."""
    imaging.LAYERS_OVERRIDE = index_layers
    imaging.VIEW_SIZE = 0 if Path(path).suffix.lower() in BROWSER_VIEWABLE else max(0, int(view_size or 0))
    imaging.use_disk_for_temp_files()
    if _CRASH_TEST and _CRASH_TEST in path:      # only for the test suite: simulate a reader running out of memory
        os._exit(137)
    out = []
    try:
        for pic in imaging.open_drawing(Path(path)):    # layered files: one picture at a time
            img = pic.image
            orb_blob, orb_n = imaging.orb_features(img, 250 if pic.layer_name else None)
            out.append({
                "layer_name": pic.layer_name, "layer_index": pic.layer_index, "width": pic.width, "height": pic.height,
                "dhash": imaging.dhash(img), "phash": imaging.phash(img), "color": imaging.color_hist(img),
                "orb": orb_blob, "orb_n": orb_n,
                "thumb": imaging.encode_webp(img, settings.thumb_size),
                "preview": imaging.encode_jpeg(img, settings.llm_image_size),
                "view": imaging.encode_webp(pic.view, imaging.VIEW_SIZE, quality=88) if pic.view is not None else None,
            })
            del img, pic
    except Exception as e:
        if not out:
            return {"error": str(e)[:500] or type(e).__name__}
        # the file itself was read; one of its layers wasn't: keep what we have
        import logging
        logging.getLogger("reader").warning("%s: stopped reading layers after %d: %s", path, len(out) - 1, e)
    try:
        size = Path(path).stat().st_size
    except OSError:
        size = 0
    return {"pics": out, "qhash": quick_hash(path, size)}
