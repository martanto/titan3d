"""Evaluate the frozen directional Jacobian on actual native corrector states."""

import json
import argparse
from pathlib import Path

import h5py
import numpy as np
from pitman_le_native_audit import FIELDS, parameters
from pitman_le_resolution_audit import native_snapshots


def directional_eigenvalues(u, k, normal, source_gravity, ratio, axis):
    """Original pressure flux plus the native directional depth source."""
    hs, hf = u[:2]
    h = hs + hf
    phi, fraction = hs / h, hf / h
    solid = u[2 + axis] / hs
    fluid = u[4 + axis] / h
    coefficient = 0.5 * (1 - ratio) * normal * k
    a = -(solid**2) + coefficient * (2 * hs + hf) + ratio * source_gravity * hs
    b = (coefficient + ratio * source_gravity) * hs
    c = normal * h - fluid**2
    jacobian = np.zeros((len(h), 4, 4))
    jacobian[:, 0, 2] = 1
    jacobian[:, 1, 0] = -fraction * fluid
    jacobian[:, 1, 1] = phi * fluid
    jacobian[:, 1, 3] = fraction
    jacobian[:, 2, 0] = a
    jacobian[:, 2, 1] = b
    jacobian[:, 2, 2] = 2 * solid
    jacobian[:, 3, 0] = c
    jacobian[:, 3, 1] = c
    jacobian[:, 3, 3] = 2 * fluid
    return np.linalg.eigvals(jacobian)


def audit(output, times):
    paths = native_snapshots()
    with h5py.File(paths[0]) as f:
        config = parameters(f)
    height = config["height_m"]
    speed = config["velocity_scale"]
    gravity = config["gravity_m_s2"]
    ratio = config["rho_f"] / config["rho_s"]
    records = []
    for t in times:
        with h5py.File(paths[t]) as f:
            e = f["ElemTable"]
            old = np.stack([e[f"prev_state_vars_{key}"][:] for key in FIELDS])
            leaves = (e["adapted_"][:] > 0) & (e["refined_"][:] == 0)
            interior = np.all([e[f"neigh_proc_{i}"][:] >= 0 for i in range(4)], axis=0)
            # Keep the same mixed wet corrector population as the operator audit.
            selected = (
                leaves
                & interior
                & (old[1] > config["tiny"])
                & (old[0] - old[1] > config["tiny"])
            )
            u = np.vstack((old[1], old[0] - old[1], old[2:]))[:, selected]
            u[:2] *= height
            u[2:] *= height * speed
            k = e["effect_kactxy_0"][:][selected] / config["epsilon"]
            normal = e["gravity_Z"][:][selected] * gravity
        if not u.shape[1]:
            continue
        for axis in (0, 1):
            # The v4.2.0 y depth-pressure source uses the reference gravity.
            source_gravity = normal if axis == 0 else gravity
            roots = directional_eigenvalues(u, k, normal, source_gravity, ratio, axis)
            imaginary = np.max(np.abs(roots.imag), axis=1)
            scale = np.maximum(np.max(np.abs(roots), axis=1), 1)
            invalid = imaginary > 1e-8 * scale
            record = {
                "t_s": t,
                "axis": "x" if axis == 0 else "y",
                "mixed_cells": int(len(roots)),
                "complex_cells": int(invalid.sum()),
                "max_imaginary_speed_m_s": float(imaginary.max()),
                "complex_max_depth_m": float((u[0] + u[1])[invalid].max())
                if invalid.any()
                else 0.0,
            }
            records.append(record)
            print(json.dumps(record), flush=True)
    output.write_text(
        json.dumps(
            {
                "method": "Direct eigenvalues of the frozen native directional pressure/depth-source Jacobian",
                "relative_imaginary_threshold": 1e-8,
                "records": records,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--times",
        type=int,
        nargs="+",
        default=[1, 15, 35, 50, 65, 90, 100, 130, 134, 135, 150],
    )
    args = parser.parse_args()
    audit(args.output, args.times)
