"""Audit Titan2D dry fronts, split faces and DEM geometry on native inputs.

Run: uv run --with h5py python tests/pitman_le_interface_audit.py
"""

import json

import h5py
import numpy as np
import rasterio
from rasterio.enums import Resampling
from pitman_le_colima import ROOT
from pitman_le_native_audit import FIELDS, scalar, parameters

from titan3d.core.curvature import bed_geometry
from titan3d.core.pitman_le_numerics import reference_pressure, upstream_face_flux


def flux_si(flux, height, velocity):
    """Translate total/solid native fluxes to partial-depth SI fluxes."""
    result = np.vstack((flux[1], flux[0] - flux[1], flux[2:]))
    result[:2] *= height * velocity
    result[2:] *= height * velocity**2
    return result


def compare_flux(expected, actual, mask):
    n = int(mask.sum())
    if n == 0:
        return {"faces": 0, "matching_faces": 0}
    expected, actual = expected[:, mask], actual[:, mask]
    error = np.abs(actual - expected)
    denom = np.sum(np.abs(expected), axis=1)
    relative = np.divide(error.sum(axis=1), denom, out=np.zeros(6), where=denom > 0)
    return {
        "faces": n,
        "matching_faces": int(
            np.all(np.isclose(actual, expected, atol=1e-10, rtol=1e-10), axis=0).sum()
        ),
        "max_si_abs_error": float(error.max()),
        "relative_l1_by_state": relative.tolist(),
    }


