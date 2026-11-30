"""Regenerate the quenching-desktop icons with the standard library only.

The mark is a filled disc in the quenching accent with a lighter ring, drawn at each size the
Tauri bundle and the tray read. Run from anywhere: `python3 make_icons.py`; it writes beside itself.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ACCENT = (0xD9, 0x5D, 0x1E)  # tempered steel orange
RING = (0xFF, 0xB0, 0x6B)
CORE = (0x2A, 0x1A, 0x12)


def _pixel(x: float, y: float, size: int) -> tuple[int, int, int, int]:
    c = (size - 1) / 2
    r = ((x - c) ** 2 + (y - c) ** 2) ** 0.5 / (size / 2)
    if r > 0.96:
        return (0, 0, 0, 0)
    if r > 0.80:
        return (*ACCENT, 255)
    if r > 0.62:
        return (*RING, 255)
    if r > 0.30:
        return (*ACCENT, 255)
    return (*CORE, 255)


def rgba(size: int) -> bytes:
    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            row.extend(_pixel(x, y, size))
        rows.append(bytes(row))
    return b"".join(rows)


def png(size: int) -> bytes:
    pixels = rgba(size)
    stride = size * 4
    raw = b"".join(b"\x00" + pixels[y * stride:(y + 1) * stride] for y in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico(sizes: list[int]) -> bytes:
    images = [png(s) for s in sizes]
    out = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    for size, data in zip(sizes, images):
        dim = 0 if size >= 256 else size
        out += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return out + b"".join(images)


def main() -> None:
    for name, size in (("32x32.png", 32), ("128x128.png", 128),
                       ("128x128@2x.png", 256), ("icon.png", 512)):
        (HERE / name).write_bytes(png(size))
    (HERE / "icon.ico").write_bytes(ico([16, 32, 48, 256]))


if __name__ == "__main__":
    main()
