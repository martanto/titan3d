"""Replay transport near the downstream native Colima front on fixed grids."""

import json
import time
import argparse
from pathlib import Path

import numpy as np
import rasterio
from rasterio.enums import Resampling
from pitman_le_colima import PILE, ROOT, colima_params
from pitman_le_report import reference_state
from rasterio.windows import from_bounds
from colima_comparison import rasterize_cells
from pitman_le_resolution_audit import wet_metrics, native_snapshots

from titan3d.core.dem import load_reference_terrain
from titan3d.core.grid import Grid
from titan3d.core.pitman_le import PhaseState, PitmanLeSolver


def intersects(bounds, rectangle):
    west, south, east, north = rectangle
    return (
        (bounds[:, 0] < east)
        & (bounds[:, 2] > west)
        & (bounds[:, 1] < north)
        & (bounds[:, 3] > south)
    )


def crop_for_front(bounds, state, domain, radius, center=None):
    if center is None:
        centres = (bounds[:, :2] + bounds[:, 2:]) / 2
        wet = state[0] + state[1] > 0.1
        distance = np.hypot(centres[:, 0] - PILE.x, centres[:, 1] - PILE.y)
        if not wet.any():
            raise ValueError("Native starting time has no wet front; specify a centre")
        center = centres[np.argmax(np.where(wet, distance, -1))]
    x, y = center
    west, south, east, north = domain
    if not (west <= x <= east and south <= y <= north):
        raise ValueError("Replay centre falls outside the native DEM")
    return (
        max(west, west + 20 * np.floor((x - radius - west) / 20)),
        max(south, south + 20 * np.floor((y - radius - south) / 20)),
        min(east, west + 20 * np.ceil((x + radius - west) / 20)),
        min(north, south + 20 * np.ceil((y + radius - south) / 20)),
    )


def replay(output, spacings, start, until, radius, center=None):
    paths = native_snapshots()
    t, bounds, area, u = reference_state(paths[start])
    if t != start:
        raise ValueError("Expected an exact native output time")
    dem_path = ROOT / "colimacoarse.tif"
    with rasterio.open(dem_path) as dem:
        crop = crop_for_front(bounds, u, dem.bounds, radius, center)
    west, south, east, north = crop
    # Assess the interior only, keeping a buffer between the measured front
    # and the artificial diagnostic crop boundaries.
    inset = radius / 2
    inner = (west + inset, south + inset, east - inset, north - inset)
    selected = intersects(bounds, crop)
    native = {}
    for t in range(start, until + 1):
        _, b, a, q = reference_state(paths[t])
        centres = (b[:, :2] + b[:, 2:]) / 2
        active = (
            (centres[:, 0] >= inner[0])
            & (centres[:, 0] < inner[2])
            & (centres[:, 1] >= inner[1])
            & (centres[:, 1] < inner[3])
        )
        native[t] = wet_metrics(
            (q[0] + q[1])[active], centres[active, 0], centres[active, 1], a[active]
        )
    output.mkdir(parents=True, exist_ok=True)
    records = []
    for dx in spacings:
        began = time.perf_counter()
        nx, ny = round((east - west) / dx), round((north - south) / dx)
        with rasterio.open(dem_path) as dem:
            window = from_bounds(*crop, transform=dem.transform)
            bed = dem.read(
                1, window=window, out_shape=(ny, nx), resampling=Resampling.bilinear
            )[::-1].astype(float)
        grid = Grid(bed, dx, west + dx / 2, south + dx / 2, "EPSG:32613")
        grid.reference_terrain = load_reference_terrain(dem_path, grid)
        if grid.reference_terrain is None:
            raise ValueError("Native GIS terrain is unavailable")
        raster = np.stack(
            [rasterize_cells(bounds[selected], f[selected], grid) for f in u]
        )
        solver = PitmanLeSolver(
            grid, colima_params(), reference_face_cfl=True, reference_normal_floor=False
        )
        iteration = int(paths[start].stem.rsplit("_i", 1)[1])
        state = PhaseState(raster, float(start), iteration)
        solver._validate(state.u)
        state.box = solver._wet_box(state.u, (slice(0, ny), slice(0, nx)))
        solver.initial_volume = solver.volume(state)
        solver._maxima(state)
        xx, yy = np.meshgrid(grid.x, grid.y)
        active = (xx >= inner[0]) & (xx < inner[2]) & (yy >= inner[1]) & (yy < inner[3])
        for frame in solver.run(state, until, 1):
            t = round(frame.t)
            candidate = wet_metrics(frame.h[active], xx[active], yy[active], dx**2)
            result = {
                "dx_m": dx,
                "t": t,
                "steps": frame.step - iteration,
                "reference": native[t],
                "candidate": candidate,
                "crop_phase_budget": solver.mass_error.tolist(),
                "crop_phase_outflow_m3": frame.out.tolist(),
                "wall_s": time.perf_counter() - began,
            }
            records.append(result)
            print(json.dumps(result), flush=True)
            np.savez_compressed(
                output / f"dx{dx:g}-t{t:03d}.npz",
                u=frame.u,
                bounds=grid.bounds,
                dx=dx,
                t=t,
            )
        (output / "front-replay.json").write_text(
            json.dumps(
                {
                    "crop": crop,
                    "comparison_interior": inner,
                    "initial_native_snapshot": str(paths[start]),
                    "records": records,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dx", type=float, nargs="+", default=[10, 5, 2.5])
    parser.add_argument("--start", type=int, default=65)
    parser.add_argument("--until", type=int, default=67)
    parser.add_argument("--radius", type=float, default=800)
    parser.add_argument("--center", type=float, nargs=2, metavar=("X", "Y"))
    args = parser.parse_args()
    if args.start >= args.until or args.radius <= 0 or any(dx <= 0 for dx in args.dx):
        parser.error("Provide positive spacings/radius and increasing integer times")
    replay(args.output, args.dx, args.start, args.until, args.radius, args.center)
