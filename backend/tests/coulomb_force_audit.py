"""Separate HLL pressure and advective/numerical transport on saved states.

The source integrals in the original candidate manifest use live float64
states. This observational replay reconstructs the pressure/transport split
from its stored float32 state. Both are density-normalized momentum rates.
"""

import json
from pathlib import Path

import matplotlib


matplotlib.use("Agg")
import numpy as np
import matplotlib.pyplot as plt
from coulomb_colima import EXPERIMENTS

from titan3d.core.titan2d_method import (
    Titan2DScale,
    hll_flux,
    physical_flux,
    limited_derivatives,
    pressure_coefficient,
)


def face_pressure(left, right, kl, kr, gl, gr, axis, dry):
    _, cl, ul = physical_flux(left, kl, gl, axis, dry)
    _, cr, ur = physical_flux(right, kr, gr, axis, dry)
    wet_l, wet_r = left[0] >= dry, right[0] >= dry
    sl = np.minimum(ul - cl, ur - cr)
    sr = np.maximum(ul + cl, ur + cr)
    sl = np.minimum(np.where(~wet_l, ur - 2 * cr, np.where(~wet_r, ul - 2 * cl, sl)), 0)
    sr = np.maximum(np.where(~wet_l, ur + 2 * cr, np.where(~wet_r, ul + 2 * cl, sr)), 0)
    pl, pr = 0.5 * left[0] * cl**2, 0.5 * right[0] * cr**2
    return np.divide(sr * pl - sl * pr, sr - sl, out=np.zeros_like(sl), where=sr > sl)


def momentum_split(u, g, dx, scale, phi_bed, phi_int):
    k = pressure_coefficient(u, limited_derivatives(u, dx), scale, phi_bed, phi_int)
    p = np.pad(u, ((0, 0), (1, 1), (1, 1)))
    pk = np.pad(k, 1, mode="edge")
    pg = np.pad(g[2], 1, mode="edge")
    xargs = (
        p[:, 1:-1, :-1],
        p[:, 1:-1, 1:],
        pk[1:-1, :-1],
        pk[1:-1, 1:],
        pg[1:-1, :-1],
        pg[1:-1, 1:],
        0,
        scale.dry_depth,
    )
    yargs = (
        p[:, :-1, 1:-1],
        p[:, 1:, 1:-1],
        pk[:-1, 1:-1],
        pk[1:, 1:-1],
        pg[:-1, 1:-1],
        pg[1:, 1:-1],
        1,
        scale.dry_depth,
    )
    fx, fy = hll_flux(*xargs), hll_flux(*yargs)
    px, py = face_pressure(*xargs), face_pressure(*yargs)
    pressure = -np.stack((np.diff(px, axis=1), np.diff(py, axis=0))) / dx
    transport = -(np.diff(fx, axis=2) + np.diff(fy, axis=1))[1:] / dx
    return pressure, transport - pressure


def main(directory: Path):
    out = directory.parent / (directory.name + "-force-split")
    out.mkdir(exist_ok=False)
    manifest = json.loads((directory / "manifest.json").read_text())
    rows = json.loads((directory / "stats.json").read_text())
    scale = Titan2DScale(**manifest["scale"])
    dx = manifest["dx_m"]
    bed, internal = np.radians(
        [manifest["params"]["phi_bed_deg"], manifest["params"]["phi_int_deg"]]
    )
    with np.load(directory / "terrain-initial.npz") as data:
        g = data["gravity"]
    for i, row in enumerate(rows):
        with np.load(directory / f"frame-{i:04d}.npz") as data:
            h = data["h"]
            where = np.nonzero(h > 0)
            j1, j2 = max(0, where[0].min() - 2), min(h.shape[0], where[0].max() + 3)
            i1, i2 = max(0, where[1].min() - 2), min(h.shape[1], where[1].max() + 3)
            win = (slice(j1, j2), slice(i1, i2))
            state = np.stack(
                [data[key][win].astype(float) for key in ("h", "hu", "hv")]
            )
        pressure, advection = momentum_split(
            state, g[(slice(None), *win)], dx, scale, bed, internal
        )
        for term, array in (
            ("pressure", pressure),
            ("advection_and_hll_diffusion", advection),
        ):
            for direction, axis in enumerate("xy"):
                row[f"{term}_{axis}_m4_s2"] = float(array[direction].sum() * dx**2)
                row[f"{term}_{axis}_abs_m4_s2"] = float(
                    np.abs(array[direction]).sum() * dx**2
                )
        if row["t"] in (0, 1, 2, 5, 10, 150):
            np.savez_compressed(
                out / f"forces-{i:04d}.npz",
                pressure=pressure,
                advection_and_hll_diffusion=advection,
                window=np.array([[j1, j2], [i1, i2]]),
            )
    (out / "force-split.json").write_text(json.dumps(rows, indent=2))
    fig, axes = plt.subplots(2, 2, figsize=(13, 8), layout="constrained")
    terms = (
        "pressure",
        "advection_and_hll_diffusion",
        "gravity",
        "basal",
        "curvature",
        "internal",
    )
    for j, axis in enumerate("xy"):
        for col, kind in enumerate(("", "_abs")):
            ax = axes[j, col]
            for term in terms:
                key = f"{term}_{axis}{kind}_m4_s2"
                ax.plot(
                    [r["t"] for r in rows],
                    [r[key] for r in rows],
                    label=term.replace("_", " "),
                )
            ax.set(
                xlabel="Time (s)",
                ylabel=f"{'Absolute integral' if kind else 'Signed integral'}, {axis} (m⁴/s²)",
            )
            ax.legend(fontsize=8)
    fig.suptitle(
        "Density-normalized force terms · pressure and transport replayed from saved float32 states"
    )
    fig.savefig(out / "components.png", dpi=170)
    plt.close(fig)


if __name__ == "__main__":
    main(EXPERIMENTS / "reference-5m-quadrature")
