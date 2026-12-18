"""Opening drawings (read-only), making small copies, and computing visual fingerprints.

Nothing here ever writes to the source files: every source is opened with "rb"
(or by libraries that only read). Results go to the cache folder or to RAM.
"""
from __future__ import annotations

import io
import logging
import threading
import zipfile
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from .config import settings

log = logging.getLogger("imaging")

Image.MAX_IMAGE_PIXELS = None  # big canvases are normal for artists
WORK_SIZE = 1600               # longest side used for fingerprinting
# Settings → Library → "Preview size for layered files": the whole picture is also kept at this size (0 = off), so
# the viewer can show something bigger than the AI preview. Set per file by reader.read_file.
VIEW_SIZE = 0


def _whole_max() -> int:
    """How big the whole picture is read: the work size, or the view size if that's bigger."""
    return max(WORK_SIZE, VIEW_SIZE)


@dataclass
class Picture:
    layer_name: str | None   # None = the whole file
    layer_index: int | None
    image: Image.Image       # RGB, already downscaled to <= WORK_SIZE
    width: int               # original size
    height: int
    view: Image.Image | None = None   # the whole picture at VIEW_SIZE, for the viewer (whole picture only)


def _whole(img: Image.Image, w: int, h: int) -> Picture:
    """The whole-file picture: the work-size copy, plus the bigger view copy when that setting is on."""
    flat = _flatten(img)
    view = _shrink(flat, VIEW_SIZE) if VIEW_SIZE > 0 else None
    return Picture(None, None, _shrink(flat), w, h, view)


# --------------------------------------------------------------------------- loading
def _flatten(img: Image.Image) -> Image.Image:
    """Any mode -> RGB on white (transparent areas of drawings become paper white)."""
    if img.mode in ("I;16", "I;16B", "I;16L", "I"):
        arr = np.asarray(img, dtype=np.float32)
        arr = (arr / max(arr.max(), 1) * 255).astype(np.uint8)
        img = Image.fromarray(arr)
    if img.mode == "P":
        img = img.convert("RGBA")
    if img.mode in ("RGBA", "LA"):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", img.size, _backdrop(rgba))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    return img.convert("RGB")


def _backdrop(rgba: Image.Image) -> tuple[int, int, int]:
    """Paper white, unless the drawing itself is (almost) all white or very light on transparency, e.g. a white
    sprite part, white lineart or highlights: on white it would vanish, so it goes on dark grey instead."""
    small = rgba.copy()
    small.thumbnail((256, 256))
    a = np.asarray(small.getchannel("A"), dtype=np.float32) / 255.0
    covered = float(a.mean())
    if covered < 0.002 or covered > 0.97:            # empty, or (almost) no transparency: white as always
        return (255, 255, 255)
    lum = np.asarray(small.convert("L"), dtype=np.float32)
    light = float((lum * a).sum() / max(a.sum(), 1e-6))
    return (64, 64, 64) if light > 215 else (255, 255, 255)


def use_disk_for_temp_files() -> None:
    """Layer exports of big projects can be gigabytes; /tmp may be in memory (tmpfs), so use the cache disk."""
    import tempfile
    d = settings.cache_dir / "tmp"
    try:
        d.mkdir(parents=True, exist_ok=True)
        tempfile.tempdir = str(d)
    except OSError:
        pass


def _shrink(img: Image.Image, size: int = WORK_SIZE) -> Image.Image:
    if max(img.size) > size:
        img = img.copy()
        img.thumbnail((size, size), Image.Resampling.LANCZOS)
    return img


def _open_pil_readonly(path: Path) -> Image.Image:
    with open(path, "rb") as fh:
        data = fh.read()
    img = Image.open(io.BytesIO(data))
    try:
        img.draft("RGB", (WORK_SIZE, WORK_SIZE))  # fast JPEG decode at reduced size
    except Exception:
        pass
    img = ImageOps.exif_transpose(img)
    img.load()
    return img


def _open_zip_merged(path: Path, names: tuple[str, ...]) -> Image.Image:
    """Krita (.kra), OpenRaster (.ora) and Procreate store a flattened PNG inside a zip."""
    with open(path, "rb") as fh, zipfile.ZipFile(fh) as z:
        lower = {n.lower(): n for n in z.namelist()}
        for want in names:
            if want.lower() in lower:
                with z.open(lower[want.lower()]) as m:
                    img = Image.open(io.BytesIO(m.read()))
                    img.load()
                    return img
    raise ValueError("no merged image inside archive")


