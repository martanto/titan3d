"""Titan2D's method on its multilevel adaptive mesh.

The formulas for one cell and one face are those of the uniform solver. Here a
cell can have two smaller neighbours on a side: slopes average both, and the
larger cell's flux is the mean of the two smaller cells' fluxes, so that mass
and momentum are conserved.
"""

from collections.abc import Callable, Iterator, Sequence

import numpy as np
from numba import njit, prange

from titan3d.core.grid import Grid
from titan3d.core.params import (
    State,
    Backend,
    FloatArray,
    FlowParams,
    FluxSource,
    PileSource,
)
from titan3d.core.sources import SampledVents, reference_pile_state
from titan3d.core.titan2d_method import (
    REFERENCE_GRAVITY,
    SourceForces,
    Titan2DScale,
    bed_terms,
    gravity_components,
)
from titan3d.core.titan2d_method_mesh import (
    EAST,
    WEST,
    NORTH,
    NEW_FATHER,
    REGRID_EVERY,
    Quadtree,
)
from titan3d.core.titan2d_method_numba import (
    NO_POULIQUEN,
    cell,
    _face,
    _minmod,
    with_bed,
    constants,
    half_cell,
    stable_dt,
    resting_pressure,
)
from titan3d.core.titan2d_method_solver import Titan2DMethodSolver


@njit(cache=True, parallel=True)
def _slopes(n, u, nb, width, out):
    """Limited slopes ``out[axis, component, cell]``; zero beside the grid's edge."""
    for a in prange(n):
        inner = nb[a, 0, 0] >= 0 and nb[a, 1, 0] >= 0
        inner = inner and nb[a, 2, 0] >= 0 and nb[a, 3, 0] >= 0
        for axis in range(2):
            if not inner:
                for q in range(3):
                    out[axis, q, a] = 0.0
                continue
            m0, m1 = nb[a, 2 * axis, 0], nb[a, 2 * axis, 1]
            p0, p1 = nb[a, 2 * axis + 1, 0], nb[a, 2 * axis + 1, 1]
            dm = 0.5 * (width[a] + width[m0])
            dp = 0.5 * (width[a] + width[p0])
            for q in range(3):
                out[axis, q, a] = _minmod(
                    (0.5 * (u[q, p0] + u[q, p1]) - u[q, a]) / dp,
                    (u[q, a] - 0.5 * (u[q, m0] + u[q, m1])) / dm,
                )


@njit(cache=True, parallel=True)
def _gravity_slopes(n, gz, nb, width, out):
    """Upstream's distance-weighted derivative, from the first cell on each side."""
    for a in prange(n):
        for axis in range(2):
            m, p = nb[a, 2 * axis, 0], nb[a, 2 * axis + 1, 0]
            lower = upper = dm = dp = 0.0
            if m >= 0:
                dm = 0.5 * (width[a] + width[m])
                lower = (gz[a] - gz[m]) / dm
            if p >= 0:
                dp = 0.5 * (width[a] + width[p])
                upper = (gz[p] - gz[a]) / dp
            if m >= 0 and p >= 0:
                out[axis, a] = (upper * dm + lower * dp) / (dm + dp)
            else:
                out[axis, a] = lower + upper


@njit(cache=True, parallel=True)
def _parent_gravity_slopes(n, gz, parent_gz, pos, nb, cell, off, dims, width, out):
    """The same derivative for the cell that four siblings would merge into."""
    for a in prange(n):
        lev, j, i = pos[a, 0], pos[a, 1] // 2 * 2, pos[a, 2] // 2 * 2
        for axis in range(2):
            lower = upper = dm = dp = 0.0
            for side in (2 * axis, 2 * axis + 1):
                # The sibling with the parent's first neighbour on this side.
                jj = j + int(side == WEST or side == NORTH)
                ii = i + int(side == EAST or side == NORTH)
                if jj >= dims[lev, 0] or ii >= dims[lev, 1]:
                    continue
                s = cell[off[lev] + jj * dims[lev, 1] + ii]
                b = nb[s, side, 0] if s >= 0 else -1
                if b < 0:
                    continue
                d = width[a] + 0.5 * width[b]
                if side % 2:
                    dp, upper = d, (gz[b] - parent_gz[a]) / d
                else:
                    dm, lower = d, (parent_gz[a] - gz[b]) / d
            if dm > 0 and dp > 0:
                out[axis, a] = (upper * dm + lower * dp) / (dm + dp)
            else:
                out[axis, a] = lower + upper


