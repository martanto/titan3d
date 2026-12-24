"""Opt-in execution of the official Titan2D 4.2.0 portable binary in Docker."""

import json
import math
import time
import shutil
import hashlib
import subprocess
from typing import Any
from pathlib import Path
from functools import lru_cache
from dataclasses import replace
from collections.abc import Callable, Iterable

import numpy as np
import rasterio
from loguru import logger
from rasterio.windows import Window

from titan3d.config import Settings
from titan3d.core.dem import DemError, utm_crs_for, lonlat_to_xy
from titan3d.core.stats import WET_THRESHOLD, FrameStats
from titan3d.core.params import (
    Rheology,
    FlowModel,
    PileShape,
    FloatArray,
    FluxSource,
    PileSource,
    StoppingRule,
    ellipse_extent,
)
from titan3d.core.numerics import velocity
from titan3d.core.scenario import Progress, Scenario, RunResult, RunCancelled
from titan3d.core.measurements import Recorder
from titan3d.core.native_output import (
    NativeFrame,
    NativePhaseFrame,
    frame_identity,
    completed_grids,
)
from titan3d.core.titan2d_method import Titan2DScale
from titan3d.api.schemas.scenario import ScenarioRequest


ARCHIVE_SHA256 = "4d173502994dc745eaa9392f1e914175fd4a7f0b8b01c3e3fa1ad677e167befc"
ARCHIVE_URL = (
    "https://github.com/TITAN2D/titan2d/releases/download/v4.2.0/"
    "titan2d-v4.2.0-Linux-64bit.tar.gz"
)
"""Official release the runtime package is built from."""

PACKAGE = "titan2d-runtime-4.2.0-r1"
PACKAGE_URL = (
    f"https://github.com/martanto/titan3d/releases/download/{PACKAGE}/{PACKAGE}.tar.gz"
)
PACKAGE_SHA256 = "290d86222e2be7212605f516eb1dbfa56b312f8fd92f2adc6a62f24763a82e54"
ROOT = "titan2d-v4.2.0"
MARKER = f"{ROOT}/titan3d-package.sha256"
"""Written last by setup, so it exists only for a complete extraction."""

BINARY = f"{ROOT}/bin/titan"
BINARY_SHA256 = "d7c355954f03128b0e033a9a33b6ca9a3c5eaffb8d84bb82aa87bbdf75c79784"
LABEL = "titan3d.native-run"
MAX_STEPS = 10_000_000
"""Titan2D needs a limit; 150 s of two-phase flow takes about 45,000 steps."""

PLATFORM = "linux/amd64"


def file_sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def container_name(run_dir: Path) -> str:
    return (
        "titan3d-native-"
        + hashlib.sha256(str(run_dir.resolve()).encode()).hexdigest()[:24]
    )


