"""Run execution shared by the background worker and the CLI.

``execute_run`` turns a validated :class:`ScenarioRequest` into a core
:class:`~titan3d.core.scenario.Scenario`, runs it, and writes all artifacts.
``worker_main`` is the child-process entry point that wires progress and
cancellation to SQLite.
"""

import sys
import json
import time
import hashlib
import platform
import traceback
from typing import Any
from pathlib import Path
from collections.abc import Callable

import numpy as np
from loguru import logger

from titan3d.config import Settings, get_settings
from titan3d.version import git_commit, package_version
from titan3d.core.cpu import cpu_limit, resolve_jobs, limit_threads
from titan3d.core.dem import (
    DemError,
    load_domain,
    lonlat_to_xy,
    xy_to_lonlat,
    load_surface_classes,
)
from titan3d.core.grid import Grid, level_count
from titan3d.core.stats import FrameStats
from titan3d.core.export import (
    FrameLoader,
    PhaseLoader,
    viewer_bundle,
    write_geotiff,
    write_json_gz,
    geojson_to_kml,
    inundation_geojson,
)
from titan3d.core.params import (
    Rheology,
    FlowModel,
    FlowParams,
    FluxSource,
    PileSource,
    TwoPhaseParams,
    NativeTitan2DParams,
    Titan2DMethodParams,
    PouliquenForterreParams,
)
from titan3d.core.scenario import (
    Progress,
    Scenario,
    RunResult,
    RunCancelled,
    run_scenario,
)
from titan3d.core.measurements import (
    Measurements,
    DischargePlane,
    MeasuringPoint,
    write_measurements_csv,
)
from titan3d.core.titan2d_method import Titan2DScale
from titan3d.api.schemas.scenario import Engine, ScenarioRequest
from titan3d.api.schemas.scenario_yaml import scenario_to_yaml
from titan3d.api.workers.native_titan2d import run_native, prepare_native


DEFAULT_VIEW_CELLS = 640
INUNDATION_THRESHOLD_M = 0.1
PHASE_FIELDS = (
    "solid_depth",
    "fluid_depth",
    "solid_speed",
    "fluid_speed",
    "solid_fraction",
)


def provenance(req: ScenarioRequest, dem_info: dict[str, Any] | None) -> dict[str, Any]:
    """Versions and inputs that identify how a run was produced."""
    import numba
    import rasterio

    n = req.numerics
    resolved = None
    if req.uses_titan2d_method:
        scale = Titan2DScale.from_release(
            n.length_scale_m, n.height_scale_m, req.released_volume_m3()
        )
        resolved = {
            "profile": f"titan2d-4.2.0-{'adaptive' if n.amr else 'uniform'}-{req.material.rheology.value}",
            "length_m": scale.length,
            "height_m": scale.height,
            "dry_depth_m": scale.dry_depth,
            "gravity_m_s2": 9.8,
        }

    return {
        "titan3d_version": package_version(),
        "git_commit": git_commit(),
        "dem_id": req.dem_id,
        "dem_sha256": (dem_info or {}).get("sha256"),
        "backend": req.numerics.backend.value,
        "model": req.model.value,
        "engine": n.engine.value,
        "titan2d_method": resolved,
        "two_phase": req.material.two_phase.model_dump()
        if req.model == FlowModel.PITMAN_LE
        else None,
        "precision": req.numerics.precision.value,
        "python": platform.python_version(),
        "numpy": np.__version__,
        "numba": numba.__version__,
        "rasterio": rasterio.__version__,
        "platform": platform.platform(),
        "mesh": {
            "type": "titan2d-adaptive",
            "finest_dx_m": n.dx,
            "output": "conservative finest-grid raster",
        }
        if n.amr and req.uses_titan2d_method
        else {
            "type": "adaptive" if req.numerics.amr else "uniform",
            "finest_dx_m": req.numerics.dx,
            "coarsest_dx_m": req.numerics.dx * (2 if req.numerics.amr else 1),
            "levels": 2 if req.numerics.amr else 1,
            "gradient": req.numerics.amr_gradient,
            "buffer_parent_cells": req.numerics.amr_buffer,
            "regrid_every_steps": req.numerics.amr_regrid_every,
            "coarsen_delay": req.numerics.amr_coarsen_delay,
            "output": "conservative finest-grid raster"
            if req.numerics.amr
            else "uniform solver grid",
        },
    }


