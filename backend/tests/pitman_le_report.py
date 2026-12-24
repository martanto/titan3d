"""Compare original two-phase HDF5 leaves with common-time titan3d rasters."""

import re
import csv
import json
import hashlib
import argparse
from pathlib import Path

import numpy as np
import rasterio
from pitman_le_colima import PILE, ROOT
from colima_comparison import depth_metrics, rasterize_cells

from titan3d.core.grid import Grid


SCREENING_FIELDS = {
    "runout": ("runout_relative_error", 0.1, False),
    "solid_speed": ("peak_solid_speed_relative_error", 0.2, False),
    "fluid_speed": ("peak_fluid_speed_relative_error", 0.2, False),
    "footprint": ("sampled_maximum_footprint_iou", 0.7, True),
    "depth": ("sampled_maximum_depth_normalized_rmse", 0.2, False),
    "concentration": ("mean_solid_fraction_mae", 0.1, False),
}


def relative_error(candidate: float, reference: float) -> float | None:
    """Relative magnitude error is undefined with a zero reference."""
    if abs(reference) < 1e-12:
        return None
    return abs(candidate - reference) / abs(reference)


def runout_acceptance(reference_final, candidate_final, maximum_runout_error):
    """Evaluate the predeclared 10% budget when the reference endpoint is dry."""
    final_error = relative_error(
        candidate_final["runout_m"], reference_final["runout_m"]
    )
    limit = SCREENING_FIELDS["runout"][1]
    if reference_final["area_m2"] == 0:
        both_dry = candidate_final["area_m2"] == 0
        return {
            "mode": "dry endpoint and maximum sampled runout",
            "reference_dry": True,
            "candidate_dry": both_dry,
            "relative_error": maximum_runout_error,
            "limit": limit,
            "pass": both_dry
            and maximum_runout_error is not None
            and maximum_runout_error <= limit,
        }
    return {
        "mode": "final wet runout",
        "reference_dry": False,
        "candidate_dry": candidate_final["area_m2"] == 0,
        "relative_error": final_error,
        "limit": limit,
        "pass": final_error is not None and final_error <= limit,
    }


def normalized_depth_error(reference, candidate, wet):
    """L2 error normalized by reference depth over the specified wet union."""
    energy = float(np.sum(reference[wet] ** 2))
    if energy == 0:
        return None
    return float(np.sqrt(np.sum((candidate[wet] - reference[wet]) ** 2) / energy))


def depth_comparison(reference, candidate, dx):
    values = depth_metrics(reference, candidate, dx)
    wet = (reference > 0.1) | (candidate > 0.1)
    values["normalized_rmse"] = normalized_depth_error(reference, candidate, wet)
    return values


def screening_status(value, limit, at_least):
    if value is None:
        return "undefined"
    passes = value >= limit if at_least else value <= limit
    return "pass" if passes else "fail"


def screening_history(rows):
    """Summarize first breaches and final contiguous failure intervals."""
    result = {}
    for name, (field, limit, at_least) in SCREENING_FIELDS.items():
        states = [screening_status(row[field], limit, at_least) for row in rows]
        failures = [
            row["t"]
            for row, status in zip(rows, states, strict=True)
            if status == "fail"
        ]
        passes = [
            row["t"]
            for row, status in zip(rows, states, strict=True)
            if status == "pass"
        ]
        undefined = [
            row["t"]
            for row, status in zip(rows, states, strict=True)
            if status == "undefined"
        ]
        final_breach_start = None
        for row, status in zip(reversed(rows), reversed(states), strict=True):
            if status != "fail":
                break
            final_breach_start = row["t"]
        result[name] = {
            "field": field,
            "limit": limit,
            "comparison": ">=" if at_least else "<=",
            "first_breach_s": failures[0] if failures else None,
            "first_pass_s": passes[0] if passes else None,
            "first_undefined_s": undefined[0] if undefined else None,
            "final_breach_start_s": final_breach_start,
            "failed_frames": len(failures),
            "undefined_frames": len(undefined),
            "final_value": rows[-1][field],
            "final_status": states[-1],
        }
    fraction_times = [
        row["t"] for row in rows if row.get("solid_fraction_mae") is not None
    ]
    result["concentration"].update(
        {
            "instantaneous_valid_frames": len(fraction_times),
            "instantaneous_unavailable_frames": len(rows) - len(fraction_times),
            "last_instantaneous_valid_s": fraction_times[-1]
            if fraction_times
            else None,
        }
    )
    return result


