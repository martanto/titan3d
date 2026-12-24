"""Diagnostic reference CFL using actual shared face bounds and native cap."""

import json
import hashlib
import argparse
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pitman_le_colima as benchmark
from pitman_le_interface_audit import native_dem_geometry
from pitman_le_geometry_variant import native_fields

from titan3d.core.curvature import BedGeometry
from titan3d.core.pitman_le import PitmanLeSolver
from titan3d.core.pitman_le_numerics import phase_velocities, upstream_wave_bounds


def reference_face_dt(solver, state):
    """Conservative sum of shared-face bounds, restricted by Titan2D's cap."""
    leaf = solver._leaf_state(state)
    if leaf is None:
        return np.inf
    mesh, u, win = leaf
    h = u[0] + u[1]
    wet = h >= solver.reference_dry
    if not wet.any():
        return np.inf
    k, _ = solver._pressure(mesh, u)
    normal = solver.material.gravity * mesh.restrict(solver.geom.cos_theta[win])[wet]
    epsilon = solver.material.reference_epsilon
    assert epsilon is not None
    velocity = phase_velocities(u[:, wet], solver.p.h_dry)
    sound = np.sqrt(normal * (k[wet] * u[0, wet] + u[1, wet] / epsilon))
    denom = np.zeros(mesh.n)
    eigen = np.zeros(int(wet.sum()))
    for axis in (0, 1):
        direction = np.full(int(wet.sum()), axis)
        low, high = upstream_wave_bounds(
            u[:, wet],
            k[wet],
            direction,
            normal,
            epsilon,
            solver.material.ratio,
            solver.p.h_dry,
            compiled=True,
        )
        # Each dry neighbor doubles the original sound increment, rather
        # than the advective velocity or the entire Jacobian interval.
        mask = (mesh.axis == axis) & mesh.left_real & mesh.right_real
        left, right = mesh.left[mask], mesh.right[mask]
        dry_neighbor = np.zeros(mesh.n, dtype=bool)
        dry_neighbor[left[wet[left] & ~wet[right]]] = True
        dry_neighbor[right[wet[right] & ~wet[left]]] = True
        solid, fluid = velocity[axis], velocity[axis + 2]
        marked = dry_neighbor[wet]
        low[marked] = np.minimum(
            low[marked], np.minimum(solid, fluid)[marked] - 2 * sound[marked]
        )
        high[marked] = np.maximum(
            high[marked], np.maximum(solid, fluid)[marked] + 2 * sound[marked]
        )
        velocity_bound = np.zeros(mesh.n)
        velocity_bound[wet] = np.maximum(np.abs(low), np.abs(high))
        face_bound = np.maximum(velocity_bound[left], velocity_bound[right])
        cell_bound = velocity_bound.copy()
        np.maximum.at(cell_bound, left, face_bound)
        np.maximum.at(cell_bound, right, face_bound)
        denom += cell_bound
        eigen = np.maximum(
            eigen, np.maximum(np.abs(solid + sound), np.abs(fluid + sound))
        )
    active = denom > 0
    guarded = float(np.min(solver.p.cfl * mesh.width[active] / denom[active]))
    native = float(
        min(
            0.25 * np.min(mesh.width[wet] / np.maximum(eigen, 1e-12)),
            0.45 * np.sqrt(h[wet].max() / 9.8),
        )
    )
    return min(guarded, native)


def run(output: Path, duration: int, dx: float, resume: bool, signed: bool):
    geometry = native_dem_geometry()
    core_digest = benchmark.numerics_digest()
    digest = hashlib.sha256(f"{core_digest}:{signed}".encode())
    for path in (
        Path(__file__),
        Path(__file__).with_name("pitman_le_geometry_variant.py"),
        Path(__file__).with_name("pitman_le_interface_audit.py"),
    ):
        digest.update(path.read_bytes())
    revision = digest.hexdigest()

    class FaceCflSolver(PitmanLeSolver):
        def __init__(self, grid, params):
            super().__init__(grid, params, reference_normal_floor=not signed)
            bx, by, bxx, byy = native_fields(grid, geometry)
            self.bed_gradient = np.stack((bx, by))
            self.geom = BedGeometry(
                1 / np.sqrt(1 + bx**2 + by**2), bxx, np.zeros_like(bxx), byy, True
            )

        def max_dt(self, state):
            return reference_face_dt(self, state)

    try:
        with (
            patch.object(benchmark, "PitmanLeSolver", FaceCflSolver),
            patch.object(benchmark, "numerics_digest", lambda: revision),
        ):
            benchmark.run(dx, duration, False, output, None, resume, True)
    finally:
        manifest = output / "manifest.json"
        if (
            manifest.exists()
            and json.loads(manifest.read_text()).get("numerics_digest") == revision
        ):
            (output / "cfl-variant.json").write_text(
                json.dumps(
                    {
                        "method": "shared face wave bounds with Gershgorin guard and native 4.2.0 time-step cap",
                        "normal_floor": not signed,
                        "numerics_digest": revision,
                        "baseline_numerics_digest": core_digest,
                    },
                    indent=2,
                )
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--duration", type=int, default=15)
    p.add_argument("--dx", type=float, default=10)
    p.add_argument("--signed-normal", action="store_true")
    p.add_argument("--resume", action="store_true")
    a = p.parse_args()
    run(a.output, a.duration, a.dx, a.resume, a.signed_normal)
