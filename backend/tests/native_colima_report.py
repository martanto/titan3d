"""Compare the application-native Colima run to a preserved official binary run."""

import argparse
import json
import re
from pathlib import Path

import numpy as np

from colima_comparison import read_adaptive_state, rasterize_cells, depth_metrics
from titan3d.core.grid import Grid
from titan3d.core.native_output import completed_grids, frame_identity


def shared_frames(directory: Path):
    return {
        round(t): (step, e)
        for e in completed_grids(directory / "vizout_xdmf_p0000.xmf")
        for t, step in [frame_identity(e)]
        if 0 <= t <= 150 and abs(t - round(t)) < 1e-6
    }


def compare(reference: Path, run: Path) -> dict:
    ref, cand = shared_frames(reference), shared_frames(run / "native")
    if set(ref) != set(range(151)) or set(cand) != set(ref):
        raise ValueError("Both native runs must have all 151 shared states")
    with np.load(run / "grid.npz") as data:
        grid = Grid(
            data["b"],
            float(data["dx"]),
            float(data["x0"]),
            float(data["y0"]),
            str(data["crs"]),
        )
    if grid.b.shape != (900, 900) or grid.dx != 5.0:
        raise ValueError("Expected the 5 m Colima output grid")
    errors = {
        name: 0.0
        for name in (
            "bounds_m",
            "area_m2",
            "depth_m",
            "hu_m2_s",
            "hv_m2_s",
            "raster_depth_m",
        )
    }
    max_ref = np.zeros_like(grid.b, dtype=float)
    max_cand = np.zeros_like(max_ref)
    topology_equal, steps_equal = True, True
    native_mass_change = []
    for t in range(151):
        rs, reference_element = ref[t]
        cs, candidate_element = cand[t]
        a = read_adaptive_state(reference_element, reference)
        b = read_adaptive_state(candidate_element, run / "native")
        steps_equal &= rs == cs
        if a[0].shape == b[0].shape:
            ia = np.lexsort(a[0].T[::-1])
            ib = np.lexsort(b[0].T[::-1])
            for key, x, y in zip(list(errors)[:5], a, b, strict=True):
                errors[key] = max(
                    errors[key], float(np.max(np.abs(x[ia] - y[ib]), initial=0))
                )
            topology_equal &= bool(np.allclose(a[0][ia], b[0][ib], rtol=0, atol=1e-8))
        else:
            topology_equal = False
        hr = rasterize_cells(a[0], a[2], grid)
        with np.load(run / "frames" / f"{t:04d}.npz") as data:
            hc = data["h"].astype(float)
        errors["raster_depth_m"] = max(
            errors["raster_depth_m"], float(np.max(np.abs(hr - hc)))
        )
        np.maximum(max_ref, hr, out=max_ref)
        np.maximum(max_cand, hc, out=max_cand)
        native_mass_change.append(float(np.sum(b[1] * b[2]) - np.sum(a[1] * a[2])))
        if t % 25 == 0:
            print(f"Compared t={t} s, topology_equal={topology_equal}", flush=True)
    stats = json.loads((run / "stats.json").read_text())
    step_pattern = re.compile(
        r"At the end of time step (\d+) the time is ([^,]+),\s*time step length is ([^ ]+) \[sec\]"
    )
    reference_steps = step_pattern.findall(
        (reference / "run.log").read_text(errors="replace")
    )
    candidate_steps = step_pattern.findall(
        (run / "native.log").read_text(errors="replace")
    )
    logged_timesteps_equal = (
        reference_steps == candidate_steps
        and len(reference_steps) == stats[-1]["steps"] + 1
    )
    result = {
        "frames": len(stats),
        "topology_equal": topology_equal,
        "steps_equal": steps_equal,
        "logged_timesteps_equal": logged_timesteps_equal,
        "logged_step_records": len(candidate_steps),
        "max_abs_errors": errors,
        "max_native_volume_difference_m3": max(abs(v) for v in native_mass_change),
        "maximum_depth": depth_metrics(max_ref, max_cand, 5),
        "final_depth": depth_metrics(hr, hc, 5),
        "peak_saved_speed_m_s": max(row["umax"] for row in stats),
        "final_runout_m": stats[-1]["runout"],
    }
    # Native HDF states must match to 1e-8 in SI units; app rasters are float32.
    result["passed"] = (
        topology_equal
        and steps_equal
        and logged_timesteps_equal
        and all(errors[k] <= 1e-8 for k in list(errors)[:5])
        and errors["raster_depth_m"] <= 1e-5
    )
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reference", type=Path)
    p.add_argument("run", type=Path)
    args = p.parse_args()
    metrics = compare(args.reference, args.run)
    with (args.run / "native-comparison.json").open("x", encoding="utf-8") as stream:
        json.dump(metrics, stream, indent=2)
    print(json.dumps(metrics, indent=2))
    raise SystemExit(0 if metrics["passed"] else 1)
