"""Common-grid deposit profiles and native adaptive wet-cell size distribution."""

import argparse
import json

import matplotlib


matplotlib.use("Agg")
import numpy as np
import matplotlib.pyplot as plt

from colima_comparison import CENTER, load_grid, read_adaptive_state
from coulomb_colima import EXPERIMENTS, REFERENCE, reference_frames


def main(output_name):
    output = EXPERIMENTS / output_name
    output.mkdir(exist_ok=False)
    grid = load_grid(5)
    x, y = np.meshgrid(grid.x - CENTER[0], grid.y - CENTER[1])
    distance = np.hypot(x, y)
    west = (x < 0) & (np.abs(x) > np.abs(y))
    south = (y < 0) & (np.abs(y) >= np.abs(x))
    with np.load(
        EXPERIMENTS / "reference-5m-quadrature-report-v2/fields.npz"
    ) as fields:
        reference = fields["reference_final"]
        candidate = fields["candidate_final"]
    bins = np.arange(0, 2501, 100)
    records = []
    fig, axes = plt.subplots(2, 2, figsize=(12, 7), layout="constrained")
    for col, (name, sector) in enumerate((("West", west), ("South", south))):
        mask = sector & ((reference > 0.1) | (candidate > 0.1))
        n = np.histogram(distance[mask], bins=bins)[0]
        for label, h in (("Titan2D", reference), ("Compatibility", candidate)):
            depth_total = np.histogram(distance[mask], bins=bins, weights=h[mask])[0]
            depth = np.divide(
                depth_total, n, out=np.full_like(depth_total, np.nan), where=n > 0
            )
            volume = np.histogram(
                distance[sector], bins=bins, weights=h[sector] * grid.dx**2
            )[0]
            centers = (bins[:-1] + bins[1:]) / 2
            axes[0, col].plot(centers, depth, marker=".", label=label)
            axes[1, col].plot(centers, volume, marker=".", label=label)
            for i in range(len(n)):
                records.append(
                    {
                        "sector": name,
                        "model": label,
                        "distance_bin_m": [int(bins[i]), int(bins[i + 1])],
                        "wet_union_cells": int(n[i]),
                        "mean_depth_m": float(depth[i]) if n[i] else None,
                        "volume_m3": float(volume[i]),
                    }
                )
        axes[0, col].set(title=name, ylabel="Wet-union mean depth (m)")
        axes[1, col].set(
            xlabel="Distance from release (m)", ylabel="Volume per 100 m (m³)"
        )
        for ax in axes[:, col]:
            ax.legend()
    fig.suptitle("Colima at 150 s · common 5 m grid · geographic sectors")
    fig.savefig(output / "depth-profiles.png", dpi=170)
    plt.close(fig)
    (output / "depth-profiles.json").write_text(json.dumps(records, indent=2))

    distribution = []
    for t, element in reference_frames():
        if t not in (0, 1, 5, 10, 20, 50, 100, 150):
            continue
        _, area, h, _, _ = read_adaptive_state(element, REFERENCE)
        wet = h > 0.1
        # Four decimal places group equal AMR sizes despite coordinate roundoff.
        sizes, counts = np.unique(np.round(np.sqrt(area[wet]), 4), return_counts=True)
        for size, count in zip(sizes, counts, strict=True):
            distribution.append(
                {"t_s": t, "cell_width_m": float(size), "wet_cells": int(count)}
            )
    (output / "native-wet-leaf-sizes.json").write_text(
        json.dumps(distribution, indent=2)
    )
    print(
        f"Wrote {len(records)} profile bins and {len(distribution)} wet leaf-size records"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-name", default="reference-5m-spatial-diagnostics-v2")
    main(parser.parse_args().output_name)
