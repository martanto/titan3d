"""Execution of lahar runs, shared by the background worker and the CLI.

``execute_lahar`` turns a validated :class:`LaharRequest` into inundation zones and
writes all artifacts. It needs a DEM only, no Titan3D run.
"""

import json
import time
import hashlib
from typing import Any
from pathlib import Path
from collections.abc import Callable, Sequence

import numpy as np
from loguru import logger

from titan3d.core.dem import DemError, load_domain, lonlat_to_xy, native_resolution
from titan3d.core.grid import Grid
from titan3d.core.lahar import (
    Cone,
    Flow,
    Start,
    Channels,
    run_flows,
    cone_starts,
    place_start,
    find_channels,
    smallest_volume,
)
from titan3d.core.export import write_geotiff, write_json_gz
from titan3d.core.scenario import RunCancelled
from titan3d.api.schemas.lahar import LaharRequest, LaharPreviewRequest
from titan3d.core.lahar_export import (
    AREA_ONLY,
    lahar_kml,
    lahar_bundle,
    volume_label,
    zones_geojson,
    points_geojson,
    flow_properties,
    proximal_geojson,
    start_properties,
)
from titan3d.api.workers.runner import (
    DEFAULT_VIEW_CELLS,
    software,
    load_grid,
    save_grid,
    grid_summary,
)
from titan3d.api.schemas.scenario_yaml import lahar_to_yaml


MIN_DX = 2.5
"""Finest grid [m] when the request leaves the spacing to the DEM."""
FEW_CELLS = 3
"""Below this many cells, the grid rather than the volume sets a cross-section."""
# Share of the work that is done after each stage, from runs on Semeru
CHANNELS_DONE, FLOWS_DONE = 0.2, 0.9

LaharProgress = Callable[[float, float, float | None], None]
"""Receives the finished fraction, the elapsed time [s] and the time left [s]."""


def lahar_provenance(
    req: LaharRequest, mosaic: Path, dem_info: dict[str, Any] | None
) -> dict[str, Any]:
    """Versions and inputs that identify how a lahar was produced."""
    sha256 = (dem_info or {}).get("sha256")
    if not sha256:
        with mosaic.open("rb") as file:
            sha256 = hashlib.file_digest(file, "sha256").hexdigest()
    return {
        **software(),
        "method": "LaharZ 2.1.4, commit d98533e, rewritten for titan3d",
        "dem_id": req.dem_id,
        "dem_sha256": sha256,
    }


def lahar_spacing(req: LaharPreviewRequest, mosaic: Path) -> float:
    """Grid spacing [m]: that of the DEM unless the request sets one."""
    if req.dx is not None:
        return req.dx
    return max(native_resolution(mosaic), MIN_DX)


def lahar_grid(req: LaharPreviewRequest, mosaic: Path) -> Grid:
    """Cut the area from the mosaic."""
    dx = lahar_spacing(req, mosaic)
    if req.dx is None and dx == MIN_DX:
        logger.info("the DEM has cells of {0} m or less; using {0} m", dx)
    return load_domain(mosaic, req.anchor, req.domain.extents_km, dx)


def lahar_places(
    req: LaharPreviewRequest, grid: Grid
) -> tuple[tuple[float, float] | None, list[tuple[float, float]]]:
    """Apex of the energy cone and starting points of a request in grid metres.

    Raises:
        DemError: If one of them lies outside the area.
    """

    def place(lon: float, lat: float, what: str) -> tuple[float, float]:
        x, y = lonlat_to_xy(grid.crs or "", lon, lat)
        if not grid.contains(x, y):
            raise DemError(f"{what} at ({lon:.5f}, {lat:.5f}) lies outside the area.")
        return x, y

    c = req.energy_cone
    apex = None if c is None else place(c.lon, c.lat, "The apex of the energy cone")
    return apex, [place(p.lon, p.lat, f"Starting point {p.name!r}") for p in req.points]