def candidate_step_log(candidate: Path) -> dict[int, int]:
    """Recover saved iteration counts for older frames that lack step metadata."""
    log = candidate.parent / f"{candidate.name}.stdout.log"
    if not log.exists():
        return {}
    return {
        round(float(t)): int(step)
        for t, step in re.findall(
            r"^t=(\d+(?:\.\d+)?) steps=(\d+)", log.read_text(), re.MULTILINE
        )
    }


def reference_state(path: Path):
    """Read the six actual upstream restart variables, excluding covered parents."""
    import h5py

    with h5py.File(path) as f:
        scale = f["Scale"].attrs
        length, height, gravity = (
            float(scale[k][0]) for k in ("length", "height", "gravity")
        )
        speed = np.sqrt(length * gravity)
        time = f["TimeProps"].attrs
        t = float(time["cur_time"][0] * time["TIME_SCALE"][0])
        e = f["ElemTable"]
        active = (e["adapted_"][:] > 0) & (e["refined_"][:] == 0)
        x, y = (e[f"coord_{axis}"][:][active] * length for axis in ("X", "Y"))
        dx, dy = (e[f"dx_{axis}"][:][active] * length for axis in ("X", "Y"))
        bounds = np.column_stack((x - dx / 2, y - dy / 2, x + dx / 2, y + dy / 2))
        h = e["state_vars_h"][:][active] * height
        hs = e["state_vars_h_liq"][:][active] * height
        momenta = [
            e[f"state_vars_{name}"][:][active] * height * speed
            for name in ("hVx_sol", "hVy_sol", "hVx_liq", "hVy_liq")
        ]
        state = np.stack((hs, h - hs, *momenta))
        return t, bounds, dx * dy, state


def metrics(u, x, y, area):
    h = u[0] + u[1]
    wet = h > 0.1
    vs = np.divide(
        np.hypot(u[2], u[3]), u[0], out=np.zeros_like(h), where=wet & (u[0] > 0.001)
    )
    vf = np.divide(
        np.hypot(u[4], u[5]), h, out=np.zeros_like(h), where=wet & (u[1] > 0.001)
    )
    return {
        "solid_volume_m3": float(np.sum(u[0] * area)),
        "fluid_volume_m3": float(np.sum(u[1] * area)),
        "solid_peak_speed": float(np.max(vs)),
        "fluid_peak_speed": float(np.max(vf)),
        "runout_m": float(np.max(np.hypot(x[wet] - PILE.x, y[wet] - PILE.y)))
        if wet.any()
        else 0,
        "area_m2": float(np.broadcast_to(area, h.shape)[wet].sum()),
        "negative_phase_cells": int(np.count_nonzero((u[:2] < 0).any(axis=0))),
    }


def native_width_counts(u, area):
    """Count native leaf widths above the wet and shallow-active depth thresholds."""
    depth = u[0] + u[1]
    width = np.sqrt(area)

    def counts(mask):
        sizes, values = np.unique(np.round(width[mask], 3), return_counts=True)
        return {
            str(size): int(count) for size, count in zip(sizes, values, strict=True)
        }

    return {
        "leaf_count": int(area.size),
        "wet_width_counts": counts(depth > 0.1),
        "active_width_counts": counts(depth > 0.001),
        "max_depth_m": float(depth.max()),
    }


