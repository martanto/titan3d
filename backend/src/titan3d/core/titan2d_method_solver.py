"""Titan2D's explicit method for single-phase flow on a uniform grid."""

import math
from types import ModuleType
from dataclasses import dataclass
from collections.abc import Callable, Iterator, Sequence

import numpy as np

from titan3d.core import titan2d_method
from titan3d.core.grid import Grid
from titan3d.core.params import (
    Order,
    State,
    Backend,
    Rheology,
    FlowModel,
    Precision,
    FloatArray,
    FlowParams,
    FluxSource,
    StoppingRule,
    titan2d_earth_pressure,
)
from titan3d.core.sources import SampledVents
from titan3d.core.numerics import velocity
from titan3d.core.curvature import bed_geometry
from titan3d.core.titan2d_method import (
    REFERENCE_GRAVITY,
    SourceForces,
    Titan2DScale,
    at_rest,
    bed_terms,
    pouliquen_terms,
    static_friction,
    gravity_components,
)


Window = tuple[slice, slice]


@dataclass(frozen=True)
class ReferenceUpdate:
    """Flux divergence and explicit source of one step."""

    window: Window
    state: FloatArray  # that the forces and fluxes were evaluated on
    transport: FloatArray
    forces: SourceForces
    k: FloatArray
    dt: float
    outflow_rate: float


