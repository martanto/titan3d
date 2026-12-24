"""Check the normal CLI/API scenario output against the frozen Colima reference."""

import json
import argparse
from pathlib import Path

import numpy as np
from coulomb_colima import REFERENCE, EXPERIMENTS
from colima_comparison import depth_metrics


def compare_cli(directory: Path) -> dict:
    meta = json.loads((directory / "meta.json").read_text())
    stats = json.loads((directory / "stats.json").read_text())
    reference_stats = json.loads((REFERENCE / "state_stats.json").read_text())
    profile = meta["titan2d_method"]
    if (
        profile["profile"] != "titan2d-4.2.0-uniform-coulomb"
        or meta["sources"][0]["shape"] != "cylinder"
    ):
        raise ValueError(
            "Expected the actual reference Coulomb cylinder application run"
        )
    if meta["grid_dx"] != 5 or meta["grid_shape"] != [900, 900]:
        raise ValueError("Expected the full 5 m Colima domain")
    if len(stats) != 151 or not np.allclose(
        [s["t"] for s in stats], [s["t"] for s in reference_stats], atol=1e-6
    ):
        raise ValueError("Missing shared output times")
    with np.load(REFERENCE / "comparison.npz") as data:
        ref_max, ref_final = data["saved_h_max"], data["final_h"]
    envelope = np.zeros_like(ref_max)
    for number in range(151):
        with np.load(directory / "frames" / f"{number:04d}.npz") as frame:
            final = frame["h"].astype(float)
        np.maximum(envelope, final, out=envelope)
    ref_speed = max(s["umax"] for s in reference_stats)
    speed = max(s["umax"] for s in stats)
    ref_runout = reference_stats[-1]["runout"]
    runout = stats[-1]["runout"]
    saved_budget = max(abs(s["vol"] + s["vol_out"] - 1) for s in stats)
    # The worst possible cumulative residual is bounded by the maximum local
    # per-step budget multiplied by the number of steps. Boundary clearing
    # is included separately and is zero in this run.
    if profile["boundary_removed_m3"] != 0:
        raise ValueError("This Colima comparison expects zero boundary clearing")
    budget_bound = (
        profile["max_step_mass_residual_m3"] * meta["steps"] / stats[0]["released_m3"]
    )
    maximum = depth_metrics(ref_max, envelope, 5)
    result = {
        "profile": profile,
        "initial_volume_m3": stats[0]["released_m3"],
        "peak_speed_m_s": speed,
        "runout_m": runout,
        "runout_relative_error": runout / ref_runout - 1,
        "peak_speed_relative_error": speed / ref_speed - 1,
        "maximum_depth": maximum,
        "final_depth": depth_metrics(ref_final, final, 5),
        "saved_mass_budget": saved_budget,
        "cumulative_mass_budget_upper_bound": budget_bound,
        "screening": {
            "runout": abs(runout / ref_runout - 1) <= 0.1,
            "speed": abs(speed / ref_speed - 1) <= 0.2,
            "footprint": maximum["footprint_iou"] >= 0.7,
            "mass": budget_bound <= 0.001,
        },
    }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory", type=Path, nargs="?", default=EXPERIMENTS / "cli-5m-nine-node"
    )
    args = parser.parse_args()
    result = compare_cli(args.directory)
    output = args.directory / "colima-screening.json"
    with output.open("x") as stream:
        json.dump(result, stream, indent=2)
    print(json.dumps(result, indent=2))
