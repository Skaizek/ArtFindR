"""Clip Studio Paint .clip layers, read with little memory.

A .clip file is a list of chunks: one holds an SQLite database (layer names, folders, visibility, offsets, which
pixel data belongs to which layer), and "external" chunks hold each layer's pixels as 256 x 256 zlib-compressed
blocks. The structure was worked out by clip_to_psd (MIT, github.com/dobrokot/clip_to_psd); this module follows
it, but reads one layer at a time and one block at a time, shrinking each block to search size straight away,
so a layer never exists at full size in memory (clip_to_psd builds every layer as a full-canvas image).

The file is only read, never written.
"""
from __future__ import annotations

import io
import sqlite3
import struct
import zlib
from pathlib import Path
from typing import Iterator

import numpy as np
from PIL import Image

BLOCK_BEGIN = "BlockDataBeginChunk".encode("utf-16-be")
BLOCK_END = "BlockDataEndChunk".encode("utf-16-be")
BLOCK_STATUS = "BlockStatus".encode("utf-16-be")
BLOCK_CHECKSUM = "BlockCheckSum".encode("utf-16-be")
B = 256                                   # block size in pixels


def _chunks(f) -> tuple[list[tuple[bytes, int, int]], int]:
    f.seek(0, 2)
    size = f.tell()
    f.seek(0)
    head = f.read(24)
    if head[:8] != b"CSFCHUNK":
        raise ValueError("not a Clip Studio file")
    out, off = [], 24
    while off + 16 <= size:
        f.seek(off)
        h = f.read(16)
        if h[:4] != b"CHNK":
            break
        n = int.from_bytes(h[12:16], "big")
        out.append((h[4:8], off + 16, n))
        off += 16 + n
    return out, size


def _attributes(blob: bytes) -> tuple[int, int, int, int, int, list[int]]:
    """Offscreen.Attribute: bitmap size, block grid size, default fill, pixel packing (see clip_to_psd)."""
    b = io.BytesIO(blob)
    nxt = lambda: int.from_bytes(b.read(4), "big")
    def skip_str():
        n = nxt()
        b.read(2 * n)
    nxt(); nxt(); nxt(); nxt()
    skip_str()                                       # "Parameter"
    bw, bh, gw, gh = nxt(), nxt(), nxt(), nxt()
    packing = [nxt() for _ in range(16)]
    skip_str()                                       # "InitColor"
    nxt()
    fill_white = nxt()
    return bw, bh, gw, gh, fill_white, packing


def _blocks(data: bytes) -> list:
    """Split an external chunk into its blocks: compressed bytes, or None for an empty block."""
    blocks, i, n = [], 0, len(data)
    mv = memoryview(data)
    while i < n:
        if data[i:i + 4 + len(BLOCK_STATUS)] == b"\0\0\0\x0b" + BLOCK_STATUS:
            count = int.from_bytes(data[i + 30:i + 34], "big")
            i += count * 4 + 12 + len(BLOCK_STATUS) + 4
        elif data[i:i + 4 + len(BLOCK_CHECKSUM)] == b"\0\0\0\x0d" + BLOCK_CHECKSUM:
            i += 4 + len(BLOCK_CHECKSUM) + 12 + len(blocks) * 4
        elif data[i + 8:i + 8 + len(BLOCK_BEGIN)] == BLOCK_BEGIN:
            size = int.from_bytes(data[i:i + 4], "big")
            body = mv[i + 8 + len(BLOCK_BEGIN):i + size - (4 + len(BLOCK_END))]
            has = int.from_bytes(body[16:20], "big")
            blocks.append(bytes(body[28:]) if has == 1 else None)
            i += size
        else:
            raise ValueError("unknown block structure")
    return blocks


