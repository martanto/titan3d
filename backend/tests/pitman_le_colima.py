"""Reproducible candidate run on the official two-phase Colima DEM."""

import json
import time
import hashlib
import argparse
from pathlib import Path
from functools import partial
from contextlib import nullcontext
from dataclasses import asdict
from unittest.mock import patch

import numpy as np
import psutil
import rasterio
from rasterio.enums import Resampling

from titan3d.core.dem import load_reference_terrain
from titan3d.core.grid import Grid
from titan3d.core.params import (
    Backend,
    FlowModel,
    FlowParams,
    PileSource,
    TwoPhaseParams,
)
from titan3d.core.amr_mesh import LeafMesh
from titan3d.core.pitman_le import PhaseState, PitmanLeSolver, phase_initial_state
from titan3d.core.pitman_le_numerics import upstream_face_flux


ROOT = Path(__file__).parent / "out_pitman_le"
PILE = PileSource(644956, 2157970, 30, 55, 0.7)
REFERENCE_HEIGHT_M = 52.238275855156


def colima_params(adaptive: bool = False) -> FlowParams:
    """Use the exact scales and angles from the original initial HDF5 file."""
    return FlowParams(
        model=FlowModel.PITMAN_LE,
        backend=Backend.NUMBA,
        phi_bed_deg=float(np.degrees(0.47123888999999997)),
        phi_int_deg=float(np.degrees(0.6457718122222222)),
        amr=adaptive,
        two_phase=TwoPhaseParams(
            rho_s=2700,
            rho_f=1200,
            viscosity=0.1,
            diameter=0.005,
            gravity=9.8,
            reference_length_m=4000,
            reference_height_m=REFERENCE_HEIGHT_M,
        ),
    )


def numerics_digest() -> str:
    """Disallow exact resume across any numerical-source revision."""
    core = Path(__file__).resolve().parents[1] / "src/titan3d/core"
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for module in sorted(core.glob("*.py")):
        digest.update(module.name.encode())
        digest.update(module.read_bytes())
    return digest.hexdigest()


def save_checkpoint(
    path: Path, solver: PitmanLeSolver, state: PhaseState, signature: str
) -> None:
    """Retain the exact solver state and accumulated diagnostics for long tests."""
    arrays = {
        "signature": signature,
        "u": state.u,
        "t": state.t,
        "step": state.step,
        "out": state.out,
        "source": state.source,
        "initial_volume": solver.initial_volume,
        "mass_error": solver.mass_error,
        "nonhyperbolic_steps": solver.nonhyperbolic_steps,
        "nonhyperbolic_max_depth": solver.nonhyperbolic_max_depth,
        "nonhyperbolic_max_cells": solver.nonhyperbolic_max_cells,
        "h_max": solver.h_max,
        "u_max": solver.u_max,
        **{f"max_{name}": array for name, array in solver.phase_max.items()},
    }
    if solver.window is not None and solver.mesh is not None:
        arrays["window"] = np.array([(axis.start, axis.stop) for axis in solver.window])
        arrays["mesh_refined"] = solver.mesh.refined
    if solver.refinement is not None:
        arrays["refinement"] = solver.refinement
        arrays["cooldown"] = solver.cooldown
    temp = path.with_suffix(".tmp.npz")
    np.savez_compressed(temp, **arrays)
    temp.replace(path)


def load_checkpoint(path: Path, solver: PitmanLeSolver, signature: str) -> PhaseState:
    """Restore mesh ownership, phase state and numerical budget without rounding."""
    with np.load(path) as data:
        if data["signature"].item() != signature:
            raise ValueError(
                "Checkpoint configuration or DEM differs from the requested run"
            )
        state = PhaseState(
            data["u"], float(data["t"]), int(data["step"]), data["out"], data["source"]
        )
        if state.u.shape != (6, solver.grid.ny, solver.grid.nx):
            raise ValueError("Checkpoint grid shape differs from the requested run")
        solver._validate(state.u)
        state.box = solver._wet_box(
            state.u, (slice(0, solver.grid.ny), slice(0, solver.grid.nx))
        )
        solver.initial_volume = data["initial_volume"]
        solver.mass_error = data["mass_error"]
        solver.nonhyperbolic_steps = int(data["nonhyperbolic_steps"])
        solver.nonhyperbolic_max_depth = float(data["nonhyperbolic_max_depth"])
        solver.nonhyperbolic_max_cells = int(data["nonhyperbolic_max_cells"])
        solver.h_max[:] = data["h_max"]
        solver.u_max[:] = data["u_max"]
        for name, array in solver.phase_max.items():
            array[:] = data[f"max_{name}"]
        if "refinement" in data:
            solver.refinement = data["refinement"]
            solver.cooldown[:] = data["cooldown"]
        if "window" in data:
            y, x = data["window"]
            j, i = slice(int(y[0]), int(y[1])), slice(int(x[0]), int(x[1]))
            solver.window = j, i
            grid = Grid(
                solver.grid.b[j, i],
                solver.grid.dx,
                solver.grid.x[i.start],
                solver.grid.y[j.start],
            )
            solver.mesh = LeafMesh(grid, data["mesh_refined"])
    return state


