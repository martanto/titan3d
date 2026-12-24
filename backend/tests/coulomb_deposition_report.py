"""Compare motion at late times without fitting a stopping threshold."""

import json
import xml.etree.ElementTree as ET

import matplotlib


matplotlib.use("Agg")
import numpy as np
import matplotlib.pyplot as plt
from coulomb_colima import EXPERIMENTS, motion
from colima_comparison import (
    load_grid,
    depth_metrics,
    rasterize_cells,
    read_adaptive_state,
)


def stationary(rows, initial_volume):
    last = rows[-11:]
    max_speed = max(row["volume_weighted_speed_m_s"] for row in last)
    max_moving = max(row["moving_volume_m3"] for row in last) / initial_volume
    return {
        "max_volume_weighted_speed_m_s": max_speed,
        "max_moving_volume_fraction": max_moving,
        "resting": max_speed <= 0.1 and max_moving <= 0.01,
    }


def main():
    native = EXPERIMENTS / "native-300s"
    candidate = EXPERIMENTS / "reference-5m-extended-300s"
    out = EXPERIMENTS / "deposition-300s-report"
    out.mkdir(exist_ok=False)
    grid = load_grid(5)
    native_rows = []
    reference_final = None
    for frame in ET.parse(native / "vizout_xdmf_p0000.xmf").findall(".//Grid[Time]"):
        t = float(frame.find("Time").attrib["Value"])
        if abs(t - round(t)) > 1e-6 or t > 300:
            continue
        bounds, area, h, hu, hv = read_adaptive_state(frame, native)
        centers = (bounds[:, :2] + bounds[:, 2:]) / 2
        row = {
            "t": t,
            "volume_m3": float(np.sum(h * area)),
            **motion(
                h, hu, hv, centers[:, 0], centers[:, 1], area, 0.006581610336012615
            ),
        }
        native_rows.append(row)
        if t == 300:
            reference_final = rasterize_cells(bounds, h, grid)
    cand_rows = json.loads((candidate / "stats.json").read_text())
    if len(native_rows) != 301 or len(cand_rows) != 301 or reference_final is None:
        raise ValueError("Incomplete 300 s comparison")
    with np.load(candidate / "frame-0300.npz") as frame:
        candidate_final = frame["h"].astype(float)
    ref_volume = native_rows[0]["volume_m3"]
    cand_volume = cand_rows[0]["released_m3"]
    result = {
        "criterion": {
            "speed_m_s": 0.1,
            "moving_volume_fraction": 0.01,
            "interval_s": 10,
        },
        "reference": stationary(native_rows, ref_volume),
        "candidate": stationary(cand_rows, cand_volume),
        "final_depth": depth_metrics(reference_final, candidate_final, 5),
        "reference_final": native_rows[-1],
        "candidate_final": cand_rows[-1],
    }
    (out / "metrics.json").write_text(json.dumps(result, indent=2))
    (out / "reference-motion.json").write_text(json.dumps(native_rows, indent=2))
    np.savez_compressed(
        out / "final-depth.npz", reference=reference_final, candidate=candidate_final
    )
    fig, axes = plt.subplots(2, 2, figsize=(11, 7), layout="constrained")
    for label, rows, volume in (
        ("Titan2D", native_rows, ref_volume),
        ("5 m compatibility", cand_rows, cand_volume),
    ):
        time = [r["t"] for r in rows]
        speed = [r["volume_weighted_speed_m_s"] for r in rows]
        moving = [100 * r["moving_volume_m3"] / volume for r in rows]
        axes[0, 0].plot(time, speed, label=label)
        axes[0, 1].plot(time, moving, label=label)
        axes[1, 0].plot(time, speed, label=label)
        axes[1, 1].plot(time, moving, label=label)
    for i, row in enumerate(axes):
        row[0].set(xlabel="Time (s)", ylabel="Volume-weighted speed (m/s)")
        row[1].set(xlabel="Time (s)", ylabel="Moving volume / initial volume (%)")
        for ax, threshold in zip(row, (0.1, 1), strict=True):
            ax.axhline(threshold, ls="--", c="gray", label="Rest criterion")
            if i == 1:
                ax.set_xlim(140, 300)
            ax.legend()
    axes[1, 0].set_ylim(0, 1)
    fig.savefig(out / "late-motion.png", dpi=170)
    plt.close(fig)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