def _rows(con, sql: str) -> list[dict]:
    cur = con.execute(sql)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def read_layers(path: Path, max_side: int, only: int | None = None) -> Iterator[tuple[str, int, Image.Image, int, int, int, int]]:
    """Yields (name with folders, index, picture RGBA scaled to max_side, painted width, painted height, x, y),
    topmost first. Raises ValueError if the file can't be understood. only: just that layer (nothing else is
    decoded), for the viewer's full-size layer."""
    with open(path, "rb") as f:
        chunks, size = _chunks(f)
        sqli = [c for c in chunks if c[0] == b"SQLi"]
        if not sqli:
            raise ValueError("no layer database in this .clip")
        _, off, n = sqli[0]
        f.seek(off)
        db_bytes = f.read(n)
        con = sqlite3.connect(":memory:")
        con.deserialize(db_bytes)
        del db_bytes
        layers = {r["MainId"]: r for r in _rows(con, "SELECT * FROM Layer")}
        mipmap = {r["MainId"]: r["BaseMipmapInfo"] for r in _rows(con, "SELECT MainId, BaseMipmapInfo FROM Mipmap")}
        mminfo = {r["MainId"]: r["Offscreen"] for r in _rows(con, "SELECT MainId, Offscreen FROM MipmapInfo")}
        offscr = {r["MainId"]: r for r in _rows(con, "SELECT MainId, BlockData, Attribute FROM Offscreen")}
        root = con.execute("SELECT CanvasRootFolder FROM Canvas").fetchone()[0]
        con.close()

        # where each external chunk's data starts
        ext: dict[bytes, tuple[int, int]] = {}
        for name, off, n in chunks:
            if name != b"Exta":
                continue
            f.seek(off)
            h = f.read(8)
            nlen = int.from_bytes(h, "big")
            cid = f.read(nlen)
            ext[cid] = (off + 8 + nlen + 8, n - (8 + nlen + 8))

        # layer tree, topmost first
        order: list[tuple[int, list[str]]] = []

        def walk(folder_id: int, folders: list[str], depth: int = 0):
            if depth > 64:
                return
            cur = layers.get(folder_id, {}).get("LayerFirstChildIndex")
            seen = 0
            while cur and cur in layers and seen < 100000:
                L = layers[cur]
                if L.get("LayerFolder"):
                    walk(cur, folders + [L.get("LayerName") or "Folder"], depth + 1)
                else:
                    order.append((cur, folders))
                cur = L.get("LayerNextIndex")
                seen += 1

        walk(root, [])

        for idx, (lid, folders) in enumerate(order):
            if only is not None and idx != only:
                continue
            L = layers[lid]
            mm = L.get("LayerRenderMipmap")
            try:
                o = offscr[mminfo[mipmap[mm]]]
            except (KeyError, TypeError):
                continue                                  # no pixels (vector layer without a raster copy, ...)
            loc = ext.get(o["BlockData"] if isinstance(o["BlockData"], bytes) else str(o["BlockData"]).encode())
            if not loc:
                continue
            try:
                bw, bh, gw, gh, fill_white, packing = _attributes(o["Attribute"])
            except Exception:
                continue
            if (packing[1], packing[2]) != (1, 4) or packing[8] == 32:
                continue                                  # only colour layers (1-bit / mask data skipped)
            f.seek(loc[0])
            blocks = _blocks(f.read(loc[1]))
            if len(blocks) != gw * gh:
                continue
            present = [k for k, b in enumerate(blocks) if b]
            if not present:
                continue
            # coarse painted area from which blocks have data; final crop after decoding
            cols = [k % gw for k in present]
            rows = [k // gw for k in present]
            x0, x1 = min(cols) * B, min((max(cols) + 1) * B, bw)
            y0, y1 = min(rows) * B, min((max(rows) + 1) * B, bh)
            k = min(1.0, max_side / max(x1 - x0, y1 - y0, 1))
            out = Image.new("RGBA", (max(1, round((x1 - x0) * k)), max(1, round((y1 - y0) * k))), (0, 0, 0, 0))
            for blk in present:
                try:
                    raw = zlib.decompress(blocks[blk])
                except zlib.error:
                    continue
                if len(raw) != 5 * B * B:
                    continue
                a = np.frombuffer(raw, np.uint8, B * B).reshape(B, B)
                bgrx = np.frombuffer(raw, np.uint8, 4 * B * B, B * B).reshape(B, B, 4)
                if not a.any():
                    continue
                rgba = np.empty((B, B, 4), np.uint8)
                rgba[..., 0], rgba[..., 1], rgba[..., 2], rgba[..., 3] = bgrx[..., 2], bgrx[..., 1], bgrx[..., 0], a
                bx, by = (blk % gw) * B, (blk // gw) * B
                w, h = min(B, bw - bx), min(B, bh - by)
                tile = Image.fromarray(rgba[:h, :w], "RGBA")
                # place by its scaled corners so neighbouring blocks meet without gaps
                px0, py0 = round((bx - x0) * k), round((by - y0) * k)
                px1, py1 = round((bx + w - x0) * k), round((by + h - y0) * k)
                if px1 <= px0 or py1 <= py0:
                    continue
                if (px1 - px0, py1 - py0) != tile.size:
                    tile = tile.resize((px1 - px0, py1 - py0), Image.Resampling.BOX)
                out.paste(tile, (px0, py0))
            del blocks
            box = out.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
            if not box:
                continue
            out = out.crop(box)
            pw, ph = round(out.width / k), round(out.height / k)
            name = " › ".join(folders + [L.get("LayerName") or f"Layer {idx}"])
            yield (name, idx, out, pw, ph,
                   int(L.get("LayerOffsetX") or 0) + int(L.get("LayerRenderOffscrOffsetX") or 0) + x0 + round(box[0] / k),
                   int(L.get("LayerOffsetY") or 0) + int(L.get("LayerRenderOffscrOffsetY") or 0) + y0 + round(box[1] / k))