def _open_clip(path: Path) -> tuple[Image.Image, int, int]:
    """Clip Studio Paint .clip / old .lip: a SQLite database is embedded in the file and
    its CanvasPreview table holds the flattened picture. Read in memory only (no temp files)."""
    import sqlite3

    with open(path, "rb") as fh:
        data = fh.read()
    start = data.rfind(b"SQLite format 3\x00")
    if start < 0:
        raise ValueError("no embedded SQLite database (not a Clip Studio file?)")
    hdr = data[start:start + 100]
    page_size = int.from_bytes(hdr[16:18], "big")
    page_size = 65536 if page_size == 1 else page_size
    pages = int.from_bytes(hdr[28:32], "big")
    end = start + page_size * pages if pages else len(data)
    con = sqlite3.connect(":memory:")
    try:
        con.deserialize(data[start:end])
        row = con.execute(
            "SELECT ImageData, ImageWidth, ImageHeight FROM CanvasPreview "
            "ORDER BY ImageWidth * ImageHeight DESC LIMIT 1").fetchone()
        if row is None or not row[0]:
            raise ValueError("Clip Studio file has no canvas preview")
        w, h = row[1], row[2]
        try:  # real canvas size, if present
            c = con.execute("SELECT CanvasWidth, CanvasHeight FROM Canvas LIMIT 1").fetchone()
            if c and c[0]:
                w, h = int(c[0]), int(c[1])
        except sqlite3.Error:
            pass
    finally:
        con.close()
    img = Image.open(io.BytesIO(row[0]))
    img.load()
    return img, w or img.width, h or img.height


def _sai_tools() -> Path:
    import os
    return Path(os.getenv("SAI_TOOLS_DIR", "/opt/libsai"))


# Windows desktop app: the reader programs run without a console window popping up
NO_WINDOW: dict = {"creationflags": 0x08000000} if __import__("os").name == "nt" else {}


def _ascii_path(p: Path) -> str:
    """Windows: libsai's thumbnail tools can't open names like "Łódź.sai"; give them the short 8.3 name
    (ASCII) when Windows has one. Elsewhere, or when there is none, the path as it is."""
    import os
    s = str(p)
    if os.name != "nt" or s.isascii():
        return s
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        n = ctypes.windll.kernel32.GetShortPathNameW(s, buf, len(buf))
        return buf.value if 0 < n < len(buf) and buf.value.isascii() else s
    except Exception:  # noqa: BLE001
        return s


def _exe(p: Path) -> Path:
    """The reader programs are called psd-layers.exe etc. on Windows (desktop app)."""
    import os
    return p.with_name(p.name + ".exe") if os.name == "nt" and not p.suffix else p


def _open_sai(path: Path) -> Image.Image:
    """PaintTool SAI (.sai / .sai2): the small preview image SAI stores in the file, extracted with
    libsai's tools (built into the Docker image). They only read the file; the PNG goes to /tmp."""
    import subprocess
    import tempfile
    tools = _sai_tools()
    order = ["Thumbnail-Sai2", "Thumbnail-Sai1"] if path.suffix.lower() == ".sai2" else ["Thumbnail-Sai1", "Thumbnail-Sai2"]
    if not any(_exe(tools / t).exists() for t in order):
        raise ValueError("SAI support isn't installed in this image (rebuild with the current Dockerfile)")
    last = "no preview found"
    for tool in order:
        exe = _exe(tools / tool)
        if not exe.exists():
            continue
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "preview.png"
            try:
                # a separate process: an unusual file can't crash the app, and it can't hang it either
                r = subprocess.run([str(exe), _ascii_path(path), str(out)], capture_output=True, timeout=120, cwd=tmp, **NO_WINDOW)
            except subprocess.TimeoutExpired:
                last = f"{tool} took too long"
                continue
            if out.exists() and out.stat().st_size > 0:    # the SAI2 tool reports success even when it fails
                img = Image.open(out)
                img.load()
                return img
            last = (r.stdout or r.stderr or b"").decode(errors="replace").strip()[-200:] or f"{tool} found no preview"
    raise ValueError(f"Can't read SAI file: {last}")


LAYERS_OVERRIDE: bool | None = None   # set in indexing worker processes (they don't read the settings table)


def _index_layers() -> bool:
    if LAYERS_OVERRIDE is not None:
        return LAYERS_OVERRIDE
    from . import prefs
    return bool(prefs.get("index_layers"))


def _keep_layer(img: Image.Image, painted_w: int, painted_h: int, canvas: int) -> bool:
    """Skip tiny scraps and truly flat fills (paper-colour backgrounds). Checked at full working size,
    so thin lineart and faint pencil sketches are kept."""
    if painted_w * painted_h < max(48 * 48, canvas * settings.psd_layer_min_fraction):
        return False
    g = np.asarray(img.convert("L"))
    return int(g.max()) - int(g.min()) >= 6