def audit_interfaces(hdf, cfg):
    e, n = hdf["ElemTable"], hdf["NodeTable"]
    old = np.stack([e[f"prev_state_vars_{key}"][:] for key in FIELDS])
    grad = (
        np.stack([e[f"d_state_vars_{i}"][:] for i in range(12)])
        .reshape(2, 6, -1)
        .transpose(1, 0, 2)
    )
    H, V, g = (cfg[key] for key in ("height_m", "velocity_scale", "gravity_m_s2"))
    eps, ratio = cfg["epsilon"], cfg["rho_f"] / cfg["rho_s"]
    wet = old[0] >= cfg["tiny"]
    # Exclude singular wet phase states and retain dry cells with their native
    # total-depth cutoff; the pinned upstream wetness factor is always one.
    eligible = (e["adapted_"][:] > 0) & (~wet | ((old[1] > 0) & (old[0] >= old[1])))
    partial = (e["Awet_"][:] > 0) & (e["Awet_"][:] < 1)
    normal = e["gravity_Z"][:] * g
    side = e["positive_x_side_"][:]
    neighbor = np.stack([e[f"neighbor_ndx_{i}"][:] for i in range(4)])
    node = np.stack([e[f"node_key_ndx_{i + 4}"][:] for i in range(4)])
    generation = e["generation_"][:]
    stored_flux = np.stack([n[f"flux_{key}"][:] for key in FIELDS])
    k, shear, _ = reference_pressure(
        old[1], old[2:4], grad[1], grad[2:4], cfg["phi_int_rad"], cfg["phi_bed_rad"]
    )
    # Use native stored pressure for dry cells (zero flux-side state) and
    # verify the reconstructed pressure coefficients on every eligible wet cell.
    stored_k = e["effect_kactxy_0"][:] / eps
    u = np.vstack((old[1] * H, (old[0] - old[1]) * H, old[2:] * H * V))
    expected_parts, actual_parts, literal_parts = [], [], []
    categories = {
        name: []
        for name in (
            "all_wet_interfaces",
            "same_width_wet_dry",
            "same_width_partial",
            "split_wet_wet",
            "split_wet_dry",
            "split_partial",
            "small_solid_phase",
        )
    }
    coarse_average = []
    for axis in (0, 1):
        split_parts = []
        for direction in (1, -1):
            ids = np.flatnonzero(eligible)
            own_side = (side[ids] + axis + (0 if direction == 1 else 2)) % 4
            other = neighbor[own_side, ids]
            valid = (other >= 0) & (other < len(eligible))
            ids, other, own_side = ids[valid], other[valid], own_side[valid]
            split = generation[ids] > generation[other]
            same = generation[ids] == generation[other]
            valid = eligible[other] & (split | (same & (direction == 1)))
            ids, other, own_side, split = (
                ids[valid],
                other[valid],
                own_side[valid],
                split[valid],
            )
            # Fine-side node holds the individual fine/coarse HLL flux. A
            # same-width face is visited from its negative-coordinate owner.
            if direction == 1:
                left, right = ids, other
            else:
                left, right = other, ids
            expected = flux_si(stored_flux[:, node[own_side, ids]], H, V)
            args = (
                u[:, left],
                u[:, right],
                stored_k[left],
                stored_k[right],
                shear[axis, left],
                shear[axis, right],
                np.full(len(left), axis),
                normal[left],
                normal[right],
                eps,
                ratio,
            )
            actual = upstream_face_flux(*args, 1e-3, total_dry=cfg["dry_m"])
            literal = upstream_face_flux(*args, 1e-30, total_dry=cfg["dry_m"])
            expected_parts.append(expected)
            actual_parts.append(actual)
            literal_parts.append(literal)
            both_wet = wet[left] & wet[right]
            one_wet = wet[left] ^ wet[right]
            any_wet = wet[left] | wet[right]
            any_partial = (partial[left] | partial[right]) & any_wet
            small_solid = (wet[left] & (u[0, left] <= 1e-3)) | (
                wet[right] & (u[0, right] <= 1e-3)
            )
            for name, mask in (
                ("all_wet_interfaces", any_wet),
                ("same_width_wet_dry", ~split & one_wet),
                ("same_width_partial", ~split & any_partial),
                ("split_wet_wet", split & both_wet),
                ("split_wet_dry", split & one_wet),
                ("split_partial", split & any_partial),
                ("small_solid_phase", small_solid),
            ):
                categories[name].append(mask)
            # Group both fine owners by the shared coarse face, including
            # dry/dry segments in the average.
            coarse_side = (side[other[split]] + axis + (2 if direction == 1 else 0)) % 4
            coarse_node = node[coarse_side, other[split]]
            split_parts.append((coarse_node, expected[:, split]))
        coarse_node = np.concatenate([part[0] for part in split_parts])
        fine_flux = np.concatenate([part[1] for part in split_parts], axis=1)
        nodes, inverse, counts = np.unique(
            coarse_node, return_inverse=True, return_counts=True
        )
        mean = np.stack(
            [
                np.bincount(inverse, weights=row, minlength=len(nodes)) / counts
                for row in fine_flux
            ]
        )
        coarse = flux_si(stored_flux[:, nodes], H, V)
        paired = counts == 2
        coarse_average.append(compare_flux(coarse, mean, paired))
    expected = np.concatenate(expected_parts, axis=1)
    actual = np.concatenate(actual_parts, axis=1)
    literal = np.concatenate(literal_parts, axis=1)
    return {
        "wet_pressure_matching_cells": int(
            np.isclose(
                k[wet & eligible], stored_k[wet & eligible], rtol=1e-12, atol=1e-12
            ).sum()
        ),
        "wet_pressure_cells": int((wet & eligible).sum()),
        "groups": {
            name: {
                "candidate": compare_flux(expected, actual, np.concatenate(masks)),
                "literal_velocity": compare_flux(
                    expected, literal, np.concatenate(masks)
                ),
            }
            for name, masks in categories.items()
        },
        "coarse_flux_equals_mean_fine_flux_by_axis": coarse_average,
    }


def dem_geometry():
    """Use the exact DEM resampling and finite differences of the 10 m run."""
    with rasterio.open(ROOT / "colimacoarse.tif") as dem:
        west, south, east, north = dem.bounds
        nx, ny = round((east - west) / 10), round((north - south) / 10)
        bed = dem.read(1, out_shape=(ny, nx), resampling=Resampling.bilinear)[
            ::-1
        ].astype(float)
    by, bx = np.gradient(bed, 10)
    geom = bed_geometry(bed, 10, True)
    return west, south, (bx, by, geom.cos_theta, geom.bxx, geom.byy)


def horn_gradient(field, resolution):
    """Pinned GIS 3×3 stencil in native north-to-south raster orientation."""
    bx = (
        (field[:-2, 2:] - field[:-2, :-2])
        + 2 * (field[1:-1, 2:] - field[1:-1, :-2])
        + (field[2:, 2:] - field[2:, :-2])
    ) / (8 * resolution)
    by = (
        (field[:-2, :-2] - field[2:, :-2])
        + 2 * (field[:-2, 1:-1] - field[2:, 1:-1])
        + (field[:-2, 2:] - field[2:, 2:])
    ) / (8 * resolution)
    return np.pad(bx, 1, mode="edge"), np.pad(by, 1, mode="edge")


