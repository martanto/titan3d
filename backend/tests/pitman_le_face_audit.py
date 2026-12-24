"""Compare HLL face operators on identical saved 20 m Colima states.

This isolates the wave envelope and total-depth dry cutoff. The face pressure,
phase velocities, terrain, pressure coefficients and wetness factor (one) are
shared so that differences here do not conflate distinct mesh or state inputs.
"""

import csv
import json
from pathlib import Path

import numpy as np
import rasterio
from pitman_le_colima import ROOT

from titan3d.core.grid import Grid
from titan3d.core.params import FlowModel, FlowParams, TwoPhaseParams
from titan3d.core.pitman_le import PhaseState, PitmanLeSolver, centred
from titan3d.core.pitman_le_numerics import (
    physical_flux,
    phase_velocities,
    upstream_face_flux,
    upstream_terrain_source,
)


def literal_wave_hll(ul, ur, kl, kr, shl, shr, axis, gl, gr, epsilon, ratio, dry):
    """SI form of the wet/wet and wet/dry bounds in upstream riemannflux()."""
    vl = phase_velocities(ul, dry)
    vr = phase_velocities(ur, dry)
    sl, fl = np.where(axis == 0, vl[0], vl[1]), np.where(axis == 0, vl[2], vl[3])
    sr, fr = np.where(axis == 0, vr[0], vr[1]), np.where(axis == 0, vr[2], vr[3])
    al = np.sqrt(gl * (kl * ul[0] + ul[1] / epsilon))
    ar = np.sqrt(gr * (kr * ur[0] + ur[1] / epsilon))
    left_dry, right_dry = ul[0] + ul[1] == 0, ur[0] + ur[1] == 0
    low = np.minimum(0, np.minimum(np.minimum(sl, fl) - al, np.minimum(sr, fr) - ar))
    high = np.maximum(0, np.maximum(np.maximum(sl, fl) + al, np.maximum(sr, fr) + ar))
    low = np.where(left_dry, np.minimum(0, np.minimum(sr, fr) - 2 * ar), low)
    low = np.where(right_dry, np.minimum(0, np.minimum(sl, fl) - 2 * al), low)
    high = np.where(left_dry, np.maximum(0, np.maximum(sr, fr) + 2 * ar), high)
    high = np.where(right_dry, np.maximum(0, np.maximum(sl, fl) + 2 * al), high)
    left_flux = physical_flux(ul, kl, shl, axis, gl, ratio, dry)
    right_flux = physical_flux(ur, kr, shr, axis, gr, ratio, dry)
    return np.divide(
        high * left_flux - low * right_flux + low * high * (ur - ul),
        high - low,
        out=np.zeros_like(left_flux),
        where=high > low,
    )


def weighted_difference(actual, reference, weights):
    denominator = np.sum(np.abs(reference) * weights, axis=-1)
    numerator = np.sum(np.abs(actual - reference) * weights, axis=-1)
    return np.divide(
        numerator,
        denominator,
        out=np.full_like(denominator, np.nan),
        where=denominator > 0,
    )