def _run_sai_tool(path: Path, args: list[str], timeout: int = 900) -> tuple[dict, Path, "tempfile.TemporaryDirectory"] | None:
    """Run sai-layers / sai2-layers into a temp folder. Returns (manifest, folder, handle) or None."""
    import json
    import subprocess
    import tempfile
    exe = _exe(_sai_tools() / ("sai2-layers" if path.suffix.lower() == ".sai2" else "sai-layers"))
    if not exe.exists():
        return None
    tmp = tempfile.TemporaryDirectory()
    try:
        r = subprocess.run([str(exe), str(path), tmp.name, *args], capture_output=True, timeout=timeout, cwd=tmp.name, **NO_WINDOW)
    except subprocess.TimeoutExpired:
        log.info("reading %s took too long", path)
        tmp.cleanup()
        return None
    man_p = Path(tmp.name) / "manifest.json"
    if r.returncode != 0 or not man_p.exists():
        log.info("could not read %s: %s", path, (r.stdout or r.stderr or b"").decode(errors="replace")[-200:])
        tmp.cleanup()
        return None
    if r.stderr:
        log.info("%s: %s", path.name, r.stderr.decode(errors="replace").strip()[-300:])
    return json.loads(man_p.read_text()), Path(tmp.name), tmp


def _layer_pictures(man: dict, folder: Path):
    W, H = man.get("canvas", [0, 0])
    count = 0
    for L in man.get("layers", []):
        if count >= settings.max_layers_per_psd:
            break
        f = folder / (L.get("file") or "-")
        if not L.get("file") or not f.exists():
            continue
        _, _, pw, ph = L.get("painted", [0, 0, L["w"], L["h"]])
        im = Image.open(f)
        im.load()
        flat = _shrink(_flatten(im))
        if _keep_layer(flat, pw, ph, W * H):
            count += 1
            yield Picture(L.get("name") or f"Layer {L['index']}", int(L["index"]), flat, pw, ph)


def _open_sai_file(path: Path):
    """SAI 1 / SAI 2: the whole picture, and with layer indexing on every painted layer too (for picture search only),
    one at a time.
    SAI 2 stores its full-size flattened picture, which is used as it is. SAI 1 stores only a tiny thumbnail
    (~150 px), so its picture is rebuilt from the layers the way SAI stacks them (folders, clipping, blend modes,
    masks, vector linework; checked against SAI's own exports). If the rebuild fails or comes out empty, SAI's
    thumbnail is used instead."""
    sai2 = path.suffix.lower() == ".sai2"
    want_layers = _index_layers()
    whole: Picture | None = None
    args = (["--preview"] if sai2 else []) + (["--layers"] if want_layers else []) + ["--layer-max", str(WORK_SIZE)]
    args += ["--max", str(_whole_max())]
    res = _run_sai_tool(path, args)
    man = folder = handle = None
    if res:
        man, folder, handle = res
        try:
            W, H = man.get("canvas", [0, 0])
            if sai2:
                prev = folder / "preview.tga"
                if not prev.exists():
                    prev = folder / "preview.png"
            else:
                prev = folder / "composite.tga"
                missing = int(man.get("linework_layers", 0)) + int(man.get("mask_layers", 0))
                if missing:
                    log.info("%s: %d linework layer(s) can't be drawn; using SAI's small thumbnail", path.name,
                             missing)
                    prev = folder / "-"
            if prev.exists():
                im = Image.open(prev)
                im.load()
                if sai2 or im.convert("RGBA").getextrema()[3][1] > 0:        # an empty rebuild (nothing visible): use the thumbnail
                    whole = _whole(im, W or im.width, H or im.height)
        except Exception:
            handle.cleanup()
            raise
    if whole is None:
        img = _open_sai(path)   # SAI's small stored preview
        whole = _whole(img, img.width, img.height)

    def pictures():
        try:
            yield whole
            if want_layers and man is not None:
                yield from _layer_pictures(man, folder)
        finally:
            if handle is not None:
                handle.cleanup()

    return pictures()


def _clip_layer_pictures(path: Path, canvas: int = 0):
    """Clip Studio layers (for picture search only). Read with our low-memory reader (app/clipreader.py: one layer
    and one 256-pixel block at a time); if it can't understand a file, clip_to_psd is used instead."""
    from . import clipreader
    count = 0
    try:
        for name, idx, img, pw, ph, _x, _y in clipreader.read_layers(path, WORK_SIZE):
            if count >= settings.max_layers_per_psd:
                return
            flat = _shrink(_flatten(img))
            del img
            if _keep_layer(flat, pw, ph, canvas):
                count += 1
                yield Picture(name, idx, flat, pw, ph)
        return
    except Exception as e:  # noqa: BLE001
        if count:
            log.info("stopped reading the layers of %s after %d: %s", path, count, e)
            return
        log.info("low-memory Clip reader could not read %s (%s); using clip_to_psd", path, e)
    yield from _clip_layer_pictures_clip_to_psd(path)


