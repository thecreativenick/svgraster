"""Anti-aliased polygon fill with the nonzero and evenodd rules.

Each pixel row is cut into SUB horizontal sample lines. On each line the exact crossings
with every edge are found, the fill rule turns them into spans, and each span adds its exact
horizontal coverage to the pixels it touches. Coverage is exact in x and sampled in y.
"""

from __future__ import annotations

import struct
import zlib
from array import array

Point = tuple[float, float]

SUB = 16  # sample lines per pixel row


def coverage(polys: list[list[Point]], width: int, height: int, rule: str = "nonzero",
             sub: int = SUB) -> list[array]:
    """Per-pixel coverage in [0, 1], one array('d') per row."""
    if rule not in ("nonzero", "evenodd"):
        raise ValueError(f"unknown fill rule {rule!r}")
    edges = []  # (ytop, ybottom, x at ytop, dx/dy, winding direction)
    for poly in polys:
        n = len(poly)
        for i in range(n):
            (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % n]
            if y0 == y1:
                continue
            w = 1
            if y0 > y1:
                x0, y0, x1, y1, w = x1, y1, x0, y0, -1
            edges.append((y0, y1, x0, (x1 - x0) / (y1 - y0), w))
    edges.sort()
    rows = [array("d", bytes(8 * width)) for _ in range(height)]
    weight = 1.0 / sub
    ei = 0
    active: list = []
    for py in range(height):
        acc = [0.0] * (width + 2)  # partial coverage per cell
        diff = [0.0] * (width + 2)  # difference array for runs of full cells
        for s in range(sub):
            y = py + (s + 0.5) / sub
            while ei < len(edges) and edges[ei][0] <= y:
                active.append(edges[ei])
                ei += 1
            active = [e for e in active if e[1] > y]
            if not active:
                continue
            xs = sorted((e[2] + (y - e[0]) * e[3], e[4]) for e in active if e[0] <= y)
            wind = 0
            for k in range(len(xs) - 1):
                wind += xs[k][1]
                inside = wind != 0 if rule == "nonzero" else wind % 2 == 1
                if inside:
                    _add_span(acc, diff, xs[k][0], xs[k + 1][0], width, weight)
        run = 0.0
        row = rows[py]
        for px in range(width):
            run += diff[px]
            v = run + acc[px]
            row[px] = 1.0 if v > 1.0 else (0.0 if v < 1e-12 else v)
    return rows


def _add_span(acc, diff, x0: float, x1: float, width: int, w: float) -> None:
    if x1 <= 0 or x0 >= width or x1 <= x0:
        return
    x0 = max(x0, 0.0)
    x1 = min(x1, float(width))
    i0, i1 = int(x0), int(x1)
    if i0 == i1:
        acc[i0] += (x1 - x0) * w
        return
    acc[i0] += (i0 + 1 - x0) * w
    if i1 < width:
        acc[i1] += (x1 - i1) * w
    if i1 > i0 + 1:  # full cells i0+1 .. i1-1
        diff[i0 + 1] += w
        diff[i1] -= w


# drawing on an RGBA canvas


class Canvas:
    """Straight-alpha RGBA, 0..1 floats, source-over compositing."""

    def __init__(self, width: int, height: int, background=(0.0, 0.0, 0.0, 0.0)):
        self.width, self.height = width, height
        self.px = [list(background) for _ in range(width * height)]

    def fill(self, polys, color, rule: str = "nonzero", opacity: float = 1.0) -> None:
        r, g, b, a = color
        cov = coverage(polys, self.width, self.height, rule)
        for y, row in enumerate(cov):
            base = y * self.width
            for x, c in enumerate(row):
                if c <= 0:
                    continue
                sa = a * c * opacity
                d = self.px[base + x]
                da = d[3]
                oa = sa + da * (1 - sa)
                if oa == 0:
                    continue
                for k, sc in enumerate((r, g, b)):
                    d[k] = (sc * sa + d[k] * da * (1 - sa)) / oa
                d[3] = oa

    def to_bytes(self) -> bytes:
        """8-bit RGBA, rounded."""
        out = bytearray()
        for p in self.px:
            out.extend(min(255, max(0, int(v * 255 + 0.5))) for v in p)
        return bytes(out)

    def to_png(self) -> bytes:
        return encode_png(self.width, self.height, self.to_bytes())


def encode_png(width: int, height: int, rgba: bytes) -> bytes:
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw.extend(rgba[y * stride:(y + 1) * stride])

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))