def run(
    dx: float,
    duration: float,
    adaptive: bool,
    output: Path,
    window_radius: float | None = None,
    resume: bool = False,
    literal_waves: bool = True,
    native_terrain: bool = False,
    face_cfl: bool = False,
    signed_normal: bool = False,
) -> None:
    with rasterio.open(ROOT / "colimacoarse.tif") as dem:
        west, south, east, north = dem.bounds
        nx, ny = round((east - west) / dx), round((north - south) / dx)
        bed = dem.read(1, out_shape=(ny, nx), resampling=Resampling.bilinear)[
            ::-1
        ].astype(np.float64)
    # Pilot-only crop aligned to the native DEM and the 2:1 coarse grid.
    # Write frames back on the full comparison raster and record any outflow.
    j0, j1, i0, i1 = 0, ny, 0, nx
    if window_radius is not None:
        block = max(20, 2 * dx)

        def bounds(center, origin, count):
            lo = np.floor((center - window_radius - origin) / block) * block
            hi = np.ceil((center + window_radius - origin) / block) * block
            return max(0, round(lo / dx)), min(count, round(hi / dx))

        j0, j1 = bounds(PILE.y, south, ny)
        i0, i1 = bounds(PILE.x, west, nx)
    grid = Grid(
        bed[j0:j1, i0:i1],
        dx,
        west + (i0 + 0.5) * dx,
        south + (j0 + 0.5) * dx,
        "EPSG:32613",
    )
    if native_terrain:
        grid.reference_terrain = load_reference_terrain(ROOT / "colimacoarse.tif", grid)
        if grid.reference_terrain is None:
            raise ValueError("Colima native GIS geometry is unavailable")
    p = colima_params(adaptive)
    material = p.two_phase
    solver_options = {}
    if face_cfl:
        solver_options["reference_face_cfl"] = True
    if signed_normal:
        solver_options["reference_normal_floor"] = False
    solver = PitmanLeSolver(grid, p, **solver_options)
    dem_hash = hashlib.sha256((ROOT / "colimacoarse.tif").read_bytes()).hexdigest()
    revision = numerics_digest()
    signature = hashlib.sha256(
        json.dumps(
            {
                "dem": dem_hash,
                "bounds": grid.bounds,
                "dx": dx,
                "params": asdict(p),
                "numerics_digest": revision,
                "literal_waves": literal_waves,
                "native_terrain": native_terrain,
                "face_cfl": face_cfl,
                "signed_normal": signed_normal,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    checkpoint = output / "checkpoint.npz"
    previous_wall = 0.0
    peak_rss = 0
    dt_min, dt_max = None, None
    if resume:
        s = load_checkpoint(checkpoint, solver, signature)
        if s.t >= duration:
            raise ValueError("Requested end time must exceed the checkpoint time")
        if (output / "manifest.json").exists():
            previous = json.loads((output / "manifest.json").read_text())
            previous_wall = previous["wall_time_s"]
            peak_rss = previous.get("peak_observed_rss_bytes", 0)
            dt_min, dt_max = previous.get("dt_min_s"), previous.get("dt_max_s")
    else:
        output.mkdir(parents=True, exist_ok=False)
        s = solver.initial_state(
            *phase_initial_state(
                grid, [PILE], p.precision.dtype, reference_quadrature=True
            )
        )
    start = time.perf_counter()
    process = psutil.Process()
    last_saved_t = s.t if resume else None
    previous_t = s.t

    def observe_step(state: PhaseState) -> None:
        nonlocal dt_min, dt_max, previous_t
        dt = state.t - previous_t
        previous_t = state.t
        dt_min = dt if dt_min is None else min(dt_min, dt)
        dt_max = dt if dt_max is None else max(dt_max, dt)

    def save_manifest() -> None:
        nonlocal peak_rss
        memory = process.memory_info()
        peak_rss = max(peak_rss, getattr(memory, "peak_wset", memory.rss))
        manifest = {
            "dx": dx,
            "amr": adaptive,
            "requested_end_s": duration,
            "t": s.t,
            "last_saved_t": last_saved_t,
            "complete": last_saved_t is not None
            and abs(last_saved_t - duration) < 1e-9,
            "steps": s.step,
            "dt_min_s": dt_min,
            "dt_max_s": dt_max,
            "dt_mean_s": s.t / s.step if s.step else None,
            "wall_time_s": previous_wall + time.perf_counter() - start,
            "peak_observed_rss_bytes": peak_rss,
            "dem_sha256": dem_hash,
            "bounds": [west, south, east, north],
            "solver_bounds": grid.bounds,
            "shape": [ny, nx],
            "solver_shape": [grid.ny, grid.nx],
            "mass_error": solver.mass_error.tolist(),
            "initial_volume": solver.initial_volume.tolist(),
            "outflow": s.out.tolist(),
            "material": asdict(material),
            "params": asdict(p),
            "pile": asdict(PILE),
            "numerics_digest": revision,
            "literal_waves": literal_waves,
            "native_terrain": native_terrain,
            "face_cfl": face_cfl,
            "signed_normal": signed_normal,
            "nonhyperbolic_steps": solver.nonhyperbolic_steps,
            "nonhyperbolic_max_depth_m": solver.nonhyperbolic_max_depth,
            "nonhyperbolic_max_cells": solver.nonhyperbolic_max_cells,
        }
        temp = output / "manifest.tmp"
        temp.write_text(json.dumps(manifest, indent=2))
        temp.replace(output / "manifest.json")

    try:
        # Diagnostic only. Both variants retain the same conservative CFL.
        wave_variant = (
            nullcontext()
            if literal_waves
            else patch(
                "titan3d.core.pitman_le.upstream_face_flux",
                partial(upstream_face_flux, guarded=True),
            )
        )
        with wave_variant:
            for state in solver.run(
                s, duration, 1, on_step=observe_step, cache_reference_diagnostics=True
            ):
                k = round(state.t)
                fields = state.fields(p.h_dry)
                temp = output / f"{k:04d}.tmp.npz"
                if window_radius is None:
                    raster = state.u.astype(np.float32)
                else:
                    raster = np.zeros((6, ny, nx), dtype=np.float32)
                    raster[:, j0:j1, i0:i1] = state.u
                np.savez_compressed(temp, t=state.t, step=state.step, u=raster)
                temp.replace(output / f"{k:04d}.npz")
                save_checkpoint(checkpoint, solver, s, signature)
                last_saved_t = state.t
                save_manifest()
                print(
                    f"t={state.t:.3f} steps={state.step} wall={time.perf_counter() - start:.2f}s "
                    f"solid/fluid max speed={np.max(fields['solid_speed']):.2f}/{np.max(fields['fluid_speed']):.2f} "
                    f"phase error={solver.mass_error}",
                    flush=True,
                )
    finally:
        save_manifest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dx", type=float, default=20)
    parser.add_argument("--duration", type=int, default=150)
    parser.add_argument("--amr", action="store_true")
    parser.add_argument(
        "--native-terrain",
        action="store_true",
        help="Use the production native-resolution GIS slopes and curvature",
    )
    parser.add_argument(
        "--face-cfl",
        action="store_true",
        help="Use the shared-face conservative CFL and native timestep cap",
    )
    parser.add_argument(
        "--signed-normal",
        action="store_true",
        help="Diagnostic literal signed reference basal normal stress",
    )
    waves = parser.add_mutually_exclusive_group()
    waves.add_argument(
        "--literal-waves",
        dest="literal_waves",
        action="store_true",
        help="Use the literal upstream HLL envelope (default)",
    )
    waves.add_argument(
        "--guarded-waves",
        dest="literal_waves",
        action="store_false",
        help="Use the historical guarded HLL envelope for diagnostics",
    )
    parser.set_defaults(literal_waves=True)
    parser.add_argument(
        "--window-radius", type=float, help="Pilot crop radius in metres"
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Continue an exact saved checkpoint in the output directory",
    )
    args = parser.parse_args()
    if args.window_radius is not None and args.window_radius < PILE.radius:
        parser.error("Pilot crop radius must enclose the release")
    if args.duration <= 0:
        parser.error("Duration must be positive")
    run(
        args.dx,
        args.duration,
        args.amr,
        args.output,
        args.window_radius,
        args.resume,
        args.literal_waves,
        args.native_terrain,
        args.face_cfl,
        args.signed_normal,
    )
