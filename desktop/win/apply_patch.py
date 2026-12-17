"""Applies a unified diff (git diff format) without git: used by build-windows.ps1 for psd/openpsd-artfindr.patch.

usage: python apply_patch.py <patch> <source folder>

Each hunk is found by its exact old lines (searched near the line number the diff gives, then anywhere), so small
offsets are fine. Windows line endings in the source files are kept. Fails loudly if a hunk doesn't match.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path


def parse(text: str) -> list[tuple[str, list[tuple[int, list[str], list[str]]]]]:
    files, cur, hunk = [], None, None
    for line in text.splitlines():
        if line.startswith("+++ "):
            name = line[4:].split("\t")[0]
            name = name[2:] if name.startswith(("a/", "b/")) else name
            cur = (name, [])
            files.append(cur)
            hunk = None
        elif line.startswith("--- ") or line.startswith("diff ") or line.startswith("index "):
            continue
        elif line.startswith("@@"):
            m = re.match(r"@@ -(\d+)", line)
            hunk = (int(m.group(1)), [], [])
            cur[1].append(hunk)
        elif hunk is not None and line.startswith("\\"):
            continue                                   # "\ No newline at end of file"
        elif hunk is not None:
            tag, body = (line[:1] or " "), line[1:]
            if tag in " -":
                hunk[1].append(body)
            if tag in " +":
                hunk[2].append(body)
    return files


def find(lines: list[str], old: list[str], near: int) -> int:
    hits = [i for i in range(len(lines) - len(old) + 1) if lines[i:i + len(old)] == old]
    if not hits:
        return -1
    return min(hits, key=lambda i: abs(i - near))


def main() -> int:
    patch, root = Path(sys.argv[1]), Path(sys.argv[2])
    for name, hunks in parse(patch.read_text(encoding="utf-8")):
        path = root / name
        raw = path.read_bytes().decode("utf-8")
        nl = "\r\n" if "\r\n" in raw else "\n"
        lines = raw.replace("\r\n", "\n").split("\n")
        shift = 0
        for start, old, new in hunks:
            i = find(lines, old, start - 1 + shift)
            if i < 0:
                print(f"patch does not fit {name} near line {start}", file=sys.stderr)
                return 1
            lines[i:i + len(old)] = new
            shift += len(new) - len(old)
        path.write_bytes(nl.join(lines).encode("utf-8"))
        print(f"patched {name} ({len(hunks)} change{'s' if len(hunks) != 1 else ''})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
