"""Trace the wetting and phase inventory around the native late runout peak."""

import csv
import json
import argparse
from pathlib import Path

import numpy as np
from pitman_le_colima import PILE, REFERENCE_HEIGHT_M
from pitman_le_report import reference_state
from pitman_le_resolution_audit import native_snapshots


DRY = 1e-4 * REFERENCE_HEIGHT_M


def region_metrics(state, area):
    depth = state[0] + state[1]
    active = depth >= DRY
    return {
        "solid_volume_m3": float(np.sum(state[0] * area)),
        "fluid_volume_m3": float(np.sum(state[1] * area)),
        "maximum_depth_m": float(depth.max()) if depth.size else 0.0,
        "active_area_m2": float(np.sum(np.broadcast_to(area, depth.shape)[active])),
        "wet_area_m2": float(np.sum(np.broadcast_to(area, depth.shape)[depth > 0.1])),
    }


def audit(candidate, output, start, until, peak_time, radius):
    paths = native_snapshots()
    _, bounds, area, state = reference_state(paths[peak_time])
    centers = (bounds[:, :2] + bounds[:, 2:]) / 2
    wet = state[0] + state[1] > 0.1
    if not wet.any():
        raise ValueError("The selected native peak time has no wet leaves")
    distance = np.hypot(centers[:, 0] - PILE.x, centers[:, 1] - PILE.y)
    center = centers[np.argmax(np.where(wet, distance, -1))]
    manifest = json.loads((candidate / "manifest.json").read_text())
    west, south, east, north = manifest["bounds"]
    dx = manifest["dx"]
    origin = np.array([west, south])
    lo = np.maximum(0, np.floor((center - radius - origin) / dx)).astype(int)
    hi = np.minimum(
        np.rint((np.array([east, north]) - origin) / dx),
        np.ceil((center + radius - origin) / dx),
    ).astype(int)
    region_lo, region_hi = origin + lo * dx, origin + hi * dx
    rows = []
    for t in range(start, min(until, int(manifest["last_saved_t"])) + 1):
        _, bounds, _, state = reference_state(paths[t])
        overlap = np.maximum(
            0,
            np.minimum(bounds[:, 2:], region_hi) - np.maximum(bounds[:, :2], region_lo),
        )
        area = np.prod(overlap, axis=1)
        selected = area > 0
        native = region_metrics(state[:, selected], area[selected])
        with np.load(candidate / f"{t:04d}.npz") as frame:
            local = frame["u"][:, lo[1] : hi[1], lo[0] : hi[0]].astype(np.float64)
        current = region_metrics(local, dx**2)
        rows.extend(
            (
                {"t": t, "model": "Titan2D", **native},
                {"t": t, "model": "titan3d", **current},
            )
        )
    if not rows:
        raise ValueError("No common outputs in the requested range")
    output.mkdir(parents=True, exist_ok=True)
    with (output / "late-lobe.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "native_peak_time_s": peak_time,
        "native_peak_center_m": center.tolist(),
        "rectangle_m": [*region_lo.tolist(), *region_hi.tolist()],
        "reference_dry_m": DRY,
        "rows": [row for row in rows if row["t"] % 10 == 0 or row["t"] == peak_time],
    }
    (output / "late-lobe-summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", type=int, default=80)
    parser.add_argument("--until", type=int, default=150)
    parser.add_argument("--peak-time", type=int, default=134)
    parser.add_argument("--radius", type=float, default=200)
    args = parser.parse_args()
    if args.start > args.until or args.radius <= 0:
        parser.error("Provide an increasing time range and a positive radius")
    audit(
        args.candidate, args.output, args.start, args.until, args.peak_time, args.radius
    )
