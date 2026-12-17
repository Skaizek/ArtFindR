"""When a file was created ("birth time"), for sorting by date created.

Python's os.stat has no creation time on Linux, so this asks the kernel directly (statx, Linux 4.11+). It works when
the file system records it: ZFS (TrueNAS), ext4, btrfs and XFS do; some network shares don't. Then it's None and the
date modified is used instead. Note: for files copied or synced to the NAS, "created" is when the copy arrived there.
"""
from __future__ import annotations

import ctypes
import os
import struct

_STATX_BTIME = 0x800
_AT_FDCWD = -100
_BUF = 256
try:
    _libc = ctypes.CDLL(None, use_errno=True)
    _statx = _libc.statx
    _statx.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_uint, ctypes.c_void_p]
    _statx.restype = ctypes.c_int
except (OSError, AttributeError, TypeError):      # not Linux (Windows: os.stat has st_birthtime)
    _statx = None


def birth_time(path: str) -> float | None:
    """Creation time in seconds, or None if the file system doesn't say."""
    if _statx is None:
        bt = getattr(os.stat(path), "st_birthtime", None)
        return float(bt) if bt else None
    buf = ctypes.create_string_buffer(_BUF)
    if _statx(_AT_FDCWD, os.fsencode(path), 0, _STATX_BTIME, buf) != 0:
        return None
    mask = struct.unpack_from("<I", buf, 0)[0]
    if not mask & _STATX_BTIME:
        return None
    sec, nsec = struct.unpack_from("<qI", buf, 80)     # struct statx: stx_btime at offset 80
    return sec + nsec / 1e9 if sec > 0 else None