def main(candidate: Path, output: Path, until: int):
    output.mkdir(parents=True, exist_ok=True)
    with rasterio.open(ROOT / "colimacoarse.tif") as d:
        west, south, east, north = d.bounds
        grid = Grid(d.read(1)[::-1], 20, west + 10, south + 10, "EPSG:32613")
    ref_env, cand_env = (
        np.zeros_like(grid.b, dtype=float),
        np.zeros_like(grid.b, dtype=float),
    )
    rows, cc_errors, native_resolution, trace = [], [], [], []
    candidate_steps = candidate_step_log(candidate)
    peak_keys = ("runout_m", "solid_peak_speed", "fluid_peak_speed")
    ref_peaks = dict.fromkeys(peak_keys, 0.0)
    cand_peaks = dict.fromkeys(peak_keys, 0.0)
    snapshots = {}
    for path in sorted((ROOT / "reference/restart").glob("*.h5")):
        try:
            t, bounds, area, u = reference_state(path)
        except (OSError, KeyError):
            # A reference process can still be writing its latest snapshot.
            continue
        k = round(t)
        if abs(t - k) < 1e-6 and k <= until:
            snapshots[k] = path
    for k in sorted(snapshots):
        file = candidate / f"{k:04d}.npz"
        if not file.exists():
            continue
        t, bounds, area, u = reference_state(snapshots[k])
        center = (bounds[:, :2] + bounds[:, 2:]) / 2
        row_ref = metrics(u, center[:, 0], center[:, 1], area)
        native_resolution.append({"t": k, **native_width_counts(u, area)})
        # Preserve raw upstream invalidity in the stats. Only tiny roundoff
        # negatives may be zeroed for wet-area comparisons.
        if u[:2].min() < -1e-8:
            raise ValueError(f"Invalid upstream phase depth at t={t:g}")
        rphase = np.stack(
            [rasterize_cells(bounds, np.maximum(a, 0), grid) for a in u[:2]]
        )
        np.testing.assert_allclose(
            rphase.sum(axis=(1, 2)) * grid.dx**2,
            [row_ref["solid_volume_m3"], row_ref["fluid_volume_m3"]],
            rtol=1e-8,
            atol=1e-4,
        )
        with np.load(file) as z:
            cu = z["u"].astype(np.float64)
            candidate_step = (
                int(z["step"].item()) if "step" in z else candidate_steps.get(k)
            )
        factor = cu.shape[1] // grid.ny
        if factor < 1 or cu.shape[1:] != (grid.ny * factor, grid.nx * factor):
            raise ValueError("Candidate must align with original 20 m raster")
        dx = 20 / factor
        xx, yy = np.meshgrid(
            west + dx / 2 + np.arange(cu.shape[2]) * dx,
            south + dx / 2 + np.arange(cu.shape[1]) * dx,
        )
        row_cand = metrics(cu, xx, yy, dx**2)
        cphase = cu[:2].reshape(2, grid.ny, factor, grid.nx, factor).mean(axis=(2, 4))
        rh, ch = rphase.sum(axis=0), cphase.sum(axis=0)
        np.maximum(ref_env, rh, out=ref_env)
        np.maximum(cand_env, ch, out=cand_env)
        both = (rh > 0.1) & (ch > 0.1)
        fraction_error = None
        if both.any():
            fraction_error = float(
                np.mean(np.abs(rphase[0][both] / rh[both] - cphase[0][both] / ch[both]))
            )
            cc_errors.append(fraction_error)
        frame_metrics = depth_comparison(rh, ch, grid.dx)
        envelope_metrics = depth_comparison(ref_env, cand_env, grid.dx)
        wet = (rh > 0.1) | (ch > 0.1)
        for key in peak_keys:
            ref_peaks[key] = max(ref_peaks[key], row_ref[key])
            cand_peaks[key] = max(cand_peaks[key], row_cand[key])
        ref_step = int(snapshots[k].stem.rsplit("_i", 1)[1])
        entry = {
            "t": k,
            "reference_step": ref_step,
            "candidate_step": candidate_step,
            "reference_mean_dt_s": None,
            "candidate_mean_dt_s": None,
            "reference_runout_m": row_ref["runout_m"],
            "candidate_runout_m": row_cand["runout_m"],
            "runout_difference_m": row_cand["runout_m"] - row_ref["runout_m"],
            "runout_relative_error": relative_error(
                row_cand["runout_m"], row_ref["runout_m"]
            ),
            "maximum_runout_relative_error": relative_error(
                cand_peaks["runout_m"], ref_peaks["runout_m"]
            ),
            "frame_footprint_iou": frame_metrics["footprint_iou"],
            "frame_depth_rmse_m": frame_metrics["rmse_m"],
            "frame_depth_bias_m": frame_metrics["bias_m"],
            "frame_depth_normalized_rmse": frame_metrics["normalized_rmse"],
            "frame_solid_depth_normalized_rmse": normalized_depth_error(
                rphase[0], cphase[0], wet
            ),
            "frame_fluid_depth_normalized_rmse": normalized_depth_error(
                rphase[1], cphase[1], wet
            ),
            "sampled_maximum_footprint_iou": envelope_metrics["footprint_iou"],
            "sampled_maximum_depth_rmse_m": envelope_metrics["rmse_m"],
            "sampled_maximum_depth_bias_m": envelope_metrics["bias_m"],
            "sampled_maximum_depth_normalized_rmse": envelope_metrics[
                "normalized_rmse"
            ],
            "solid_fraction_mae": fraction_error,
            "mean_solid_fraction_mae": float(np.mean(cc_errors)) if cc_errors else None,
        }
        for phase in ("solid", "fluid"):
            key = f"{phase}_peak_speed"
            entry[f"reference_{phase}_speed_m_s"] = row_ref[key]
            entry[f"candidate_{phase}_speed_m_s"] = row_cand[key]
            entry[f"{phase}_speed_relative_error"] = relative_error(
                row_cand[key], row_ref[key]
            )
            entry[f"peak_{phase}_speed_relative_error"] = relative_error(
                cand_peaks[key], ref_peaks[key]
            )
            volume_key = f"{phase}_volume_m3"
            for model, current, initial in (
                ("reference", row_ref, rows[0] if rows else row_ref),
                ("candidate", row_cand, rows[1] if rows else row_cand),
            ):
                initial_volume = initial[volume_key]
                entry[f"{model}_{phase}_inventory_change"] = (
                    (current[volume_key] - initial_volume) / initial_volume
                    if initial_volume
                    else None
                )
        if trace:
            previous = trace[-1]
            for model in ("reference", "candidate"):
                step_key = f"{model}_step"
                before, after = previous[step_key], entry[step_key]
                if before is not None and after is not None and after > before:
                    entry[f"{model}_mean_dt_s"] = (k - previous["t"]) / (after - before)
        trace.append(entry)
        rows.extend(
            [
                {"t": k, "model": "Titan2D", **row_ref},
                {"t": k, "model": "titan3d", **row_cand},
            ]
        )
    if not rows:
        raise ValueError("No shared saved states")
    times = [r["t"] for r in rows if r["model"] == "Titan2D"]
    with (output / "time_series.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with (output / "error-trace.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(trace[0]))
        writer.writeheader()
        writer.writerows(trace)
    history = screening_history(trace)
    (output / "error-trace-summary.json").write_text(json.dumps(history, indent=2))
    total = depth_comparison(ref_env, cand_env, 20)
    ref = [r for r in rows if r["model"] == "Titan2D"]
    cand = [r for r in rows if r["model"] == "titan3d"]

    runout_error = relative_error(cand[-1]["runout_m"], ref[-1]["runout_m"])
    maximum_runout_error = relative_error(
        max(r["runout_m"] for r in cand), max(r["runout_m"] for r in ref)
    )
    runout_gate = runout_acceptance(ref[-1], cand[-1], maximum_runout_error)
    speed_errors = {
        phase: relative_error(
            max(r[f"{phase}_peak_speed"] for r in cand),
            max(r[f"{phase}_peak_speed"] for r in ref),
        )
        for phase in ("solid", "fluid")
    }
    concentration_mae = float(np.mean(cc_errors)) if cc_errors else None
    result = {
        "candidate": candidate.name,
        "requested_end_s": until,
        "shared_times": times,
        "complete": times == list(range(until + 1)),
        "comparison_grid_dx_m": grid.dx,
        "candidate_output_dx_m": dx,
        "maximum_depth": total,
        "final_depth": depth_metrics(rh, ch, 20),
        "final_runout_error": runout_error,
        "maximum_runout_error": maximum_runout_error,
        "runout_acceptance": runout_gate,
        "peak_speed_errors": speed_errors,
        "solid_fraction_mae": concentration_mae,
        "screening": {
            **{
                name: details["final_status"] == "pass"
                for name, details in history.items()
            },
            "runout": runout_gate["pass"],
        },
        "reference_final": ref[-1],
        "candidate_final": cand[-1],
        "dem_sha256": hashlib.sha256(
            (ROOT / "colimacoarse.tif").read_bytes()
        ).hexdigest(),
    }
    (output / "metrics.json").write_text(json.dumps(result, indent=2))
    (output / "reference-native-resolution.json").write_text(
        json.dumps(native_resolution, indent=2)
    )
    np.savez_compressed(
        output / "maximum_depth.npz", reference=ref_env, candidate=cand_env
    )
    print(json.dumps(result, indent=2))
    return result


