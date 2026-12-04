"""svgraster: an SVG path rasterizer with anti-aliasing."""

from .path import Path, arc_center, arc_to_cubics, flatten, parse_path
from .raster import Canvas, coverage, encode_png

__all__ = ["Canvas", "Path", "arc_center", "arc_to_cubics", "coverage", "encode_png",
           "fill_path", "flatten", "parse_path"]


def fill_path(d: str, width: int, height: int, rule: str = "nonzero", transform=None):
    """Coverage rows for one path's d attribute."""
    return coverage(flatten(parse_path(d), transform=transform), width, height, rule)