def lahar_starts(
    req: LaharPreviewRequest, grid: Grid, channels: Channels
) -> tuple[list[Start], Cone | None]:
    """Starting points of a request, and its energy cone if it has one.

    Raises:
        DemError: If the apex or a point lies outside the area, or a point in the sea.
    """
    apex, places = lahar_places(req, grid)
    cone = None
    if (c := req.energy_cone) is not None and apex is not None:
        cone = cone_starts(
            grid,
            channels,
            apex,
            search_radius=c.search_radius_m,
            extra_height=c.extra_height_m,
            hl=c.hl,
            sea=req.sea_level_m,
        )
    if cone is not None and not req.points:
        return cone.starts, cone
    starts = [
        place_start(
            grid,
            channels,
            p.name,
            xy,
            snap_distance=req.snap_distance_m,
            sea=req.sea_level_m,
        )
        for p, xy in zip(req.points, places, strict=True)
    ]
    return starts, cone


def lahar_warnings(
    req: LaharPreviewRequest,
    grid: Grid,
    starts: Sequence[Start],
    cone: Cone | None,
    flows: Sequence[Flow],
) -> list[str]:
    """What a reader must know before using the zones."""
    out = []
    if cone is not None and cone.cut_off and not req.points:
        out.append(
            "The energy cone reaches the edge of the area, so starting points may be "
            "missing. Use a larger area or a steeper cone (higher H/L)."
        )
    if away := [s.name for s in starts if not s.on_stream]:
        near = f" within {req.snap_distance_m:g} m of" if req.snap_distance_m else " at"
        out.append(
            f"No stream{near}: {', '.join(away)}. "
            "These lahars start at the place that you gave."
        )
    if cut := sum(not f.zone.complete for f in flows):
        out.append(
            f"{cut} of {len(flows)} lahars reach the edge of the terrain. Their zones "
            "are cut off: use a larger area or DEM."
        )
    one_cell = grid.dx * req.level_step_m
    c1, _ = req.coefficients
    if small := [
        v for v in sorted(req.volumes_m3) if c1 * v ** (2 / 3) < FEW_CELLS * one_cell
    ]:
        out.append(
            f"Cross-sections of {', '.join(map(volume_label, small))} fill fewer than "
            f"{FEW_CELLS} cells of {grid.dx:g} m, so the grid sets the width of these "
            "zones. Use smaller cells or larger volumes."
        )
    return out


