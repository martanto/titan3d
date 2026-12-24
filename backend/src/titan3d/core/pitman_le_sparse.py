"""Active-tile transport for the uniform reference-scale Pitman–Le profile.

Dormant depths and momenta stay on the regular output raster. The transport
mesh includes each above-cutoff cell and a tile-wide halo of its neighbours.
Every mixed positive cell still participates in the directional diagnostic.
"""

from typing import TYPE_CHECKING

import numpy as np
from numba import njit, prange

from titan3d.core.grid import Grid
from titan3d.core.params import EarthPressure
from titan3d.core.amr_mesh import LeafMesh
from titan3d.core.pitman_le_kernels import _limited_gradient, reference_parallel
from titan3d.core.pitman_le_numerics import (
    REFERENCE_FRICTION_TINY,
    REFERENCE_FRICTION_TINY_LATE,
    hyperbolic,
    phase_velocities,
    reference_pressure,
)


if TYPE_CHECKING:
    from titan3d.core.pitman_le import PhaseState, PitmanLeSolver


def active_tiles(wet: np.ndarray, size: int) -> np.ndarray:
    """Tag active tiles and their eight neighbours, including the dry halo."""
    ny, nx = wet.shape
    py, px = (-ny) % size, (-nx) % size
    blocks = (
        np.pad(wet, ((0, py), (0, px)))
        .reshape((ny + py) // size, size, (nx + px) // size, size)
        .any(axis=(1, 3))
    )
    padded = np.pad(blocks, 1)
    return np.logical_or.reduce(
        [
            padded[j : j + blocks.shape[0], i : i + blocks.shape[1]]
            for j in range(3)
            for i in range(3)
        ]
    )


class SparseRegularMesh(LeafMesh):
    """Regular leaves selected by tiles; omitted cells have identically zero flux."""

    def __init__(self, grid: Grid, tiles: np.ndarray, tile_size: int):
        self.grid = grid
        self.tiles = tiles
        # The saved refinement mask retains the regular-window checkpoint format.
        self.refined = np.ones(((grid.ny + 1) // 2, (grid.nx + 1) // 2), dtype=bool)
        mask = np.repeat(np.repeat(tiles, tile_size, axis=0), tile_size, axis=1)
        self.j, self.i = np.nonzero(mask[: grid.ny, : grid.nx])
        self.n = len(self.j)
        self.ncoarse = 0
        self.count = np.ones(self.n)
        self.width = np.full(self.n, grid.dx)
        self.area = np.full(self.n, grid.dx**2)
        self.owner = np.full((grid.ny, grid.nx), -1, dtype=np.int64)
        self.owner[self.j, self.i] = np.arange(self.n)
        self.coarse_j = self.coarse_i = np.empty(0, dtype=np.int64)
        self.b = grid.b[self.j, self.i]
        self.x, self.y = grid.x[self.i], grid.y[self.j]
        self.child_b = np.empty((0, 4))
        padded = np.pad(self.owner, 1, constant_values=-1)
        self.neighbors = np.stack(
            [
                padded[self.j + 1, self.i + 2],
                padded[self.j + 1, self.i],
                padded[self.j + 2, self.i + 1],
                padded[self.j, self.i + 1],
            ]
        )
        self.boundary = (
            (self.j == 0)
            | (self.i == 0)
            | (self.j == grid.ny - 1)
            | (self.i == grid.nx - 1)
        )
        faces = []
        owner = self.owner
        # Preserve the regular mesh's directional, row-major face order.
        for axis in (0, 1):
            left, right = (
                (owner[:, :-1], owner[:, 1:]) if axis == 0 else (owner[:-1], owner[1:])
            )
            real = (left >= 0) & (right >= 0)
            sides = (owner[:, 0], owner[:, -1]) if axis == 0 else (owner[0], owner[-1])
            for ll, rr, lr, rt in (
                (left[real], right[real], True, True),
                (sides[0], sides[0], False, True),
                (sides[1], sides[1], True, False),
            ):
                valid = ll >= 0
                ll, rr = ll[valid], rr[valid]
                faces.append(
                    (
                        ll,
                        rr,
                        np.full(len(ll), grid.dx),
                        np.full(len(ll), axis),
                        np.full(len(ll), lr),
                        np.full(len(ll), rt),
                    )
                )
        (
            self.left,
            self.right,
            self.length,
            self.axis,
            self.left_real,
            self.right_real,
        ) = (np.concatenate([face[k] for face in faces]) for k in range(6))

    def restrict(self, raster):
        return raster[self.j, self.i].astype(np.float64, copy=False)


def _sparse_gradients(fields, neighbors, boundary, width, length_scale):
    result = np.zeros((fields.shape[0], 2, fields.shape[1]))
    distance = (width + width) / (2 * length_scale)
    weight = distance * width
    for cell in prange(fields.shape[1]):
        if boundary[cell]:
            continue
        for field in range(fields.shape[0]):
            for direction in range(2):
                plus = neighbors[2 * direction, cell]
                minus = neighbors[2 * direction + 1, cell]
                value = fields[field, cell]
                p = fields[field, plus] if plus >= 0 else 0.0
                m = fields[field, minus] if minus >= 0 else 0.0
                dp = ((p - value) * width / distance) / width
                dm = ((value - m) * width / distance) / width
                result[field, direction, cell] = _limited_gradient(
                    dp, dm, weight, weight
                )
    return result


serial_sparse_gradients = njit(cache=True, fastmath=False, error_model="numpy")(
    _sparse_gradients
)
parallel_sparse_gradients = njit(parallel=True, fastmath=False, error_model="numpy")(
    _sparse_gradients
)


def sparse_gradients(mesh, fields, length_scale):
    kernel = (
        parallel_sparse_gradients
        if reference_parallel(mesh.n)
        else serial_sparse_gradients
    )
    return kernel(fields, mesh.neighbors, mesh.boundary, mesh.grid.dx, length_scale)


@njit(inline="always", fastmath=False, error_model="numpy")
def _scaled_value(u, field, j, i, height, momentum_scale):
    if field == 0:
        return (u[0, j, i] + u[1, j, i]) / height
    if field == 1:
        return u[0, j, i] / height
    return u[field, j, i] / momentum_scale


def _selected_derivatives(u, rows, cols, dx, length, height, speed):
    n = len(rows)
    ny, nx = u.shape[1:]
    fields = np.empty((4, n))
    gradients = np.zeros((4, 2, n))
    distance = (dx + dx) / (2 * length)
    weight = distance * dx
    momentum_scale = height * speed
    for cell in prange(n):
        j, i = rows[cell], cols[cell]
        for field in range(4):
            value = _scaled_value(u, field, j, i, height, momentum_scale)
            fields[field, cell] = value
            if j == 0 or j == ny - 1 or i == 0 or i == nx - 1:
                continue
            for axis in range(2):
                dj, di = int(axis == 1), int(axis == 0)
                plus = _scaled_value(u, field, j + dj, i + di, height, momentum_scale)
                minus = _scaled_value(u, field, j - dj, i - di, height, momentum_scale)
                dp = ((plus - value) * dx / distance) / dx
                dm = ((value - minus) * dx / distance) / dx
                gradients[field, axis, cell] = _limited_gradient(dp, dm, weight, weight)
    return fields, gradients


serial_selected_derivatives = njit(cache=True, fastmath=False, error_model="numpy")(
    _selected_derivatives
)
parallel_selected_derivatives = njit(
    parallel=True, fastmath=False, error_model="numpy"
)(_selected_derivatives)


class SparseReferenceWindow:
    """Build tile-local transport while checking all actual mixed phase states."""

    tile_size = 16

    def __init__(self, solver: "PitmanLeSolver"):
        self.solver = solver
        self.reset_cache(False)

    def reset_cache(self, enabled: bool) -> None:
        """Keep the invariant only inside a run with observational callbacks."""
        self.cache_enabled = enabled
        self.invalid_cache: np.ndarray | None = None
        self.invalid_count = 0
        self.dirty: np.ndarray | None = None

    def leaf_state(self, state: "PhaseState"):
        solver = self.solver
        required = solver._active_window(state)
        if required is None:
            return None
        win = solver.window
        if win is None or any(
            old.start > need.start or old.stop < need.stop
            for old, need in zip(win, required, strict=True)
        ):
            win = solver._active_window(state, 8)
        assert win is not None
        j, i = win
        local = state.u[(slice(None), *win)]
        wet = local[0] + local[1] >= solver.reference_dry
        if not wet.any():
            return None
        tiles = active_tiles(wet, self.tile_size)
        mesh = solver.mesh
        if isinstance(mesh, SparseRegularMesh) and win == solver.window:
            if (
                not np.any(tiles & ~mesh.tiles)
                and mesh.tiles.sum() <= 1.25 * tiles.sum()
            ):
                tiles = mesh.tiles
        if (
            not isinstance(mesh, SparseRegularMesh)
            or win != solver.window
            or not np.array_equal(tiles, mesh.tiles)
        ):
            grid = Grid(
                solver.grid.b[win],
                solver.grid.dx,
                solver.grid.x[i.start],
                solver.grid.y[j.start],
            )
            mesh = SparseRegularMesh(grid, tiles, self.tile_size)
            solver.mesh, solver.window = mesh, win
        return mesh, local[:, mesh.j, mesh.i].astype(np.float64, copy=False), win

    def record_characteristics(self, state: "PhaseState", leaf) -> None:
        solver = self.solver
        nx = solver.grid.nx
        if self.cache_enabled and self.invalid_cache is not None:
            assert self.dirty is not None
            rows, cols = np.divmod(self.dirty, nx)
            self.invalid_count -= int(self.invalid_cache[rows, cols].sum())
            self.invalid_cache[rows, cols] = False
            local = state.u[:, rows, cols]
            mixed = (local[0] > solver.p.h_dry) & (local[1] > solver.p.h_dry)
            rows, cols = rows[mixed], cols[mixed]
        else:
            if self.cache_enabled:
                self.invalid_cache = np.zeros(solver.grid.b.shape, dtype=bool)
                self.invalid_count = 0
            if state.box is None:
                rows = cols = np.empty(0, dtype=np.int64)
            else:
                j, i = state.box
                local = state.u[(slice(None), *state.box)]
                rows, cols = np.nonzero(
                    (local[0] > solver.p.h_dry) & (local[1] > solver.p.h_dry)
                )
                rows, cols = rows + j.start, cols + i.start
        if self.cache_enabled:
            # A tile halo includes every cell whose state or limited gradient
            # can change during transport. Re-evaluate these on the next step.
            if leaf is None:
                self.dirty = np.empty(0, dtype=np.int64)
            else:
                mesh, _, win = leaf
                j, i = win
                self.dirty = (mesh.j + j.start) * nx + mesh.i + i.start
        invalid = self._invalid_cells(state, rows, cols)
        count = int(invalid.sum())
        if self.cache_enabled:
            assert self.invalid_cache is not None
            self.invalid_cache[rows, cols] = invalid
            self.invalid_count += count
            count = self.invalid_count
        if count:
            solver.nonhyperbolic_steps += 1
            solver.nonhyperbolic_max_cells = max(solver.nonhyperbolic_max_cells, count)
        if invalid.any():
            h = (
                state.u[0, rows[invalid], cols[invalid]]
                + state.u[1, rows[invalid], cols[invalid]]
            )
            solver.nonhyperbolic_max_depth = max(
                solver.nonhyperbolic_max_depth, float(h.max())
            )

    def _invalid_cells(self, state: "PhaseState", rows, cols):
        solver = self.solver
        if not len(rows):
            return np.zeros(0, dtype=bool)
        u = state.u[:, rows, cols]
        material = solver.material
        length, height = material.reference_length_m, material.reference_height_m
        assert length is not None and height is not None
        speed = np.sqrt(material.gravity * length)
        kernel = (
            parallel_selected_derivatives
            if reference_parallel(len(rows))
            else serial_selected_derivatives
        )
        fields, gradients = kernel(
            state.u, rows, cols, solver.grid.dx, length, height, speed
        )
        k, _, _ = reference_pressure(
            fields[1],
            fields[2:],
            gradients[1],
            gradients[2:],
            np.radians(solver.p.phi_int_deg),
            np.radians(solver.p.phi_bed_deg),
            solver.p.earth_pressure == EarthPressure.HYDROSTATIC,
            REFERENCE_FRICTION_TINY
            if state.step < 50
            else REFERENCE_FRICTION_TINY_LATE,
            compiled=True,
        )
        normal = material.gravity * solver.geom.cos_theta[rows, cols]
        invalid = np.zeros(len(rows), dtype=bool)
        for direction in (0, 1):
            invalid |= ~hyperbolic(
                u,
                k,
                np.full(len(rows), direction),
                normal,
                material.ratio,
                solver.p.h_dry,
                compiled=True,
            )
        return invalid

    def maxima(self, state: "PhaseState") -> None:
        """Reuse phase velocities while retaining maxima over the full wet box."""
        win = state.box
        if win is None:
            return
        solver = self.solver
        local = state.u[(slice(None), *win)]
        h = local[0] + local[1]
        v = phase_velocities(local, solver.p.h_dry)
        q = local[0] * v[:2] + local[1] * v[2:]
        np.maximum(solver.h_max[win], h, out=solver.h_max[win])
        np.maximum(
            solver.u_max[win],
            np.divide(
                np.hypot(q[0], q[1]), h, out=np.zeros_like(h), where=h > solver.p.h_dry
            ),
            out=solver.u_max[win],
        )
        fields = {
            "solid_depth": local[0],
            "fluid_depth": local[1],
            "solid_speed": np.hypot(v[0], v[1]),
            "fluid_speed": np.where(local[1] > solver.p.h_dry, np.hypot(v[2], v[3]), 0),
        }
        for name, maximum in solver.phase_max.items():
            np.maximum(maximum[win], fields[name], out=maximum[win])
