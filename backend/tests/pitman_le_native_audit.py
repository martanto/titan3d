"""Replay a saved native Titan2D corrector step from original HDF5 arrays.

Run with uv run --with h5py python tests/pitman_le_native_audit.py.
The source formulas are kept independent of the candidate step integrator.
"""

import json
import argparse
from pathlib import Path

import h5py
import numpy as np
from pitman_le_colima import PILE, ROOT, colima_params

from titan3d.core.pitman_le_numerics import (
    apply_drag,
    phase_velocities,
    reference_pressure,
    upstream_face_flux,
    upstream_terrain_source,
)


FIELDS = ("h", "h_liq", "hVx_sol", "hVy_sol", "hVx_liq", "hVy_liq")


def scalar(hdf, group, name, index=0):
    return float(hdf[group].attrs[name][index])


def parameters(hdf):
    scale = {
        name: scalar(hdf, "Scale", name)
        for name in (
            "height",
            "length",
            "gravity",
            "epsilon",
            "frict_tiny",
            "max_negligible_height",
        )
    }
    H, L, g = (scale[name] for name in ("height", "length", "gravity"))
    material = colima_params().two_phase
    p = colima_params()
    actual = {
        "length_m": L,
        "height_m": H,
        "gravity_m_s2": g,
        "rho_s": scalar(hdf, "MatProps", "den_solid"),
        "rho_f": scalar(hdf, "MatProps", "den_fluid"),
        "viscosity": scalar(hdf, "MatProps", "viscosity"),
        "terminal_velocity": scalar(hdf, "MatProps", "v_terminal"),
        "phi_bed_rad": scalar(hdf, "MatProps", "bedfrict", 1),
        "phi_int_rad": scalar(hdf, "Integrator", "int_frict"),
        "pile_x": scalar(hdf, "PileProps", "xCen") * L,
        "pile_y": scalar(hdf, "PileProps", "yCen") * L,
        "pile_height": scalar(hdf, "PileProps", "pileheight") * H,
        "pile_radius": scalar(hdf, "PileProps", "majorrad") * L,
        "pile_fraction": scalar(hdf, "PileProps", "vol_fract"),
    }
    expected = (
        material.reference_length_m,
        material.reference_height_m,
        material.gravity,
        material.rho_s,
        material.rho_f,
        material.viscosity,
        material.terminal_velocity,
        np.radians(p.phi_bed_deg),
        np.radians(p.phi_int_deg),
        PILE.x,
        PILE.y,
        PILE.height,
        PILE.radius,
        PILE.solid_fraction,
    )
    np.testing.assert_allclose(list(actual.values()), expected, rtol=1e-12, atol=1e-12)
    assert scalar(hdf, "MatProps", "gamma") == 1
    assert scalar(hdf, "Integrator", "order") == 1
    assert scalar(hdf, "MatProps", "flow_type") == 0
    assert scalar(hdf, "PileProps", "pile_type") == 1
    assert scalar(hdf, "PileProps", "minorrad") * L == PILE.radius
    assert (
        scalar(hdf, "PileProps", "initialVx")
        == scalar(hdf, "PileProps", "initialVy")
        == 0
    )
    V = np.sqrt(g * L)
    return {
        **actual,
        "epsilon": scale["epsilon"],
        "tiny": scale["max_negligible_height"],
        "frict_tiny": scale["frict_tiny"],
        "velocity_scale": V,
        "time_scale": L / V,
        "dry_m": H * scale["max_negligible_height"],
        "velocity_tiny_m_s": V * scale["max_negligible_height"],
        "shear_tiny_s_inv": scale["frict_tiny"] * V / L,
        "gamma": 1,
        "order": 1,
        "flow_type": 0,
        "pile_type": 1,
    }


