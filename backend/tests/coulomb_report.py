"""Compare a preserved Coulomb candidate with the shared native Colima states."""

import json
import argparse
from pathlib import Path

import matplotlib


matplotlib.use("Agg")
import numpy as np
import matplotlib.pyplot as plt
from coulomb_colima import REFERENCE, EXPERIMENTS, motion, reference_frames
from colima_comparison import (
    CENTER,
    load_grid,
    depth_metrics,
    rasterize_cells,
    read_adaptive_state,
)
from matplotlib.colors import LightSource


THRESHOLDS = (0.05, 0.1, 0.5, 1.0)


def cache_reference() -> Path:
    """Rasterize native shared states once and retain motion on native leaves."""
    out = EXPERIMENTS / "reference-shared-5m"
    if (out / "stats.json").is_file():
        return out
    out.mkdir(exist_ok=True)
    grid = load_grid(5)
    native_stats = json.loads((REFERENCE / "state_stats.json").read_text())
    rows = []
    for t, element in reference_frames():
        bounds, area, h, hu, hv = read_adaptive_state(element, REFERENCE)
        centers = (bounds[:, :2] + bounds[:, 2:]) / 2
        raster = rasterize_cells(bounds, h, grid)
        np.testing.assert_allclose(
            raster.sum() * 25, np.sum(h * area), atol=1e-4, rtol=1e-8
        )
        row = dict(native_stats[t])
        row.update(
            motion(h, hu, hv, centers[:, 0], centers[:, 1], area, 0.006581610373436007)
        )
        rows.append(row)
        np.savez_compressed(out / f"frame-{t:04d}.npz", h=raster)
    if len(rows) != 151:
        raise ValueError("Incomplete shared reference time series")
    (out / "stats.json").write_text(json.dumps(rows, indent=2))
    return out


def common_raster(h: np.ndarray, dx: float) -> np.ndarray:
    if dx == 5:
        return h.astype(np.float64)
    if dx == 10:
        return np.repeat(np.repeat(h, 2, axis=0), 2, axis=1).astype(np.float64)
    if dx == 2.5:
        return h.reshape(h.shape[0] // 2, 2, h.shape[1] // 2, 2).mean(
            axis=(1, 3), dtype=np.float64
        )
    raise ValueError("Supported common-grid comparisons: 10, 5 and 2.5 m")


def fields(directory: Path, count: int, dx: float):
    grid = load_grid(5)
    envelope = np.zeros_like(grid.b)
    arrival = np.full_like(grid.b, np.nan)
    peak_t = np.zeros_like(grid.b)
    first = None
    for t in range(count):
        with np.load(directory / f"frame-{t:04d}.npz") as data:
            h = common_raster(data["h"], dx)
        if first is None:
            first = h.copy()
        arrival[(h > 0.1) & np.isnan(arrival)] = t
        peak_t[h > envelope] = t
        np.maximum(envelope, h, out=envelope)
    return first, envelope, h, arrival, peak_t