def run_cpus(req: ScenarioRequest, settings: Settings) -> int:
    """CPUs this run may use.

    Raises:
        ValueError: If the scenario asks for more than this computer allows.
    """
    n = req.numerics
    if n.n_jobs is None and n.engine == Engine.TITAN2D:
        return min(settings.native_titan2d_threads, cpu_limit())
    return resolve_jobs(n.n_jobs)


def build_scenario(
    req: ScenarioRequest, mosaic: Path, material: Path | None = None
) -> Scenario:
    """Cut the domain from the mosaic and place sources in grid coordinates.

    ``material`` is the DEM's prepared material map, needed for ``bed_classes``.

    Raises:
        DemError: If the domain leaves DEM coverage, a source lies outside it, or
            the DEM has no material map although the scenario needs one.
    """
    d = req.domain
    if req.material.bed_classes and material is None:
        raise DemError("The scenario has bed_classes, but there is no material map.")
    grid = load_domain(
        mosaic,
        req.anchor,
        (d.west_km, d.east_km, d.south_km, d.north_km),
        req.numerics.dx,
        reference_terrain=(
            req.model == FlowModel.PITMAN_LE
            and req.material.two_phase.reference_length_m is not None
        )
        or req.uses_titan2d_method,
        adaptive=req.numerics.amr and req.uses_titan2d_method,
    )
    if req.material.bed_classes and material is not None and req.uses_titan2d_method:
        levels = level_count(grid.ny, grid.nx) if req.numerics.amr else 0
        grid.surface_classes = load_surface_classes(material, grid, levels)
    crs = grid.crs or ""

    def place(lon: float, lat: float, what: str) -> tuple[float, float]:
        x, y = lonlat_to_xy(crs, lon, lat)
        if not grid.contains(x, y):
            raise DemError(f"{what} at ({lon:.5f}, {lat:.5f}) lies outside the domain.")
        return x, y

    piles = []
    for k, p in enumerate(req.piles):
        x, y = place(p.lon, p.lat, f"Pile {k + 1}")
        piles.append(
            PileSource(
                x=x,
                y=y,
                height=p.height,
                radius=p.radius,
                solid_fraction=p.solid_fraction,
                shape=p.shape,
                radius_minor=p.radius_minor,
                orientation_deg=p.orientation_deg,
                speed=p.speed,
                direction_deg=p.direction_deg,
            )
        )
    planes = [
        DischargePlane(
            q.name,
            *place(q.a.lon, q.a.lat, f"Line {q.name!r}, end A,"),
            *place(q.b.lon, q.b.lat, f"Line {q.name!r}, end B,"),
        )
        for q in req.measurements.planes
    ]
    points = [
        MeasuringPoint(q.name, *place(q.lon, q.lat, f"Point {q.name!r}"))
        for q in req.measurements.points
    ]
    fluxes = []
    for k, f in enumerate(req.flux_sources):
        x, y = place(f.lon, f.lat, f"Flux source {k + 1}")
        fluxes.append(
            FluxSource(
                x=x,
                y=y,
                radius=f.radius,
                influx=f.influx,
                start=f.start,
                duration=f.duration,
                speed=f.speed,
                direction_deg=f.direction_deg,
                solid_fraction=f.solid_fraction,
                profile=f.profile,
                radius_minor=f.radius_minor,
                orientation_deg=f.orientation_deg,
            )
        )
    m, n = req.material, req.numerics
    native_region = None
    if n.engine == Engine.TITAN2D:
        cx, cy = lonlat_to_xy(crs, *req.anchor)
        native_region = (
            round(cx - d.west_km * 1000, 8),
            round(cy - d.south_km * 1000, 8),
            round(cx + d.east_km * 1000, 8),
            round(cy + d.north_km * 1000, 8),
        )
    params = FlowParams(
        rheology=m.rheology,
        phi_bed_deg=m.phi_bed_deg,
        phi_int_deg=m.phi_int_deg,
        bed_classes=tuple((c.code, c.phi_bed_deg) for c in m.bed_classes),
        mu=m.mu,
        xi=m.xi,
        pouliquen=PouliquenForterreParams(**m.pouliquen_forterre.model_dump()),
        earth_pressure=m.earth_pressure,
        curvature=m.curvature,
        stopping=m.stopping,
        cfl=n.cfl,
        h_dry=n.h_dry,
        precision=n.precision,
        backend=n.backend,
        amr=n.amr,
        amr_gradient=n.amr_gradient,
        amr_buffer=n.amr_buffer,
        amr_regrid_every=n.amr_regrid_every,
        amr_coarsen_delay=n.amr_coarsen_delay,
        model=req.model,
        two_phase=TwoPhaseParams(**m.two_phase.model_dump()),
        titan2d_method=Titan2DMethodParams(n.length_scale_m, n.height_scale_m, n.order),
    )
    return Scenario(
        grid=grid,
        params=params,
        piles=piles,
        flux_sources=fluxes,
        t_end=req.t_end,
        output_every=req.output_every,
        native_titan2d=NativeTitan2DParams(
            n.length_scale_m, n.height_scale_m, n.order, n.cells_across_axis
        )
        if n.engine == Engine.TITAN2D
        else None,
        native_region=native_region,
        measurements=Measurements(tuple(planes), tuple(points)),
    )