def replay(hdf, cfg):
    e, n = hdf["ElemTable"], hdf["NodeTable"]
    dt = scalar(hdf, "TimeProps", "dtime")
    old = np.stack([e[f"prev_state_vars_{key}"][:] for key in FIELDS])
    actual = np.stack([e[f"state_vars_{key}"][:] for key in FIELDS])
    gradients = (
        np.stack([e[f"d_state_vars_{i}"][:] for i in range(12)])
        .reshape(2, 6, -1)
        .transpose(1, 0, 2)
    )
    interior = (e["adapted_"][:] > 0) & np.all(
        [e[f"neigh_proc_{i}"][:] >= 0 for i in range(4)], axis=0
    )
    # Select cells that existed in the last corrector, with both phases wet.
    use = interior & (old[1] > cfg["tiny"]) & (old[0] - old[1] > cfg["tiny"])
    ids = np.flatnonzero(use)
    side = e["positive_x_side_"][:][ids]
    node_ndx = np.stack([e[f"node_key_ndx_{i + 4}"][:][ids] for i in range(4)])
    flux = np.stack([n[f"flux_{key}"][:] for key in FIELDS])
    transport = old[:, ids].copy()
    for axis, coord in enumerate(("X", "Y")):
        pos = node_ndx[(side + axis) % 4, np.arange(len(ids))]
        neg = node_ndx[(side + axis + 2) % 4, np.arange(len(ids))]
        transport -= dt * (flux[:, pos] - flux[:, neg]) / e[f"dx_{coord}"][:][ids]
    transport += dt * np.stack([e[f"Influx_{key}"][:][ids] for key in FIELDS])
    wet = transport[0] > cfg["tiny"]
    ids, transport = ids[wet], transport[:, wet]
    old = old[:, ids]
    grad = gradients[:, :, ids]
    H, L, g, V = (
        cfg[key] for key in ("height_m", "length_m", "gravity_m_s2", "velocity_scale")
    )
    eps, r = cfg["epsilon"], cfg["rho_f"] / cfg["rho_s"]
    friction_tiny = scalar(hdf, "Integrator", "frict_tiny")
    k, _, shear = reference_pressure(
        old[1],
        old[2:4],
        grad[1],
        grad[2:4],
        cfg["phi_int_rad"],
        cfg["phi_bed_rad"],
        friction_tiny=friction_tiny,
    )
    stored_k = e["effect_kactxy_0"][:][ids] / eps
    bed = np.stack([e[f"zeta_{a}"][:][ids] for a in ("X", "Y")])
    normal = e["gravity_Z"][:][ids]
    gravity = np.stack([e[f"gravity_{a}"][:][ids] for a in ("X", "Y")])
    curvature = np.stack([e[f"curvature_{a}"][:][ids] for a in ("X", "Y")])
    vs, vf = old[2:4] / old[1], old[4:6] / old[0]
    speed = np.hypot(*vs)
    unit = np.divide(vs, speed, out=np.zeros_like(vs), where=speed > 0)
    # Original t1–t4 in independent nondimensional variables.
    # With shear = -sin(phi)*K*sign(strain), original alphaxy = -eps*shear.
    # Use the extracted slope and its own sign, independently of candidate K.
    strain = np.stack(
        (
            (grad[2, 1] - vs[0] * grad[1, 1]) / old[1],
            (grad[3, 0] - vs[1] * grad[1, 0]) / old[1],
        )
    )
    cross = (
        np.where(np.abs(strain) > friction_tiny, np.sign(strain), 0)
        * np.sin(cfg["phi_int_rad"])
        * stored_k
    )
    terrain_s = (
        (1 - r) * (-eps * stored_k * bed - eps * cross * bed[::-1]) * old[1] * normal
        - eps * r * old[1] * normal * (grad[0] + bed)
        + old[1] * gravity
    )
    terrain_f = old[0] * gravity
    friction = (
        -(1 - r)
        * old[1]
        * unit
        * np.tan(cfg["phi_bed_rad"])
        * (normal + vs**2 * curvature)
    )
    drag = (
        (1 - r)
        * old[1]
        * (1 - old[1] / old[0]) ** -2
        * (vf - vs)
        / cfg["terminal_velocity"]
    )
    # The original corrector's y depth-gradient term omits g_z.
    terrain_s[1] -= eps * r * old[1] * (1 - normal) * grad[0, 1]
    predicted = transport.copy()
    predicted[2:4] += dt * (terrain_s + friction + drag)
    predicted[4:6] += dt * (terrain_f - drag / r)
    si = np.vstack((old[1] * H, (old[0] - old[1]) * H, old[2:] * H * V))
    candidate_terrain = upstream_terrain_source(
        si, k, shear, normal * g, bed, grad[0] * eps, eps, r, reference_gravity=g
    )
    # Isolate the stable split source update on the same post-flux states,
    # using the original cell geometry rather than the resampled raster.
    split = np.vstack(
        (transport[1] * H, (transport[0] - transport[1]) * H, transport[2:] * H * V)
    )
    dt_si = dt * cfg["time_scale"]
    split[2:] += dt_si * candidate_terrain
    v = phase_velocities(split, colima_params().h_dry)
    effective_g = np.maximum(normal * g + v[:2] ** 2 * curvature / L, 0)
    resist = (1 - r) * split[0] * effective_g * np.tan(cfg["phi_bed_rad"])
    mag = np.hypot(*split[2:4])
    split[2:4] *= np.maximum(mag - dt_si * resist, 0) / np.maximum(mag, 1e-300)
    apply_drag(split, dt_si, colima_params().two_phase, colima_params().h_dry)
    explicit = predicted[2:] * H * V
    split_relative_l2 = np.linalg.norm(split[2:] - explicit, axis=1) / np.maximum(
        np.linalg.norm(explicit, axis=1), 1e-300
    )
    errors = np.abs(predicted - actual[:, ids])
    return {
        "time_s": scalar(hdf, "TimeProps", "cur_time") * cfg["time_scale"],
        "dt_s": dt * cfg["time_scale"],
        "step": int(scalar(hdf, "TimeProps", "iter")),
        "friction_tiny": friction_tiny,
        "mixed_interior_cells": len(ids),
        "k_max_abs_error": float(np.max(np.abs(k - stored_k))),
        "k_matching_cells": int(
            np.count_nonzero(np.isclose(k, stored_k, atol=1e-12, rtol=1e-12))
        ),
        "replay_max_abs_error_by_state": np.max(errors, axis=1).tolist(),
        "replay_matching_cells": int(np.count_nonzero(np.max(errors, axis=0) < 1e-12)),
        "terrain_max_si_error": float(
            np.max(
                np.abs(candidate_terrain - H * g * np.vstack((terrain_s, terrain_f)))
            )
        ),
        "split_source_momentum_relative_l2_by_component": split_relative_l2.tolist(),
    }


