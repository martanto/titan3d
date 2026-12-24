"""Compare accelerated and original reference arithmetic on an exact Colima checkpoint."""

import json
import time
import hashlib
import argparse
from pathlib import Path
from dataclasses import asdict

import numpy as np
import rasterio
from rasterio.enums import Resampling
from pitman_le_colima import ROOT, colima_params, load_checkpoint, numerics_digest

from titan3d.core.dem import load_reference_terrain
from titan3d.core.grid import Grid
from titan3d.core.pitman_le import PitmanLeSolver


def load_case(folder, *, require_complete=True):
    manifest = json.loads((folder / "manifest.json").read_text())
    if (require_complete and not manifest["complete"]) or not manifest["literal_waves"]:
        raise ValueError("An appropriate literal-wave checkpoint is required")
    if not require_complete:
        with np.load(folder / "checkpoint.npz") as checkpoint:
            if (
                float(checkpoint["t"]) != manifest["last_saved_t"]
                or int(checkpoint["step"]) != manifest["steps"]
            ):
                raise ValueError("Copied checkpoint and manifest do not agree")
    dx = manifest["dx"]
    west, south, east, north = manifest["bounds"]
    sw, ss, se, sn = manifest["solver_bounds"]
    dem = ROOT / "colimacoarse.tif"
    dem_hash = hashlib.sha256(dem.read_bytes()).hexdigest()
    if dem_hash != manifest["dem_sha256"]:
        raise ValueError("DEM hash differs from checkpoint")
    with rasterio.open(dem) as src:
        bed = src.read(
            1,
            out_shape=(round((north - south) / dx), round((east - west) / dx)),
            resampling=Resampling.bilinear,
        )[::-1].astype(float)
    i0, i1 = round((sw - west) / dx), round((se - west) / dx)
    j0, j1 = round((ss - south) / dx), round((sn - south) / dx)
    grid = Grid(bed[j0:j1, i0:i1], dx, sw + dx / 2, ss + dx / 2, "EPSG:32613")
    if manifest.get("native_terrain", False):
        grid.reference_terrain = load_reference_terrain(dem, grid)
    params = colima_params(manifest["amr"])
    if asdict(params) != manifest["params"]:
        raise ValueError("Parameters differ from checkpoint")
    settings = {
        "dem": dem_hash,
        "bounds": grid.bounds,
        "dx": dx,
        "params": asdict(params),
        "numerics_digest": manifest["numerics_digest"],
        "literal_waves": True,
    }
    for key in ("native_terrain", "face_cfl", "signed_normal"):
        if key in manifest:
            settings[key] = manifest[key]
    signature = hashlib.sha256(
        json.dumps(
            settings,
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return manifest, grid, params, signature


def compare(folder: Path, output: Path, steps: int):
    manifest, grid, params, signature = load_case(folder)
    old, new = [
        PitmanLeSolver(
            grid,
            params,
            reference_acceleration=enabled,
            reference_face_cfl=manifest.get("face_cfl", False),
            reference_normal_floor=not manifest.get("signed_normal", False),
        )
        for enabled in (False, True)
    ]
    a, b = [
        load_checkpoint(folder / "checkpoint.npz", solver, signature)
        for solver in (old, new)
    ]
    t0 = a.t
    wall = np.zeros(2)
    for step in range(steps + 1):
        dt = []
        for index, (solver, state) in enumerate(zip((old, new), (a, b), strict=True)):
            start = time.perf_counter()
            dt.append(solver.max_dt(state))
            solver.step(state, dt[-1])
            if step:
                wall[index] += time.perf_counter() - start
        assert dt[0] == dt[1]
        assert a.t == b.t and a.step == b.step
        np.testing.assert_array_equal(a.u, b.u)
        np.testing.assert_array_equal(a.out, b.out)
        np.testing.assert_array_equal(a.source, b.source)
        np.testing.assert_array_equal(old.mass_error, new.mass_error)
        assert old.nonhyperbolic_steps == new.nonhyperbolic_steps
        assert old.nonhyperbolic_max_cells == new.nonhyperbolic_max_cells
        assert old.nonhyperbolic_max_depth == new.nonhyperbolic_max_depth
    np.testing.assert_array_equal(old.h_max, new.h_max)
    np.testing.assert_array_equal(old.u_max, new.u_max)
    for name in old.phase_max:
        np.testing.assert_array_equal(old.phase_max[name], new.phase_max[name])
    record = {
        "source": str(folder),
        "source_numerics_digest": manifest["numerics_digest"],
        "candidate_numerics_digest": numerics_digest(),
        "initial_time_s": t0,
        "end_time_s": a.t,
        "checked_steps": steps + 1,
        "exact_state_and_diagnostics": True,
        "reference_wall_s": wall[0],
        "accelerated_wall_s": wall[1],
        "speedup": wall[0] / wall[1],
    }
    output.write_text(json.dumps(record, indent=2))
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=30)
    args = parser.parse_args()
    if args.steps < 1:
        parser.error("Steps must be positive")
    compare(args.checkpoint, args.output, args.steps)
