"""Run the independent uniform reference Coulomb profile on the frozen Colima case."""

import json
import time
import hashlib
import argparse
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from dataclasses import asdict

import numpy as np
from colima_comparison import (
    ROOT,
    CENTER,
    HEIGHT,
    OUTPUT,
    RADIUS,
    ANALYTIC_VOLUME,
    load_grid,
    cylinder_depth,
    rasterize_cells,
    read_adaptive_state,
)

from titan3d.core.dem import load_reference_terrain
from titan3d.core.grid import Grid
from titan3d.core.stats import frame_stats
from titan3d.core.params import State, Backend, FlowParams
from titan3d.core.titan2d_method_solver import Titan2DMethodSolver
from titan3d.core.titan2d_method import Titan2DScale


EXPERIMENTS = Path(__file__).parent / "out_coulomb_parity"
REFERENCE = OUTPUT / "titan2d"
DEM = ROOT / "dem/colimafinemini.tif"


def nine_node_cylinder(grid: Grid) -> np.ndarray:
    """Upstream weighted nine-node release integration on the candidate grid."""
    x, y = np.meshgrid(grid.x - CENTER[0], grid.y - CENTER[1])
    h = np.zeros_like(grid.b)
    for i, wx in ((-0.5, 1), (0, 2), (0.5, 1)):
        for j, wy in ((-0.5, 1), (0, 2), (0.5, 1)):
            in_pile = (x + i * grid.dx) ** 2 + (y + j * grid.dx) ** 2 < RADIUS**2
            h += HEIGHT * wx * wy / 16 * in_pile
    return h


def reference_frames():
    """Read the shared timestamp elements from the unmodified reference run."""
    tree = ET.parse(REFERENCE / "vizout_xdmf_p0000.xmf")
    for element in tree.findall(".//Grid[Time]"):
        t = float(element.find("Time").attrib["Value"])
        if 0 <= t <= 150 and abs(t - round(t)) < 1e-6:
            yield round(t), element


def initial_depth(grid: Grid, mode: str) -> np.ndarray:
    if mode == "quadrature":
        return cylinder_depth(grid)
    if mode == "nine-node":
        return nine_node_cylinder(grid)
    t, element = next(reference_frames())
    if t != 0:
        raise ValueError("Expected original Titan2D initial state")
    bounds, area, h, hu, hv = read_adaptive_state(element, REFERENCE)
    if np.any(hu) or np.any(hv):
        raise ValueError("Colima reference release is not stationary")
    raster = rasterize_cells(bounds, h, grid)
    if not np.isclose(raster.sum() * grid.dx**2, (h * area).sum(), rtol=1e-8):
        raise ValueError("Initial reference rasterization did not conserve volume")
    return raster


def motion(h, hu, hv, x, y, area, dry):
    """Density-normalized motion integrals; speed and moving volume use h>dry."""
    speed = np.divide(np.hypot(hu, hv), h, out=np.zeros_like(h), where=h > dry)
    volume = float(np.sum(h * area))
    wet = h > 0.1
    return {
        "centroid_x_m": float(np.sum(h * area * x) / volume) if volume else 0.0,
        "centroid_y_m": float(np.sum(h * area * y) / volume) if volume else 0.0,
        "volume_weighted_speed_m_s": float(np.sum(h * area * speed) / volume)
        if volume
        else 0.0,
        "moving_volume_m3": float(np.sum(np.where(wet & (speed > 0.1), h * area, 0))),
        "kinetic_energy_per_density_m5_s2": float(0.5 * np.sum(h * area * speed**2)),
    }