def grid_summary(grid: Grid) -> dict[str, Any]:
    """JSON description of a computational grid."""
    w, s, e, n = grid.bounds
    corners = (
        [xy_to_lonlat(grid.crs, x, y) for x, y in ((w, s), (e, n))] if grid.crs else []
    )
    return {
        "nx": grid.nx,
        "ny": grid.ny,
        "dx": grid.dx,
        "x0": grid.x0,
        "y0": grid.y0,
        "crs": grid.crs,
        "bounds": [w, s, e, n],
        "bounds_lonlat": [*corners[0], *corners[1]] if corners else None,
        "zmin": float(np.min(grid.b)),
        "zmax": float(np.max(grid.b)),
    }


def _bundle_meta(run_dir: Path) -> dict[str, Any]:
    return json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))


def build_bundle(run_dir: Path, max_cells: int = DEFAULT_VIEW_CELLS) -> Path:
    """(Re)build the viewer bundle for a finished run at a given detail level."""
    out = run_dir / f"bundle_{max_cells}.json.gz"
    if out.exists():
        return out
    with np.load(run_dir / "maxima.npz") as z:
        h_max = z["h_max"]
    stats = [
        FrameStats(**s)
        for s in json.loads((run_dir / "stats.json").read_text(encoding="utf-8"))
    ]
    meta = _bundle_meta(run_dir)
    load, load_phase = frame_loaders(run_dir)
    data = viewer_bundle(
        load_grid(run_dir),
        load,
        stats,
        h_max,
        meta,
        max_cells,
        load_phase=load_phase
        if meta.get("model") == FlowModel.PITMAN_LE.value
        else None,
    )
    tmp = out.with_suffix(".tmp")
    write_json_gz(tmp, data)
    tmp.replace(out)
    return out


def save_grid(run_dir: Path, grid: Grid) -> None:
    """Save the terrain before the run starts, so its states can be drawn at any time."""
    np.savez_compressed(
        run_dir / "grid.npz",
        b=grid.b.astype(np.float32),
        dx=grid.dx,
        x0=grid.x0,
        y0=grid.y0,
        crs=np.array(grid.crs or ""),
    )


def load_grid(run_dir: Path) -> Grid:
    """Grid written by :func:`save_grid`."""
    with np.load(run_dir / "grid.npz") as z:
        crs = str(z["crs"]) or None
        return Grid(
            b=z["b"], dx=float(z["dx"]), x0=float(z["x0"]), y0=float(z["y0"]), crs=crs
        )


def frame_loaders(run_dir: Path) -> tuple[FrameLoader, PhaseLoader]:
    """Readers of the saved states: depth and speed, and the two-phase fields."""

    def load(k: int) -> tuple[np.ndarray, np.ndarray]:
        with np.load(run_dir / "frames" / f"{k:04d}.npz") as z:
            return z["h"], z["speed"]

    def load_phase(k: int) -> dict[str, np.ndarray]:
        with np.load(run_dir / "frames" / f"{k:04d}.npz") as z:
            return {name: z[name] for name in PHASE_FIELDS}

    return load, load_phase