def write_lahar(
    run_dir: Path,
    req: LaharRequest,
    grid: Grid,
    channels: Channels,
    starts: Sequence[Start],
    cone: Cone | None,
    flows: Sequence[Flow],
    prov: dict[str, Any],
    dem_name: str,
) -> dict[str, Any]:
    """Write the zones, points and streams for GIS and for the browser."""

    def write_json(name: str, data: dict[str, Any]) -> None:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        (run_dir / name).write_text(text, encoding="utf-8")

    shape = (grid.ny, grid.nx)
    volumes = sorted(req.volumes_m3)
    stream = channels.stream[::-1]
    band = smallest_volume(flows, volumes, shape)
    tags = {"meaning": "Smallest volume that covers the cell [m3]", "note": AREA_ONLY}
    write_geotiff(run_dir / "zones.tif", band, grid, nodata=0, tags=tags)
    tags = {"meaning": f"1: more than {req.stream_threshold} cells upstream"}
    write_geotiff(run_dir / "streams.tif", stream, grid, nodata=0, tags=tags)

    zones = zones_geojson(grid, flows, req.name)
    points = points_geojson(start_properties(grid, starts))
    write_json("zones.geojson", zones)
    write_json("points.geojson", points)
    proximal = None
    if cone is not None and req.energy_cone is not None:
        proximal = proximal_geojson(grid, cone, req.energy_cone.hl)
        write_json("proximal_zone.geojson", proximal)
    (run_dir / "zones.kml").write_text(
        lahar_kml(req.name, zones, points, proximal), encoding="utf-8"
    )
    (run_dir / "lahar.yaml").write_text(lahar_to_yaml(req), encoding="utf-8")

    np.savez_compressed(
        run_dir / "zones.npz",
        allow_pickle=False,
        cells=np.concatenate([f.zone.cells for f in flows]),
        ends=np.cumsum([f.zone.cells.size for f in flows]),
        stream=stream,
        **({} if cone is None else {"proximal": cone.zone}),
    )
    c1, c2 = req.coefficients

    def covered_km2(volume: float) -> float:
        """Area of one volume; a cell that several flows cover counts once."""
        covered = np.zeros(grid.ny * grid.nx, bool)
        for f in flows:
            if f.volume == volume:
                covered[f.zone.cells] = True
        return float(covered.sum()) * grid.dx**2 / 1e6

    summary = {
        "title": req.name,
        "dem": dem_name,
        "grid": grid_summary(grid),
        "flow_type": req.flow_type,
        "c1": c1,
        "c2": c2,
        "diagonal": req.diagonal,
        "flow_directions": req.flow_directions,
        "volumes": [
            {"volume_m3": v, "area_km2": round(covered_km2(v), 4)} for v in volumes
        ],
        "energy_cone": None
        if proximal is None
        else proximal["features"][0]["properties"],
        "points": start_properties(grid, starts),
        "flows": [flow_properties(f) for f in flows],
        "complete": sum(f.zone.complete for f in flows),
        "warnings": lahar_warnings(req, grid, starts, cone, flows),
        "note": AREA_ONLY,
        "provenance": prov,
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    build_lahar_bundle(run_dir)
    return summary


def build_lahar_bundle(run_dir: Path, max_cells: int = DEFAULT_VIEW_CELLS) -> Path:
    """(Re)build the viewer bundle of a finished lahar at a given detail level."""
    out = run_dir / f"bundle_{max_cells}.json.gz"
    if out.exists():
        return out
    with np.load(run_dir / "zones.npz") as z:
        cells = np.split(z["cells"], z["ends"][:-1])
        stream = z["stream"]
        proximal = z["proximal"] if "proximal" in z else None
    meta = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    data = lahar_bundle(load_grid(run_dir), cells, stream, proximal, meta, max_cells)
    tmp = out.with_suffix(".tmp")
    write_json_gz(tmp, data)
    tmp.replace(out)
    return out


def execute_lahar(
    req: LaharRequest,
    mosaic: Path,
    run_dir: Path,
    dem_info: dict[str, Any] | None = None,
    dem_name: str = "",
    on_started: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
    on_progress: LaharProgress | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Find the channels, run every volume from every point and export the zones.

    Args:
        req: Validated request.
        mosaic: Stitched DEM GeoTIFF.
        run_dir: Output directory.
        dem_info: Mosaic metadata (for provenance).
        dem_name: Display name of the DEM.
        on_started: Called with ``(provenance, grid_summary)`` once the grid exists.
        on_progress: Progress callback.
        should_cancel: Cancellation poll.

    Returns:
        Run summary.
    """
    started = time.monotonic()

    def report(done: float, eta: float | None = None) -> None:
        if should_cancel is not None and should_cancel():
            raise RunCancelled
        if on_progress is not None:
            on_progress(done, time.monotonic() - started, eta)

    run_dir.mkdir(parents=True, exist_ok=True)
    prov = lahar_provenance(req, mosaic, dem_info)
    grid = lahar_grid(req, mosaic)
    save_grid(run_dir, grid)
    g = grid_summary(grid)
    logger.info("grid {}×{} @ {} m ({})", g["ny"], g["nx"], g["dx"], g["crs"])
    if on_started is not None:
        on_started(prov, g)
    report(0.0)
    channels = find_channels(grid, req.stream_threshold, req.flow_directions)
    starts, cone = lahar_starts(req, grid, channels)
    logger.info("{} starting points, {} volumes", len(starts), len(req.volumes_m3))
    report(CHANNELS_DONE)
    flows_started = time.monotonic()

    def on_flow(done: int, total: int) -> None:
        left = (time.monotonic() - flows_started) * (total - done) / done
        report(CHANNELS_DONE + (FLOWS_DONE - CHANNELS_DONE) * done / total, left)

    flows = run_flows(
        grid,
        channels,
        starts,
        req.volumes_m3,
        req.coefficients,
        sea=req.sea_level_m,
        diagonal=req.diagonal,
        level_step=req.level_step_m,
        on_flow=on_flow,
        should_cancel=should_cancel,
    )
    logger.info("{} lahars finished; writing artifacts", len(flows))
    summary = write_lahar(
        run_dir, req, grid, channels, starts, cone, flows, prov, dem_name
    )
    for text in summary["warnings"]:
        logger.warning(text)
    return summary
