"""Draws the amazon_agent icon and saves it as installer/amazon_agent.ico.

Pure Python (standard library only): every size is drawn from simple shapes (a warm rounded square with a white
magnifier), saved as a PNG image (zlib) and wrapped in one Windows .ico file. The drawing is exact arithmetic,
so running this again gives the same pixels.

    python installer/make_icon.py                 writes installer/amazon_agent.ico
    python installer/make_icon.py out.ico         writes somewhere else
    python installer/make_icon.py --png 256 x.png one size as a PNG, to look at it
"""

from __future__ import annotations

import math
import struct
import sys
import zlib
from pathlib import Path

SIZES = (16, 24, 32, 48, 64, 128, 256)
DEFAULT_OUT = Path(__file__).resolve().parent / "amazon_agent.ico"

TOP = (255, 168, 76)        # warm orange at the top of the square
BOTTOM = (232, 89, 12)      # deeper orange at the bottom
WHITE = (255, 255, 255)


def _clamp01(x: float) -> float:
    return 0.0 if x < 0.0 else 1.0 if x > 1.0 else x


def _rounded_square(u: float, v: float, lo: float, hi: float, radius: float) -> float:
    """Signed distance (negative inside) from (u, v) to a square from lo to hi with rounded corners."""
    centre = (lo + hi) / 2
    half = (hi - lo) / 2 - radius
    qx = abs(u - centre) - half
    qy = abs(v - centre) - half
    outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
    inside = min(max(qx, qy), 0.0)
    return outside + inside - radius


def _segment(u: float, v: float, ax: float, ay: float, bx: float, by: float, radius: float) -> float:
    """Signed distance to a line from a to b with round ends (a capsule) of the given radius."""
    dx, dy = bx - ax, by - ay
    t = _clamp01(((u - ax) * dx + (v - ay) * dy) / (dx * dx + dy * dy))
    return math.hypot(u - ax - t * dx, v - ay - t * dy) - radius


def _mix(a: tuple[float, float, float], b: tuple[float, float, float], t: float) -> tuple[float, float, float]:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def render(size: int) -> bytes:
    """RGBA pixels (straight alpha), row by row from the top, for a size x size icon."""
    # Lines get a little thicker at small sizes so the magnifier still reads at 16 px.
    stroke = max(0.085, 1.6 / size)
    handle = max(0.065, 1.2 / size)
    margin = 0.0 if size <= 24 else 0.03
    cx, cy, ring = 0.43, 0.43, 0.215                 # lens centre and the middle of its white ring
    hx0 = cx + (ring + stroke * 0.3) * 0.7071
    hy0 = cy + (ring + stroke * 0.3) * 0.7071        # handle starts at the ring, at 45 degrees down-right
    hx1, hy1 = 0.77, 0.77
    out = bytearray()
    for y in range(size):
        v = (y + 0.5) / size
        base = _mix(TOP, BOTTOM, v)
        for x in range(size):
            u = (x + 0.5) / size
            d_bg = _rounded_square(u, v, margin, 1.0 - margin, 0.22)
            alpha = _clamp01(0.5 - d_bg * size)
            if alpha <= 0.0:
                out += b"\x00\x00\x00\x00"
                continue
            dist = math.hypot(u - cx, v - cy)
            glass = _clamp01(0.5 - (dist - ring) * size) * 0.16       # lens slightly lighter inside
            d_ring = abs(dist - ring) - stroke / 2
            d_handle = _segment(u, v, hx0, hy0, hx1, hy1, handle)
            white = _clamp01(0.5 - min(d_ring, d_handle) * size)
            colour = _mix(_mix(base, WHITE, glass), WHITE, white)
            out += bytes((round(colour[0]), round(colour[1]), round(colour[2]), round(alpha * 255)))
    return bytes(out)


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def png(size: int, pixels: bytes | None = None) -> bytes:
    """One size as a PNG file (8-bit RGBA, no filter)."""
    pixels = render(size) if pixels is None else pixels
    stride = size * 4
    raw = b"".join(b"\x00" + pixels[row * stride:(row + 1) * stride] for row in range(size))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(raw, 9))
            + _chunk(b"IEND", b""))


def ico(sizes: tuple[int, ...] = SIZES) -> bytes:
    """A Windows .ico file holding one PNG image per size."""
    images = [png(s) for s in sizes]
    head = struct.pack("<HHH", 0, 1, len(images))
    offset = len(head) + 16 * len(images)
    entries = b""
    for s, data in zip(sizes, images):
        dim = 0 if s >= 256 else s                        # 0 means 256 in an .ico directory entry
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return head + entries + b"".join(images)


def main(argv: list[str]) -> int:
    if argv[:1] == ["--png"] and len(argv) == 3:
        Path(argv[2]).write_bytes(png(int(argv[1])))
        print(f"Wrote {argv[2]}")
        return 0
    if len(argv) > 1 or argv[:1] and argv[0].startswith("-"):
        print(__doc__)
        return 2
    target = Path(argv[0]) if argv else DEFAULT_OUT
    data = ico()
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(target)
    print(f"Wrote {target} ({len(data)} bytes, sizes {', '.join(str(s) for s in SIZES)})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
