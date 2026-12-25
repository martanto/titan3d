"""The cross-section that the results of a lahar show at a place."""

import json
from typing import Any, NamedTuple
from pathlib import Path
from functools import lru_cache

import numpy as np

from titan3d.core.dem import lonlat_to_xy, xy_to_lonlat
from titan3d.core.grid import Grid
from titan3d.core.lahar import LaharError
from titan3d.api.schemas.lahar import LaharRequest
from titan3d.api.workers.runner import load_grid
from titan3d.core.lahar_section import (
    SECTION_NOTE,
    Channelled,
    cross_section,
    load_channels,
    nearest_place,
)


class _Run(NamedTuple):
    grid: Grid
    saved: Channelled
    flows: list[dict[str, Any]]
    cells: list[np.ndarray]


@lru_cache(maxsize=1)
def _load(run_dir: Path) -> _Run:
    """A finished lahar; the last one stays in memory, because reading takes a second.

    The files of a run never change, and its terrain needs 4 bytes per cell.
    """
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    with np.load(run_dir / "zones.npz") as z:
        cells = np.split(z["cells"], z["ends"][:-1])
    return _Run(load_grid(run_dir), load_channels(run_dir), summary["flows"], cells)


def lahar_section(
    run_dir: Path,
    req: LaharRequest,
    point: str | None,
    place: tuple[float, float] | None,
    distance_km: float | None,
) -> dict[str, Any]:
    """Sections at the channel cell nearest to ``place``, or ``distance_km`` down it.

    Raises:
        LaharError: If the run has no channels, or not this starting point.
    """
    grid, saved, flows, cells = _load(run_dir)
    way = saved.way.tolist()
    names = [flows[way.index(k)]["point"] for k in range(len(saved.channels))]
    if point is not None and point not in names:
        raise LaharError(f"No lahar starts at a point {point!r}.")
    chosen = range(len(names)) if point is None else [names.index(point)]
    moved = None
    if place is not None:
        x, y = lonlat_to_xy(grid.crs or "", *place)
        k, at = nearest_place(grid, [saved.channels[c] for c in chosen], x, y)
        k = chosen[k]
    else:
        assert distance_km is not None
        k = chosen[0]
        along = saved.channels[k].distance(grid.dx)
        at = int(np.abs(along - 1000 * distance_km).argmin())
    channel = saved.channels[k]
    cell = int(channel.cells[at])
    j, i = divmod(cell, grid.nx)
    here = float(grid.x[i]), float(grid.y[j])
    if place is not None:
        moved = round(float(np.hypot(here[0] - x, here[1] - y)), 1)

    own = [f for f, w in enumerate(way) if w == k]
    own.sort(key=lambda f: float(saved.volumes[f]))
    lines = cross_section(
        grid,
        channel,
        at,
        [float(saved.volumes[f]) for f in own],
        np.concatenate([cells[f] for f in own]),
        req.coefficients,
        sea=req.sea_level_m,
        diagonal=req.diagonal,
        level_step=req.level_step_m,
    )
    for line in lines:
        for f, level in zip(own, line["levels"], strict=True):
            level["volume_m3"] = flows[f]["volume_m3"]
            level["fraction"] = flows[f].get("fraction")
    along = channel.distance(grid.dx)
    lon, lat = xy_to_lonlat(grid.crs or "", *here)
    return {
        "point": names[k],
        "points": [
            n for n, c in zip(names, saved.channels, strict=True) if cell in c.cells
        ],
        "distance_km": round(float(along[at]) / 1000, 4),
        "length_km": round(float(along[-1]) / 1000, 4),
        "lon": round(lon, 7),
        "lat": round(lat, 7),
        "x": here[0],
        "y": here[1],
        "elevation_m": round(float(grid.b[j, i]), 2),
        "moved_m": moved,
        "lines": lines,
        "note": SECTION_NOTE,
    }