@njit(cache=True, parallel=True)
def _cells(n, u, s, ground, dg, width, dry, c, bed, k, forces):
    crossing, max_h = np.inf, 0.0
    for a in prange(n):
        h = u[0, a]
        k[a] = 1.0
        if h <= dry:
            for m in range(10):
                forces[m // 2, m % 2, a] = 0.0
            continue
        k[a], eigen, f = cell(
            h,
            u[1, a],
            u[2, a],
            s[0, 0, a],
            s[1, 0, a],
            s[0, 1, a],
            s[1, 1, a],
            s[0, 2, a],
            s[1, 2, a],
            ground[0, a],
            ground[1, a],
            ground[2, a],
            dg[0, a],
            dg[1, a],
            ground[3, a],
            ground[4, a],
            with_bed(c, bed[0, a], bed[1, a]) if bed.size else c,
        )
        crossing = min(crossing, width[a] / eigen)
        max_h = max(max_h, h)
        for m in range(10):
            forces[m // 2, m % 2, a] = f[m]
    return crossing, max_h


@njit(cache=True, parallel=True)
def _half_step(n, u, s, k, supply, ground, dg, half_dt, dry, c, bed, out):
    for a in prange(n):
        out[0, a], out[1, a], out[2, a] = half_cell(
            u[0, a],
            (u[1, a], u[2, a]),
            (s[0, 0, a], s[1, 0, a]),
            ((s[0, 1, a], s[1, 1, a]), (s[0, 2, a], s[1, 2, a])),
            supply[0, a],
            supply[1, a],
            supply[2, a],
            k[a],
            ground[0, a],
            ground[1, a],
            ground[2, a],
            dg[0, a],
            dg[1, a],
            ground[3, a],
            ground[4, a],
            half_dt,
            dry,
            with_bed(c, bed[0, a], bed[1, a]) if bed.size else c,
        )


@njit(cache=True)
def _find_faces(n, nb, width):
    """Unique faces ``(lower, upper, axis)`` and each cell's faces per side."""
    faces = np.empty((8 * n, 3), dtype=np.int32)
    of_cell = np.full((n, 4, 2), -1, dtype=np.int32)
    count = 0
    for a in range(n):
        for side in range(4):
            axis, upper = side // 2, side % 2
            if nb[a, side, 0] >= 0 and not upper:
                continue  # the cell on the lower side adds this face
            for t in range(2):
                b = nb[a, side, t]
                if t and b == nb[a, side, 0]:
                    of_cell[a, side, 1] = of_cell[a, side, 0]
                    continue
                faces[count, 0] = a if upper else -1
                faces[count, 1] = b if upper else a
                faces[count, 2] = axis
                of_cell[a, side, t] = count
                if b >= 0:
                    back = 2 * axis
                    if of_cell[b, back, 0] < 0:
                        of_cell[b, back, 0] = of_cell[b, back, 1] = count
                    else:
                        of_cell[b, back, 1] = count
                count += 1
    return faces[:count].copy(), of_cell


@njit(cache=True, parallel=True)
def _face_fluxes(faces, u, s, k, gz, width, dry, second, hold, flux):
    for f in prange(len(faces)):
        axis = faces[f, 2]
        left = right = (0.0, 0.0, 0.0)
        still = hold
        kl = kr = gl = gr = 1.0
        a, b = faces[f, 0], faces[f, 1]
        if a >= 0:
            kl, gl = k[a], gz[a]
            still = still and (u[0, a] < dry or (u[1, a] == 0.0 and u[2, a] == 0.0))
            if u[0, a] >= dry:
                r = 0.5 * width[a] * second
                left = (
                    u[0, a] + r * s[axis, 0, a],
                    u[1, a] + r * s[axis, 1, a],
                    u[2, a] + r * s[axis, 2, a],
                )
        if b >= 0:
            kr, gr = k[b], gz[b]
            still = still and (u[0, b] < dry or (u[1, b] == 0.0 and u[2, b] == 0.0))
            if u[0, b] >= dry:
                r = 0.5 * width[b] * second
                right = (
                    u[0, b] - r * s[axis, 0, b],
                    u[1, b] - r * s[axis, 1, b],
                    u[2, b] - r * s[axis, 2, b],
                )
        flux[0, f], flux[1, f], flux[2, f] = _face(
            left[0],
            left[1],
            left[2],
            kl,
            gl,
            right[0],
            right[1],
            right[2],
            kr,
            gr,
            axis,
        )
        if still:
            flux[0, f] = flux[1, f] = flux[2, f] = 0.0
            if left[0] > 0.0 and right[0] > 0.0:
                flux[axis + 1, f] = resting_pressure(u[0, a], u[0, b], gl, gr)


@njit(cache=True, parallel=True)
def _transport(n, flux, of_cell, width, out, change):
    """Flux divergence, and the flux differences that decide on refinement."""
    for a in prange(n):
        for q in range(3):
            total = size = 0.0
            for axis in range(2):
                m, p = 2 * axis, 2 * axis + 1
                d = 0.5 * (
                    flux[q, of_cell[a, p, 0]]
                    + flux[q, of_cell[a, p, 1]]
                    - flux[q, of_cell[a, m, 0]]
                    - flux[q, of_cell[a, m, 1]]
                )
                total += d
                size += abs(d)
            out[q, a] = -total / width[a]
            change[q, a] = size


class AdaptiveTitan2DMethodSolver(Titan2DMethodSolver):
    """Titan2D's method on a quadtree whose finest cells are the grid's cells.

    The mesh follows upstream's rules and constants. Results are returned on the
    regular grid, where a larger cell's value fills the cells that it covers.
    """

    adaptive = True

    def __init__(
        self,
        grid: Grid,
        params: FlowParams,
        scale: Titan2DScale,
        sources: Sequence[FluxSource] = (),
        piles: Sequence[PileSource] = (),
    ):
        super().__init__(grid, params, scale, sources)
        if params.backend != Backend.NUMBA:
            raise ValueError("The adaptive mesh requires the numba backend")
        # Rows: h, hu, hv; the highest depth and speed since the last transfer; the
        # slope of normal gravity of the cell, and of its parent.
        self.tree = Quadtree(grid.ny, grid.nx, 9)
        self.piles = piles
        levels = range(self.tree.levels + 1)
        self.grids = [self._level_grid(lev) for lev in levels]
        self.level_vents = [SampledVents(g, sources) for g in self.grids]
        self.waiting = sorted(sources, key=lambda s: s.start)
        self._ground = np.concatenate(
            [self._level_ground(lev).reshape(5, -1) for lev in levels], axis=1
        )
        self._bed = np.empty((2, 0))
        if params.bed_classes:
            if len(grid.surface_classes) <= self.tree.levels:
                raise ValueError(
                    "The adaptive mesh needs a material map for every cell size"
                )
            self._bed = np.concatenate(
                [
                    bed_terms(grid.surface_classes[lev], params).reshape(2, -1)
                    for lev in levels
                ],
                axis=1,
            )
        self.regrids = 0
        self.cell_steps = 0
        self.max_cells = 0

    def _level_grid(self, lev: int) -> Grid:
        """The regular grid of one level's cell centres (its bed is not used)."""
        size, g = 2**lev, self.grid
        shift = (size - 1) / 2 * g.dx
        bed = np.broadcast_to(0.0, tuple(self.tree.dims[lev]))
        return Grid(bed, g.dx * size, g.x0 + shift, g.y0 + shift)

    def _level_ground(self, lev: int) -> FloatArray:
        """Gravity components and curvature at one level's cell centres."""
        if lev == 0:
            return np.concatenate((self.gravity, self.curvature))
        terrain = self.grid.reference_terrain
        ny, nx = self.tree.dims[lev]
        if terrain is not None:
            if len(terrain.coarser) < lev:
                raise ValueError("The adaptive mesh needs terrain for every cell size")
            level = terrain.coarser[lev - 1]
            curvature = np.stack((level.geometry.bxx, level.geometry.byy))
            if not self.p.curvature:
                curvature.fill(0)
            return np.concatenate((gravity_components(level.gradient), curvature))
        # Synthetic bed: the mean of the covered cells, ignoring an uneven edge.
        size = 2**lev
        out = np.zeros((5, ny, nx))
        rows, cols = self.grid.ny // size, self.grid.nx // size
        full = np.concatenate((self.gravity, self.curvature))
        out[2] = REFERENCE_GRAVITY
        out[:, :rows, :cols] = (
            full[:, : rows * size, : cols * size]
            .reshape(5, rows, size, cols, size)
            .mean(axis=(2, 4))
        )
        return out

    def _place(self, lev: np.ndarray, at: np.ndarray) -> np.ndarray:
        """Position of cells ``at`` (row, column) in the arrays over all levels."""
        return self.tree.off[lev] + at[:, 0] * self.tree.dims[lev, 1] + at[:, 1]

    def _update_gravity_slopes(self, parents: bool = False) -> None:
        """Set the slopes of normal gravity on the current cells.

        Upstream does this before it merges cells, and not again afterwards, so a
        merged cell and its neighbours keep the slopes of the finer mesh.
        """
        tree, n = self.tree, self.tree.n
        lev, at = tree.pos[:n, 0], tree.pos[:n, 1:]
        width = self.dx * 2.0**lev
        gz = self._ground[2, self._place(lev, at)]
        _gravity_slopes(n, gz, tree.nb, width, tree.values[5:7])
        if parents:
            up = np.minimum(lev + 1, tree.levels)
            place = np.minimum(self._place(up, at // 2), self._ground.shape[1] - 1)
            _parent_gravity_slopes(
                n,
                gz,
                self._ground[2, place],
                tree.pos,
                tree.nb,
                tree.cell,
                tree.off,
                tree.dims,
                width,
                tree.values[7:9],
            )

    def _remap(self) -> None:
        """Prepare the per-cell arrays after a change of the mesh."""
        tree, n = self.tree, self.tree.n
        lev = tree.pos[:n, 0]
        self.width = self.dx * 2.0**lev
        self.area = self.width**2
        place = self._place(lev, tree.pos[:n, 1:])
        self.ground = self._ground[:, place]
        self.cell_bed = self._bed[:, place] if self._bed.size else self._bed
        self.mu = self.cell_bed[1] if self._bed.size else self.friction
        self.ground_slope = tree.values[5:7, :n]
        self.faces, self.of_cell = _find_faces(n, tree.nb, self.width)
        self.edge = (tree.nb[:n, :, 0] < 0).any(axis=1)
        self.slopes = np.empty((2, 3, n))
        self.k = np.empty(n)
        self.forces = np.empty((5, 2, n))
        self.flux = np.empty((3, len(self.faces)))
        self.transport = np.empty((3, n))
        self.change = np.zeros((3, n))
        self.max_cells = max(self.max_cells, n)

    def _cell_supply(self, t0: float, t1: float) -> FloatArray | None:
        """Rates of ``(h, hu, hv)`` that the vents add to each cell."""
        supply = None
        for lev, vents in enumerate(self.level_vents):
            found = vents.rate(t0, t1)
            if found is None:
                continue
            (j0, j1, i0, i1), rates = found
            index = self.tree.level_view(lev)[j0:j1, i0:i1]
            here = index >= 0
            if here.any():
                if supply is None:
                    supply = np.zeros((3, self.tree.n))
                supply[:, index[here]] = rates[:, here]
        return supply

    def _mark_vents(self, t0: float, t1: float) -> None:
        supply = self._cell_supply(t0, t1)
        self.tree.rate[: self.tree.n] = 0 if supply is None else supply[0]

    def _position(self, x: float, y: float) -> tuple[float, float]:
        west, south, _, _ = self.grid.bounds
        return (x - west) / self.dx, (y - south) / self.dx

    def _seed(self, opening: Sequence[FluxSource], t: float, layers: int) -> None:
        """Refine around vents that are about to open, and at t = 0 around piles."""
        initial = layers == 4
        piles = self.piles if initial else ()
        depths = [reference_pile_state(g, piles) for g in self.grids] if initial else []
        tree = self.tree
        soon = max((1e-6 * s.duration for s in opening), default=1e-9)

        def resample() -> None:
            if initial:
                for lev, depth in enumerate(depths):
                    index = tree.level_view(lev)
                    here = index >= 0
                    tree.values[:3, index[here]] = depth[:, here]
            self._mark_vents(t, t + soon)

        centres = [self._position(s.x, s.y) for s in (*piles, *opening)]
        tree.seed(centres, self.scale.dry_depth, layers, resample)
        self._update_gravity_slopes()
        self._remap()

    def _store_maxima(self) -> None:
        """Move the cells' maxima to the regular grid."""
        self.tree.raise_maxima(self.tree.values[3:5], self.maxima)

    def _reset_maxima(self) -> None:
        n, values = self.tree.n, self.tree.values
        h = values[0, :n]
        values[3, :n] = h
        values[4, :n] = self._speed(h, values[1, :n], values[2, :n])

    def _speed(self, h: FloatArray, hu: FloatArray, hv: FloatArray) -> FloatArray:
        return np.divide(
            np.hypot(hu, hv), h, out=np.zeros_like(h), where=h > self.scale.dry_depth
        )

    def _regrid(self) -> None:
        n, scale = self.tree.n, self.scale
        self._store_maxima()
        # Upstream's error measure, in its nondimensional units.
        size = self.change[0] / (scale.height * scale.velocity)
        momentum = scale.height * REFERENCE_GRAVITY * scale.length
        size = size + (self.change[1] + self.change[2]) / momentum
        error = size**2 * scale.length / self.width + 1.0
        self.tree.adapt(
            error[:n], scale.dry_depth, lambda: self._update_gravity_slopes(True)
        )
        merged = self.tree.flag[: self.tree.n] == NEW_FATHER
        slopes = self.tree.values[:, : self.tree.n]
        slopes[5:7, merged] = slopes[7:9, merged]
        self._remap()
        self._reset_maxima()
        self.regrids += 1

    def start(self) -> State:
        """Build the first mesh and release the piles; returns the clock."""
        opening = [s for s in self.waiting if s.start <= 0]
        self.waiting = [s for s in self.waiting if s.start > 0]
        self._seed(opening, 0.0, 4)
        self.maxima = np.zeros((2, *self.grid.b.shape))
        self.h_max, self.u_max = self.maxima
        self._reset_maxima()
        self._store_maxima()
        empty = np.empty((0, 0))
        return State(empty, empty, empty)

    def mesh_summary(self) -> dict[str, int | float | str]:
        """What the mesh looked like over the run."""
        steps = len(self.dt_history)
        return {
            "coarsest_cell_m": self.dx * 2 ** int(self.tree.levels),
            "max_cells": self.max_cells,
            "mean_cells": round(self.cell_steps / steps) if steps else self.tree.n,
            "regrids": self.regrids,
        }

    def cell_volume(self) -> float:
        """Volume in all cells [m³]."""
        return float(self.tree.values[0, : self.tree.n] @ self.area)

    def snapshot(self, clock: State) -> State:
        """The state on the regular grid."""
        h, hu, hv = self.tree.raster(self.tree.values[:3], self.grid.b.shape)
        return State(
            h, hu, hv, clock.t, clock.step, clock.vol_out, clock.vol_source, None
        )

    def _evaluate(self, u: FloatArray, step: int) -> float:
        """Slopes, pressure and forces of a state; returns the stable time step."""
        n = self.tree.n
        c = constants(
            self.scale,
            self.phi_bed,
            self.phi_int,
            step,
            self.friction,
            self.turbulence,
            self.pouliquen or NO_POULIQUEN,
        )
        _slopes(n, u, self.tree.nb, self.width, self.slopes)
        crossing, deepest = _cells(
            n,
            u,
            self.slopes,
            self.ground,
            self.ground_slope,
            self.width,
            self.scale.dry_depth,
            c,
            self.cell_bed,
            self.k,
            self.forces,
        )
        return stable_dt(crossing, deepest)

    def advance(self, clock: State, limit: float) -> float:
        """Take one step of at most ``limit``; returns its length."""
        if clock.step % REGRID_EVERY == REGRID_EVERY - 1:
            self._regrid()
        tree, n = self.tree, self.tree.n
        u = tree.values[:3, :n]
        dt = min(self._limit_dt(clock, self._evaluate(u, clock.step)), limit)
        opening = [s for s in self.waiting if s.start < clock.t + dt]
        if opening:
            self.waiting = [s for s in self.waiting if s not in opening]
            self._store_maxima()
            self._seed(opening, max(s.start for s in opening), 5)
            self._reset_maxima()
            n = tree.n
            u = tree.values[:3, :n]
            stable = self._limit_dt(clock, self._evaluate(u, clock.step))
            dt = min(stable, dt)
        supply = self._cell_supply(clock.t, clock.t + dt)
        tree.rate[:n] = 0 if supply is None else supply[0]
        state = u.copy() if self.hold else u
        if self.second_order:
            state = np.empty_like(u)
            c = constants(
                self.scale,
                0.0,
                self.phi_int,
                clock.step,
                self.friction,
                self.turbulence,
                self.pouliquen or NO_POULIQUEN,
            )
            _half_step(
                n,
                u,
                self.slopes,
                self.k,
                np.zeros_like(u) if supply is None else supply,
                self.ground,
                self.ground_slope,
                0.5 * dt,
                self.scale.dry_depth,
                c,
                self.cell_bed,
                state,
            )
            if self.hold:
                self._hold_half_step(u, state, self.ground[2], self.mu, dt)
            state[:, self.edge] = 0
            self._evaluate(state, clock.step)
        if self.hold:
            self._settle(state, self.k, self.ground[2], self.mu, dt)
        _face_fluxes(
            self.faces,
            state,
            self.slopes,
            self.k,
            self.ground[2],
            self.width,
            self.scale.dry_depth,
            self.second_order,
            self.hold,
            self.flux,
        )
        _transport(n, self.flux, self.of_cell, self.width, self.transport, self.change)
        self._correct(clock, u, state, supply, dt)
        clock.t += dt
        clock.step += 1
        self.dt_history.append(dt)
        self.cell_steps += n
        return dt

    def _correct(
        self,
        clock: State,
        u: FloatArray,
        state: FloatArray,
        supply: FloatArray | None,
        dt: float,
    ) -> None:
        """Upstream's corrector with volume accounting, in place."""
        n, area = self.tree.n, self.area
        before = float(u[0] @ area)
        h0 = u[0].copy() if self.hold else None
        tolerance = 16 * np.finfo(float).eps * max(1.0, float(u[0].max()))
        u += dt * self.transport
        # What the fluxes removed from all cells left through the grid's edge.
        left = -dt * float(self.transport[0] @ area)
        added = 0.0
        if supply is not None:
            u += dt * supply
            added = dt * float(supply[0] @ area)
            clock.vol_source += added
        forces = SourceForces(*self.forces)
        drag = forces.drag
        stopped = None
        if self.drag_stopping:
            stopped = np.abs(u[1:] + dt * forces.gravity) <= dt * np.abs(drag)
        trial = u[1:] + dt * forces.gravity if self.hold else None
        u[1:] += dt * (forces.gravity - drag)
        if stopped is not None:
            u[1:][stopped] = 0
        if trial is not None and h0 is not None:
            self._hold(u, trial, u[0] - h0, state, self.ground[2], self.mu, dt)
        if self.second_order:
            clipped = -float(np.minimum(u[0], 0) @ area)
            self.clipped_volume += clipped
            added += clipped
            np.maximum(u[0], 0, out=u[0])
        if not np.isfinite(u).all() or float(u[0].min()) < -tolerance:
            raise FloatingPointError(
                "Reference corrector produced invalid depth or momentum"
            )
        np.maximum(u[0], 0, out=u[0])
        after = float(u[0] @ area)
        cleared = float(u[0, self.edge] @ area[self.edge])
        u[:, self.edge] = 0
        clock.vol_out += left + cleared
        self.boundary_removed += cleared
        self.max_mass_residual = max(
            self.max_mass_residual, abs(after + left - before - added)
        )
        highest = self.tree.values[3:5, :n]
        np.maximum(highest[0], u[0], out=highest[0])
        np.maximum(highest[1], self._speed(*u), out=highest[1])

    def run(
        self,
        state: State,
        t_end: float,
        output_every: float,
        on_step: Callable[[State], None] | None = None,
    ) -> Iterator[State]:
        """Run from ``start()``, yielding the state on the regular grid."""
        if t_end <= 0 or output_every <= 0:
            raise ValueError("Invalid reference run interval")
        clock = state
        yield self.snapshot(clock)
        next_out = min(output_every, t_end)
        while clock.t < t_end - 1e-9:
            self.advance(clock, next_out - clock.t)
            if on_step is not None:
                on_step(clock)
            if clock.t >= next_out - 1e-9:
                self._store_maxima()
                yield self.snapshot(clock)
                next_out = min(next_out + output_every, t_end)
