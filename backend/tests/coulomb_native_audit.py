"""Compare dimensional operators to saved original Titan2D corrector fields."""

import json

import h5py
import numpy as np
import rasterio
from coulomb_colima import DEM, EXPERIMENTS

from titan3d.core.curvature import reference_bed_geometry
from titan3d.core.titan2d_method import (
    Titan2DScale,
    hll_flux,
    source_terms,
    gravity_components,
    pressure_coefficient,
)


FIELDS = ("h", "hVx", "hVy")


def scalar(f, group, key, index=0):
    return float(f[group].attrs[key][index])


def audit(path):
    with h5py.File(path) as f:
        e, n = f["ElemTable"], f["NodeTable"]
        scale = Titan2DScale(scalar(f, "Scale", "length"), scalar(f, "Scale", "height"))
        grav = scalar(f, "Scale", "gravity")
        assert grav == 9.8
        H, L, V, T = scale.height, scale.length, scale.velocity, scale.time
        bed, internal = (
            scalar(f, "MatProps", "bedfrict", 1),
            scalar(f, "Integrator", "int_frict"),
        )
        step = int(scalar(f, "TimeProps", "iter"))
        dt = scalar(f, "TimeProps", "dtime")
        shear_tiny = scalar(f, "Integrator", "frict_tiny")
        assert shear_tiny == (0.1 if step <= 50 else 1e-9)
        state_scale = np.array([H, H * V, H * V])[:, None]
        flux_scale = state_scale * V
        old = np.stack([e["prev_state_vars_" + key][:] for key in FIELDS]) * state_scale
        actual = np.stack([e["state_vars_" + key][:] for key in FIELDS]) * state_scale
        gradients = (
            np.stack([e[f"d_state_vars_{i}"][:] for i in range(6)]).reshape(2, 3, -1)
            * state_scale
            / L
        )
        gradient_g = np.stack([e["d_gravity_X"][:], e["d_gravity_Y"][:]]) * grav / L
        g = np.stack([e[f"gravity_{i}"][:] for i in "XYZ"]) * grav
        curvature = np.stack([e[f"curvature_{i}"][:] for i in "XY"]) / L
        k = e["effect_kactxy_0"][:] / (H / L)
        adapted = e["adapted_"][:] > 0
        wet = old[0] > scale.dry_depth
        side = e["positive_x_side_"][:]
        neigh_proc = np.stack([e[f"neigh_proc_{i}"][:] for i in range(8)])
        node = np.stack([e[f"node_key_ndx_{4 + i}"][:] for i in range(4)])
        neighbors = np.stack([e[f"neighbor_ndx_{i}"][:] for i in range(8)])
        width = np.stack([e[f"dx_{axis}"][:] for axis in "XY"]) * L
        flux = np.stack([n["flux_" + key][:] for key in FIELDS]) * flux_scale
        indices = np.flatnonzero(adapted & np.all(neigh_proc[:4] >= 0, axis=0))
        use = indices[wet[indices]]
        calc_k = pressure_coefficient(
            old[:, use], gradients[:, :, use], scale, bed, internal
        )
        # The same native cell state, slopes and flags isolate source equations
        # and avoid confusing leaf interpolation with the corrector comparison.
        forces = source_terms(
            old[:, use],
            gradients[:, :, use],
            g[:, use],
            gradient_g[:, use],
            curvature[:, use],
            k[use],
            scale,
            bed,
            internal,
            step - 1,
        )
        transport = old[:, use].copy()
        for axis in range(2):
            positive = node[(side[use] + axis) % 4, use]
            negative = node[(side[use] + axis + 2) % 4, use]
            transport -= (
                dt * T * (flux[:, positive] - flux[:, negative]) / width[axis, use]
            )
        predicted = transport.copy()
        predicted[0] = np.maximum(predicted[0], 0)
        predicted[1:] += dt * T * forces.total
        error = np.max(np.abs(predicted - actual[:, use]), axis=1)
        # Select regular equal-level neighboring cells with a shared face node.
        face_error, face_count = 0.0, 0
        for axis in range(2):
            direction = (side[indices] + axis) % 4
            right = neighbors[direction, indices]
            good = (right >= 0) & (right < len(adapted))
            left, right = indices[good], right[good]
            left_node = node[(side[left] + axis) % 4, left]
            right_node = node[(side[right] + axis + 2) % 4, right]
            good = (
                adapted[right]
                & (left_node == right_node)
                & np.all(np.isclose(width[:, left], width[:, right]), axis=0)
                & (wet[left] | wet[right])
            )
            left, right, left_node = left[good], right[good], left_node[good]
            if len(left):
                # Dry k can be unset in an old element; it has zero flux.
                kl, kr = (
                    np.where(wet[left], k[left], 1),
                    np.where(wet[right], k[right], 1),
                )
                value = hll_flux(
                    old[:, left],
                    old[:, right],
                    kl,
                    kr,
                    g[2, left],
                    g[2, right],
                    axis,
                    scale.dry_depth,
                )
                face_error = max(
                    face_error, float(np.max(np.abs(value - flux[:, left_node])))
                )
                face_count += len(left)
        # Verify gravity and native GIS data before the flux computations.
        slopes = np.stack([e["zeta_X"][:], e["zeta_Y"][:]])
        gravity_error = float(
            np.max(np.abs(gravity_components(slopes[:, use]) - g[:, use]))
        )
        x, y = e["coord_X"][:][use] * L, e["coord_Y"][:][use] * L
        ux, ix = np.unique(x, return_inverse=True)
        uy, iy = np.unique(y, return_inverse=True)
        with rasterio.open(DEM) as dem:
            sampled = reference_bed_geometry(
                dem.read(1), dem.bounds.left, dem.bounds.top, dem.res[0], ux, uy
            )
        terrain_error = np.max(np.abs(sampled.gradient[:, iy, ix] - slopes[:, use]))
        curvature_error = np.max(
            np.abs(
                np.stack((sampled.geometry.bxx[iy, ix], sampled.geometry.byy[iy, ix]))
                - curvature[:, use]
            )
        )
        eigen = np.max(np.abs(old[1:, use] / old[0, use]), axis=0) + np.sqrt(
            k[use] * g[2, use] * old[0, use]
        )
        native_dt = min(
            0.25 * np.min(np.min(width[:, use], axis=0) / eigen),
            0.45 * np.sqrt(np.max(old[0, use]) / 9.8),
        )
        return {
            "step": step,
            "t": scalar(f, "TimeProps", "cur_time") * T,
            "dt": dt * T,
            "dt_computed": float(native_dt),
            "wet_cells": len(use),
            "equal_faces": face_count,
            "k_error": float(np.max(np.abs(calc_k - k[use]))),
            "source_corrector_max_abs_error": error.tolist(),
            "face_max_abs_error": face_error,
            "gravity_error": gravity_error,
            "terrain_gradient_error": float(terrain_error),
            "terrain_curvature_error_per_m": float(curvature_error),
            "scale": {
                "L": L,
                "H": H,
                "g": grav,
                "bed_rad": bed,
                "internal_rad": internal,
                "dry_m": scale.dry_depth,
            },
        }


if __name__ == "__main__":
    directory = EXPERIMENTS / "native-audit/restart"
    rows = []
    for step in (1, 2, 10, 20, 40, 49, 50, 51, 55):
        row = audit(directory / f"snapshot_p0000_i{step:08d}.h5")
        rows.append(row)
        print(json.dumps(row), flush=True)
    (directory.parent / "operator-audit.json").write_text(json.dumps(rows, indent=2))