def native_dem_geometry():
    """Reproduce Get_slope/Get_curvature on the original 20 m grid."""
    with rasterio.open(ROOT / "colimacoarse.tif") as dem:
        west, _, _, north = dem.bounds
        resolution = dem.res[0]
        bed = dem.read(1).astype(np.float32)
    bx, by = horn_gradient(bed, resolution)
    bxx, _ = horn_gradient(bx, resolution)
    _, byy = horn_gradient(by, resolution)
    return west, north, resolution, (bed, bx, by, bxx, byy)


def replay_native_geometry(hdf, cfg, geometry):
    """Compare GIS stencils and upstream edge-origin interpolation to HDF5."""
    west, north, dx, fields = geometry
    e = hdf["ElemTable"]
    L = cfg["length_m"]
    wet = (e["adapted_"][:] > 0) & (e["prev_state_vars_h"][:] > cfg["tiny"])
    x = (e["coord_X"][:][wet] * L - west) / dx
    y = (north - e["coord_Y"][:][wet] * L) / dx
    i, j = np.floor(x).astype(int), np.floor(y).astype(int)
    # Interior native cells use the bilinear stencil for both slopes and curvature.
    valid = (
        (i >= 1)
        & (j >= 1)
        & (i < fields[0].shape[1] - 3)
        & (j < fields[0].shape[0] - 3)
    )
    i, j, fx, fy = i[valid], j[valid], (x - i)[valid], (y - j)[valid]
    elevation, bx, by, bxx, byy = [
        f[j, i] * (1 - fx) * (1 - fy)
        + f[j, i + 1] * fx * (1 - fy)
        + f[j + 1, i] * (1 - fx) * fy
        + f[j + 1, i + 1] * fx * fy
        for f in fields
    ]
    cos = 1 / np.sqrt(1 + bx**2 + by**2)
    native = np.stack(
        (
            e["elevation_"][:][wet][valid] * L,
            e["zeta_X"][:][wet][valid],
            e["zeta_Y"][:][wet][valid],
            e["gravity_Z"][:][wet][valid],
            e["curvature_X"][:][wet][valid] / L,
            e["curvature_Y"][:][wet][valid] / L,
        )
    )
    candidate = np.stack((elevation, bx, by, cos, bxx, byy))
    error = np.abs(candidate - native)
    return {
        "cells": int(valid.sum()),
        "variables": [
            "elevation_m",
            "slope_x",
            "slope_y",
            "normal_gravity_fraction",
            "curvature_x_m_inv",
            "curvature_y_m_inv",
        ],
        "max_abs_error": np.max(error, axis=1).tolist(),
        "rmse": np.sqrt(np.mean(error**2, axis=1)).tolist(),
    }


def sample_geometry(hdf, cfg, geometry):
    """Interpolate 10 m candidate geometry to the native wet leaf centres."""
    west, south, fields = geometry
    e = hdf["ElemTable"]
    length = cfg["length_m"]
    wet = (e["adapted_"][:] > 0) & (e["prev_state_vars_h"][:] > cfg["tiny"])
    x = (e["coord_X"][:][wet] * length - west) / 10 - 0.5
    y = (e["coord_Y"][:][wet] * length - south) / 10 - 0.5
    i, j = np.floor(x).astype(int), np.floor(y).astype(int)
    valid = (
        (i >= 0)
        & (j >= 0)
        & (i + 1 < fields[0].shape[1])
        & (j + 1 < fields[0].shape[0])
    )
    i, j, fx, fy = i[valid], j[valid], (x - i)[valid], (y - j)[valid]
    native = np.stack(
        (
            e["zeta_X"][:][wet][valid],
            e["zeta_Y"][:][wet][valid],
            e["gravity_Z"][:][wet][valid],
            e["curvature_X"][:][wet][valid] / length,
            e["curvature_Y"][:][wet][valid] / length,
        )
    )
    candidate = np.stack(
        [
            f[j, i] * (1 - fx) * (1 - fy)
            + f[j, i + 1] * fx * (1 - fy)
            + f[j + 1, i] * (1 - fx) * fy
            + f[j + 1, i + 1] * fx * fy
            for f in fields
        ]
    )
    area = e["dx_X"][:][wet][valid] * e["dx_Y"][:][wet][valid] * length**2
    difference = candidate - native
    mse = np.average(difference**2, axis=1, weights=area)
    reference_energy = np.average(native**2, axis=1, weights=area)
    return {
        "cells": int(valid.sum()),
        "variables": [
            "slope_x",
            "slope_y",
            "normal_gravity_fraction",
            "curvature_x_m_inv",
            "curvature_y_m_inv",
        ],
        "rmse": np.sqrt(mse).tolist(),
        "normalized_rmse": np.sqrt(mse / np.maximum(reference_energy, 1e-300)).tolist(),
    }


