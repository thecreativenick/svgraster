import math
import random

import pytest

from svgraster import arc_center, arc_to_cubics, flatten, parse_path


def test_number_tokens_exact():
    # "1e1-2.5e-1" is 10 then -0.25; ",3" makes a third number, an odd one: error
    p = parse_path("M0.5.5L1e1-2.5e-1")
    assert p.segments == [("M", (0.5, 0.5)), ("L", (10.0, -0.25))]
    assert p.error is None
    assert parse_path("M0.5.5L1e1-2.5e-1,3").error is not None


def test_implicit_lineto_after_moveto():
    assert parse_path("M 10 10 20 20 30 10").segments == [
        ("M", (10, 10)), ("L", (20, 20)), ("L", (30, 10))]
    assert parse_path("m 10 10 5 0 0 5").segments == [
        ("M", (10, 10)), ("L", (15, 10)), ("L", (15, 15))]


def test_relative_h_v_and_close():
    p = parse_path("m1 1h4v4h-4z l2 2")
    assert p.segments == [("M", (1, 1)), ("L", (5, 1)), ("L", (5, 5)), ("L", (1, 5)), ("Z",),
                          ("M", (1, 1)), ("L", (3, 3))]


def test_smooth_reflection():
    p = parse_path("M0 0 C 1 2 3 2 4 0 S 7 -2 8 0")
    assert p.segments[2] == ("C", (5, -2), (7, -2), (8, 0))
    p = parse_path("M0 0 Q 1 2 2 0 T 4 0")
    assert p.segments[2] == ("Q", (3, -2), (4, 0))
    # S after a non-curve uses the current point as the first control point
    p = parse_path("M0 0 L 1 1 S 2 2 3 1")
    assert p.segments[2] == ("C", (1, 1), (2, 2), (3, 1))


def test_errors_keep_what_came_before():
    p = parse_path("M 10 10 L 20 20 L 30")
    assert p.segments == [("M", (10, 10)), ("L", (20, 20))] and p.error
    assert parse_path("L 10 10").segments == []
    assert parse_path("M 1 1 X 2 2").error
    assert parse_path("").segments == [] and parse_path("").error is None


def test_compact_arc_flags():
    p = parse_path("M0 0a5 5 0 0110 0")
    assert p.error is None
    assert p.segments[-1][-1] == (10, 0)
    # a half circle above the x axis in SVG's y-down coordinates with sweep=1
    ys = [seg[1][1] for seg in p.segments[1:]]
    assert all(y < 0 for y in ys)


def test_arc_center_basic_and_scaling():
    cx, cy, rx, ry, phi, t1, dt = arc_center((0, 0), 1, 1, 0, False, True, (2, 0))
    assert (round(cx, 9), round(cy, 9)) == (1, 0) and math.isclose(abs(dt), math.pi)
    # radii too small are scaled up so the arc just fits
    cx, cy, rx, ry, *_ = arc_center((0, 0), 0.25, 0.25, 0, False, True, (2, 0))
    assert math.isclose(rx, 1) and math.isclose(ry, 1)
    assert arc_center((1, 1), 5, 5, 0, False, True, (1, 1)) is None
    assert arc_to_cubics((0, 0), 0, 5, 0, False, True, (3, 4)) == [("L", (3, 4))]


@pytest.mark.parametrize("seed", range(30))
def test_arc_points_lie_on_the_ellipse(seed):
    rng = random.Random(seed)
    p1 = (rng.uniform(-50, 50), rng.uniform(-50, 50))
    p2 = (rng.uniform(-50, 50), rng.uniform(-50, 50))
    rx, ry, rot = rng.uniform(1, 60), rng.uniform(1, 60), rng.uniform(-360, 360)
    large, sweep = rng.random() < 0.5, rng.random() < 0.5
    cx, cy, rx2, ry2, phi, t1, dt = arc_center(p1, rx, ry, rot, large, sweep, p2)
    if large:
        assert abs(dt) >= math.pi - 1e-9
    else:
        assert abs(dt) <= math.pi + 1e-9
    assert (dt > 0) == sweep
    poly = flatten(parse_path(f"M{p1[0]} {p1[1]}A{rx} {ry} {rot} {int(large)} {int(sweep)} "
                              f"{p2[0]} {p2[1]}"), tolerance=0.01)[0]
    c, s = math.cos(phi), math.sin(phi)
    for x, y in poly:
        dx, dy = x - cx, y - cy
        u, v = (c * dx + s * dy) / rx2, (-s * dx + c * dy) / ry2
        assert abs(math.hypot(u, v) - 1) < 2e-3
    assert poly[-1] == p2


def test_flatten_tolerance():
    poly = flatten(parse_path("M0 0 C 0 100 100 100 100 0"), tolerance=0.1)[0]
    # every flattened point is on the curve; segment midpoints are within tolerance
    def bez(t):
        u = 1 - t
        return (3 * u * t * t * 100 + t ** 3 * 100, 3 * u * u * t * 100 + 3 * u * t * t * 100)
    samples = [bez(i / 2000) for i in range(2001)]
    for a, b in zip(poly, poly[1:]):
        m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        assert min(math.dist(m, s) for s in samples) < 0.1 + 0.05
