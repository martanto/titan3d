"""Streams and starting points of a lahar before it runs.

Finding the streams takes most of the time, so the result stays on disk. Another energy
cone, stream threshold or point then needs no new search.
"""

import os
import json
import hashlib
from typing import Any
from pathlib import Path
from zipfile import BadZipFile

import numpy as np
from loguru import logger

from titan3d.core.grid import Grid
from titan3d.core.lahar import Channels, find_channels
from titan3d.core.lahar_link import FlowResult
from titan3d.laharz.hydrology import Drainage, streams
from titan3d.api.schemas.lahar import LaharPreviewRequest
from titan3d.core.lahar_export import lahar_bundle, cone_properties, start_properties
from titan3d.api.workers.runner import DEFAULT_VIEW_CELLS, grid_summary
from titan3d.api.workers.lahar_runner import (
    plan_lahar,
    link_source,
    lahar_spacing,
    lahar_terrain,
    lahar_warnings,
    source_properties,
)


CHANNEL_CACHE = "channels_*.npz"
KEEP = 3
"""Areas whose streams stay on disk: 17 bytes per cell, so up to 0.4 GB each."""
_FORMAT = 1  # raise it when the search for streams gives another result


def _cache_path(req: LaharPreviewRequest, mosaic: Path, folder: Path) -> Path:
    dx = lahar_spacing(req, mosaic)
    area = [*req.anchor, *req.domain.extents_km, dx, req.flow_directions]
    if req.source is not None and req.source.add_deposit_to_terrain:
        area.append(req.source.simulation_id)  # a completed run never changes
    key = hashlib.sha256(json.dumps([_FORMAT, *area]).encode()).hexdigest()[:16]
    return folder / CHANNEL_CACHE.replace("*", key)


def _read(path: Path, threshold: int) -> tuple[Grid, Channels] | None:
    if not path.exists():
        return None
    try:
        with np.load(path) as z:
            grid = Grid(
                b=z["b"].astype(np.float64),
                dx=float(z["dx"]),
                x0=float(z["x0"]),
                y0=float(z["y0"]),
                crs=str(z["crs"]),
            )
            water = Drainage(z["filled"], z["flow"], z["upstream"])
        os.utime(path)  # the areas used last are kept
    except (OSError, ValueError, KeyError, BadZipFile) as exc:
        logger.warning("cannot read {}: {}", path.name, exc)
        return None
    dem = np.ascontiguousarray(grid.b[::-1])
    return grid, Channels(dem, water, streams(water.upstream, threshold))


def _write(path: Path, grid: Grid, water: Drainage) -> None:
    tmp = path.with_suffix(".tmp")
    try:
        with tmp.open("wb") as file:
            np.savez(
                file,
                allow_pickle=False,
                b=grid.b.astype(np.float32),  # the DEM has no more digits
                filled=water.filled,
                flow=water.flow,
                upstream=water.upstream.astype(np.int32),
                dx=grid.dx,
                x0=grid.x0,
                y0=grid.y0,
                crs=np.array(grid.crs or ""),
            )
        tmp.replace(path)
        areas = path.parent.parent.glob(f"*/{CHANNEL_CACHE}")
        for old in sorted(areas, key=lambda p: -p.stat().st_mtime)[KEEP:]:
            old.unlink(missing_ok=True)
    except OSError as exc:  # a full disk must not stop the preview
        logger.warning("cannot keep the streams of this area: {}", exc)
        tmp.unlink(missing_ok=True)


def area_channels(
    req: LaharPreviewRequest,
    mosaic: Path,
    folder: Path,
    flow: FlowResult | None = None,
) -> tuple[Grid, Channels]:
    """Terrain and streams of an area, from ``folder`` if they were found before."""
    path = _cache_path(req, mosaic, folder)
    if known := _read(path, req.stream_threshold):
        return known
    grid, _ = lahar_terrain(req, mosaic, flow)
    channels = find_channels(grid, req.stream_threshold, req.flow_directions)
    _write(path, grid, channels.drainage)
    return grid, channels


def preview_lahar(
    req: LaharPreviewRequest,
    mosaic: Path,
    folder: Path,
    max_cells: int = DEFAULT_VIEW_CELLS,
    flow: FlowResult | None = None,
) -> dict[str, Any]:
    """Terrain, streams, proximal zone and starting points for the browser.

    Settings that give no usable starting points still return the streams, with the
    reason in ``meta["problem"]``.

    Args:
        req: Settings; without an energy cone and points, only the streams are shown.
        mosaic: Stitched DEM GeoTIFF.
        folder: Folder of the DEM, where the streams are kept.
        max_cells: Most display cells per side.
        flow: Result of the Titan3D run that a request with a source names.

    Raises:
        DemError: If the DEM does not cover the area, or a point cannot be used.
        LaharError: If the deposit of the Titan3D run cannot be used in this area.
    """
    grid, channels = area_channels(req, mosaic, folder, flow)
    linked = link_source(req, grid, flow)
    plan = plan_lahar(req, grid, channels, flow, linked)
    cone = plan.cone
    problem = plan.problem if cone or req.points or req.source else None
    points = [] if problem else start_properties(grid, plan.starts)
    meta = {
        "dem_id": req.dem_id,
        "name": req.name,
        "grid": grid_summary(grid),
        "stream_threshold_km2": req.stream_threshold * grid.dx**2 / 1e6,
        "energy_cone": None
        if cone is None or req.energy_cone is None
        else cone_properties(grid, cone, req.energy_cone.hl),
        "source": source_properties(req, plan),
        "points": points,
        "problem": problem,
        "warnings": lahar_warnings(req, grid, plan, []),
    }
    zone = None if cone is None else cone.zone
    return lahar_bundle(grid, [], channels.stream[::-1], zone, meta, max_cells)