def frame_map(
    run_dir: Path,
    k: int,
    stats: dict[str, Any],
    model: FlowModel,
    max_cells: int = DEFAULT_VIEW_CELLS,
) -> dict[str, Any]:
    """Viewer bundle with one saved state, also of a run that is not complete."""
    load, load_phase = frame_loaders(run_dir)
    depth, speed = load(k)
    return viewer_bundle(
        load_grid(run_dir),
        lambda _: (depth, speed),
        [FrameStats(**stats)],
        depth,
        {"model": model.value, "frame": k, "t": stats["t"], "partial": True},
        max_cells,
        load_phase=(lambda _: load_phase(k)) if model == FlowModel.PITMAN_LE else None,
    )


def write_artifacts(
    run_dir: Path,
    req: ScenarioRequest,
    scenario: Scenario,
    result: RunResult,
    prov: dict[str, Any],
    dem_name: str,
) -> dict[str, Any]:
    """Write maxima, stats, GeoTIFFs, inundation outline, YAML and bundle."""
    grid = scenario.grid
    np.savez_compressed(
        run_dir / "maxima.npz",
        allow_pickle=False,
        h_max=result.h_max.astype(np.float32),
        u_max=result.u_max.astype(np.float32),
        **{f"max_{name}": a.astype(np.float32) for name, a in result.phase_max.items()},
    )
    stats = [s.to_dict() for s in result.stats]
    (run_dir / "stats.json").write_text(json.dumps(stats), encoding="utf-8")
    (run_dir / "scenario.yaml").write_text(scenario_to_yaml(req), encoding="utf-8")
    native_tags = (
        {
            "TITAN3D_ENGINE": "titan2d-native",
            "TITAN3D_MAXIMA_BASIS": "shared saved states",
        }
        if result.native_titan2d
        else None
    )
    write_geotiff(run_dir / "max_depth.tif", result.h_max, grid, tags=native_tags)
    write_geotiff(run_dir / "max_speed.tif", result.u_max, grid, tags=native_tags)
    for name, a in result.phase_max.items():
        write_geotiff(run_dir / f"max_{name}.tif", a, grid, tags=native_tags)
    if result.phase_max:
        with np.load(result.frames_dir / f"{len(stats) - 1:04d}.npz") as z:
            concentration = np.where(
                z["h"] > scenario.params.h_dry, z["solid_fraction"] * 100, np.nan
            )
            write_geotiff(
                run_dir / "final_solid_fraction.tif", concentration, grid, nodata=np.nan
            )
    if result.measurements:
        write_measurements_csv(run_dir / "measurements.csv", result.measurements)
    fc = inundation_geojson(grid, result.h_max, INUNDATION_THRESHOLD_M)
    fc["properties"] |= {"scenario": req.name, "dem": dem_name}
    if result.native_titan2d:
        fc["properties"] |= {
            "engine": "titan2d-native",
            "maxima_basis": "shared saved states",
        }
    (run_dir / "inundation.geojson").write_text(json.dumps(fc), encoding="utf-8")
    (run_dir / "inundation.kml").write_text(
        geojson_to_kml(fc, req.name), encoding="utf-8"
    )

    ref = scenario.reference_point
    sources = [
        {
            "kind": "pile",
            "x": p.x,
            "y": p.y,
            "height": p.height,
            "radius": p.radius,
            "shape": p.shape.value,
            "radius_minor": p.radius_minor,
            "orientation_deg": p.orientation_deg,
            "speed": p.speed,
            "direction_deg": p.direction_deg,
            "lon": q.lon,
            "lat": q.lat,
            "solid_fraction": p.solid_fraction,
        }
        for p, q in zip(scenario.piles, req.piles, strict=True)
    ] + [
        {
            "kind": "flux",
            "x": f.x,
            "y": f.y,
            "radius": f.radius,
            "radius_minor": f.radius_minor,
            "orientation_deg": f.orientation_deg,
            "speed": f.speed,
            "direction_deg": f.direction_deg,
            "influx": f.influx,
            "start": f.start,
            "duration": f.duration,
            "profile": f.profile.value,
            "lon": q.lon,
            "lat": q.lat,
            "solid_fraction": f.solid_fraction,
        }
        for f, q in zip(scenario.flux_sources, req.flux_sources, strict=True)
    ]
    last = result.stats[-1]
    meta = {
        "title": req.name,
        "model": req.model.value,
        "phase_diagnostics": result.phase_diagnostics,
        "titan2d_method": result.titan2d_method,
        "native_titan2d": result.native_titan2d,
        "two_phase": req.material.two_phase.model_dump()
        if req.model == FlowModel.PITMAN_LE
        else None,
        "dem": dem_name,
        "rheology": req.material.rheology.value,
        "phi_bed": req.material.phi_bed_deg,
        "phi_int": req.material.phi_int_deg,
        "bed_classes": [c.model_dump() for c in req.material.bed_classes],
        "mu": req.material.mu,
        "xi": req.material.xi,
        "pouliquen_forterre": req.material.pouliquen_forterre.model_dump()
        if req.material.rheology == Rheology.POULIQUEN_FORTERRE
        else None,
        "measurements": result.measurements,
        "pressure": req.material.earth_pressure.value,
        "curvature": req.material.curvature,
        "every": req.output_every,
        "t_end": req.t_end,
        "volume_m3": last.released_m3,
        "sources": sources,
        "ref": {"x": ref[0], "y": ref[1]},
        "grid_dx": grid.dx,
        "grid_shape": [grid.ny, grid.nx],
        "steps": last.steps,
        "wall_time_s": round(result.wall_time_s, 1),
        "provenance": prov,
    }
    (run_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    build_bundle(run_dir, DEFAULT_VIEW_CELLS)
    summary = {
        "frames": len(result.stats),
        "steps": last.steps,
        "wall_time_s": result.wall_time_s,
        "hmax": max(s.hmax for s in result.stats)
        if result.native_titan2d
        else float(np.max(result.h_max)),
        "umax": max(s.umax for s in result.stats)
        if result.native_titan2d
        else float(np.max(result.u_max)),
        "runout": max(s.runout for s in result.stats),
        "inundated_km2": fc["properties"]["area_km2"],
        "vol_in_domain": last.vol,
        "vol_out": last.vol_out,
        "released_m3": last.released_m3,
        "backend": str(result.backend),
        "model": req.model.value,
        "phase": last.phase,
        "phase_mass_error": result.phase_mass_error,
        "phase_diagnostics": result.phase_diagnostics,
        "titan2d_method": result.titan2d_method,
        "native_titan2d": result.native_titan2d,
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary


def execute_run(
    req: ScenarioRequest,
    mosaic: Path,
    run_dir: Path,
    dem_info: dict[str, Any] | None = None,
    dem_name: str = "",
    on_started: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
    on_progress: Callable[[Progress], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    settings: Settings | None = None,
    material: Path | None = None,
) -> dict[str, Any]:
    """Build, run and export one scenario.

    Args:
        req: Validated scenario.
        mosaic: Stitched DEM GeoTIFF.
        run_dir: Output directory.
        dem_info: Mosaic metadata (for provenance).
        dem_name: Display name of the DEM.
        on_started: Called with ``(provenance, grid_summary)`` once the grid exists.
        on_progress: Progress callback.
        should_cancel: Cancellation poll.
        settings: Settings of the original engine (default: the process settings).
        material: Material map from ``prepare_material``, used with ``bed_classes``.

    Returns:
        Run summary.
    """
    settings = settings or get_settings()
    n_jobs = run_cpus(req, settings)
    run_dir.mkdir(parents=True, exist_ok=True)
    prov = provenance(req, dem_info) | {"n_jobs": n_jobs}
    if req.uses_titan2d_method and not prov["dem_sha256"]:
        with mosaic.open("rb") as dem_file:
            prov["dem_sha256"] = hashlib.file_digest(dem_file, "sha256").hexdigest()
    scenario = build_scenario(req, mosaic, material)
    if req.material.bed_classes and material is not None:
        with material.open("rb") as file:
            prov["material_sha256"] = hashlib.file_digest(file, "sha256").hexdigest()
    if req.numerics.engine == Engine.TITAN2D_METHOD:
        terrain = scenario.grid.reference_terrain
        prov["terrain_geometry"] = {
            "method": "native GIS Horn derivatives"
            if terrain is not None
            else "resampled finite differences",
            "resolution_m": terrain.resolution_m
            if terrain is not None
            else scenario.grid.dx,
        }
    save_grid(run_dir, scenario.grid)
    g = grid_summary(scenario.grid)
    logger.info(
        "grid {}×{} @ {} m ({}) — {} piles, {} flux sources, t_end {} s, {} CPUs",
        g["ny"],
        g["nx"],
        g["dx"],
        g["crs"],
        len(scenario.piles),
        len(scenario.flux_sources),
        req.t_end,
        n_jobs,
    )
    if scenario.native_titan2d is not None:
        command, native = prepare_native(
            scenario, mosaic, run_dir, settings, n_jobs, material
        )
        prov.update(
            {
                "backend": "titan2d-native",
                "dem_sha256": native["dem_sha256"],
                "native_titan2d": native,
                "precision": "float64",
                "mesh": {
                    "type": "native-multilevel-adaptive",
                    "output": "conservative saved-state raster",
                    "output_dx_m": scenario.grid.dx,
                },
            }
        )
        if on_started is not None:
            on_started(prov, g)
        result = run_native(
            scenario, run_dir, command, native, on_progress, should_cancel
        )
    else:
        if on_started is not None:
            on_started(prov, g)
        with limit_threads(n_jobs):
            result = run_scenario(scenario, run_dir, on_progress, should_cancel)
    if result.titan2d_method is not None:
        prov["titan2d_method"] = result.titan2d_method
    logger.info("solver finished in {:.1f} s; writing artifacts", result.wall_time_s)
    return write_artifacts(run_dir, req, scenario, result, prov, dem_name)


def worker_main(
    job_id: str,
    settings: Settings,
) -> None:
    """Child-process entry point: run one job using its own database engine."""
    from titan3d.logging import setup_logging
    from titan3d.db.database import Database
    from titan3d.db.repositories import DemRepository, JobRepository

    run_dir = settings.runs_dir / job_id
    run_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(settings.log_level, run_dir / "run.log")
    database = Database(settings)
    jobs, dems = JobRepository(database), DemRepository(database)
    job = jobs.get(job_id)
    if job is None:
        logger.error("job {} not found", job_id)
        database.dispose()
        return
    import os

    jobs.set_pid(job_id, os.getpid())
    last_cancel_check = 0.0
    cancelled = False

    def should_cancel() -> bool:
        nonlocal last_cancel_check, cancelled
        now = time.monotonic()
        if now - last_cancel_check >= 1.0:
            last_cancel_check = now
            cancelled = jobs.cancel_requested(job_id)
        return cancelled

    frames_logged = 0

    def on_progress(p: Progress) -> None:
        nonlocal frames_logged
        values: dict[str, Any] = {
            "sim_t": p.sim_t,
            "steps": p.steps,
            "frames": p.frames,
            "elapsed_s": p.elapsed_s,
            "eta_s": p.eta_s,
        }
        if p.latest is not None:
            s = p.latest
            values |= {
                "hmax": s.hmax,
                "umax": s.umax,
                "runout": s.runout,
                "area": s.area,
                "vol_in_domain": s.vol,
                "vol_out": s.vol_out,
                "released_m3": s.released_m3,
            }
            if p.frames > frames_logged:
                jobs.add_frame(job_id, p.frames - 1, s.to_dict())
                frames_logged = p.frames
        jobs.update_progress(job_id, values)

    try:
        dem = dems.get(job.dem_id)
        if dem is None or dem.status != "ready" or not dem.mosaic_path:
            raise DemError(f"DEM '{job.dem_id}' is not ready.")
        req = ScenarioRequest.model_validate(job.scenario)
        logger.info("job {} started: {}", job_id, req.name)
        summary = execute_run(
            req,
            settings.resolve_path(dem.mosaic_path),
            run_dir,
            dem_info=dem.info,
            dem_name=dem.name,
            on_started=lambda prov, grid: jobs.set_started(job_id, prov, grid),
            on_progress=on_progress,
            should_cancel=should_cancel,
            settings=settings,
            material=settings.dems_dir / job.dem_id / "material.tif"
            if req.material.bed_classes
            else None,
        )
        jobs.update_progress(
            job_id,
            {
                "sim_t": req.t_end,
                "frames": summary["frames"],
                "steps": summary["steps"],
                "eta_s": 0.0,
            },
        )
        jobs.finish(job_id, "completed")
        logger.info("job {} completed", job_id)
    except RunCancelled:
        jobs.finish(job_id, "cancelled")
        logger.warning("job {} cancelled", job_id)
    except Exception as exc:  # noqa: BLE001 - every failure must be recorded
        logger.error("job {} failed: {}\n{}", job_id, exc, traceback.format_exc())
        jobs.finish(job_id, "failed", f"{type(exc).__name__}: {exc}")
        sys.exit(1)
    finally:
        database.dispose()