def _clip_layer_pictures_clip_to_psd(path: Path):
    """Clip Studio layers exported with clip_to_psd (MIT, github.com/dobrokot/clip_to_psd, built into the Docker
    image). It only reads the .clip; layer PNGs go to a temp folder. Needs a lot of memory for big canvases."""
    import os
    import re
    import subprocess
    import sys
    import tempfile
    tool = Path(os.getenv("CLIP_TOOL", "/opt/clip/clip_to_psd.py"))
    if not tool.exists():
        return
    with tempfile.TemporaryDirectory() as tmp:
        try:
            r = subprocess.run([sys.executable, "-I", str(tool), str(path), "--output-dir", tmp, "--log-level", "ERROR",
                                "--text-layer-raster", "enable", "--gradient-layer-raster", "enable"],
                               capture_output=True, timeout=900, cwd=tmp, **NO_WINDOW)
        except subprocess.TimeoutExpired:
            log.info("reading the layers of %s took too long", path)
            return
        if r.returncode != 0:
            log.info("could not read the layers of %s: %s", path, (r.stderr or r.stdout or b"").decode(errors="replace")[-300:])
            return
        files = sorted(Path(tmp).glob("chunk_*.png"))
        canvas = 0
        for f in files:   # canvas = the largest layer bitmap (header only, cheap)
            try:
                with Image.open(f) as hdr:
                    canvas = max(canvas, hdr.width * hdr.height)
            except OSError:
                pass
        count = 0
        for f in files:
            if count >= settings.max_layers_per_psd:
                break
            m = re.match(r"chunk_(\d+)_[^_]*_\[(.*)\]\.png$", f.name)
            idx, name = (int(m.group(1)), m.group(2).replace("_", " ")) if m else (count, f.stem)
            try:
                im = Image.open(f)
                im.load()
            except OSError:
                continue
            box = im.getchannel("A").getbbox() if im.mode in ("RGBA", "LA") else im.getbbox()
            if not box:
                continue  # empty layer
            im = im.crop(box)
            flat = _shrink(_flatten(im))
            if _keep_layer(flat, im.width, im.height, canvas):
                count += 1
                yield Picture(name, idx, flat, im.width, im.height)


_PSD_DRAWN = {"pixel", "shape", "type", "smartobject", "group"}


def _psd_layer_name(layer) -> str:
    names = []
    while layer is not None and getattr(layer, "kind", "") != "psdimage":
        names.append(layer.name or "Layer")
        layer = getattr(layer, "parent", None)
    return " › ".join(reversed(names))


def _psd_group_preview(group, size: int = 1800) -> "Image.Image | None":
    gl, gt, gr, gb = group.bbox
    gw, gh = gr - gl, gb - gt
    if gw <= 0 or gh <= 0:
        return None
    k = min(1.0, size / max(gw, gh))
    out = Image.new("RGBA", (max(1, round(gw * k)), max(1, round(gh * k))), (0, 0, 0, 0))
    drawn = 0
    for child in group.descendants():
        if getattr(child, "kind", "") not in ("pixel", "shape", "type", "smartobject") or not child.visible:
            continue
        p = child.parent                       # skip layers inside hidden sub-folders
        hidden = False
        while p is not None and p is not group:
            if not getattr(p, "visible", True):
                hidden = True
                break
            p = getattr(p, "parent", None)
        if hidden:
            continue
        try:
            im = child.topil()
        except Exception:
            im = None
        if im is None:
            continue
        l, t, r, b = child.bbox
        im = im.convert("RGBA")
        w, h = max(1, round((r - l) * k)), max(1, round((b - t) * k))
        if (w, h) != im.size:
            im = im.resize((w, h), Image.Resampling.BILINEAR)
        out.alpha_composite(im, (round((l - gl) * k), round((t - gt) * k)))
        drawn += 1
        del im
    return out if drawn else None


def _psd_layer_picture(layer, idx: int, canvas: int) -> "Picture | None":
    kind = getattr(layer, "kind", "pixel")
    if kind not in _PSD_DRAWN:
        return None                          # adjustment / fill layers have no drawing of their own
    l, t, r, b = layer.bbox
    if (r - l) * (b - t) < canvas * settings.psd_layer_min_fraction:
        return None
    img = None
    if kind == "group":
        if sum(1 for _ in layer.descendants()) < 2:
            return None                      # a folder with one layer: that layer is indexed already
        # the whole folder as you see it (hidden folder or not), put together at search size from its layers,
        # so a huge canvas never has to be rendered at full size in memory
        img = _psd_group_preview(layer)
    else:
        # the layer's own pixels at full strength: a sketch at 20% opacity is found as easily as at 100%
        try:
            img = layer.topil()
        except Exception:
            img = None
        if img is None:
            img = layer.composite(layer_filter=lambda x: x is layer)
    if img is None:
        return None
    if img.mode in ("RGBA", "LA"):
        box = img.getchannel("A").getbbox()
        if not box:
            return None
        img = img.crop(box)
    flat = _shrink(_flatten(img))
    if not _keep_layer(flat, img.width, img.height, canvas):
        return None
    return Picture(_psd_layer_name(layer), idx, flat, img.width, img.height)