def run(out: Path, dx: float, duration: float, initial: str, backend: Backend) -> None:
    import numba

    numba.set_num_threads(min(8, numba.get_num_threads()))
    out.mkdir(parents=True, exist_ok=False)
    grid = load_grid(dx)
    grid.reference_terrain = load_reference_terrain(DEM, grid)
    if grid.reference_terrain is None:
        raise ValueError("Native GIS slopes unavailable")
    h0 = initial_depth(grid, initial)
    # Titan2D's PI constant is 3.1415926. Reproduce its automatic height
    # scale, and retain the nominal material angles in the dimensional model.
    scale = Titan2DScale(4000, (3.1415926 * RADIUS**2 * HEIGHT) ** (1 / 3))
    p = FlowParams(phi_bed_deg=27, phi_int_deg=37, backend=backend)
    solver = Titan2DMethodSolver(grid, p, scale)
    s = solver.initial_state(h0)
    volume = solver.volume(h0)
    initial_k = solver.operators(s)
    assert initial_k is not None
    np.savez_compressed(
        out / "terrain-initial.npz",
        h=h0,
        b=grid.b,
        gravity=solver.gravity,
        curvature=solver.curvature,
        gradient=grid.reference_terrain.gradient,
    )
    stats = []
    budget_max = 0.0
    min_depth = float(h0.min())
    source_hashes = {
        name: hashlib.sha256(
            (ROOT / "backend/src/titan3d/core" / name).read_bytes()
        ).hexdigest()
        for name in (
            "titan2d_method.py",
            "titan2d_method_solver.py",
            "titan2d_method_numba.py",
            "curvature.py",
            "dem.py",
            "params.py",
        )
    }
    harness_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    start = time.perf_counter()

    def observe(new: State) -> None:
        nonlocal budget_max, min_depth
        if new.box is None:
            v = 0.0
        else:
            j0, j1, i0, i1 = new.box
            h = new.h[j0:j1, i0:i1]
            v = solver.volume(h)
            min_depth = min(min_depth, float(h.min()))
        budget_max = max(budget_max, abs((v + new.vol_out) / volume - 1))

    for frame in solver.run(s, duration, 1.0, observe):
        row = asdict(
            frame_stats(frame, dx, grid.x, grid.y, CENTER, volume, scale.dry_depth)
        )
        row.update(
            motion(
                frame.h,
                frame.hu,
                frame.hv,
                grid.x[None, :],
                grid.y[:, None],
                dx**2,
                scale.dry_depth,
            )
        )
        update = solver.operators(frame)
        if update is not None:
            terms = {
                "transport": update.transport[1:],
                "gravity": update.forces.gravity,
                "basal": -update.forces.basal,
                "curvature": -update.forces.curvature,
                "internal": -update.forces.shear,
            }
            for key, values in terms.items():
                for axis, name in enumerate("xy"):
                    row[f"{key}_{name}_m4_s2"] = float(
                        np.sum(values[axis], dtype=np.float64) * dx**2
                    )
                    row[f"{key}_{name}_abs_m4_s2"] = float(
                        np.sum(np.abs(values[axis]), dtype=np.float64) * dx**2
                    )
            if frame.t in (0, 1, 2, 5, 10, 150):
                np.savez_compressed(
                    out / f"forces-{int(frame.t):04d}.npz",
                    window=np.array([(sl.start, sl.stop) for sl in update.window]),
                    k=update.k,
                    **terms,
                )
        stats.append(row)
        np.savez_compressed(
            out / f"frame-{len(stats) - 1:04d}.npz",
            h=frame.h.astype(np.float32),
            hu=frame.hu.astype(np.float32),
            hv=frame.hv.astype(np.float32),
            t=frame.t,
        )
        if frame.t % 5 == 0 or frame.t == duration:
            print(
                f"{out.name}: t={frame.t:g} steps={frame.step} speed={row['umax']:.3f} runout={row['runout']:.1f} mass_error={budget_max:.3g}",
                flush=True,
            )
    manifest = {
        "model": "titan2d-coulomb-uniform",
        "dx_m": dx,
        "duration_s": duration,
        "initial_mode": initial,
        "initial_volume_m3": volume,
        "analytic_volume_m3": ANALYTIC_VOLUME,
        "scale": asdict(scale),
        "dry_depth_m": scale.dry_depth,
        "params": asdict(p),
        "backend": solver.backend,
        "dem_sha256": hashlib.sha256(DEM.read_bytes()).hexdigest(),
        "git_sha": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "source_sha256": source_hashes,
        "harness_sha256": harness_hash,
        "mass_budget_max": budget_max,
        "minimum_depth_m": min_depth,
        "boundary_removed_m3": solver.boundary_removed,
        "dt_min_s": min(solver.dt_history),
        "dt_max_s": max(solver.dt_history),
        "wall_time_s": time.perf_counter() - start,
        "numpy": np.__version__,
        "numba": numba.__version__,
        "numba_threads": numba.get_num_threads(),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    (out / "stats.json").write_text(json.dumps(stats, indent=2))
    np.savez_compressed(
        out / "maxima.npz", h_max=solver.h_max, u_max=solver.u_max, dt=solver.dt_history
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--dx", type=float, default=5)
    parser.add_argument("--duration", type=float, default=150)
    parser.add_argument(
        "--initial", choices=("quadrature", "nine-node", "native"), default="quadrature"
    )
    parser.add_argument(
        "--backend", type=Backend, choices=list(Backend), default=Backend.NUMPY
    )
    args = parser.parse_args()
    if Path(args.name).name != args.name:
        parser.error("experiment name must be a single directory name")
    run(EXPERIMENTS / args.name, args.dx, args.duration, args.initial, args.backend)
