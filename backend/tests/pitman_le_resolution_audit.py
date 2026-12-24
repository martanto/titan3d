"""Measure how the native solution's wet runout survives conservative rasterization.

This isolates spatial representation from the candidate time integration. It
uses the original 0.1 m wet threshold and unchanged native restart states.
"""

import csv
import json
import argparse
from pathlib import Path

import h5py
import numpy as np
import rasterio
from pitman_le_colima import PILE, ROOT
from pitman_le_report import reference_state
from colima_comparison import rasterize_cells

from titan3d.core.grid import Grid


WET_DEPTH = 0.1


def wet_metrics(depth, x, y, area):
    wet = depth > WET_DEPTH
    if depth.size == 0:
        return {"runout_m": 0.0, "wet_area_m2": 0.0, "max_depth_m": 0.0}
    return {
        "runout_m": float(np.max(np.hypot(x[wet] - PILE.x, y[wet] - PILE.y)))
        if wet.any()
        else 0.0,
        "wet_area_m2": float(np.broadcast_to(area, depth.shape)[wet].sum()),
        "max_depth_m": float(depth.max()),
    }


def native_snapshots():
    snapshots = {}
    for path in sorted((ROOT / "reference/restart").glob("*.h5")):
        with h5py.File(path) as f:
            attrs = f["TimeProps"].attrs
            t = float(attrs["cur_time"][0] * attrs["TIME_SCALE"][0])
        if abs(t - round(t)) < 1e-6:
            snapshots[round(t)] = path
    return snapshots


def native_raster_metrics(bounds, depth, domain, dx):
    west, south, east, north = domain
    valid = depth > 0
    if not valid.any():
        return {"runout_m": 0.0, "wet_area_m2": 0.0, "max_depth_m": 0.0}
    bounds, depth = bounds[valid], depth[valid]
    i0 = max(0, int(np.floor((bounds[:, 0].min() - west) / dx)))
    j0 = max(0, int(np.floor((bounds[:, 1].min() - south) / dx)))
    i1 = min(round((east - west) / dx), int(np.ceil((bounds[:, 2].max() - west) / dx)))
    j1 = min(
        round((north - south) / dx), int(np.ceil((bounds[:, 3].max() - south) / dx))
    )
    grid = Grid(
        np.zeros((j1 - j0, i1 - i0)),
        dx,
        west + (i0 + 0.5) * dx,
        south + (j0 + 0.5) * dx,
        "EPSG:32613",
    )
    raster = rasterize_cells(bounds, depth, grid)
    native_volume = np.sum(depth * np.prod(bounds[:, 2:] - bounds[:, :2], axis=1))
    np.testing.assert_allclose(
        raster.sum() * dx**2, native_volume, rtol=1e-8, atol=1e-4
    )
    j, i = np.nonzero(raster > WET_DEPTH)
    return {
        "runout_m": float(np.max(np.hypot(grid.x[i] - PILE.x, grid.y[j] - PILE.y)))
        if len(i)
        else 0.0,
        "wet_area_m2": float(len(i) * dx**2),
        "max_depth_m": float(raster.max()),
    }


def audit(output, spacings, start, until):
    with rasterio.open(ROOT / "colimacoarse.tif") as dem:
        domain = dem.bounds
    for dx in spacings:
        dimensions = np.array([domain.right - domain.left, domain.top - domain.bottom])
        if not np.allclose(
            dimensions / dx, np.rint(dimensions / dx), rtol=0, atol=1e-8
        ):
            raise ValueError("Spacing must divide the native comparison domain")
    rows = []
    for t, path in sorted(native_snapshots().items()):
        if not start <= t <= until:
            continue
        _, bounds, area, state = reference_state(path)
        depth = np.maximum(state[0] + state[1], 0)
        centres = (bounds[:, :2] + bounds[:, 2:]) / 2
        native = wet_metrics(depth, centres[:, 0], centres[:, 1], area)
        rows.append({"t": t, "representation": "native", **native})
        for dx in spacings:
            raster = native_raster_metrics(bounds, depth, domain, dx)
            rows.append({"t": t, "representation": f"{dx:g} m", **raster})
        print(
            f"t={t}: "
            + ", ".join(
                f"{r['representation']} runout={r['runout_m']:.1f} m, wet area={r['wet_area_m2']:.0f} m²"
                for r in rows[-(len(spacings) + 1) :]
            ),
            flush=True,
        )
    if not rows:
        raise ValueError("No native snapshots in the requested time range")
    output.mkdir(parents=True, exist_ok=True)
    with (output / "resolution-trace.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    reference = max(r["runout_m"] for r in rows if r["representation"] == "native")
    summary = []
    for name in ("native", *(f"{dx:g} m" for dx in spacings)):
        group = [r for r in rows if r["representation"] == name]
        peak = max(group, key=lambda r: r["runout_m"])
        error = abs(peak["runout_m"] - reference) / reference if reference else None
        summary.append(
            {
                "representation": name,
                "peak_runout_m": peak["runout_m"],
                "peak_time_s": peak["t"],
                "relative_error": error,
                "final_wet_area_m2": group[-1]["wet_area_m2"],
            }
        )
    (output / "resolution-summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dx", type=float, nargs="+", default=[10, 5])
    parser.add_argument("--start", type=int, default=50)
    parser.add_argument("--until", type=int, default=150)
    args = parser.parse_args()
    if args.start > args.until or any(dx <= 0 for dx in args.dx):
        parser.error("Provide positive spacings and an increasing time range")
    audit(args.output, args.dx, args.start, args.until)