def time_step(hdf, cfg):
    """Recompute get_coef_and_eigen's pre-output-clipping time step."""
    e = hdf["ElemTable"]
    h, hs = e["prev_state_vars_h"][:], e["prev_state_vars_h_liq"][:]
    wet = (e["adapted_"][:] > 0) & (h > cfg["tiny"]) & (hs > 0)
    h, hs = h[wet], hs[wet]
    solid = np.stack([e[f"prev_state_vars_hV{a}_sol"][:][wet] for a in ("x", "y")]) / hs
    fluid = np.stack([e[f"prev_state_vars_hV{a}_liq"][:][wet] for a in ("x", "y")]) / h
    k = np.abs(e["kactxy_X"][:][wet])
    sound = np.sqrt((k * hs + h - hs) * e["gravity_Z"][:][wet])
    eig = np.maximum(np.abs(solid + sound), np.abs(fluid + sound))
    stored = np.stack([e[f"eigenvxymax_{a}"][:][wet] for a in ("X", "Y")])
    width = np.minimum(e["dx_X"][:][wet], e["dx_Y"][:][wet])
    cap = 0.5 * min(
        0.5 * np.min(width / np.max(eig, axis=0)),
        0.9 * np.sqrt(np.max(h) * cfg["epsilon"] * cfg["gravity_m_s2"] / 9.8),
    )
    dt = scalar(hdf, "TimeProps", "dtime")
    return {
        "eligible_cells": int(wet.sum()),
        "eigenvalue_max_abs_error": float(np.max(np.abs(eig - stored))),
        "pre_clip_dt_s": float(cap * cfg["time_scale"]),
        "actual_dt_s": dt * cfg["time_scale"],
        "within_cap": bool(dt <= cap + 1e-12),
    }


