"""SVG path data (the "d" attribute): parsing to absolute segments, and flattening.

Follows SVG 2 section 9.3: implicit command repeats, relative commands, smooth curve
reflection, arc flags without separators, and the error rule (render up to the last correct
command).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

Point = tuple[float, float]

_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_WSP = " \t\n\r\f"
_COMMANDS = "MmZzLlHhVvCcSsQqTtAa"
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


@dataclass
class Path:
    """Absolute segments: ("M", p), ("L", p), ("Q", c, p), ("C", c1, c2, p), ("Z",).
    Arcs are converted to cubic curves while parsing. error is None if all of d parsed."""

    segments: list
    error: str | None = None


class _Scanner:
    def __init__(self, d: str):
        self.d = d
        self.i = 0

    def skip_wsp(self):
        while self.i < len(self.d) and self.d[self.i] in _WSP:
            self.i += 1

    def skip_comma_wsp(self):
        self.skip_wsp()
        if self.i < len(self.d) and self.d[self.i] == ",":
            self.i += 1
            self.skip_wsp()

    def number(self) -> float | None:
        m = _NUMBER.match(self.d, self.i)
        if not m:
            return None
        self.i = m.end()
        return float(m.group())

    def flag(self) -> int | None:
        if self.i < len(self.d) and self.d[self.i] in "01":
            self.i += 1
            return int(self.d[self.i - 1])
        return None

    def at_number(self) -> bool:
        return _NUMBER.match(self.d, self.i) is not None


def parse_path(d: str) -> Path:
    sc = _Scanner(d)
    segs: list = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    last_ctrl: Point | None = None  # reflection point for S / T
    last_cmd = ""
    sc.skip_wsp()
    first = True
    cmd = None
    while True:
        sc.skip_wsp()
        if sc.i >= len(d):
            return Path(segs)
        ch = d[sc.i]
        if ch in _COMMANDS:
            cmd = ch
            sc.i += 1
        elif cmd is None or not sc.at_number() or cmd in "Zz":
            return Path(segs, f"unexpected {ch!r} at {sc.i}")
        if first and cmd not in "Mm":
            return Path(segs, "path data must start with a moveto")
        first = False
        up = cmd.upper()
        rel = cmd.islower()
        if up == "Z":
            segs.append(("Z",))
            cur = start
            last_ctrl, last_cmd = None, "Z"
            continue
        sc.skip_wsp()
        # read one argument group
        save = sc.i
        args: list[float] = []
        for k in range(_ARGS[up]):
            if k:
                sc.skip_comma_wsp()
            if up == "A" and k in (3, 4):
                v = sc.flag()
            else:
                v = sc.number()
            if v is None:
                return Path(segs, f"bad argument for {cmd} at {sc.i}")
            args.append(float(v))
        sc.skip_comma_wsp()
        if sc.i == save:
            return Path(segs, f"missing arguments for {cmd}")
        if last_cmd == "Z" and up != "M":
            segs.append(("M", cur))  # a command right after Z starts a new subpath there
        ox, oy = cur if rel else (0.0, 0.0)
        if up == "M":
            cur = (args[0] + ox, args[1] + oy)
            start = cur
            segs.append(("M", cur))
            cmd = "l" if rel else "L"  # extra pairs after a moveto are linetos
            last_ctrl = None
        elif up == "L":
            cur = (args[0] + ox, args[1] + oy)
            segs.append(("L", cur))
            last_ctrl = None
        elif up == "H":
            cur = (args[0] + ox, cur[1])
            segs.append(("L", cur))
            last_ctrl = None
        elif up == "V":
            cur = (cur[0], args[0] + (cur[1] if rel else 0.0))
            segs.append(("L", cur))
            last_ctrl = None
        elif up == "C":
            c1 = (args[0] + ox, args[1] + oy)
            c2 = (args[2] + ox, args[3] + oy)
            cur = (args[4] + ox, args[5] + oy)
            segs.append(("C", c1, c2, cur))
            last_ctrl = c2
        elif up == "S":
            c1 = _reflect(cur, last_ctrl) if last_cmd in "CS" else cur
            c2 = (args[0] + ox, args[1] + oy)
            cur = (args[2] + ox, args[3] + oy)
            segs.append(("C", c1, c2, cur))
            last_ctrl = c2
        elif up == "Q":
            c = (args[0] + ox, args[1] + oy)
            cur = (args[2] + ox, args[3] + oy)
            segs.append(("Q", c, cur))
            last_ctrl = c
        elif up == "T":
            c = _reflect(cur, last_ctrl) if last_cmd in "QT" else cur
            cur = (args[0] + ox, args[1] + oy)
            segs.append(("Q", c, cur))
            last_ctrl = c
        elif up == "A":
            end = (args[5] + ox, args[6] + oy)
            segs.extend(arc_to_cubics(cur, args[0], args[1], args[2], bool(args[3]),
                                      bool(args[4]), end))
            cur = end
            last_ctrl = None
        last_cmd = up if up != "M" else "L"
        if last_cmd in "HV":
            last_cmd = "L"


def _reflect(p: Point, c: Point | None) -> Point:
    if c is None:
        return p
    return (2 * p[0] - c[0], 2 * p[1] - c[1])


# arcs (SVG 2 appendix B.2.4 / implementation notes F.6.5)


def arc_center(p1: Point, rx: float, ry: float, phi_deg: float, large: bool, sweep: bool,
               p2: Point):
    """Endpoint to center parameterization. Returns (cx, cy, rx, ry, phi, theta1, dtheta)
    with radii scaled up if they are too small, or None if the arc is a straight line."""
    if p1 == p2:
        return None
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return None
    phi = math.radians(phi_deg % 360)
    cos, sin = math.cos(phi), math.sin(phi)
    dx, dy = (p1[0] - p2[0]) / 2, (p1[1] - p2[1]) / 2
    x1p = cos * dx + sin * dy
    y1p = -sin * dx + cos * dy
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    coef = math.sqrt(max(0.0, num / den))
    if large == sweep:
        coef = -coef
    cxp = coef * rx * y1p / ry
    cyp = -coef * ry * x1p / rx
    cx = cos * cxp - sin * cyp + (p1[0] + p2[0]) / 2
    cy = sin * cxp + cos * cyp + (p1[1] + p2[1]) / 2

    def angle(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
    vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
    theta1 = angle(1, 0, ux, uy)
    dtheta = angle(ux, uy, vx, vy)
    if not sweep and dtheta > 0:
        dtheta -= 2 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2 * math.pi
    return cx, cy, rx, ry, phi, theta1, dtheta


def arc_to_cubics(p1: Point, rx, ry, phi_deg, large, sweep, p2: Point) -> list:
    c = arc_center(p1, rx, ry, phi_deg, large, sweep, p2)
    if c is None:
        return [] if p1 == p2 else [("L", p2)]
    cx, cy, rx, ry, phi, t1, dt = c
    n = max(1, math.ceil(abs(dt) / (math.pi / 2) - 1e-9))
    step = dt / n
    k = 4 / 3 * math.tan(step / 4)
    cos, sin = math.cos(phi), math.sin(phi)

    def pt(x, y):
        return (cx + cos * x - sin * y, cy + sin * x + cos * y)

    out = []
    t = t1
    for i in range(n):
        a, b = t, t + step
        ca, sa, cb, sb = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
        c1 = pt(rx * (ca - k * sa), ry * (sa + k * ca))
        c2 = pt(rx * (cb + k * sb), ry * (sb - k * cb))
        end = p2 if i == n - 1 else pt(rx * cb, ry * sb)
        out.append(("C", c1, c2, end))
        t = b
    return out


# flattening


def flatten(path: Path, tolerance: float = 0.05, transform=None) -> list[list[Point]]:
    """Turn segments into closed polylines (fill treats every subpath as closed).
    transform is an optional affine (a, b, c, d, e, f) as in SVG matrix()."""
    tf = transform or (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    a, b, c, d, e, f = tf

    def T(p):
        return (a * p[0] + c * p[1] + e, b * p[0] + d * p[1] + f)

    polys: list[list[Point]] = []
    poly: list[Point] = []
    cur = (0.0, 0.0)
    for seg in path.segments:
        kind = seg[0]
        if kind == "M":
            if len(poly) > 1:
                polys.append(poly)
            cur = T(seg[1])
            poly = [cur]
        elif kind == "L":
            cur = T(seg[1])
            poly.append(cur)
        elif kind == "Q":
            c1, p = T(seg[1]), T(seg[2])
            poly.extend(_flatten_quad(cur, c1, p, tolerance))
            cur = p
        elif kind == "C":
            c1, c2, p = T(seg[1]), T(seg[2]), T(seg[3])
            poly.extend(_flatten_cubic(cur, c1, c2, p, tolerance))
            cur = p
        elif kind == "Z":
            if len(poly) > 1:
                polys.append(poly)
            cur = poly[0] if poly else cur
            poly = [cur]
    if len(poly) > 1:
        polys.append(poly)
    return polys


def _flatten_quad(p0, p1, p2, tol):
    dd = math.hypot(p0[0] - 2 * p1[0] + p2[0], p0[1] - 2 * p1[1] + p2[1])
    n = max(1, math.ceil(math.sqrt(dd / (4 * tol))))  # Wang's formula for degree 2
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
                    u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
    return out


def _flatten_cubic(p0, p1, p2, p3, tol):
    dd = max(math.hypot(p0[0] - 2 * p1[0] + p2[0], p0[1] - 2 * p1[1] + p2[1]),
             math.hypot(p1[0] - 2 * p2[0] + p3[0], p1[1] - 2 * p2[1] + p3[1]))
    n = max(1, math.ceil(math.sqrt(3 * dd / (4 * tol))))  # Wang's formula for degree 3
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        w0, w1, w2, w3 = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        out.append((w0 * p0[0] + w1 * p1[0] + w2 * p2[0] + w3 * p3[0],
                    w0 * p0[1] + w1 * p1[1] + w2 * p2[1] + w3 * p3[1]))
    return out
