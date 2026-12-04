import math
import random
import zlib

import pytest

from svgraster import Canvas, coverage, fill_path, flatten, parse_path
from svgraster.raster import encode_png


def total(rows) -> float:
    return sum(sum(r) for r in rows)


def test_rectangle_area_is_exact():
    rows = fill_path("M1.25 2.25 H7.75 V9.5 H1.25 Z", 12, 12)
    assert math.isclose(total(rows), 6.5 * 7.25, abs_tol=1e-9)
    assert rows[5][1] == pytest.approx(0.75) and rows[5][7] == pytest.approx(0.75)
    assert rows[5][3] == 1.0 and rows[0][3] == 0.0
    assert rows[2][3] == pytest.approx(0.75) and rows[9][3] == pytest.approx(0.5)


def test_pixel_aligned_square_is_crisp():
    rows = fill_path("M2 2h4v4h-4z", 8, 8)
    assert all(v in (0.0, 1.0) for r in rows for v in r)
    assert total(rows) == 16


def test_direction_does_not_matter():
    a = fill_path("M1 1 L9 2 L5 9 Z", 10, 10)
    b = fill_path("M1 1 L5 9 L9 2 Z", 10, 10)
    assert all(math.isclose(x, y, abs_tol=1e-12) for ra, rb in zip(a, b) for x, y in zip(ra, rb))


def test_circle_area():
    r = 20
    rows = fill_path(f"M5 25 a{r} {r} 0 1 0 {2 * r} 0 a{r} {r} 0 1 0 {-2 * r} 0z", 50, 50)
    # chords cut off at most the flattening tolerance (0.05 px), which loses about
    # 2/3 * tolerance * perimeter of area at most compared with the true circle
    loss = 2 / 3 * 0.05 * 2 * math.pi * r
    assert math.pi * r * r - loss - 0.2 <= total(rows) <= math.pi * r * r + 0.2


def test_triangle_area():
    rows = fill_path("M0.3 0.7 L 17.9 3.1 L 6.2 15.4 Z", 20, 20)
    area = abs((17.9 - 0.3) * (15.4 - 0.7) - (6.2 - 0.3) * (3.1 - 0.7)) / 2
    assert total(rows) == pytest.approx(area, abs=0.05)


def test_fill_rules_on_overlapping_squares():
    same_dir = "M0 0h6v6h-6z M3 3h6v6h-6z"
    opposite = "M0 0h6v6h-6z M3 3v6h6v-6z"
    assert total(fill_path(same_dir, 10, 10, "nonzero")) == pytest.approx(36 + 36 - 9)
    assert total(fill_path(same_dir, 10, 10, "evenodd")) == pytest.approx(36 + 36 - 18)
    assert total(fill_path(opposite, 10, 10, "nonzero")) == pytest.approx(36 + 36 - 18)
    assert total(fill_path(opposite, 10, 10, "evenodd")) == pytest.approx(36 + 36 - 18)


def test_pentagram_center():
    pts = [(10 + 9 * math.sin(2 * math.pi * k * 2 / 5), 10 - 9 * math.cos(2 * math.pi * k * 2 / 5))
           for k in range(5)]
    d = "M" + " L".join(f"{x} {y}" for x, y in pts) + "Z"
    assert fill_path(d, 20, 20, "nonzero")[10][10] == 1.0
    assert fill_path(d, 20, 20, "evenodd")[10][10] == 0.0


def test_clipping_and_translation():
    inside = fill_path("M2 2 L7 3 L4 8 Z", 12, 12)
    moved = fill_path("M2 2 L7 3 L4 8 Z", 12, 12, transform=(1, 0, 0, 1, 3, 2))
    for y in range(12):
        for x in range(12):
            want = inside[y - 2][x - 3] if y >= 2 and x >= 3 else 0.0
            assert moved[y][x] == pytest.approx(want, abs=1e-12)
    # shapes outside the canvas are clipped
    rows = fill_path("M-5 -5 H5 V5 H-5 Z", 10, 10)
    assert total(rows) == pytest.approx(25)
    assert total(fill_path("M20 20 h5 v5 h-5z", 10, 10)) == 0


def brute_force(polys, w, h, rule, n=16):
    """Winding number at n*n sample points per pixel."""
    out = [[0.0] * w for _ in range(h)]
    edges = []
    for poly in polys:
        for i in range(len(poly)):
            edges.append((poly[i], poly[(i + 1) % len(poly)]))
    for py in range(h):
        for sy in range(n):
            y = py + (sy + 0.5) / n
            xs = []
            for (x0, y0), (x1, y1) in edges:
                if (y0 <= y) != (y1 <= y):
                    xs.append((x0 + (y - y0) * (x1 - x0) / (y1 - y0), 1 if y1 > y0 else -1))
            for px in range(w):
                for sx in range(n):
                    x = px + (sx + 0.5) / n
                    wind = sum(d for cx, d in xs if cx < x)
                    if (wind != 0) if rule == "nonzero" else (wind % 2 == 1):
                        out[py][px] += 1 / (n * n)
    return out


@pytest.mark.parametrize("seed", range(12))
def test_random_polygons_match_brute_force(seed):
    rng = random.Random(seed)
    w = h = 10
    polys = [[(rng.uniform(-1, 11), rng.uniform(-1, 11)) for _ in range(rng.randint(3, 7))]
             for _ in range(rng.randint(1, 2))]
    rule = rng.choice(["nonzero", "evenodd"])
    got = coverage(polys, w, h, rule)
    want = brute_force(polys, w, h, rule)
    for y in range(h):
        for x in range(w):
            assert got[y][x] == pytest.approx(want[y][x], abs=0.08), (x, y)
    assert total(got) == pytest.approx(sum(map(sum, want)), abs=0.5)


def test_coverage_stays_in_range():
    d = "M5 5 " + " ".join(f"L{5 + 4 * math.cos(k * 2.4)} {5 + 4 * math.sin(k * 2.4)}"
                           for k in range(40)) + "Z"
    for rule in ("nonzero", "evenodd"):
        assert all(0.0 <= v <= 1.0 for r in fill_path(d, 10, 10, rule) for v in r)


def test_canvas_and_png():
    c = Canvas(4, 2)
    c.fill(flatten(parse_path("M0 0h2v2h-2z")), (1.0, 0.0, 0.0, 1.0))
    c.fill(flatten(parse_path("M1 0h3v2h-3z")), (0.0, 0.0, 1.0, 1.0), opacity=0.5)
    raw = c.to_bytes()
    assert raw[0:4] == bytes([255, 0, 0, 255])
    assert raw[4:8] == bytes([128, 0, 128, 255])  # half blue over red
    assert raw[12:16] == bytes([0, 0, 255, 128])  # half blue over nothing
    png = encode_png(4, 2, raw)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    idat = png[png.index(b"IDAT") + 4:png.index(b"IEND") - 8]
    data = zlib.decompress(idat)
    assert data == b"\x00" + raw[:16] + b"\x00" + raw[16:]
