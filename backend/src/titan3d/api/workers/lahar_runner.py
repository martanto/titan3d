"""Execution of lahar runs, shared by the background worker and the CLI.

``execute_lahar`` turns a validated :class:`LaharRequest` into inundation zones and
writes all artifacts. It needs a DEM only, no Titan3D run.
"""

import json
import time
import hashlib
from typing import Any
from pathlib import Path
from dataclasses import field, dataclass
from collections.abc import Callable, Sequence

import numpy as np
from loguru import logger

from titan3d.core.dem import DemError, load_domain, lonlat_to_xy, native_resolution
from titan3d.core.grid import Grid
from titan3d.core.lahar import (
    Cone,
    Flow,
    Start,
    Release,
    Channels,
    LaharError,
    run_flows,
    cone_starts,
    place_start,
    find_channels,
    smallest_size,
    starts_problem,
)
from titan3d.core.export import write_geotiff, write_json_gz
from titan3d.core.scenario import RunCancelled
from titan3d.core.lahar_link import (
    FlowResult,
    LinkedDeposit,
    link_flow,
    link_warnings,
    raise_terrain,
    deposit_starts,
    deposit_releases,
)
from titan3d.api.schemas.lahar import LaharRequest, LaharPreviewRequest
from titan3d.core.lahar_chance import LEVELS, ChanceMaps, chance_maps
from titan3d.core.lahar_export import (
    AREA_ONLY,
    CHANCE_NOTE,
    lahar_kml,
    size_label,
    lahar_bundle,
    volume_label,
    zones_geojson,
    chance_geojson,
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
from titan3d.core.lahar_section import save_channels
from titan3d.laharz.uncertainty import SCATTER, coefficient_factors
from titan3d.api.schemas.scenario_yaml import lahar_to_yaml


MIN_DX = 2.5
"""Finest grid [m] when the request leaves the spacing to the DEM."""
FEW_CELLS = 3
"""Below this many cells, the grid rather than the volume sets a cross-section."""
SMALLEST_LAHAR = 1e5
"""Smallest volume [m³] behind the lahar coefficients (Griswold and Iverson, 2008)."""
# Share of the work that is done after each stage, from runs on Semeru
CHANNELS_DONE, FLOWS_DONE = 0.2, 0.9
FLOWS_DONE_OF_CHANCE = 0.25
"""The same after the zones, if the many lahars of the uncertainty follow."""

LaharProgress = Callable[[float, float, float | None], None]
"""Receives the finished fraction, the elapsed time [s] and the time left [s]."""


@dataclass(frozen=True)
class LaharPlan:
    """What will run on the terrain, and where it comes from.

    Attributes:
        starts: Starting points.
        releases: Every volume from every point.
        cone: Energy cone, if the request has one.
        flow: Titan3D run that feeds the lahars, if any.
        linked: Its deposit on the grid of the lahars.
    """

    starts: list[Start]
    releases: list[Release] = field(default_factory=list)
    cone: Cone | None = None
    flow: FlowResult | None = None
    linked: LinkedDeposit | None = None

    @property
    def problem(self) -> str | None:
        """Why this cannot run, and what to change."""
        return starts_problem(self.starts, self.linked is not None)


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


def lahar_terrain(
    req: LaharPreviewRequest, mosaic: Path, flow: FlowResult | None = None
) -> tuple[Grid, LinkedDeposit | None]:
    """Terrain of the lahars, with the deposit on it if the request says so."""
    grid = lahar_grid(req, mosaic)
    linked = link_source(req, grid, flow)
    if req.source is not None and linked and req.source.add_deposit_to_terrain:
        grid = raise_terrain(grid, linked)
    return grid, linked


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


def link_source(
    req: LaharPreviewRequest, grid: Grid, flow: FlowResult | None
) -> LinkedDeposit | None:
    """Deposit that feeds the lahars, on their grid; None without a source.

    Raises:
        LaharError: If the deposit is missing, or this grid cannot hold it.
    """
    if req.source is None:
        return None
    if flow is None:
        raise LaharError("The result of the Titan3D run is missing.")
    return link_flow(flow, grid)


def plan_lahar(
    req: LaharPreviewRequest,
    grid: Grid,
    channels: Channels,
    flow: FlowResult | None = None,
    linked: LinkedDeposit | None = None,
) -> LaharPlan:
    """Starting points and volumes of a request, with their energy cone or deposit.

    Raises:
        DemError: If the apex or a point lies outside the area, or a point in the sea.
    """
    if req.source is not None and linked is not None:
        s = req.source
        starts = deposit_starts(
            grid,
            channels,
            linked,
            min_deposit=s.min_volume_m3 / (max(s.fractions) * s.bulking_factor),
            sea=req.sea_level_m,
        )
        releases = deposit_releases(
            starts, s.fractions, s.bulking_factor, s.min_volume_m3
        )
        return LaharPlan(starts, releases, flow=flow, linked=linked)

    def plan(starts: list[Start]) -> LaharPlan:
        releases = [Release(s, v) for s in starts for v in req.volumes_m3]
        return LaharPlan(starts, releases, cone)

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
        return plan(cone.starts)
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
    return plan(starts)


def source_properties(
    req: LaharPreviewRequest, plan: LaharPlan
) -> dict[str, Any] | None:
    """The Titan3D run that feeds the lahars, and how much of its deposit they use."""
    if req.source is None or plan.flow is None or plan.linked is None:
        return None
    flow, used = plan.flow, sum(s.deposit_m3 or 0.0 for s in plan.starts)
    return {
        **req.source.model_dump(),
        "title": flow.title,
        "dem": flow.dem,
        "time_s": flow.time_s,
        "solids_only": flow.solids_only,
        "moving": round(flow.moving, 4),
        "deposit_m3": round(flow.volume, 1),
        "deposit_in_area_m3": round(plan.linked.volume, 1),
        "deposit_upstream_m3": round(used, 1),
    }


def lahar_warnings(
    req: LaharPreviewRequest,
    grid: Grid,
    plan: LaharPlan,
    flows: Sequence[Flow],
    chances: ChanceMaps | None = None,
) -> list[str]:
    """What a reader must know before using the zones."""
    out = []
    starts, cone = plan.starts, plan.cone
    if req.source is not None and plan.flow is not None and plan.linked is not None:
        out += link_warnings(plan.flow, plan.linked, starts)
        if few := len(starts) * len(req.source.fractions) - len(plan.releases):
            out.append(
                f"{few} lahars of less than {volume_label(req.source.min_volume_m3)} "
                "are left out."
            )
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
    if chances is not None and any(chances.cut_off):
        share = sum(chances.cut_off) / len(chances.cut_off)
        shown = f"{share:.0%}" if share >= 0.01 else "Less than 1%"
        out.append(
            f"{shown} of the lahars behind the chance reach the edge of the terrain. "
            "The chance beyond it is unknown, and near it the chance can be too low: "
            "use a larger area or DEM."
        )
    one_cell = grid.dx * req.level_step_m
    c1, _ = req.coefficients
    volumes = [r.volume for r in plan.releases] if req.source else req.volumes_m3

    def which(small: list[float]) -> str:
        if req.source:
            return f"{len(small)} of {len(volumes)} lahars"
        return ", ".join(map(volume_label, small))

    below = [v for v in sorted(volumes) if v < SMALLEST_LAHAR]
    if below and req.flow_type == "lahar":
        out.append(
            f"Smaller than {volume_label(SMALLEST_LAHAR)}: {which(below)}. The lahar "
            "coefficients come from larger lahars, so these zones are less certain."
        )
    if small := [
        v for v in sorted(volumes) if c1 * v ** (2 / 3) < FEW_CELLS * one_cell
    ]:
        out.append(
            f"Cross-sections of {which(small)} fill fewer than "
            f"{FEW_CELLS} cells of {grid.dx:g} m, so the grid sets the width of these "
            "zones. Use smaller cells or larger volumes."
        )
    return out


def run_chances(
    req: LaharRequest,
    grid: Grid,
    channels: Channels,
    plan: LaharPlan,
    on_sample: Callable[[int, int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> ChanceMaps | None:
    """Chance of every size, if the request asks for it."""
    if (u := req.uncertainty) is None:
        return None
    flow_type = None if req.flow_type == "custom" else req.flow_type
    return chance_maps(
        grid,
        channels,
        plan.releases,
        req.coefficients,
        coefficient_factors(u.samples, flow_type, u.factors),
        sea=req.sea_level_m,
        diagonal=req.diagonal,
        level_step=req.level_step_m,
        on_sample=on_sample,
        should_cancel=should_cancel,
    )


def chance_properties(
    req: LaharRequest, grid: Grid, chances: ChanceMaps
) -> dict[str, Any]:
    """What the chance is based on, and the area of each level and size."""
    assert req.uncertainty is not None
    factors = req.uncertainty.factors
    if published := factors is None:
        assert req.flow_type != "custom"
        section, area = SCATTER[req.flow_type]
        factors = section.factor, area.factor
    key = "fraction" if req.source else "volume_m3"

    def km2(size: float, level: int) -> float:
        cells = int(chances.reached(size, level).sum())
        return round(cells * grid.dx**2 / 1e6, 4)

    return {
        "samples": chances.samples,
        "section_factor": round(factors[0], 2),
        "area_factor": round(factors[1], 2),
        "published": published,
        "levels_percent": list(LEVELS),
        "sizes": [
            {key: size, "area_km2": [km2(size, level) for level in LEVELS]}
            for size in chances.counts
        ],
        "cut_off": [round(share, 4) for share in chances.cut_off],
        "note": CHANCE_NOTE,
    }


def write_lahar(
    run_dir: Path,
    req: LaharRequest,
    grid: Grid,
    channels: Channels,
    plan: LaharPlan,
    flows: Sequence[Flow],
    prov: dict[str, Any],
    dem_name: str,
    chances: ChanceMaps | None = None,
) -> dict[str, Any]:
    """Write the zones, points and streams for GIS and for the browser."""

    def write_json(name: str, data: dict[str, Any]) -> None:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        (run_dir / name).write_text(text, encoding="utf-8")

    starts, cone, from_deposit = plan.starts, plan.cone, req.source is not None
    stream = channels.stream[::-1]
    band = smallest_size(flows, (grid.ny, grid.nx))
    meaning = "Smallest volume that covers the cell [m3]"
    if from_deposit:
        band *= 100
        meaning = "Smallest share of the deposit that covers the cell [%]"
    tags = {"meaning": meaning, "note": AREA_ONLY}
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
    save_channels(run_dir, grid, channels, flows)
    if chances is not None:
        write_geotiff(
            run_dir / "probability.tif",
            {size_label(s, from_deposit): chances.percent(s) for s in chances.counts},
            grid,
            nodata=0,
            tags={"meaning": "Chance that a lahar covers the cell [%]"}
            | {"samples": str(chances.samples), "note": CHANCE_NOTE},
        )
        write_json(
            "probability.geojson", chance_geojson(grid, chances, from_deposit, req.name)
        )
        np.savez_compressed(
            run_dir / "probability.npz",
            allow_pickle=False,
            counts=np.stack(list(chances.counts.values())),
            samples=chances.samples,
        )
    c1, c2 = req.coefficients

    def size_properties(size: float) -> dict[str, Any]:
        """Area of one size; a cell that several flows cover counts once."""
        covered = np.zeros(grid.ny * grid.nx, bool)
        volume = 0.0
        for f in flows:
            if f.size == size:
                covered[f.zone.cells] = True
                volume += f.volume
        area = round(float(covered.sum()) * grid.dx**2 / 1e6, 4)
        if from_deposit:
            return {"fraction": size, "volume_m3": round(volume, 1), "area_km2": area}
        return {"volume_m3": size, "area_km2": area}

    summary = {
        "title": req.name,
        "dem": dem_name,
        "grid": grid_summary(grid),
        "flow_type": req.flow_type,
        "c1": c1,
        "c2": c2,
        "diagonal": req.diagonal,
        "flow_directions": req.flow_directions,
        "source": source_properties(req, plan),
        "volumes": [size_properties(s) for s in sorted({f.size for f in flows})],
        "energy_cone": None
        if proximal is None
        else proximal["features"][0]["properties"],
        "points": start_properties(grid, starts),
        "flows": [flow_properties(f) for f in flows],
        "complete": sum(f.zone.complete for f in flows),
        "warnings": lahar_warnings(req, grid, plan, flows, chances),
        "uncertainty": None
        if chances is None
        else chance_properties(req, grid, chances),
        "sections": True,  # the channels are kept: see lahar_section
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
    chance, counted = None, run_dir / "probability.npz"
    if counted.exists():
        with np.load(counted) as z:
            chance = z["counts"], int(z["samples"])
    data = lahar_bundle(
        load_grid(run_dir), cells, stream, proximal, meta, max_cells, chance
    )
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
    source: FlowResult | None = None,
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
        source: Result of the Titan3D run that a request with a source names.

    Returns:
        Run summary.

    Raises:
        LaharError: If the settings give no lahar.
    """
    started = time.monotonic()

    def report(done: float, eta: float | None = None) -> None:
        if should_cancel is not None and should_cancel():
            raise RunCancelled
        if on_progress is not None:
            on_progress(done, time.monotonic() - started, eta)

    run_dir.mkdir(parents=True, exist_ok=True)
    prov = lahar_provenance(req, mosaic, dem_info)
    grid, linked = lahar_terrain(req, mosaic, source)
    save_grid(run_dir, grid)
    g = grid_summary(grid)
    logger.info("grid {}×{} @ {} m ({})", g["ny"], g["nx"], g["dx"], g["crs"])
    if on_started is not None:
        on_started(prov, g)
    report(0.0)
    channels = find_channels(grid, req.stream_threshold, req.flow_directions)
    plan = plan_lahar(req, grid, channels, source, linked)
    if plan.problem:
        raise LaharError(plan.problem)
    logger.info("{} starting points, {} lahars", len(plan.starts), len(plan.releases))
    report(CHANNELS_DONE)
    flows_started = time.monotonic()
    sampled = req.uncertainty is not None
    flows_done = FLOWS_DONE_OF_CHANCE if sampled else FLOWS_DONE

    def on_flow(done: int, total: int) -> None:
        left = (time.monotonic() - flows_started) * (total - done) / done
        share = CHANNELS_DONE + (flows_done - CHANNELS_DONE) * done / total
        report(share, None if sampled else left)  # the samples take longest

    flows = run_flows(
        grid,
        channels,
        plan.releases,
        req.coefficients,
        sea=req.sea_level_m,
        diagonal=req.diagonal,
        level_step=req.level_step_m,
        on_flow=on_flow,
        should_cancel=should_cancel,
    )
    samples_started = time.monotonic()

    def on_sample(done: int, total: int) -> None:
        left = (time.monotonic() - samples_started) * (total - done) / done
        report(flows_done + (FLOWS_DONE - flows_done) * done / total, left)

    chances = run_chances(req, grid, channels, plan, on_sample, should_cancel)
    if chances is not None:
        count = len(flows) * chances.samples
        logger.info("chance of every cell from {} lahars", count)
    logger.info("{} lahars finished; writing artifacts", len(flows))
    summary = write_lahar(
        run_dir, req, grid, channels, plan, flows, prov, dem_name, chances
    )
    for text in summary["warnings"]:
        logger.warning(text)
    return summary