def report(directory: Path, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=False)
    manifest = json.loads((directory / "manifest.json").read_text())
    candidate = json.loads((directory / "stats.json").read_text())
    for row in candidate:
        row["volume_m3"] = row["vol"] * row["released_m3"]
    reference_dir = cache_reference()
    reference = json.loads((reference_dir / "stats.json").read_text())[: len(candidate)]
    if len(reference) != len(candidate) or not np.allclose(
        [r["t"] for r in reference], [r["t"] for r in candidate], atol=1e-6
    ):
        raise ValueError(
            "Candidate and reference outputs must share integer-second times"
        )
    ref0, refmax, reffinal, refarrival, refpeakt = fields(
        reference_dir, len(reference), 5
    )
    c0, cmax, cfinal, carrival, cpeakt = fields(
        directory, len(candidate), manifest["dx_m"]
    )
    rpeak, cpeak = max(r["umax"] for r in reference), max(r["umax"] for r in candidate)
    rr, cr = reference[-1]["runout"], candidate[-1]["runout"]
    max_depth = depth_metrics(refmax, cmax, 5)
    final_depth = depth_metrics(reffinal, cfinal, 5)
    both = np.isfinite(refarrival) & np.isfinite(carrival)
    arrival_diff = carrival[both] - refarrival[both]
    result = {
        "candidate": directory.name,
        "duration_s": candidate[-1]["t"],
        "reference_runout_m": rr,
        "candidate_runout_m": cr,
        "reference_peak_speed_m_s": rpeak,
        "candidate_peak_speed_m_s": cpeak,
        "runout_relative_error": cr / rr - 1,
        "peak_speed_relative_error": cpeak / rpeak - 1,
        "runout_time_series_rmse_m": float(
            np.sqrt(
                np.mean(
                    [
                        (a["runout"] - b["runout"]) ** 2
                        for a, b in zip(candidate, reference, strict=True)
                    ]
                )
            )
        ),
        "speed_time_series_rmse_m_s": float(
            np.sqrt(
                np.mean(
                    [
                        (a["umax"] - b["umax"]) ** 2
                        for a, b in zip(candidate, reference, strict=True)
                    ]
                )
            )
        ),
        "initial_depth": depth_metrics(ref0, c0, 5),
        "maximum_depth": max_depth,
        "final_depth": final_depth,
        "mass_budget_max": manifest["mass_budget_max"],
        "reference_final_motion": {
            k: reference[-1][k]
            for k in (
                "volume_weighted_speed_m_s",
                "moving_volume_m3",
                "kinetic_energy_per_density_m5_s2",
            )
        },
        "candidate_final_motion": {
            k: candidate[-1][k]
            for k in (
                "volume_weighted_speed_m_s",
                "moving_volume_m3",
                "kinetic_energy_per_density_m5_s2",
            )
        },
        "arrival_common_cell_count": int(both.sum()),
        "arrival_rmse_s": float(np.sqrt(np.mean(arrival_diff**2)))
        if both.any()
        else None,
        "threshold_sensitivity": {},
        "screening": {
            "runout": abs(cr / rr - 1) <= 0.1,
            "speed": abs(cpeak / rpeak - 1) <= 0.2,
            "footprint": max_depth["footprint_iou"] >= 0.7,
            "mass": manifest["mass_budget_max"] <= 0.001,
        },
    }
    for threshold in THRESHOLDS:
        entry = {}
        for label, a, b in (("maximum", refmax, cmax), ("final", reffinal, cfinal)):
            aa, bb = a > threshold, b > threshold
            union = aa | bb
            entry[label] = {
                "iou": float((aa & bb).sum() / union.sum()) if union.any() else 1.0,
                "reference_area_m2": int(aa.sum()) * 25,
                "candidate_area_m2": int(bb.sum()) * 25,
            }
        result["threshold_sensitivity"][str(threshold)] = entry
    np.savez_compressed(
        output / "fields.npz",
        reference_initial=ref0,
        candidate_initial=c0,
        reference_max=refmax,
        candidate_max=cmax,
        reference_final=reffinal,
        candidate_final=cfinal,
        reference_arrival=refarrival,
        candidate_arrival=carrival,
        reference_peak_t=refpeakt,
        candidate_peak_t=cpeakt,
    )

    grid = load_grid(5)
    xx, yy = np.meshgrid(grid.x - CENTER[0], grid.y - CENTER[1])
    west = (xx < 0) & (np.abs(xx) > np.abs(yy))
    south = (yy < 0) & (np.abs(yy) >= np.abs(xx))
    result["final_volume_by_directional_sector_m3"] = {
        label: {
            "reference": float(reffinal[mask].sum() * 25),
            "candidate": float(cfinal[mask].sum() * 25),
        }
        for label, mask in (
            ("west", west),
            ("south", south),
            ("other", ~(west | south)),
        )
    }
    (output / "metrics.json").write_text(json.dumps(result, indent=2))
    wet = (refmax > 0.1) | (cmax > 0.1)
    j, i = np.nonzero(wet)
    extent = (grid.bounds[0], grid.bounds[2], grid.bounds[1], grid.bounds[3])
    xlim = (grid.x[i.min()] - 150, grid.x[i.max()] + 150)
    ylim = (grid.y[j.min()] - 150, grid.y[j.max()] + 150)
    fig, axes = plt.subplots(3, 3, figsize=(14, 13), layout="constrained")
    shade = LightSource(azdeg=315, altdeg=45).hillshade(grid.b[::-1], dx=5, dy=5)
    for row, label, a, b in zip(
        axes,
        ("Max depth (m)", "Final depth (m)", "Arrival (s)"),
        (refmax, reffinal, refarrival),
        (cmax, cfinal, carrival),
        strict=True,
    ):
        valid = (
            np.isfinite(a) | np.isfinite(b)
            if label == "Arrival (s)"
            else (a > 0.1) | (b > 0.1)
        )
        upper = (
            candidate[-1]["t"]
            if label == "Arrival (s)"
            else max(1, float(np.percentile(np.r_[a[a > 0.1], b[b > 0.1]], 99.5)))
        )
        diff = b - a
        limit = max(0.1, float(np.nanpercentile(np.abs(diff[valid]), 99)))
        for ax, data, title in zip(
            row,
            (a, b, diff),
            (f"Titan2D {label}", f"Candidate {label}", f"Candidate − Titan2D {label}"),
            strict=True,
        ):
            ax.imshow(shade, origin="upper", extent=extent, cmap="gray", vmin=0, vmax=1)
            difference = title.startswith("Candidate −")
            mask = (
                ~valid
                if difference
                else (~np.isfinite(data) if label == "Arrival (s)" else data <= 0.1)
            )
            data = np.ma.masked_where(mask | ~np.isfinite(data), data)
            art = ax.imshow(
                data,
                origin="lower",
                extent=extent,
                cmap="RdBu_r" if title.startswith("Candidate −") else "viridis",
                vmin=-limit if title.startswith("Candidate −") else 0,
                vmax=limit if title.startswith("Candidate −") else upper,
            )
            ax.set(xlim=xlim, ylim=ylim, title=title, xlabel="Easting (m, UTM 13N)")
            if ax is row[0]:
                ax.set_ylabel("Northing (m, UTM 13N)")
            ax.ticklabel_format(style="plain", useOffset=False)
            ax.scatter(*CENTER, marker="+", c="black", s=15)
            fig.colorbar(
                art,
                ax=ax,
                shrink=0.75,
                extend="both"
                if difference
                else "neither"
                if label == "Arrival (s)"
                else "max",
            )
    fig.suptitle(
        f"Colima 0–{candidate[-1]['t']:g} s · shared 1 s states · h > 0.1 m",
        fontsize=13,
    )
    fig.savefig(output / "comparison-maps.png", dpi=150)
    plt.close(fig)
    fig, axes = plt.subplots(2, 4, figsize=(17, 8), layout="constrained")
    labels = {
        "umax": "Peak speed (m/s)",
        "runout": "Front distance (m)",
        "area": "Wet area (km²)",
        "kinetic_energy_per_density_m5_s2": "Kinetic energy / density (m⁵/s²)",
        "volume_weighted_speed_m_s": "Volume-weighted speed (m/s)",
        "moving_volume_m3": "Moving volume (m³)",
        "volume_m3": "Integrated in-domain volume (m³)",
    }
    for ax, (key, label) in zip(axes.flat, labels.items()):
        ax.plot(
            [r["t"] for r in reference], [r[key] for r in reference], label="Titan2D"
        )
        ax.plot(
            [r["t"] for r in candidate], [r[key] for r in candidate], label="candidate"
        )
        ax.set(xlabel="Time (s)", ylabel=label)
        ax.legend()
    for label, rows in (("Titan2D", reference), ("candidate", candidate)):
        axes.flat[-1].plot(
            [r["centroid_x_m"] for r in rows],
            [r["centroid_y_m"] for r in rows],
            label=label,
        )
    axes.flat[-1].set(xlabel="Centroid easting (m)", ylabel="Centroid northing (m)")
    axes.flat[-1].ticklabel_format(style="plain", useOffset=False)
    axes.flat[-1].legend()
    fig.savefig(output / "time-series.png", dpi=150)
    plt.close(fig)
    fig, axes = plt.subplots(2, 1, figsize=(10, 7), layout="constrained")
    for ax, axis in zip(axes, "xy", strict=True):
        for term in ("transport", "gravity", "basal", "curvature", "internal"):
            key = f"{term}_{axis}_m4_s2"
            if key in candidate[0]:
                ax.plot(
                    [r["t"] for r in candidate],
                    [r.get(key, 0) for r in candidate],
                    label=term,
                )
        ax.set(
            xlabel="Time (s)", ylabel=f"Signed {axis} momentum source / density (m⁴/s²)"
        )
        ax.legend()
    fig.savefig(output / "forces.png", dpi=150)
    plt.close(fig)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--output-name", default=None)
    args = parser.parse_args()
    candidate = EXPERIMENTS / args.name
    print(
        json.dumps(
            report(
                candidate, EXPERIMENTS / (args.output_name or args.name + "-report")
            ),
            indent=2,
        )
    )