def slopes(hdf):
    """Replay conserved-variable slopes on native cells with four equal-size neighbours."""
    e = hdf["ElemTable"]
    old = np.stack([e[f"prev_state_vars_{key}"][:] for key in FIELDS])
    stored = np.stack([e[f"d_state_vars_{i}"][:] for i in range(12)]).reshape(2, 6, -1)
    proc = np.stack([e[f"neigh_proc_{i}"][:] for i in range(4)])
    ndx = np.stack([e[f"neighbor_ndx_{i}"][:] for i in range(4)])
    gen = e["generation_"][:]
    ids = np.flatnonzero(
        (e["adapted_"][:] > 0) & (old[0] > 1e-4) & (proc >= 0).all(axis=0)
    )
    same = (ndx[:, ids] >= 0).all(axis=0) & (ndx[:, ids] < len(gen)).all(axis=0)
    ids = ids[same]
    ids = ids[(gen[ndx[:, ids]] == gen[ids]).all(axis=0)]
    side = e["positive_x_side_"][:][ids]
    result = []
    for axis, coord in enumerate(("X", "Y")):
        plus, minus = ndx[(side + axis) % 4, ids], ndx[(side + axis + 2) % 4, ids]
        q = e[f"coord_{coord}"][:]
        dp = (old[:, plus] - old[:, ids]) / (q[plus] - q[ids])
        dm = (old[:, ids] - old[:, minus]) / (q[ids] - q[minus])
        dc = (dp * (q[ids] - q[minus]) + dm * (q[plus] - q[ids])) / (q[plus] - q[minus])
        sign_p = np.where(np.abs(dp) > 1e-4, np.sign(dp), 0)
        sign_m = np.where(np.abs(dm) > 1e-4, np.sign(dm), 0)
        result.append(
            0.5
            * (sign_p + sign_m)
            * np.minimum.reduce((np.abs(dp), np.abs(dm), np.abs(dc)))
        )
    error = np.abs(np.stack(result) - stored[:, :, ids])
    return {
        "cells": len(ids),
        "matching_cells": int(np.count_nonzero(np.max(error, axis=(0, 1)) < 1e-10)),
        "max_abs_error": float(error.max()),
    }


def faces(hdf, cfg):
    """Check native equal-width completely wet HLL faces on identical inputs."""
    e, n = hdf["ElemTable"], hdf["NodeTable"]
    old = np.stack([e[f"prev_state_vars_{key}"][:] for key in FIELDS])
    grad = (
        np.stack([e[f"d_state_vars_{i}"][:] for i in range(12)])
        .reshape(2, 6, -1)
        .transpose(1, 0, 2)
    )
    H, g, V = (cfg[key] for key in ("height_m", "gravity_m_s2", "velocity_scale"))
    eps, r = cfg["epsilon"], cfg["rho_f"] / cfg["rho_s"]
    k, shear, _ = reference_pressure(
        old[1], old[2:4], grad[1], grad[2:4], cfg["phi_int_rad"], cfg["phi_bed_rad"]
    )
    good = (
        (e["adapted_"][:] > 0)
        & (e["Awet_"][:] == 1)
        & (old[1] > cfg["tiny"])
        & (old[0] - old[1] > cfg["tiny"])
    )
    normal = e["gravity_Z"][:] * g
    side = e["positive_x_side_"][:]
    neighbor = np.stack([e[f"neighbor_ndx_{i}"][:] for i in range(4)])
    node = np.stack([e[f"node_key_ndx_{i + 4}"][:] for i in range(4)])
    generation = e["generation_"][:]
    stored_flux = np.stack([n[f"flux_{key}"][:] for key in FIELDS])
    u = np.vstack((old[1] * H, (old[0] - old[1]) * H, old[2:] * H * V))
    results = []
    for axis in (0, 1):
        left = np.flatnonzero(good)
        side_index = (side[left] + axis) % 4
        right = neighbor[side_index, left]
        valid = (right >= 0) & (right < len(good))
        left, right = left[valid], right[valid]
        valid = good[right] & (generation[left] == generation[right])
        left, right = left[valid], right[valid]
        expected = stored_flux[:, node[(side[left] + axis) % 4, left]]
        expected = np.vstack((expected[1], expected[0] - expected[1], expected[2:]))
        expected[:2] *= H * V
        expected[2:] *= H * V**2
        actual = upstream_face_flux(
            u[:, left],
            u[:, right],
            k[left],
            k[right],
            shear[axis, left],
            shear[axis, right],
            np.full(len(left), axis),
            normal[left],
            normal[right],
            eps,
            r,
            1e-3,
            total_dry=cfg["dry_m"],
            guarded=False,
        )
        error = np.abs(actual - expected)
        matches = np.all(np.isclose(actual, expected, rtol=1e-10, atol=1e-10), axis=0)
        results.append(
            {
                "axis": axis,
                "faces": len(left),
                "matches": int(matches.sum()),
                "max_si_abs_error": float(error.max()),
                "matching_max_si_abs_error": float(error[:, matches].max())
                if matches.any()
                else None,
            }
        )
    return results


