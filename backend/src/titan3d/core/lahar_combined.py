"""A Titan3D run and a lahar on one map: where each of them went, and where both did.

The rows of all arrays run from south to north, on the grid of the lahar.
"""

from typing import Any
from dataclasses import dataclass
from collections.abc import Sequence
from xml.sax.saxutils import escape

import numpy as np

from titan3d.core.grid import Grid
from titan3d.core.lahar import LaharError
from titan3d.core.export import _pack, _quantise, reduce_block, display_stride
from titan3d.core.params import FloatArray
from titan3d.core.lahar_link import (
    FOOTPRINT_DEPTH,
    FlowResult,
    link_depth,
    share_outside,
)
from titan3d.core.lahar_export import _multi, _style, _outline, _placemark


FLOW_ONLY, LAHAR_ONLY, BOTH = 1, 2, 3
CLASSES = {
    FLOW_ONLY: ("flow_only", "Titan3D flow only", "#d97a0b"),
    LAHAR_ONLY: ("lahar_only", "Lahar only", "#8a3fb0"),
    BOTH: ("both", "Titan3D flow and lahar", "#a3123a"),
}
"""Key, name and colour of each class of the map."""
TWO_METHODS = (
    "The areas come from different methods. Titan3D simulates the flow; LaharZ gives "
    "the area that a lahar of each volume can cover, without depth, speed or arrival "
    "time. This is not an official hazard map."
)
OUTSIDE_SHARE = 0.01
"""Share of the flow that may lie outside the lahar grid without a warning."""


@dataclass(frozen=True)
class Combined:
    """Both results on the grid of the lahar.

    Attributes:
        depth: Largest depth of the Titan3D flow during the run [m].
        size: Smallest volume [m³], or share of the deposit, that covers the cell; else 0.
        classes: 0, :data:`FLOW_ONLY`, :data:`LAHAR_ONLY` or :data:`BOTH`.
        outside: Share of the area of the flow outside this grid.
    """

    depth: FloatArray
    size: FloatArray
    classes: np.ndarray
    outside: float


def _classes(flow: np.ndarray, lahar: np.ndarray) -> np.ndarray:
    return flow.astype(np.uint8) * FLOW_ONLY + lahar.astype(np.uint8) * LAHAR_ONLY


def combine(
    flow: FlowResult, grid: Grid, cells: Sequence[np.ndarray], sizes: Sequence[float]
) -> Combined:
    """Put a Titan3D run and the zones of a lahar on one map.

    Args:
        flow: Result of the Titan3D run.
        grid: Grid of the lahar.
        cells: Flat cell indices of each zone.
        sizes: Volume of each zone, or its share of the deposit.

    Raises:
        LaharError: If the flow did not reach the area of the lahar.
    """
    depth = link_depth(flow, grid)
    if not (depth > FOOTPRINT_DEPTH).any():
        raise LaharError(
            f"The Titan3D flow did not reach the area of the lahar with more than "
            f"{FOOTPRINT_DEPTH:g} m of depth, so there is nothing to combine."
        )
    size = np.zeros(grid.ny * grid.nx)
    for k in np.argsort(sizes)[::-1]:  # the smallest last, on top
        size[cells[k]] = sizes[k]
    size = size.reshape(grid.ny, grid.nx)
    classes = _classes(depth > FOOTPRINT_DEPTH, size > 0)
    return Combined(depth, size, classes, share_outside(flow, grid))


def class_areas(classes: np.ndarray, dx: float) -> dict[str, float]:
    """Area of each class [km²]."""
    count = np.bincount(classes.ravel(), minlength=4)
    return {
        f"{key}_km2": round(float(count[c]) * dx**2 / 1e6, 4)
        for c, (key, _, _) in CLASSES.items()
    }


def areas_by_size(
    combined: Combined,
    dx: float,
    cells: Sequence[np.ndarray],
    sizes: Sequence[float],
    key: str,
) -> list[dict[str, float]]:
    """Areas for the lahars of one volume or share at a time; ``key`` names the size."""
    wet = combined.depth > FOOTPRINT_DEPTH
    out = []
    for size in sorted(set(sizes)):
        lahar = np.zeros(wet.size, bool)
        for c, s in zip(cells, sizes, strict=True):
            if s == size:
                lahar[c] = True
        areas = class_areas(_classes(wet, lahar.reshape(wet.shape)), dx)
        out.append({key: size, **areas})
    return out


def combined_warnings(combined: Combined, cut_off: int, lahars: int) -> list[str]:
    """What a reader must know before using the areas."""
    out = []
    if combined.outside > OUTSIDE_SHARE:
        out.append(
            f"{combined.outside:.0%} of the area of the Titan3D flow lies outside the "
            "area of the lahar and does not count."
        )
    if cut_off:
        out.append(
            f"{cut_off} of {lahars} lahars reach the edge of the terrain. Their zones "
            "are cut off, so the areas are too small."
        )
    return out


def combined_geojson(
    grid: Grid, classes: np.ndarray, meta: dict[str, Any]
) -> dict[str, Any]:
    """One feature per class, in EPSG:4326."""
    features = []
    for c, (key, name, _) in CLASSES.items():
        cells = np.flatnonzero(classes == c)
        if cells.size:
            area = meta["areas"][f"{key}_km2"]
            features.append(
                {
                    "type": "Feature",
                    "properties": {"class": key, "name": name, "area_km2": area},
                    "geometry": _outline(grid, cells),
                }
            )
    return {
        "type": "FeatureCollection",
        "name": "combined",
        "properties": {
            "lahar": meta["lahar"]["title"],
            "simulation": meta["simulation"]["title"],
            "threshold_m": meta["threshold_m"],
            "note": meta["note"],
        },
        "features": features,
    }


def combined_kml(zones: dict[str, Any]) -> str:
    """KML of :func:`combined_geojson`."""
    p = zones["properties"]
    title = f"{p['simulation']} and {p['lahar']}"
    about = f"Titan3D flow deeper than {p['threshold_m']:g} m. {p['note']}"
    styles = [_style(key, colour, 1, "99") for key, _, colour in CLASSES.values()]
    marks = [
        _placemark(
            f["properties"]["name"],
            f"{f['properties']['area_km2']:.2f} km²",
            f["properties"]["class"],
            _multi(f["geometry"]),
        )
        for f in zones["features"]
    ]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"<name>{escape(title)}</name><description>{escape(about)}</description>"
        f"{''.join(styles)}{''.join(marks)}</Document></kml>\n"
    )


def combined_bundle(
    depth: FloatArray, classes: np.ndarray, meta: dict[str, Any], max_cells: int
) -> dict[str, Any]:
    """Depth and classes for the browser, on the display cells of the lahar bundle.

    A display cell shows the highest class in it, so that narrow zones stay visible.
    """
    s = display_stride(*depth.shape, max_cells)
    shown = reduce_block(classes, s, "max").astype(np.uint8)
    hmax = max(float(np.max(depth)), 1e-3)
    ny, nx = shown.shape
    return {
        "meta": {**meta, "nx": nx, "ny": ny, "stride": s, "hmax": hmax},
        "depth": _pack(_quantise(reduce_block(depth, s, "max"), hmax, sqrt=True)),
        "classes": _pack(shown),
    }
