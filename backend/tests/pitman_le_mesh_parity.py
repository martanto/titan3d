"""Screen AMR against the matching uniform Colima reference-profile run."""

import csv
import json
import argparse
from pathlib import Path

import numpy as np
from pitman_le_colima import PILE
from pitman_le_report import relative_error
from colima_comparison import depth_metrics


def runout(depth, west, south, dx):
    j, i = np.where(depth > 0.1)
    return (
        float(
            np.max(
                np.hypot(
                    west + (i + 0.5) * dx - PILE.x, south + (j + 0.5) * dx - PILE.y
                )
            )
        )
        if len(i)
        else 0.0
    )


def compare(uniform: Path, adaptive: Path, output: Path, until: int):
    um, am = (
        json.loads((folder / "manifest.json").read_text())
        for folder in (uniform, adaptive)
    )
    if um["amr"] or not am["amr"]:
        raise ValueError("Specify the uniform run first and the adaptive run second")
    for key in (
        "dx",
        "bounds",
        "shape",
        "dem_sha256",
        "numerics_digest",
        "literal_waves",
        "native_terrain",
        "face_cfl",
        "signed_normal",
    ):
        if um.get(key) != am.get(key):
            raise ValueError(f"Run configuration differs for {key}")
    up, ap = um["params"].copy(), am["params"].copy()
    up.pop("amr")
    ap.pop("amr")
    if up != ap:
        raise ValueError("The uniform and AMR material/numerical inputs differ")
    dx = um["dx"]
    west, south, _, _ = um["bounds"]
    ue = ae = None
    rows = []
    for t in range(until + 1):
        with (
            np.load(uniform / f"{t:04d}.npz") as u,
            np.load(adaptive / f"{t:04d}.npz") as a,
        ):
            uh = u["u"][:2].sum(axis=0)
            ah = a["u"][:2].sum(axis=0)
            if ue is None:
                ue, ae = uh.copy(), ah.copy()
            else:
                np.maximum(ue, uh, out=ue)
                np.maximum(ae, ah, out=ae)
            ur, ar = runout(uh, west, south, dx), runout(ah, west, south, dx)
            rows.append(
                {
                    "t": t,
                    "uniform_steps": int(u["step"]),
                    "adaptive_steps": int(a["step"]),
                    "uniform_runout_m": ur,
                    "adaptive_runout_m": ar,
                    "runout_relative_error": relative_error(ar, ur),
                    "instantaneous_iou": depth_metrics(uh, ah, dx)["footprint_iou"],
                }
            )
    assert ue is not None and ae is not None
    envelope = depth_metrics(ue, ae, dx)
    ur, ar = rows[-1]["uniform_runout_m"], rows[-1]["adaptive_runout_m"]
    peak_error = relative_error(
        max(r["adaptive_runout_m"] for r in rows),
        max(r["uniform_runout_m"] for r in rows),
    )
    final_error = relative_error(ar, ur)
    if not np.any(uh > 0.1):
        runout_ok = (
            not np.any(ah > 0.1) and peak_error is not None and peak_error <= 0.05
        )
    else:
        runout_ok = final_error is not None and final_error <= 0.05
    result = {
        "until": until,
        "maximum_depth": envelope,
        "max_depth_absolute_difference_m": float(np.max(abs(ue - ae))),
        "final_runout_relative_error": final_error,
        "maximum_runout_relative_error": peak_error,
        "screening": {
            "footprint": envelope["footprint_iou"] >= 0.9,
            "runout": runout_ok,
            "phase_budget": max(um["mass_error"] + am["mass_error"]) <= 1e-6,
        },
    }
    output.mkdir(parents=True, exist_ok=True)
    with (output / "mesh-trace.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (output / "mesh-metrics.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
    return all(result["screening"].values())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("uniform", type=Path)
    p.add_argument("adaptive", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--until", type=int, required=True)
    args = p.parse_args()
    raise SystemExit(
        0 if compare(args.uniform, args.adaptive, args.output, args.until) else 1
    )