def _psd_tool() -> "Path | None":
    import os
    t = _exe(Path(os.getenv("PSD_TOOL", "/opt/psd/psd-layers")))
    return t if t.exists() else None


def _open_psd_low_memory(path: Path) -> "list[Picture] | None":
    """Read a PSD/PSB with psd-layers (openpsd, MIT): the file stays on disk and is read one layer at a time,
    so even multi-gigabyte projects need about one layer of memory. Returns None when it can't read the file,
    and the regular reader (psd-tools) is used instead."""
    import json
    import subprocess
    import tempfile
    tool = _psd_tool()
    if tool is None:
        return None
    layers_on = _index_layers()
    handle = tempfile.TemporaryDirectory()
    tmp = handle.name
    try:
        args = [str(tool), str(path), tmp, "--preview", "--max", str(_whole_max()), "--layer-max", str(WORK_SIZE)]
        if layers_on:
            args.append("--layers")
        try:
            r = subprocess.run(args, capture_output=True, timeout=1800, cwd=tmp, **NO_WINDOW)
        except subprocess.TimeoutExpired:
            handle.cleanup()
            return None
        man_path = Path(tmp) / "manifest.json"
        if r.returncode != 0 or not man_path.exists():
            log.debug("psd-layers could not read %s: %s", path, (r.stderr or b"").decode(errors="replace")[-300:])
            handle.cleanup()
            return None
        try:
            man = json.loads(man_path.read_text(encoding="utf-8", errors="replace"))
        except ValueError:
            handle.cleanup()
            return None
        if man.get("depth", 8) != 8 and layers_on and not man.get("layers"):
            handle.cleanup()
            return None              # 16/32-bit layers are stored differently: let psd-tools read those
    except Exception:
        handle.cleanup()
        raise
    return _pictures_from_manifest(man, Path(tmp), handle, layers_on)