def audit(candidate: Path, output: Path, times: list[int]):
    import h5py

    manifest = json.loads((candidate / "manifest.json").read_text())
    if manifest["dx"] != 20 or manifest["amr"]:
        raise ValueError("This operator audit expects the uniform 20 m candidate")
    with rasterio.open(ROOT / "colimacoarse.tif") as dem:
        grid = Grid(
            dem.read(1)[::-1].astype(float),
            20,
            dem.bounds.left + 10,
            dem.bounds.bottom + 10,
        )
    first = sorted((ROOT / "reference/restart").glob("*.h5"))[0]
    with h5py.File(first) as hdf:
        scale = hdf["Scale"].attrs
        height = float(scale["height"][0])
        length = float(scale["length"][0])
        gravity = float(scale["gravity"][0])
        reference_dry = height * float(hdf["TitanSimulation"].attrs["GEOFLOW_TINY"][0])
        reference_shear = (
            float(hdf["Integrator"].attrs["frict_tiny"][0])
            * np.sqrt(gravity * length)
            / length
        )
    material = TwoPhaseParams(
        reference_length_m=manifest["material"]["reference_length_m"],
        reference_height_m=manifest["material"]["reference_height_m"],
        gravity=gravity,
    )
    params = FlowParams(
        model=FlowModel.PITMAN_LE, phi_bed_deg=27, phi_int_deg=37, two_phase=material
    )
    solver = PitmanLeSolver(grid, params)
    rows = []
    for t in times:
        with np.load(candidate / f"{t:04d}.npz") as data:
            state = PhaseState(data["u"].astype(float), t=float(t))
        state.box = solver._wet_box(state.u, (slice(0, grid.ny), slice(0, grid.nx)))
        mesh, u, win = solver._leaf_state(state)
        # This report replays the historical centred-pressure baseline.
        k, shear = solver._centred_pressure(mesh, u)
        normal_g = material.gravity * mesh.restrict(solver.geom.cos_theta[win])
        h = u[0] + u[1]
        active = (h[mesh.left] > 0) | (h[mesh.right] > 0)
        left, right, axis = mesh.left[active], mesh.right[active], mesh.axis[active]
        lengths = mesh.length[active]
        ul, ur = u[:, left], u[:, right]
        args = (
            k[left],
            k[right],
            shear[axis, left],
            shear[axis, right],
            axis,
            normal_g[left],
            normal_g[right],
            material.reference_epsilon,
            material.ratio,
            params.h_dry,
        )
        actual = upstream_face_flux(ul, ur, *args, guarded=True)
        literal = literal_wave_hll(ul, ur, *args)
        ul_dry, ur_dry = ul.copy(), ur.copy()
        ul_dry[:, ul[:2].sum(axis=0) < reference_dry] = 0
        ur_dry[:, ur[:2].sum(axis=0) < reference_dry] = 0
        literal_dry = literal_wave_hll(ul_dry, ur_dry, *args)
        wave_error = weighted_difference(actual[:2], literal[:2], lengths)
        dry_error = weighted_difference(literal[:2], literal_dry[:2], lengths)
        v = phase_velocities(u, params.h_dry)
        strain = np.stack((centred(mesh, v[0])[1], centred(mesh, v[1])[0]))
        corrected_shear = np.where(np.abs(strain) > reference_shear, shear, 0)
        bed_grad = np.stack([mesh.restrict(a[win]) for a in solver.bed_gradient])
        depth_grad = centred(mesh, h)
        source_args = (
            normal_g,
            bed_grad,
            depth_grad,
            material.reference_epsilon,
            material.ratio,
        )
        actual_source = upstream_terrain_source(u, k, shear, *source_args)
        corrected_source = upstream_terrain_source(u, k, corrected_shear, *source_args)
        source_error = weighted_difference(
            actual_source[:2], corrected_source[:2], mesh.area
        )
        wet = h > reference_dry
        rows.append(
            {
                "t": t,
                "active_faces": int(active.sum()),
                "solid_mass_flux_wave_bound_relative_l1": float(wave_error[0]),
                "fluid_mass_flux_wave_bound_relative_l1": float(wave_error[1]),
                "solid_mass_flux_dry_cutoff_relative_l1": float(dry_error[0]),
                "fluid_mass_flux_dry_cutoff_relative_l1": float(dry_error[1]),
                "wet_leaves_with_corrector_shear_deadband_difference": int(
                    np.count_nonzero(wet & (corrected_shear != shear).any(axis=0))
                ),
                "solid_x_terrain_source_deadband_relative_l1": float(source_error[0]),
                "solid_y_terrain_source_deadband_relative_l1": float(source_error[1]),
            }
        )
    output.mkdir(parents=True, exist_ok=True)
    with (output / "face-operator-audit.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    audit(
        ROOT / "uniform-20m-full",
        ROOT / "uniform-20m-full-stepwise",
        [0, 1, 5, 14, 32, 42, 50, 95, 150],
    )