class Titan2DMethodSolver:
    """Uniform counterpart of the upstream integrator in SI units.

    It covers Coulomb, Voellmy–Salm and Pouliquen–Forterre friction, initial depth
    and vents. Second order (Coulomb only) adds upstream's half-step predictor and face slopes.

    The solver uses native reference terrain when available. A finite,
    unreferenced synthetic bed uses its own cell-centre derivatives. Outer
    boundary cells are absorbing, with volume accounted as outflow.
    """

    adaptive = False

    def __init__(
        self,
        grid: Grid,
        params: FlowParams,
        scale: Titan2DScale,
        sources: Sequence[FluxSource] = (),
    ):
        if (
            params.model != FlowModel.SINGLE_PHASE
            or params.earth_pressure != titan2d_earth_pressure(params.rheology)
            or params.amr != self.adaptive
            or not 0 <= params.phi_bed_deg <= params.phi_int_deg < 90
        ):
            raise ValueError(
                "The Titan2D method requires single-phase flow, Coulomb with Savage–Hutter or another friction law with hydrostatic pressure, and valid friction angles"
            )
        if params.precision != Precision.FLOAT64:
            raise ValueError("The Titan2D method requires float64")
        if min(grid.b.shape) < 3 or grid.dx <= 0 or not np.isfinite(grid.b).all():
            raise ValueError(
                "The Titan2D method requires a finite grid of at least 3×3 cells"
            )
        self.grid, self.p, self.scale = grid, params, scale
        self.dtype = params.precision.dtype
        self.dx = grid.dx
        self.backend = params.backend
        self.kernels: ModuleType = titan2d_method
        if params.backend == Backend.NUMBA:
            from titan3d.core import titan2d_method_numba

            self.kernels = titan2d_method_numba
        self.second_order = params.titan2d_method.order == Order.SECOND
        self.phi_bed = math.radians(params.phi_bed_deg)
        self.phi_int = math.radians(params.phi_int_deg)
        self.friction = math.tan(self.phi_bed)
        self.turbulence = 0.0
        voellmy = params.rheology == Rheology.VOELLMY
        pouliquen = params.rheology == Rheology.POULIQUEN_FORTERRE
        self.pouliquen = pouliquen_terms(params.pouliquen) if pouliquen else None
        self.drag_stopping = (
            voellmy or pouliquen or params.stopping == StoppingRule.DRAG_BASED
        )
        self.hold = params.stopping == StoppingRule.STATIC_FRICTION
        if voellmy or pouliquen:
            # Zero angles give upstream's pressure coefficient 1 and no internal shear.
            self.phi_bed = self.phi_int = 0.0
            self.friction = params.mu if voellmy else 0.0
        if voellmy:
            self.turbulence = REFERENCE_GRAVITY / params.xi
        if params.bed_classes and not grid.surface_classes:
            raise ValueError("Bed classes need a material map")
        self.bed = (
            np.ascontiguousarray(bed_terms(grid.surface_classes[0], params))
            if params.bed_classes
            else None
        )
        self.vents = SampledVents(grid, sources)
        terrain = grid.reference_terrain
        if terrain is not None:
            slope = terrain.gradient
            geometry = terrain.geometry
        else:
            if grid.crs is not None:
                raise ValueError(
                    "The Titan2D method on georeferenced terrain requires native GIS terrain derivatives"
                )
            by, bx = np.gradient(grid.b, grid.dx)
            slope = np.stack((bx, by))
            geometry = bed_geometry(grid.b, grid.dx, params.curvature)
        self.gravity = np.ascontiguousarray(gravity_components(slope), dtype=self.dtype)
        gy, gx = np.gradient(self.gravity[2], grid.dx)
        self.gravity_gradient = np.ascontiguousarray(
            np.stack((gx, gy)), dtype=self.dtype
        )
        self.curvature = np.ascontiguousarray(
            np.stack((geometry.bxx, geometry.byy)), dtype=self.dtype
        )
        if not params.curvature:
            self.curvature.fill(0)
        self.h_max = np.zeros_like(grid.b, dtype=self.dtype)
        self.u_max = np.zeros_like(self.h_max)
        self.dt_history: list[float] = []
        self.max_mass_residual = 0.0
        self.boundary_removed = 0.0
        self.clipped_volume = 0.0

    def volume(self, h: FloatArray) -> float:
        return float(h.sum(dtype=np.float64)) * self.dx**2

    @staticmethod
    def _box(
        h: FloatArray, j0: int = 0, i0: int = 0
    ) -> tuple[int, int, int, int] | None:
        rows = np.flatnonzero(h.any(axis=1))
        cols = np.flatnonzero(h.any(axis=0))
        if not rows.size:
            return None
        return (
            j0 + int(rows[0]),
            j0 + int(rows[-1]) + 1,
            i0 + int(cols[0]),
            i0 + int(cols[-1]) + 1,
        )

    def initial_state(
        self, h0: FloatArray, momentum: FloatArray | None = None
    ) -> State:
        """State with depth ``h0`` and optional ``(hu, hv)`` (copied), else at rest."""
        h = np.array(h0, dtype=self.dtype, copy=True, order="C")
        if h.shape != self.grid.b.shape or not np.isfinite(h).all() or np.any(h < 0):
            raise ValueError("Invalid initial reference depth")
        np.copyto(self.h_max, h)
        q = np.zeros((2, *h.shape), dtype=self.dtype)
        if momentum is not None:
            if momentum.shape != q.shape or not np.isfinite(momentum).all():
                raise ValueError("Invalid initial reference momentum")
            q[:] = momentum
        self.u_max[:] = velocity(h, np.hypot(*q), self.scale.dry_depth)
        self.dt_history.clear()
        self.max_mass_residual = 0.0
        self.boundary_removed = 0.0
        self.clipped_volume = 0.0
        return State(h, q[0].copy(), q[1].copy(), box=self._box(h))

    def _window(self, state: State) -> Window | None:
        if state.box is None:
            state.box = self._box(state.h)
        boxes = self.vents.pending_boxes(state.t)
        if state.box is not None:
            boxes.append(state.box)
        if not boxes:
            return None
        j0, i0 = min(b[0] for b in boxes), min(b[2] for b in boxes)
        j1, i1 = max(b[1] for b in boxes), max(b[3] for b in boxes)
        # One face plus one derivative-stencil cell around the wet box.
        return slice(max(0, j0 - 2), min(self.grid.ny, j1 + 2)), slice(
            max(0, i0 - 2), min(self.grid.nx, i1 + 2)
        )

    def operators(
        self, state: State, limit: float = math.inf, dt: float | None = None
    ) -> ReferenceUpdate | None:
        """Evaluate one step's operators on the active rectangle.

        The time step is ``dt`` if given, else the stable one, at most ``limit``.
        Second order evaluates forces and fluxes after half of that step.
        """
        window = self._window(state)
        if window is None:
            return None
        u = np.stack((state.h[window], state.hu[window], state.hv[window]))
        g = self.gravity[(slice(None), *window)]
        dg = self.gravity_gradient[(slice(None), *window)]
        curv = self.curvature[(slice(None), *window)]
        dry = self.scale.dry_depth
        bed = None if self.bed is None else self.bed[(slice(None), *window)]
        mu = self.friction if bed is None else bed[1]

        def cells(u: FloatArray) -> tuple[FloatArray, SourceForces, float]:
            return self.kernels.cell_terms(
                u,
                g,
                dg,
                curv,
                self.dx,
                self.scale,
                self.phi_bed,
                self.phi_int,
                state.step,
                self.friction,
                self.turbulence,
                bed,
                self.pouliquen,
            )

        k, forces, stable = cells(u)
        if dt is None:
            dt = min(self._limit_dt(state, stable), limit)
        if self.second_order and math.isfinite(dt):
            supply = np.zeros_like(u)
            vents = self._supply(state, dt, window)
            if vents is not None:
                supply[vents[0]] = vents[1]
            start = u
            u = self.kernels.half_step(
                u,
                k,
                supply,
                g,
                dg,
                curv,
                self.dx,
                dt,
                self.scale,
                self.phi_int,
                state.step,
                self.friction,
                bed,
                self.turbulence,
                self.pouliquen,
            )
            if self.hold:
                self._hold_half_step(start, u, g[2], mu, dt)
            self._clear_boundary(u, window)
            k, forces, _ = cells(u)
        if self.hold and math.isfinite(dt):
            self._settle(u, k, g[2], mu, dt)
        transport, outflow = self.kernels.face_transport(
            u, k, g[2], self.dx, dry, self.second_order, self.hold
        )
        return ReferenceUpdate(window, u, transport, forces, k, dt, outflow)

    def _impulse(
        self, h: FloatArray, gz: FloatArray, mu: float | FloatArray, dt: float
    ) -> FloatArray:
        """Momentum that friction can absorb in ``dt``.

        The bed's curvature is left out: its force vanishes with the velocity.
        """
        return dt * mu * gz * np.where(h > self.scale.dry_depth, h, 0)

    def _settle(
        self,
        state: FloatArray,
        k: FloatArray,
        gz: FloatArray,
        mu: float | FloatArray,
        dt: float,
    ) -> None:
        """Use the pressure coefficient of rest, 1, where friction can stop the flow.

        Otherwise it jumps between active and passive in neighbouring slow cells,
        and these pressure differences keep a deposit moving.
        """
        k[np.hypot(state[1], state[2]) <= self._impulse(state[0], gz, mu, dt)] = 1

    def _hold_half_step(
        self,
        start: FloatArray,
        half: FloatArray,
        gz: FloatArray,
        mu: float | FloatArray,
        dt: float,
    ) -> None:
        """Keep cells at rest in the predictor unless friction is overcome."""
        rest = at_rest(start)
        impulse = self._impulse(half[0], gz, mu, 0.5 * dt)
        held = static_friction(half[1:], half[1:], impulse, rest)
        half[1:] = np.where(rest, held, half[1:])

    def _hold(
        self,
        u: FloatArray,
        trial: FloatArray,
        gained: FloatArray,
        state: FloatArray,
        gz: FloatArray,
        mu: float | FloatArray,
        dt: float,
    ) -> None:
        """Apply static friction to the corrected momentum, in place."""
        impulse = self._impulse(state[0], gz, mu, dt)
        u[1:] = static_friction(trial, u[1:], impulse, at_rest(state))
        # Pressure beside a held edge pushes on dry cells. Without this they would
        # store momentum until a later flow reaches them.
        u[1:, (u[0] <= self.scale.dry_depth) & (gained <= 0)] = 0

    def _supply(
        self, state: State, dt: float, window: Window
    ) -> tuple[tuple[slice, slice, slice], FloatArray] | None:
        """The vents' rates in the next ``dt`` and their place in ``window``."""
        vents = self.vents.rate(state.t, state.t + dt)
        if vents is None:
            return None
        (j0, j1, i0, i1), rates = vents
        js, xs = window
        part = (
            slice(None),
            slice(j0 - js.start, j1 - js.start),
            slice(i0 - xs.start, i1 - xs.start),
        )
        return part, rates

    def _clear_boundary(self, u: FloatArray, window: Window) -> None:
        """Empty the cells on the grid's edge, as upstream after each stage."""
        js, xs = window
        if js.start == 0:
            u[:, 0, :] = 0
        if js.stop == self.grid.ny:
            u[:, -1, :] = 0
        if xs.start == 0:
            u[:, :, 0] = 0
        if xs.stop == self.grid.nx:
            u[:, :, -1] = 0

    def _limit_dt(self, state: State, dt: float) -> float:
        """Use the vents' time step while no cell is wet, as upstream."""
        if math.isfinite(dt):
            return dt
        return self.vents.first_dt(state.t, self.scale.dry_depth, REFERENCE_GRAVITY)

    def max_dt(self, state: State) -> float:
        update = self.operators(state)
        return math.inf if update is None else update.dt

    def step(self, state: State, dt: float) -> State:
        """Advance by ``dt`` and account boundary volume."""
        return self._advance(state, dt, self.operators(state, dt=dt))

    def _advance(
        self, state: State, dt: float, update: ReferenceUpdate | None
    ) -> State:
        if dt <= 0 or not math.isfinite(dt):
            raise ValueError("Reference timestep must be positive and finite")
        if update is not None:
            win = update.window
            h = state.h[win]
            hu = state.hu[win]
            hv = state.hv[win]
            before = self.volume(h)
            u = np.stack((h, hu, hv)) + dt * update.transport
            js, xs = win
            added = 0.0
            vents = self._supply(state, dt, win)
            if vents is not None:
                part, rates = vents
                u[part] += dt * rates
                added = dt * self.volume(rates[0])
                state.vol_source += added
            forces = update.forces
            trial = u[1:] + dt * forces.gravity if self.hold else None
            if self.drag_stopping:
                # Upstream stops each momentum component whose friction is at least
                # as large as its inertia: optional for Coulomb, else always.
                inertia = np.abs(u[1:] + dt * forces.gravity)
                stopped = inertia <= dt * np.abs(forces.drag)
            else:
                stopped = None
            u[1:] += dt * forces.total
            if stopped is not None:
                u[1:][stopped] = 0
            if trial is not None:
                gz = self.gravity[(2, *win)]
                mu = self.friction if self.bed is None else self.bed[(1, *win)]
                self._hold(u, trial, u[0] - h, update.state, gz, mu, dt)
            tolerance = 16 * np.finfo(self.dtype).eps * max(1.0, float(np.max(h)))
            if self.second_order:
                # Upstream sets a negative depth to zero, which adds volume.
                clipped = -self.volume(np.minimum(u[0], 0))
                self.clipped_volume += clipped
                added += clipped
                np.maximum(u[0], 0, out=u[0])
            if not np.isfinite(u).all() or float(u[0].min()) < -tolerance:
                raise FloatingPointError(
                    "Reference corrector produced invalid depth or momentum"
                )
            np.maximum(u[0], 0, out=u[0])
            after_flux = self.volume(u[0])
            # The upstream corrector clears the exterior element. Include this
            # in the budget in addition to the outward numerical face flux.
            self._clear_boundary(u, win)
            boundary = after_flux - self.volume(u[0])
            state.vol_out += dt * update.outflow_rate + boundary
            self.boundary_removed += boundary
            residual = abs(after_flux + dt * update.outflow_rate - before - added)
            self.max_mass_residual = max(self.max_mass_residual, residual)
            h[:], hu[:], hv[:] = u
            state.box = self._box(h, js.start, xs.start)
            np.maximum(self.h_max[win], h, out=self.h_max[win])
            speed = np.divide(
                np.hypot(hu, hv),
                h,
                out=np.zeros_like(h),
                where=h > self.scale.dry_depth,
            )
            np.maximum(self.u_max[win], speed, out=self.u_max[win])
        state.t += dt
        state.step += 1
        self.dt_history.append(dt)
        return state

    def run(
        self,
        state: State,
        t_end: float,
        output_every: float,
        on_step: Callable[[State], None] | None = None,
    ) -> Iterator[State]:
        """Advance to shared output times without crossing a scheduled output."""
        if t_end <= state.t or output_every <= 0:
            raise ValueError("Invalid reference run interval")
        yield state.copy()
        next_out = min(state.t + output_every, t_end)
        while state.t < t_end - 1e-9:
            remaining = next_out - state.t
            update = self.operators(state, remaining)
            dt = remaining if update is None else update.dt
            self._advance(state, dt, update)
            if on_step is not None:
                on_step(state)
            if state.t >= next_out - 1e-9:
                yield state.copy()
                next_out = min(next_out + output_every, t_end)