def curvature_clamp_audit(hdf, cfg):
    """Measure the candidate normal-stress floor on identical native states."""
    e = hdf["ElemTable"]
    H, L, g, V = (
        cfg[key] for key in ("height_m", "length_m", "gravity_m_s2", "velocity_scale")
    )
    h = e["prev_state_vars_h"][:] * H
    hs = e["prev_state_vars_h_liq"][:] * H
    wet = (e["adapted_"][:] > 0) & (h > 0.1) & (hs > H * cfg["tiny"])
    solid = np.stack(
        [e[f"prev_state_vars_hV{a}_sol"][:][wet] * H * V / hs[wet] for a in ("x", "y")]
    )
    speed = np.hypot(*solid)
    unit = np.divide(solid, speed, out=np.zeros_like(solid), where=speed > 0)
    curvature = np.stack([e[f"curvature_{a}"][:][wet] / L for a in ("X", "Y")])
    normal = g * e["gravity_Z"][:][wet] + solid**2 * curvature
    area = e["dx_X"][:][wet] * e["dx_Y"][:][wet] * L**2
    factor = (
        (1 - cfg["rho_f"] / cfg["rho_s"]) * hs[wet] * np.tan(cfg["phi_bed_rad"]) * unit
    )
    native = -factor * normal
    clamped = -factor * np.maximum(normal, 0)
    relative = np.sum(np.abs(native - clamped) * area, axis=1) / np.maximum(
        np.sum(np.abs(native) * area, axis=1), 1e-300
    )
    negative = (normal < 0).any(axis=0)
    return {
        "wet_cells": int(wet.sum()),
        "negative_normal_area_fraction": float(area[negative].sum() / area.sum()),
        "friction_relative_l1_xy": relative.tolist(),
        "minimum_normal_acceleration_m_s2": float(normal.min()),
    }


def main():
    paths = sorted((ROOT / "reference/restart").glob("*.h5"))
    with h5py.File(paths[0]) as f:
        cfg = parameters(f)
    geometry = dem_geometry()
    native_geometry = native_dem_geometry()
    records = []
    for path in paths[1:]:
        with h5py.File(path) as f:
            t = scalar(f, "TimeProps", "cur_time") * cfg["time_scale"]
            if any(abs(t - x) < 1e-8 for x in (1, 5, 14, 20, 25, 32, 35, 50)):
                records.append(
                    {
                        "time_s": round(t),
                        "interfaces": audit_interfaces(f, cfg),
                        "terrain_geometry": sample_geometry(f, cfg, geometry),
                        "native_geometry_replay": replay_native_geometry(
                            f, cfg, native_geometry
                        ),
                        "curvature_clamp": curvature_clamp_audit(f, cfg),
                    }
                )
    output = ROOT / "native-interface-audit.json"
    output.write_text(json.dumps(records, indent=2))
    for record in records:
        groups = record["interfaces"]["groups"]
        print(
            record["time_s"],
            {
                name: (
                    values["candidate"]["matching_faces"],
                    values["candidate"]["faces"],
                    values["literal_velocity"]["matching_faces"],
                )
                for name, values in groups.items()
            },
            flush=True,
        )
    print(output)
    # The unguarded SI flux must reproduce each nonsingular stored native
    # interface, including wet/dry and split faces. The actual candidate's
    # velocity floor and raster geometry are explicitly measured differences.
    assert len(records) == 8
    for record in records:
        interfaces = record["interfaces"]
        assert (
            interfaces["wet_pressure_matching_cells"]
            == interfaces["wet_pressure_cells"]
        )
        for values in interfaces["groups"].values():
            literal = values["literal_velocity"]
            assert literal["matching_faces"] == literal["faces"]
        for face in interfaces["coarse_flux_equals_mean_fine_flux_by_axis"]:
            assert face["matching_faces"] == face["faces"]
        assert max(record["native_geometry_replay"]["max_abs_error"]) < 1e-9


if __name__ == "__main__":
    main()