def plot_report(output: Path) -> None:
    """Render the saved comparison without rerunning the simulations."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import PowerNorm

    report = json.loads((output / "metrics.json").read_text())
    times = report["shared_times"]
    subtitle = f"Colima • shared {times[0]}–{times[-1]} s outputs"
    manifest_path = ROOT / report["candidate"] / "manifest.json"
    candidate_title = "titan3d"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        dx = manifest["dx"]
        resolution = (
            f"{dx:g}–{2 * dx:g} m AMR" if manifest["amr"] else f"{dx:g} m uniform"
        )
        candidate_title += f" ({resolution})"
    with np.load(output / "maximum_depth.npz") as data:
        reference, candidate = data["reference"], data["candidate"]
    with rasterio.open(ROOT / "colimacoarse.tif") as dem:
        west, south = dem.bounds.left, dem.bounds.bottom
    wet = (reference > 0.1) | (candidate > 0.1)
    j, i = np.nonzero(wet)
    j0, j1 = max(0, j.min() - 5), min(reference.shape[0], j.max() + 6)
    i0, i1 = max(0, i.min() - 5), min(reference.shape[1], i.max() + 6)
    window = np.s_[j0:j1, i0:i1]
    extent = (west + 20 * i0, west + 20 * i1, south + 20 * j0, south + 20 * j1)
    extent = tuple(v / 1000 for v in extent)
    upper = max(float(reference.max()), float(candidate.max()))
    difference = candidate - reference
    lim = max(float(np.abs(difference[wet]).max()), 0.01)
    fig, axes = plt.subplots(1, 3, figsize=(12, 5), layout="constrained")
    for ax, array, title in zip(
        axes[:2],
        (reference, candidate),
        ("Titan2D 4.2.0", candidate_title),
        strict=True,
    ):
        im = ax.imshow(
            np.ma.masked_where(array[window] <= 0.1, array[window]),
            origin="lower",
            extent=extent,
            norm=PowerNorm(gamma=0.5, vmin=0.1, vmax=upper),
            cmap="viridis",
        )
        ax.set_title(title)
    fig.colorbar(
        im, ax=axes[:2], shrink=0.75, label="Sampled maximum depth (m, √ scale)"
    )
    im = axes[2].imshow(
        np.ma.masked_where(~wet[window], difference[window]),
        origin="lower",
        extent=extent,
        vmin=-lim,
        vmax=lim,
        cmap="RdBu_r",
    )
    axes[2].set_title("titan3d − Titan2D")
    fig.colorbar(im, ax=axes[2], shrink=0.75, label="Depth difference (m)")
    for ax in axes:
        ax.set_xlabel("Easting (km)")
        ax.set_ylabel("Northing (km)")
        ax.ticklabel_format(useOffset=False)
    fig.suptitle(f"{subtitle} • 20 m raster • h > 0.1 m")
    fig.savefig(output / "depth-comparison.png", dpi=160)
    plt.close(fig)

    with (output / "time_series.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    fig, axes = plt.subplots(2, 3, figsize=(13, 7), layout="constrained")
    for model, style in (("Titan2D", "-"), ("titan3d", "--")):
        selected = [row for row in rows if row["model"] == model]
        time = [float(row["t"]) for row in selected]
        for ax, key, label in (
            (axes[0, 0], "runout_m", "Runout (m)"),
            (axes[0, 1], "solid_volume_m3", "Solid volume (m³)"),
            (axes[0, 2], "fluid_volume_m3", "Fluid volume (m³)"),
            (axes[1, 0], "solid_peak_speed", "Solid peak speed (m/s)"),
            (axes[1, 1], "fluid_peak_speed", "Fluid peak speed (m/s)"),
            (axes[1, 2], "area_m2", "Wet area (m²)"),
        ):
            ax.plot(time, [float(row[key]) for row in selected], style, label=model)
            ax.set(xlabel="Simulated time (s)", ylabel=label)
    axes[0, 0].legend()
    fig.suptitle(f"{subtitle} • {candidate_title}")
    fig.savefig(output / "time-comparison.png", dpi=160)
    plt.close(fig)
    if (output / "error-trace.csv").exists():
        plot_error_trace(output, f"{subtitle} • {candidate_title}")


def plot_error_trace(output: Path, title: str) -> None:
    """Plot the unchanged screening budgets along the common-time trajectory."""
    import matplotlib.pyplot as plt

    with (output / "error-trace.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    time = [float(row["t"]) for row in rows]

    def series(key, scale=1):
        return [float(row[key]) * scale if row[key] else np.nan for row in rows]

    fig, axes = plt.subplots(3, 2, figsize=(12, 11), layout="constrained")
    panels = (
        (
            axes[0, 0],
            "Runout error (%)",
            10,
            "Endpoint limit",
            (
                ("runout_relative_error", "At saved time", 100),
                ("maximum_runout_relative_error", "Maximum through time", 100),
            ),
        ),
        (
            axes[0, 1],
            "Peak speed error (%)",
            20,
            "Peak limit",
            (
                ("peak_solid_speed_relative_error", "Solid peak through time", 100),
                ("peak_fluid_speed_relative_error", "Fluid peak through time", 100),
            ),
        ),
        (
            axes[1, 0],
            "Footprint IoU",
            0.7,
            "Envelope limit",
            (
                ("frame_footprint_iou", "At saved time", 1),
                ("sampled_maximum_footprint_iou", "Maximum-depth envelope", 1),
            ),
        ),
        (
            axes[1, 1],
            "Normalized depth RMSE (%)",
            20,
            "Envelope limit",
            (
                ("frame_depth_normalized_rmse", "At saved time", 100),
                (
                    "sampled_maximum_depth_normalized_rmse",
                    "Maximum-depth envelope",
                    100,
                ),
            ),
        ),
        (
            axes[2, 0],
            "Solid fraction MAE (percentage points)",
            10,
            "Mean limit",
            (
                ("solid_fraction_mae", "At saved time", 100),
                ("mean_solid_fraction_mae", "Mean through time", 100),
            ),
        ),
    )
    for ax, ylabel, limit, limit_label, fields in panels:
        for idx, (key, label, scale) in enumerate(fields):
            ax.plot(
                time,
                series(key, scale),
                "--" if idx == 0 else "-",
                label=label,
                linewidth=1.5,
            )
        ax.axhline(limit, color="0.4", linestyle=":", label=limit_label)
        ax.set(xlabel="Simulated time (s)", ylabel=ylabel)
        ax.grid(alpha=0.2)
        ax.legend(fontsize=8, loc="best")
    axes[1, 0].set_ylim(0, 1.05)
    axes[1, 1].set_yscale("symlog", linthresh=20)
    axes[1, 1].set_ylim(bottom=0)
    axes[1, 1].set_ylabel("Normalized depth RMSE (%) · symlog scale")
    concentration_times = [float(row["t"]) for row in rows if row["solid_fraction_mae"]]
    if concentration_times and concentration_times[-1] < time[-1]:
        axes[2, 0].axvspan(
            concentration_times[-1],
            time[-1],
            color="0.3",
            alpha=0.1,
            label="No new mutually wet frames",
        )
        axes[2, 0].legend(fontsize=8, loc="best")
    ax = axes[2, 1]
    for phase, color in (("solid", "C0"), ("fluid", "C1")):
        for model, style, label in (
            ("reference", "-", "Titan2D"),
            ("candidate", "--", "titan3d"),
        ):
            ax.plot(
                time,
                series(f"{model}_{phase}_inventory_change", 100),
                style,
                color=color,
                label=f"{label} {phase}",
            )
    ax.set(xlabel="Simulated time (s)", ylabel="Phase inventory change from t = 0 (%)")
    ax.grid(alpha=0.2)
    ax.legend(fontsize=8, loc="best")
    fig.suptitle(f"{title}\nError progression at matched saved times")
    fig.savefig(output / "error-trace.png", dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("candidate", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--until", type=int, default=150)
    p.add_argument("--figures", action="store_true")
    a = p.parse_args()
    main(a.candidate, a.output, a.until)
    if a.figures:
        plot_report(a.output)