def _pictures_from_manifest(man: dict, folder: Path, handle, layers_on: bool):
    """Shared by the PSD and GIMP readers: the whole picture (the stored merged picture, or the visible layers
    put together), then each layer and each folder, one at a time. Returns None if there's nothing to show.
    `handle` (the temporary folder) is cleaned up when done."""
    tmp = str(folder)
    try:
        W, H = man["canvas"]
        entries = man.get("layers", [])
        def load(e):
            im = Image.open(Path(tmp) / e["file"])
            im.load()
            return im.convert("RGBA")

        drawn = [e for e in entries if e["kind"] != "group"]
        kids: dict[int, list] = {}
        for e in entries:                               # manifest order = topmost first
            kids.setdefault(int(e.get("parent", -1)), []).append(e)

        def place(out, im, x, y, x0, y0, k):
            dx, dy = round((x - x0) * k), round((y - y0) * k)
            if dx < 0 or dy < 0:                        # sticks out to the left / top
                im = im.crop((max(0, -dx), max(0, -dy), im.width, im.height))
                dx, dy = max(0, dx), max(0, dy)
            if im.width and im.height and dx < out.width and dy < out.height:
                out.alpha_composite(im, (dx, dy))
                return True
            return False

        def fade(im, opacity):
            if opacity < 255:
                im.putalpha(im.getchannel("A").point(lambda v, o=opacity: v * o // 255))
            return im

        def compose_level(parent: int, box, k: float, size):
            """the visible contents of one folder (or the whole canvas for -1), painted bottom to top"""
            x0, y0 = box[0], box[1]
            out = Image.new("RGBA", size, (0, 0, 0, 0))
            n = 0
            for e in reversed(kids.get(parent, [])):
                if not e["visible"]:
                    continue
                if e["kind"] == "group":
                    sub, m = compose_level(int(e["index"]), box, k, size)
                    if not m:
                        continue
                    sub = fade(apply_mask(sub, e, box, k), e.get("opacity", 255))
                    out.alpha_composite(sub)
                    n += m
                else:
                    im = load(e)
                    s2 = (max(1, round(e["w"] * k)), max(1, round(e["h"] * k)))
                    if im.size != s2:
                        im = im.resize(s2, Image.Resampling.BILINEAR)
                    if place(out, fade(im, e.get("opacity", 255)), e["x"], e["y"], x0, y0, k):
                        n += 1
            return out, n

        def apply_mask(img, g, box, k):
            """a folder's mask (GIMP): what's outside it is hidden"""
            if not g.get("mask"):
                return img
            mx, my, mw, mh = g["mask_box"]
            mk = Image.open(Path(tmp) / g["mask"]).convert("L")
            mk = mk.resize((max(1, round(mw * k)), max(1, round(mh * k))), Image.Resampling.BILINEAR)
            holder = Image.new("RGBA", img.size, (0, 0, 0, 0))
            m_rgba = Image.merge("RGBA", (mk, mk, mk, Image.new("L", mk.size, 255)))
            place(holder, m_rgba, mx, my, box[0], box[1], k)
            full = holder.getchannel("R")
            a = np.asarray(img.getchannel("A"), np.uint16) * np.asarray(full, np.uint16) // 255
            img.putalpha(Image.fromarray(a.astype(np.uint8)))
            return img

        def compose(parent: int, box) -> "Image.Image | None":
            x0, y0, x1, y1 = box
            k = min(1.0, (_whole_max() if parent == -1 else WORK_SIZE) / max(x1 - x0, y1 - y0, 1))
            size = (max(1, round((x1 - x0) * k)), max(1, round((y1 - y0) * k)))
            out, n = compose_level(parent, box, k, size)
            return out if n else None

        def visible_layers_inside(parent: int) -> list:
            found = []
            for e in kids.get(parent, []):
                if not e["visible"]:
                    continue
                if e["kind"] == "group":
                    found += visible_layers_inside(int(e["index"]))
                else:
                    found.append(e)
            return found

        whole = None
        if man.get("preview"):
            whole = Image.open(Path(tmp) / man["preview"])
            whole.load()
            g = np.asarray(whole.convert("L"))
            if int(g.max()) - int(g.min()) < 3 and drawn:
                whole = None             # no real merged picture saved ("Maximize compatibility" off)
        if whole is None:
            whole = compose(-1, (0, 0, W, H))
        if whole is None:
            handle.cleanup()
            return None
        first = _whole(whole, W, H)
    except Exception:
        handle.cleanup()
        raise

    def pictures():
        # one picture at a time: a sketchbook with hundreds of layers never has them all in memory at once
        try:
            yield first
            if not layers_on:
                return
            canvas = max(W * H, 1)
            count = 0
            for e in entries:
                if count >= settings.max_layers_per_psd:
                    break
                path_names = e["folder"] + [e["name"] or "Layer"]
                name = " › ".join(n or "Layer" for n in path_names)
                if e["kind"] == "group":
                    members = visible_layers_inside(int(e["index"]))
                    if len(members) < 2:
                        continue         # a folder with one layer: that layer is indexed already
                    box = (min(d["x"] for d in members), min(d["y"] for d in members),
                           max(d["x"] + d["w"] for d in members), max(d["y"] + d["h"] for d in members))
                    img = compose(int(e["index"]), box)
                    if img is None:
                        continue
                    k = min(1.0, WORK_SIZE / max(box[2] - box[0], box[3] - box[1], 1))
                    img = apply_mask(img, e, box, k)
                    pw, ph = box[2] - box[0], box[3] - box[1]
                else:
                    img, pw, ph = load(e), e["w"], e["h"]   # the layer's own pixels, at full strength
                flat = _shrink(_flatten(img))
                del img
                if _keep_layer(flat, pw, ph, canvas):
                    count += 1
                    yield Picture(name, e["index"], flat, pw, ph)
        finally:
            handle.cleanup()

    return pictures()


def _open_xcf(path: Path):
    """GIMP .xcf, read one layer at a time by xcf-layers (ours, written from GIMP's XCF specification). XCF files
    have no merged picture, so the whole picture is the visible layers put together (normal blending)."""
    import json
    import os
    import subprocess
    import tempfile
    tool = _exe(Path(os.getenv("XCF_TOOL", "/opt/xcf/xcf-layers")))
    if not tool.exists():
        raise ValueError("GIMP reader (xcf-layers) is not installed")
    handle = tempfile.TemporaryDirectory()
    tmp = handle.name
    try:
        try:
            r = subprocess.run([str(tool), str(path), tmp, "--layer-max", str(WORK_SIZE)],
                               capture_output=True, timeout=1800, cwd=tmp, **NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise ValueError("reading the GIMP file took too long")
        man_path = Path(tmp) / "manifest.json"
        if r.returncode != 0 or not man_path.exists():
            raise ValueError((r.stderr or b"").decode(errors="replace").strip()[-300:] or "cannot read GIMP file")
        man = json.loads(man_path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        handle.cleanup()
        raise
    pics = _pictures_from_manifest(man, Path(tmp), handle, _index_layers())
    if pics is None:
        raise ValueError("the GIMP file has no visible pixels")
    return pics


def _open_psd(path: Path) -> list[Picture]:
    pics = _open_psd_low_memory(path)
    if pics is not None:
        return pics
    pics = []
    try:
        from psd_tools import PSDImage
    except ImportError:  # pragma: no cover
        PSDImage = None

    if PSDImage is None:
        img = _open_pil_readonly(path)
        return [_whole(img, *img.size)]

    with open(path, "rb") as fh:
        psd = PSDImage.open(fh)
        W, H = psd.width, psd.height
        comp = None
        try:
            # the merged image Photoshop saved ("Maximize compatibility"): ready-made and light on memory
            if psd.has_preview():
                comp = psd.topil()
        except Exception as e:
            log.debug("no merged image in %s: %s", path, e)
        if comp is None:
            try:
                comp = psd.composite()     # render the visible layers ourselves (needs much more memory)
            except Exception as e:
                log.debug("composite failed for %s: %s", path, e)
        if comp is None:
            raise ValueError("PSD has no renderable image")
        pics.append(_whole(comp, W, H))

        if _index_layers():
            canvas = max(W * H, 1)
            count = 0
            # every layer, also the ones inside groups (folders) and hidden ones; groups are indexed as a whole too
            for idx, layer in enumerate(psd.descendants()):
                if count >= settings.max_layers_per_psd:
                    break
                try:
                    pic = _psd_layer_picture(layer, idx, canvas)
                    if pic is not None:
                        pics.append(pic)
                        count += 1
                except Exception as e:  # one bad layer must not break the file
                    log.debug("layer %s of %s failed: %s", idx, path, e)
    return pics


def open_drawing(path: Path):
    """The whole-image picture first, then (with layer indexing on) the layer pictures. Layered files give them
    one at a time (an iterator), so a file with hundreds of layers never has them all in memory."""
    ext = path.suffix.lower()
    if ext in (".psd", ".psb"):
        try:
            return _open_psd(path)
        except Exception as e:
            log.info("psd-tools failed on %s (%s), trying Pillow", path, e)
            img = _open_pil_readonly(path)
            return [_whole(img, *img.size)]
    if ext in (".clip", ".lip"):
        img, w, h = _open_clip(path)
        first = _whole(img, w, h)

        def pictures():
            yield first
            if ext == ".clip" and _index_layers():
                yield from _clip_layer_pictures(path, w * h)
        return pictures()
    if ext in (".sai", ".sai2"):
        return _open_sai_file(path)
    if ext == ".xcf":
        return _open_xcf(path)
    if ext in (".kra", ".ora"):
        img = _open_zip_merged(path, ("mergedimage.png", "Thumbnails/thumbnail.png", "preview.png"))
    elif ext == ".procreate":
        img = _open_zip_merged(path, ("QuickLook/Thumbnail.png",))
    else:
        img = _open_pil_readonly(path)
    return [_whole(img, *img.size)]


# ---------------------------------------------------------------- one layer at full size (the layer viewer)
FULL_LAYER_MAX = 16384


class FolderLayer(ValueError):
    """The picked "layer" is a folder (all its layers together): not available at full size."""


def full_layer(path: Path, index: int) -> Image.Image:
    """One layer of a layered file at its real size (RGBA, cropped to what's painted, up to FULL_LAYER_MAX).
    Read on demand for the viewer: nothing stored for search (previews, picture search, characters) changes.
    Raises FolderLayer for folders and ValueError when the layer can't be read."""
    import json
    import os
    import subprocess
    import tempfile
    ext = path.suffix.lower()

    def from_manifest(man: dict, folder: Path) -> Image.Image:
        for e in man.get("layers", []):
            if int(e.get("index", -1)) != index:
                continue
            if e.get("kind") == "group":
                raise FolderLayer("folders (all their layers together) can't be loaded at full size")
            if not e.get("file"):
                break
            im = Image.open(folder / e["file"])
            im.load()
            return im.convert("RGBA")
        raise ValueError("this layer is no longer in the file (it may have changed since it was read)")

    def run_tool(tool: Path, args: list[str]) -> Image.Image:
        if not tool.exists():
            raise ValueError(f"{tool.name} is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([str(tool), str(path), tmp, *args], capture_output=True, timeout=1800, cwd=tmp, **NO_WINDOW)
            man_p = Path(tmp) / "manifest.json"
            if r.returncode != 0 or not man_p.exists():
                raise ValueError((r.stderr or r.stdout or b"").decode(errors="replace").strip()[-200:] or "could not read the file")
            return from_manifest(json.loads(man_p.read_text(encoding="utf-8", errors="replace")), Path(tmp))

    big = ["--only", str(index), "--layer-max", str(FULL_LAYER_MAX)]
    if ext in (".psd", ".psb"):
        tool = _psd_tool()
        if tool is not None:
            try:
                return run_tool(tool, big)
            except FolderLayer:
                raise
            except Exception as e:  # noqa: BLE001
                log.info("psd-layers could not give layer %s of %s (%s): trying psd-tools", index, path, e)
        from psd_tools import PSDImage
        with open(path, "rb") as fh:
            psd = PSDImage.open(fh)
            for idx, layer in enumerate(psd.descendants()):
                if idx != index:
                    continue
                img = layer.composite() if layer.is_group() else layer.topil()
                if img is None:
                    break
                img = img.convert("RGBA")
                box = img.getchannel("A").getbbox()
                if not box:
                    break
                return img.crop(box)
        raise ValueError("this layer has no pixels")
    if ext in (".sai", ".sai2"):
        name = "sai2-layers" if ext == ".sai2" else "sai-layers"
        return run_tool(_exe(_sai_tools() / name), big)
    if ext == ".xcf":
        return run_tool(_exe(Path(os.getenv("XCF_TOOL", "/opt/xcf/xcf-layers"))), big)
    if ext == ".clip":
        from . import clipreader
        for _name, _idx, img, *_rest in clipreader.read_layers(path, FULL_LAYER_MAX, only=index):
            return img.convert("RGBA")
        raise ValueError("this layer could not be read at full size")
    raise ValueError("this file has no separate layers")


def load_query_image(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)
    img.load()
    return _shrink(_flatten(img))


# --------------------------------------------------------------------------- small copies
def encode_jpeg(img: Image.Image, size: int, quality: int = 85) -> bytes:
    im = _shrink(img, size)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality, optimize=False)
    return buf.getvalue()


def encode_webp(img: Image.Image, size: int, quality: int = 80) -> bytes:
    im = _shrink(img, size)
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=quality, method=4)
    return buf.getvalue()


class LRUBytes:
    """Small in-RAM cache of downscaled images that get fed to the LLM."""

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self._d: OrderedDict[int, bytes] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: int) -> bytes | None:
        with self._lock:
            v = self._d.get(key)
            if v is not None:
                self._d.move_to_end(key)
            return v

    def put(self, key: int, value: bytes) -> None:
        with self._lock:
            self._d[key] = value
            self._d.move_to_end(key)
            while len(self._d) > self.cap:
                self._d.popitem(last=False)

    def drop(self, key: int) -> None:
        with self._lock:
            self._d.pop(key, None)


llm_images = LRUBytes(settings.memory_cache_items)


# --------------------------------------------------------------------------- fingerprints
def _to_signed(v: int) -> int:
    return v - (1 << 64) if v >= (1 << 63) else v


def _gray(img: Image.Image) -> np.ndarray:
    return cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2GRAY)


def dhash(img: Image.Image) -> int:
    g = cv2.resize(_gray(img), (9, 8), interpolation=cv2.INTER_AREA)
    bits = (g[:, 1:] > g[:, :-1]).flatten()
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return _to_signed(v)


def phash(img: Image.Image) -> int:
    g = cv2.resize(_gray(img), (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    d = cv2.dct(g)[:8, :8]
    med = np.median(d.flatten()[1:])
    bits = (d > med).flatten()
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return _to_signed(v)


def color_hist(img: Image.Image) -> bytes:
    small = cv2.resize(np.asarray(img), (128, 128), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    h = cv2.calcHist([hsv], [0, 1, 2], None, [8, 4, 4], [0, 180, 0, 256, 0, 256]).flatten()
    h = h / max(h.sum(), 1.0)
    return h.astype(np.float32).tobytes()


_orb_lock = threading.Lock()
_orb = None


FEATURES_VERSION = 2   # bump when feature_gray changes: every file is then refreshed in the background


def paper_level(g: np.ndarray) -> np.ndarray:
    """The paper / background brightness around every pixel (a very wide blur), computed at quarter size:
    3x faster, and the same result for all practical purposes."""
    h, w = g.shape
    small = cv2.resize(g, (max(1, w // 4), max(1, h // 4)), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), max(h, w) / 100)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)


def feature_gray(img: Image.Image) -> np.ndarray:
    """The picture the keypoints are taken from. Divides out the paper/background colour and uneven light, so a
    phone photo of a sketch on a grey screen looks like the clean lineart on white in the file (and a faint
    sketch gets the same strong lines as an inked one)."""
    g = _gray(_shrink(img, 900)).astype(np.float32)
    paper = paper_level(g)
    g = g / np.maximum(paper, 1.0)                       # 1.0 = paper, below = ink
    lo = float(np.percentile(g, 0.5))
    g = np.clip((g - lo) / max(0.98 - lo, 1e-3), 0.0, 1.0)
    return cv2.equalizeHist((g * 255).astype(np.uint8))


def orb_features(img: Image.Image, n: int | None = None) -> tuple[bytes, int]:
    """ORB keypoints + descriptors. Packed as [n*2 float32 xy (0..1)] + [n*32 uint8]."""
    global _orb
    n = n or settings.orb_features
    g = feature_gray(img)
    with _orb_lock:
        if _orb is None or _orb.getMaxFeatures() != n:
            _orb = cv2.ORB_create(nfeatures=n, scaleFactor=1.2, nlevels=8, fastThreshold=10)
        kps, des = _orb.detectAndCompute(g, None)
    if des is None or not kps:
        return b"", 0
    h, w = g.shape
    xy = np.array([[k.pt[0] / w, k.pt[1] / h] for k in kps], dtype=np.float32)
    return xy.tobytes() + des.astype(np.uint8).tobytes(), len(kps)


def unpack_orb(blob: bytes, count: int) -> tuple[np.ndarray, np.ndarray]:
    xy = np.frombuffer(blob[: count * 8], dtype=np.float32).reshape(count, 2)
    des = np.frombuffer(blob[count * 8 :], dtype=np.uint8).reshape(count, 32)
    return xy, des