def cleanup_native_container(run_dir: Path) -> None:
    """Remove only the container associated with this exact local run directory."""
    if not (run_dir / "native-manifest.json").is_file():
        return
    name = container_name(run_dir)
    try:
        info = subprocess.run(
            [
                "docker",
                "inspect",
                "--type",
                "container",
                "--format",
                f'{{{{ index .Config.Labels "{LABEL}" }}}}',
                name,
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if info.returncode == 0 and info.stdout.strip() == name:
            subprocess.run(
                ["docker", "rm", "-f", name],
                capture_output=True,
                timeout=15,
                check=True,
            )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("native container cleanup for {} failed: {}", name, exc)


@lru_cache(maxsize=16)
def _native_dem_bounds(
    mosaic: Path, crs: str | None, modified: int, size: int
) -> tuple[float, float, float, float]:
    """Inspect the original GIS raster once per file revision, without warping it."""
    with rasterio.open(mosaic) as src:
        tr = src.transform
        if (
            src.crs is None
            or src.crs.to_string() != crs
            or src.count != 1
            or tr.a <= 0
            or tr.e >= 0
            or tr.b != 0
            or tr.d != 0
            or not math.isclose(tr.a, -tr.e, rel_tol=1e-9)
        ):
            raise DemError(
                "Native Titan2D requires a north-up square-pixel GeoTIFF in the release's local UTM CRS"
            )
        for _, window in src.block_windows(1):
            bed = src.read(1, window=window, masked=True)
            if (
                np.ma.getmaskarray(bed).any()
                or not np.isfinite(bed.data).all()
                or np.any(bed.data < -1000)
            ):
                raise DemError(
                    "Native Titan2D DEM must contain finite valid elevations throughout"
                )
        return src.bounds.left, src.bounds.bottom, src.bounds.right, src.bounds.top


def _validate_native_region(
    mosaic: Path,
    crs: str | None,
    output_bounds: tuple[float, float, float, float],
    region: tuple[float, float, float, float],
    sources: Iterable[tuple[float, float, float, float]],
    measured: Iterable[tuple[float, float]] = (),
) -> tuple[float, float, float, float] | None:
    stat = mosaic.stat()
    bounds = _native_dem_bounds(mosaic, crs, stat.st_mtime_ns, stat.st_size)
    w, s, e, n = region
    tolerance = 1e-6
    if (
        w < bounds[0] - tolerance
        or s < bounds[1] - tolerance
        or e > bounds[2] + tolerance
        or n > bounds[3] + tolerance
    ):
        raise DemError(
            "Native Titan2D simulation region must lie fully inside the original DEM"
        )
    # Upstream createfunky removes 0.098 of each GIS region width on both sides.
    mx, my = 0.098 * (e - w), 0.098 * (n - s)
    ow, os, oe, on = output_bounds
    if ow > w + mx or os > s + my or oe < e - mx or on < n - my:
        raise DemError(
            "Native output raster does not cover the preprocessor's interior; adjust output spacing"
        )
    for x, y, half_width, half_height in sources:
        if not (
            w + mx <= x - half_width
            and x + half_width <= e - mx
            and s + my <= y - half_height
            and y + half_height <= n - my
        ):
            raise DemError(
                "Native Titan2D piles and vents must fit inside the original preprocessor's interior mesh; enlarge the domain"
            )
    for x, y in measured:
        if not (w + mx <= x <= e - mx and s + my <= y <= n - my):
            raise DemError(
                "Measuring points and lines must lie inside the original preprocessor's interior mesh; enlarge the domain"
            )
    if np.allclose(region, bounds, rtol=0, atol=tolerance):
        return None
    return region


def native_dem_region(
    mosaic: Path, scenario: Scenario
) -> tuple[float, float, float, float] | None:
    """Keep the actual native GIS raster; region limits select a subdomain."""
    grid = scenario.grid
    return _validate_native_region(
        mosaic,
        grid.crs,
        grid.bounds,
        scenario.native_region or grid.bounds,
        (
            (s.x, s.y, *ellipse_extent(s.radius, s.radius_minor, s.orientation_deg))
            for s in [*scenario.piles, *scenario.flux_sources]
        ),
        scenario.measurements.locations,
    )


def native_request_region(
    mosaic: Path, req: ScenarioRequest
) -> tuple[float, float, float, float] | None:
    """Preflight native terrain and interior mesh without allocating the output grid.

    The grid edges follow load_domain's rounding and ScenarioRequest.grid_shape.
    The full warp is still checked when the simulation is submitted.
    """
    crs = utm_crs_for(*req.anchor)
    cx, cy = lonlat_to_xy(crs, *req.anchor)
    d, dx = req.domain, req.numerics.dx
    west, south = cx - d.west_km * 1000, cy - d.south_km * 1000
    region = (
        round(west, 8),
        round(south, 8),
        round(cx + d.east_km * 1000, 8),
        round(cy + d.north_km * 1000, 8),
    )
    ow, os = round(west / dx) * dx, round(south / dx) * dx
    ny, nx = req.grid_shape()
    output_bounds = (ow, os, ow + nx * dx, os + ny * dx)
    sources = (
        (
            *lonlat_to_xy(crs, s.lon, s.lat),
            *ellipse_extent(s.radius, s.radius_minor, s.orientation_deg),
        )
        for s in [*req.piles, *req.flux_sources]
    )
    m = req.measurements
    places = [*(q for p in m.planes for q in (p.a, p.b)), *m.points]
    measured = [lonlat_to_xy(crs, q.lon, q.lat) for q in places]
    return _validate_native_region(
        mosaic, crs, output_bounds, region, sources, measured
    )


def write_material_map(material: Path, scenario: Scenario, folder: Path) -> list[str]:
    """Write the material map as GRASS files; return the Docker options to mount them.

    Titan2D reads material maps from GRASS only. With GeoTIFF terrain its GRASS
    database is empty, which leaves ``/<part>/<terrain>_Mat`` as their location.
    It needs classes numbered from 1 without gaps and stops on pixels without one,
    so those form a last class with the general angle.
    """
    codes = [code for code, _ in scenario.params.bed_classes]
    table = np.full(256, len(codes) + 1, dtype=np.uint8)
    table[codes] = np.arange(1, len(codes) + 1)
    folder.mkdir()
    with rasterio.open(material) as src, open(folder / "cell", "wb") as cell:
        b, t = src.bounds, src.transform
        for row in range(0, src.height, 512):
            stop = min(row + 512, src.height)
            window = Window.from_slices((row, stop), (0, src.width))
            cell.write(table[src.read(1, window=window)].tobytes())
        header = {
            "proj": 0,
            "zone": 0,
            "north": b.top,
            "south": b.bottom,
            "east": b.right,
            "west": b.left,
            "cols": src.width,
            "rows": src.height,
            "e-w resol": t.a,
            "n-s resol": -t.e,
            "format": 0,
            "compressed": 0,
        }
    names = [f"{k}:Mat{k}" for k in range(1, len(codes) + 2)]
    cats = [f"# {len(names)} categories", "", "", "0.00 0.00 0.00 0.00", *names]
    for part, lines in (
        ("cellhd", [f"{k + ':':<12}{v!r}" for k, v in header.items()]),
        ("cats", cats),
    ):
        (folder / part).write_bytes(("\n".join(lines) + "\n").encode())
    mounts = []
    for part in ("cellhd", "cats", "cell"):
        source = (folder / part).resolve()
        target = f"/{part}/dem/terrain.tif_Mat"
        mounts += ["--mount", f"type=bind,source={source},target={target},readonly"]
    return mounts


def native_input(
    scenario: Scenario, region: tuple[float, float, float, float] | None
) -> str:
    """Generate a trusted Python 2 input from finite, validated scenario fields."""
    settings = scenario.native_titan2d
    if settings is None:
        raise ValueError("Missing native Titan2D configuration")
    gis = 'sim.setGIS(gis_format="GDAL", gis_map="/dem/terrain.tif"'
    if region is not None:
        gis += f", region_limits={tuple(round(x, 8) for x in region)!r}"
    scale = f"sim.setScale(length_scale={settings.length_m!r}, gravity_scale=9.8"
    if settings.height_m is not None:
        scale += f", height_scale={settings.height_m!r}"
    p = scenario.params
    if p.stopping == StoppingRule.STATIC_FRICTION:
        raise ValueError("The original Titan2D has no static friction")
    two_phase = p.model == FlowModel.PITMAN_LE
    if two_phase:
        material = (
            f'model="TwoPhases-Pitman-Le", int_frict={p.phi_int_deg!r}, '
            f"bed_frict={p.phi_bed_deg!r}"
        )
    elif p.rheology == Rheology.POULIQUEN_FORTERRE:
        f = p.pouliquen
        material = (
            f'model="Pouliquen-Forterre", phi1={f.phi1_deg!r}, phi2={f.phi2_deg!r}, '
            f"phi3={f.phi3_deg!r}, Beta={f.beta!r}, L_material={f.length_m!r}"
        )
    elif p.rheology == Rheology.VOELLMY:
        material = f'model="Voellmy-Salm", mu={p.mu!r}, xi={p.xi!r}'
    else:
        bed = repr(p.phi_bed_deg)
        if p.bed_classes:
            angles = [angle for _, angle in p.bed_classes] + [p.phi_bed_deg]
            classes = {f"Mat{k}": angle for k, angle in enumerate(angles, 1)}
            bed = f"{classes!r}, use_gis_matmap=True"
        material = f'model="Coulomb", int_frict={p.phi_int_deg!r}, bed_frict={bed}'
        if p.stopping == StoppingRule.DRAG_BASED:
            material += ', stopping_criteria="DragBased"'
    lines = [
        "sim = TitanSimulation(overwrite_output=True)",
        gis + ")",
        scale + ")",
        f'sim.setNumProp(AMR=True, number_of_cells_across_axis={settings.cells_across_axis}, order="{settings.order.capitalize()}")',
        f"sim.setMatModel({material})",
    ]

    def geometry(s: PileSource | FluxSource) -> str:
        # Titan2D measures angles counter-clockwise from east, not from north.
        minor = s.radius if s.radius_minor is None else s.radius_minor
        orientation = (90.0 - s.orientation_deg) % 360.0
        direction = (90.0 - s.direction_deg) % 360.0
        return (
            f"center=[{s.x:.8f}, {s.y:.8f}], radii=[{s.radius!r}, {minor!r}], "
            f"orientation={orientation!r}, Vmagnitude={s.speed!r}, Vdirection={direction!r}"
        )

    for pile in scenario.piles:
        shape = "Cylinder" if pile.shape == PileShape.CYLINDER else "Paraboloid"
        fraction = f", vol_fract={pile.solid_fraction!r}" if two_phase else ""
        lines.append(
            f'sim.addPile(pile_type="{shape}", height={pile.height!r}, {geometry(pile)}{fraction})'
        )
    for vent in scenario.flux_sources:
        lines.append(
            f"sim.addFluxSource(influx={vent.influx!r}, start_time={vent.start!r}, end_time={vent.end!r}, {geometry(vent)})"
        )
    lines += [
        f"sim.setTimeProps(max_iter={MAX_STEPS}, max_time={scenario.t_end!r})",
        # Only restart files hold the depth of each phase; the run deletes them.
        f"sim.setRestartOutput(enabled=True, dtime={scenario.output_every!r}, diter=None, "
        'keep_all=True, keep_redundant_data=False, output_prefix="restart")'
        if two_phase
        else "sim.setRestartOutput(enabled=False)",
        f'sim.setTimeSeriesOutput(vizoutput="xdmf", dtime={scenario.output_every!r})',
        "sim.run()",
    ]
    return "\n".join(lines) + "\n"


def docker_state() -> str:
    """Docker availability: ready, missing, stopped, denied or windows (wrong mode)."""
    if shutil.which("docker") is None:
        return "missing"
    try:
        info = subprocess.run(
            ["docker", "info", "--format", "{{.OSType}}"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return "stopped"
    os_type = info.stdout.strip()
    if info.returncode != 0 or not os_type:
        return "denied" if "permission denied" in info.stderr.lower() else "stopped"
    return "ready" if os_type == "linux" else "windows"


def docker_version() -> str | None:
    """Version of the running Docker engine, or ``None`` if it does not answer."""
    return _docker_text(["version", "--format", "{{.Server.Version}}"])


def running_native_containers() -> int:
    """Number of Titan2D runs that Docker is executing now."""
    names = _docker_text(["ps", "--quiet", "--filter", f"label={LABEL}"])
    return len(names.split()) if names else 0


def _docker_text(arguments: list[str]) -> str | None:
    try:
        result = subprocess.run(
            ["docker", *arguments], capture_output=True, text=True, timeout=15
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None if result.returncode == 0 else None


DOCKER_PROBLEMS = {
    "missing": "Docker is not installed; run `titan3d titan2d setup`",
    "stopped": "Docker is not running; start it or run `titan3d titan2d setup`",
    "denied": "This user may not access Docker; run `sudo usermod -aG docker $USER`, then log in again",
    "windows": "Docker is in Windows container mode; run `docker desktop engine use linux`",
}


def native_image_id(image: str) -> str | None:
    """Immutable ID of the local runtime image, or ``None`` if it is not present."""
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", image, "--format", "{{.Id}}"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None if result.returncode == 0 else None


def toolchain_ready(toolchain: Path) -> bool:
    """Whether a complete, unmodified runtime package is installed."""
    binary, marker = toolchain / BINARY, toolchain / MARKER
    try:
        installed = marker.read_text(encoding="utf-8").strip()
        return installed == PACKAGE_SHA256 and file_sha256(binary) == BINARY_SHA256
    except OSError:
        return False


def verify_native_installation(toolchain: Path, image: str) -> str:
    """Verify the Titan2D files, Docker engine and runtime image; return the image ID."""
    if not toolchain_ready(toolchain):
        raise ValueError(
            f"Titan2D 4.2.0 is not installed in {toolchain}; run `titan3d titan2d setup`"
        )
    state = docker_state()
    if state != "ready":
        raise ValueError(DOCKER_PROBLEMS[state])
    image_id = native_image_id(image)
    if image_id is None:
        raise ValueError(
            f"Titan2D runtime image {image} is not available; run `titan3d titan2d setup`"
        )
    return image_id


@lru_cache(maxsize=8)
def _native_runtime_problem(toolchain: Path, image: str, interval: int) -> str | None:
    # Short-lived readiness probe; do not hash the portable archive on every keystroke.
    try:
        verify_native_installation(toolchain, image)
    except (ValueError, OSError) as exc:
        return str(exc)
    return None


def native_runtime_problem(settings: Settings, *, refresh: bool = False) -> str | None:
    if refresh:
        _native_runtime_problem.cache_clear()
    return _native_runtime_problem(
        settings.titan2d_toolchain,
        settings.native_titan2d_image,
        int(time.monotonic() // 15),
    )


def prepare_native(
    scenario: Scenario,
    mosaic: Path,
    run_dir: Path,
    settings: Settings,
    threads: int,
    material: Path | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """Validate the pinned installation and preserve the resolved runtime/input."""
    image_id = verify_native_installation(
        settings.titan2d_toolchain, settings.native_titan2d_image
    )
    toolchain = settings.titan2d_toolchain
    region = native_dem_region(mosaic, scenario)
    case = run_dir / "native"
    case.mkdir(exist_ok=False)
    script = native_input(scenario, region)
    (case / "input.py").write_text(script, encoding="utf-8")
    (run_dir / "native-input.py").write_text(script, encoding="utf-8")
    mounts = []
    if scenario.params.bed_classes:
        if material is None:
            raise ValueError("Bed classes need a material map")
        mounts = write_material_map(material, scenario, run_dir / "native-material")
    name = container_name(run_dir)
    config = scenario.native_titan2d
    assert config is not None
    scale = Titan2DScale.from_release(
        config.length_m,
        config.height_m,
        sum(s.volume for s in [*scenario.piles, *scenario.flux_sources]),
    )
    manifest: dict[str, Any] = {
        "engine": "titan2d-native",
        "version": "4.2.0",
        "archive_sha256": ARCHIVE_SHA256,
        "package_sha256": PACKAGE_SHA256,
        "binary_sha256": BINARY_SHA256,
        "image_id": image_id,
        "dem_sha256": file_sha256(mosaic),
        "input_sha256": file_sha256(case / "input.py"),
        "threads": threads,
        "container": name,
        "cells_across_axis": config.cells_across_axis,
        "length_m": scale.length,
        "height_m": scale.height,
        "dry_depth_m": scale.dry_depth,
        "gravity_m_s2": 9.8,
        "order": config.order.capitalize(),
        "model": scenario.params.model.value,
        "amr": True,
        "region_limits": region,
        "requested_region_m": scenario.native_region or scenario.grid.bounds,
        "output_spacing_m": scenario.grid.dx,
        "maxima_basis": "shared saved states",
        "outflow_measured": False,
    }
    (run_dir / "native-manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    command = [
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--platform",
        PLATFORM,
        "--network=none",
        "--name",
        name,
        "--label",
        f"{LABEL}={name}",
        "--mount",
        f"type=bind,source={case.resolve()},target=/case",
        "--mount",
        f"type=bind,source={toolchain},target=/work/toolchain,readonly",
        "--mount",
        f"type=bind,source={mosaic.resolve()},target=/dem/terrain.tif,readonly",
        *mounts,
        "-w",
        "/case",
        image_id,
        f"/work/toolchain/{BINARY}",
        "-nt",
        str(threads),
        "input.py",
    ]
    return command, manifest


PHASE_MAXIMA = ("solid_depth", "fluid_depth", "solid_speed", "fluid_speed")


def _snapshot_finished(folder: Path, step: int) -> bool:
    """Whether Titan2D has moved on from this restart file.

    The first one is still being written when its XDMF entry appears, and reading
    it at that moment makes Titan2D's own write fail and the run crash.
    """
    later = (p.stem.rpartition("_i")[2] for p in folder.glob("snapshot_*_i*.h5"))
    return any(number.isdigit() and int(number) > step for number in later)


def _delete_snapshots(folder: Path, step: int) -> None:
    """Delete imported restart files up to ``step``; a long run writes many gigabytes."""
    for path in folder.glob("snapshot_*_i*"):
        number = path.stem.rpartition("_i")[2]
        if number.isdigit() and int(number) <= step:
            try:
                path.unlink()
            except OSError as exc:
                logger.debug("cannot delete {} yet: {}", path.name, exc)


def _delete_mesh_files(folder: Path) -> bool:
    """Delete Titan2D's mesh files, about 2 GB for a long two-phase run."""
    shutil.rmtree(folder, ignore_errors=True)
    if folder.exists():
        logger.warning("could not delete all Titan2D mesh files in {}", folder)
    return not folder.exists()


def _exit_message(code: int) -> str:
    if code == 139:
        return (
            "Original Titan2D crashed (segmentation fault); see native.log. "
            "It sometimes crashes at the start: try the same run again"
        )
    return f"Original Titan2D exited with code {code}; see native.log"


def run_native(
    scenario: Scenario,
    run_dir: Path,
    command: list[str],
    manifest: dict[str, Any],
    on_progress: Callable[[Progress], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> RunResult:
    """Stream completed native frames, preserve raw files, and import saved maxima."""
    case = run_dir / "native"
    xmf = case / "vizout_xdmf_p0000.xmf"
    frames_dir = run_dir / "frames"
    frames_dir.mkdir(exist_ok=False)
    grid = scenario.grid
    h_max = np.zeros_like(grid.b, dtype=np.float64)
    u_max = np.zeros_like(h_max)
    stats: list[FrameStats] = []
    initial = 0.0
    smallest, largest = math.inf, 0.0
    cursor = 0
    two_phase = scenario.params.model == FlowModel.PITMAN_LE
    phases = scenario.params.two_phase
    phase_released = (0.0, 0.0)
    phase_max: dict[str, FloatArray] = {}
    recorder = Recorder(scenario.measurements)
    dry = float(manifest["dry_depth_m"])
    times = [
        min(k * scenario.output_every, scenario.t_end) for k in range(scenario.n_frames)
    ]
    start = time.perf_counter()

    def cancelled() -> None:
        if should_cancel is not None and should_cancel():
            raise RunCancelled

    def consume(ended: bool = False) -> None:
        nonlocal cursor, initial, smallest, largest, phase_released
        for element in completed_grids(xmf)[cursor:]:
            cancelled()
            stamp, step = frame_identity(element)
            if len(stats) == len(times):
                cursor += 1
                continue
            expected = times[len(stats)]
            # XDMF uses six significant figures; additional iteration-triggered outputs are retained raw.
            if not math.isclose(
                stamp, float(f"{expected:.6g}"), rel_tol=0, abs_tol=1e-6
            ):
                if stamp > expected + max(1e-6, abs(expected) * 5e-6):
                    raise ValueError(
                        f"Native Titan2D is missing the scheduled output at {expected:g} s"
                    )
                cursor += 1
                continue
            phase_frame = None
            if two_phase:
                if not ended and not _snapshot_finished(case / "restart", step):
                    return
                snapshot = case / "restart" / f"snapshot_p0000_i{step:08d}.h5"
                phase_frame = NativePhaseFrame.read(snapshot)
                frame = phase_frame.mixture(dry)
            else:
                frame = NativeFrame.read(element, case)
            if not stats:
                initial = frame.volume
                if initial <= 0 and scenario.piles:
                    raise ValueError("Native Titan2D released no material")
                if phase_frame is not None:
                    phase_released = phase_frame.volumes()
            # Titan2D does not record vent supply, so this part is analytic.
            released = initial + sum(
                f.released(expected) for f in scenario.flux_sources
            )
            st = frame.stats(expected, step, scenario.reference_point, released, dry)
            fields: dict[str, FloatArray] = {}
            if phase_frame is None:
                h, hu, hv, speed = frame.raster(grid, dry)
                fields = {"hu": hu, "hv": hv}
            else:
                state = phase_frame.raster(grid)
                mixture = state.mixture(dry)
                h = mixture.h
                speed = velocity(h, np.hypot(mixture.hu, mixture.hv), dry)
                fields = state.fields(dry)
                for name in PHASE_MAXIMA:
                    phase_max[name] = np.maximum(phase_max.get(name, 0.0), fields[name])
                st = replace(
                    st,
                    phase=phase_frame.phase_stats(
                        phase_released, (phases.rho_s, phases.rho_f), dry
                    ),
                )
            recorder.record(
                expected, frame.bounds, frame.depth, frame.hu, frame.hv, dry
            )
            np.maximum(h_max, h, out=h_max)
            np.maximum(u_max, speed, out=u_max)
            sizes = np.sqrt(frame.area[frame.depth > WET_THRESHOLD])
            if sizes.size:
                smallest = min(smallest, float(np.min(sizes)))
                largest = max(largest, float(np.max(sizes)))
            np.savez_compressed(
                frames_dir / f"{len(stats):04d}.npz",
                allow_pickle=False,
                h=h.astype(np.float32),
                speed=speed.astype(np.float32),
                **{name: a.astype(np.float32) for name, a in fields.items()},
            )
            stats.append(st)
            cursor += 1
            if two_phase:
                _delete_snapshots(case / "restart", step)
            if on_progress is not None:
                elapsed = time.perf_counter() - start
                eta = (
                    elapsed / expected * (scenario.t_end - expected)
                    if expected > 0
                    else None
                )
                on_progress(
                    Progress(
                        expected, scenario.t_end, step, elapsed, eta, len(stats), st
                    )
                )

    cancelled()
    try:
        with (run_dir / "native.log").open("wb") as log:
            process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            try:
                while process.poll() is None:
                    cancelled()
                    try:
                        consume()
                    except (OSError, PermissionError):
                        # Docker may still be closing the newest HDF file.
                        pass
                    time.sleep(0.5)
                if process.returncode != 0:
                    raise RuntimeError(_exit_message(process.returncode))
                consume(ended=True)
            finally:
                if process.poll() is None:
                    cleanup_native_container(run_dir)
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
    finally:
        cleanup_native_container(run_dir)
    if len(stats) != len(times):
        raise ValueError(
            f"Original Titan2D completed only {len(stats)} of {len(times)} requested outputs; see native.log"
        )
    # Only now: a failed run keeps everything for diagnosis.
    deleted = two_phase and _delete_mesh_files(case / "vizout")
    manifest.update(
        {
            "mesh_files_deleted": deleted,
            "native_min_wet_cell_m": smallest if math.isfinite(smallest) else None,
            "native_max_wet_cell_m": largest,
            "native_initial_volume_m3": initial,
            "analytic_vent_volume_m3": stats[-1].released_m3 - initial,
            "native_final_volume_m3": stats[-1].vol * stats[-1].released_m3,
            "native_volume_relative_change": stats[-1].vol - 1,
            "saved_frames": len(stats),
            "steps": stats[-1].steps,
        }
    )
    (run_dir / "native-manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    return RunResult(
        stats,
        frames_dir,
        h_max,
        u_max,
        initial,
        time.perf_counter() - start,
        "titan2d-native",
        phase_max=phase_max,
        native_titan2d=manifest,
        measurements=recorder.result(),
    )