def initial_pile(hdf, cfg):
    """Check the nine-node initialization at the original native leaf sizes."""
    e = hdf["ElemTable"]
    L, H = cfg["length_m"], cfg["height_m"]
    x, y = e["coord_X"][:] * L, e["coord_Y"][:] * L
    dx, dy = e["dx_X"][:] * L, e["dx_Y"][:] * L
    expected = np.zeros_like(x)
    for ox, wx in ((-0.5, 1), (0.0, 2), (0.5, 1)):
        for oy, wy in ((-0.5, 1), (0.0, 2), (0.5, 1)):
            r2 = (
                (x + ox * dx - PILE.x) ** 2 + (y + oy * dy - PILE.y) ** 2
            ) / PILE.radius**2
            expected += wx * wy / 16 * PILE.height * np.maximum(1 - r2, 0)
    actual = e["state_vars_h"][:] * H
    valid = (e["adapted_"][:] > 0) & ((actual > 0) | (expected > 0))
    n = hdf["NodeTable"]
    ids = np.flatnonzero(valid)
    node_ids = np.stack(
        [e[f"node_key_ndx_{i}"][:][ids] for i in range(8)]
        + [e["node_bubble_ndx_"][:][ids]]
    )
    node_r2 = (
        (n["coord_X"][:][node_ids] * L - PILE.x) ** 2
        + (n["coord_Y"][:][node_ids] * L - PILE.y) ** 2
    ) / PILE.radius**2
    node_depth = PILE.height * np.maximum(1 - node_r2, 0)
    native_quadrature = np.array([1] * 4 + [2] * 4 + [4]) @ node_depth / 16
    return {
        "wet_cells": int(valid.sum()),
        "depth_matching_cells": int(
            np.count_nonzero(np.abs(actual[valid] - expected[valid]) < 1e-9)
        ),
        "maximum_depth_error_m": float(np.max(np.abs(actual[valid] - expected[valid]))),
        "native_node_depth_error_m": float(
            np.max(np.abs(actual[valid] - native_quadrature))
        ),
        "reference_volume_m3": float(np.sum(actual[valid] * dx[valid] * dy[valid])),
        "quadrature_volume_m3": float(np.sum(expected[valid] * dx[valid] * dy[valid])),
        "solid_fraction_error": float(
            np.max(
                np.abs(
                    e["state_vars_h_liq"][:][valid] * H
                    - PILE.solid_fraction * actual[valid]
                )
            )
        ),
    }


def main(times=(1, 5, 14, 32, 50), output=None):
    paths = sorted((ROOT / "reference/restart").glob("*.h5"))
    with h5py.File(paths[0]) as f:
        cfg = parameters(f)
        initial = initial_pile(f, cfg)
    records = []
    for path in paths[1:]:
        with h5py.File(path) as f:
            t = scalar(f, "TimeProps", "cur_time") * cfg["time_scale"]
            if any(abs(t - x) < 1e-8 for x in times):
                record = replay(f, cfg)
                record["time_step"] = time_step(f, cfg)
                record["limited_slopes"] = slopes(f)
                record["wet_same_width_faces"] = faces(f, cfg)
                records.append(record)
    report = {"parameters": cfg, "initial_pile": initial, "native_corrector": records}
    output = output or ROOT / "native-operator-audit.json"
    output.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    assert len(records) == len(times)
    assert initial["solid_fraction_error"] < 1e-10
    assert (
        abs(initial["quadrature_volume_m3"] / initial["reference_volume_m3"] - 1) < 0.01
    )
    for record in records:
        assert record["k_matching_cells"] == record["mixed_interior_cells"]
        assert record["replay_matching_cells"] == record["mixed_interior_cells"]
        assert record["terrain_max_si_error"] < 1e-10
        assert record["time_step"]["within_cap"]
        assert record["time_step"]["eigenvalue_max_abs_error"] < 1e-12
        assert (
            record["limited_slopes"]["cells"]
            == record["limited_slopes"]["matching_cells"]
        )
        for face in record["wet_same_width_faces"]:
            assert face["matches"] == face["faces"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--times", type=float, nargs="+", default=[1, 5, 14, 32, 50])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if len(set(args.times)) != len(args.times) or any(t <= 0 for t in args.times):
        parser.error("Specify distinct positive native output times")
    main(args.times, args.output)
