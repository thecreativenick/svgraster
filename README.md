# svgraster

An SVG renderer in pure Python, written from scratch with no imaging libraries. It reads
path data and shapes and draws them with anti-aliasing to a PNG. The references are exact
geometry (areas we can compute by hand) and Chrome: the same SVG drawn by svgraster and by
headless Chrome should look the same pixel for pixel, within a small tolerance.

## Status

Early scaffold. Done so far:

- A path data parser for the full SVG 2 grammar: all commands in absolute and relative form,
  implicit repeats, compact numbers like `0.5.5` and `1e1-2`, arc flags without separators,
  smooth curve reflection for S and T, and the SVG error rule (draw everything up to the last
  correct command).
- Elliptical arcs: endpoint to center conversion with radius scaling, as in the SVG
  implementation notes, then conversion to cubic curves.
- Curve flattening with a tolerance, using Wang's formula, and affine transforms.
- An anti-aliased scanline filler for the nonzero and evenodd rules. Coverage is exact in x
  and uses 16 sample lines per pixel in y.
- An RGBA canvas with source-over compositing and opacity, and a PNG encoder.
- Tests: exact areas for rectangles, triangles and circles, both fill rules on overlapping
  and self-intersecting shapes, arcs that stay on their ellipse, and random self-intersecting
  polygons compared with a brute-force winding-number sampler.

## Planned milestones

1. An SVG document reader for a useful subset: rect, circle, ellipse, line, polyline,
   polygon, path, g, transforms, viewBox and preserveAspectRatio, fill, opacity, colors.
2. Strokes: width, line joins (miter, round, bevel) with miterlimit, line caps, and dashes,
   turned into fill outlines.
3. Linear and radial gradients with all spread methods and gradient transforms, and
   clipPath.
4. A Chrome comparison harness: Playwright takes screenshots of each SVG in headless Chrome,
   and a diff tool shows where the images differ.
5. Speed: sparse cells and active edge tables so a 1000 by 1000 image with complex paths
   renders in a few seconds in pure Python.

## Success bar

On a test set of 300 SVG files (hand-made cases plus generated random shapes, strokes and
gradients), at least 99.5% of pixels differ from Chrome's rendering by no more than 8 in
any channel (out of 255), and no file has a visible error. Areas of filled shapes match the
exact geometry to within 0.1%.

## Development

```bash
pip install -e .[dev]
pytest
```
