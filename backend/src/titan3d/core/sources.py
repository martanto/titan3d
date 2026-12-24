"""Material sources: initial piles and time-dependent flux (vent) sources."""

from dataclasses import dataclass
from collections.abc import Sequence

import numpy as np

from titan3d.core.grid import Grid
from titan3d.core.params import (
    PileShape,
    FloatArray,
    FluxSource,
    PileSource,
    ellipse_extent,
)


def ellipse_r2(
    dx: FloatArray,
    dy: FloatArray,
    radius: float,
    radius_minor: float | None = None,
    orientation_deg: float = 0.0,
) -> FloatArray:
    """Squared distance from the centre, scaled so that the footprint edge is 1."""
    if radius_minor is None:
        return (dx**2 + dy**2) / radius**2
    azimuth = np.radians(orientation_deg)
    s, c = np.sin(azimuth), np.cos(azimuth)
    along, across = dx * s + dy * c, dx * c - dy * s
    return (along / radius) ** 2 + (across / radius_minor) ** 2


def paraboloid(
    x: FloatArray,
    y: FloatArray,
    xc: float,
    yc: float,
    height: float,
    radius: float,
    radius_minor: float | None = None,
    orientation_deg: float = 0.0,
) -> FloatArray:
    """Paraboloid ``height · (1 - r²)`` clipped at zero, on the ``(y, x)`` mesh."""
    X, Y = np.meshgrid(x, y)
    r2 = ellipse_r2(X - xc, Y - yc, radius, radius_minor, orientation_deg)
    return np.clip(height * (1.0 - r2), 0.0, None)


def cylinder(grid: Grid, pile: PileSource) -> FloatArray:
    """Cylinder depth, scaled by the covered fraction in cells crossing its edge.

    Partial cells keep the volume close to the analytic one on coarse grids.
    """
    axes = pile.radius, pile.radius_minor, pile.orientation_deg
    X, Y = np.meshgrid(grid.x - pile.x, grid.y - pile.y)
    smallest = min(pile.radius, pile.radius_minor or pile.radius)
    # A lower bound of the distance to the edge, exact for a circle.
    inward = (1.0 - np.sqrt(ellipse_r2(X, Y, *axes))) * smallest
    half_diagonal = grid.dx * np.sqrt(0.5)
    covered = (inward >= half_diagonal).astype(np.float64)
    edge = np.abs(inward) < half_diagonal
    samples = 64 if edge.sum() < 500 else 16  # few cells need finer sampling
    offsets = ((np.arange(samples) + 0.5) / samples - 0.5) * grid.dx
    ox, oy = np.meshgrid(offsets, offsets)
    r2 = ellipse_r2(X[edge][:, None] + ox.ravel(), Y[edge][:, None] + oy.ravel(), *axes)
    covered[edge] = (r2 < 1.0).mean(axis=1)
    return pile.height * covered


def heading(source: PileSource | FluxSource) -> tuple[float, float]:
    """Eastward and northward velocity of a source's material [m/s]."""
    azimuth = np.radians(source.direction_deg)
    return float(source.speed * np.sin(azimuth)), float(source.speed * np.cos(azimuth))


def pile_state(grid: Grid, piles: Sequence[PileSource]) -> FloatArray:
    """Initial ``(h, hu, hv)`` from the sum of all piles."""
    state = np.zeros((3, *grid.b.shape), dtype=np.float64)
    for p in piles:
        axes = p.radius, p.radius_minor, p.orientation_deg
        if p.shape == PileShape.CYLINDER:
            h = cylinder(grid, p)
        else:
            h = paraboloid(grid.x, grid.y, p.x, p.y, p.height, *axes)
        for q, factor in zip(state, (1.0, *heading(p)), strict=True):
            q += h * factor
    return state


def reference_pile_state(grid: Grid, piles: Sequence[PileSource]) -> FloatArray:
    """Initial ``(h, hu, hv)`` from the upstream nine-node pile quadrature.

    Each corner has weight 1/16, each edge midpoint 2/16 and the centre
    4/16. At coincident sources the highest node value is used, as upstream,
    with the depth-averaged velocity of all piles there. Upstream scales that
    momentum by the last pile's depth instead, which loses the momentum of
    every pile that the last one does not cover.
    """
    state = np.zeros((3, *grid.b.shape), dtype=np.float64)
    for i, wx in ((-0.5, 1), (0, 2), (0.5, 1)):
        for j, wy in ((-0.5, 1), (0, 2), (0.5, 1)):
            xx, yy = np.meshgrid(grid.x + i * grid.dx, grid.y + j * grid.dx)
            node = np.zeros_like(state[0])
            total = np.zeros_like(node)
            momentum = np.zeros((2, *node.shape))
            for p in piles:
                r2 = ellipse_r2(
                    xx - p.x, yy - p.y, p.radius, p.radius_minor, p.orientation_deg
                )
                height = (
                    p.height * (r2 < 1)
                    if p.shape == PileShape.CYLINDER
                    else p.height * np.maximum(1 - r2, 0)
                )
                np.maximum(node, height, out=node)
                total += height
                for q, velocity in zip(momentum, heading(p), strict=True):
                    q += height * velocity
            share = np.divide(node, total, out=np.zeros_like(total), where=total > 0)
            weight = wx * wy / 16
            state[0] += node * weight
            state[1:] += momentum * share * weight
    return state


class SampledVents:
    """Vents as Titan2D adds them: one rate per time step, on nine nodes per cell.

    The rate is sampled at the end of the step. Where vents overlap, each node takes
    the strongest one, with the velocity averaged over all vents active there.
    Unlike ``FluxSources``, the released volume depends slightly on the time steps.
    """

    def __init__(self, grid: Grid, sources: Sequence[FluxSource]):
        """Pre-compute the weighted node values of every vent that touches the grid."""
        self.dx = grid.dx
        self.vents: list[tuple[FluxSource, tuple[int, int, int, int], FloatArray]] = []
        for s in sources:
            axes = s.radius, s.radius_minor, s.orientation_deg
            ex, ey = ellipse_extent(*axes)
            cols = np.flatnonzero(np.abs(grid.x - s.x) < ex + grid.dx / 2)
            rows = np.flatnonzero(np.abs(grid.y - s.y) < ey + grid.dx / 2)
            if not rows.size or not cols.size:
                continue
            box = int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1
            nodes = [
                paraboloid(
                    grid.x[cols] + i * grid.dx,
                    grid.y[rows] + j * grid.dx,
                    s.x,
                    s.y,
                    wx * wy / 16,
                    *axes,
                )
                for i, wx in ((-0.5, 1), (0, 2), (0.5, 1))
                for j, wy in ((-0.5, 1), (0, 2), (0.5, 1))
            ]
            self.vents.append((s, box, np.stack(nodes)))

    def pending_boxes(self, t: float) -> list[tuple[int, int, int, int]]:
        """Cell boxes ``(j0, j1, i0, i1)`` of the vents that end after ``t``."""
        return [box for s, box, _ in self.vents if s.end > t]

    def first_dt(self, t: float, dry_depth: float, gravity: float) -> float:
        """Time step while the grid is dry, where the flow itself sets no limit.

        Upstream uses ``min(dx/s, 0.81 s/g) / 2``, with ``s`` from the peak influx and
        the vent speed. Its ``dx`` can be that of a coarse cell, which lets a fast vent
        cross several fine cells in one step; here it is always the finest. A slow vent instead steps to the dry depth, so that it does
        not need thousands of steps to become wet. Before a vent, stop at its start.
        """
        limit = np.inf
        for s, _, _ in self.vents:
            if s.start > t + 1e-9:
                limit = min(limit, s.start - t)
            elif s.end > t + 1e-9 and s.influx > 0:
                speed = float(np.hypot(s.influx, s.speed))
                dt = 0.5 * min(self.dx / speed, 0.81 * speed / gravity)
                wetting = min(dry_depth / s.influx, s.duration / 100)
                limit = min(limit, max(dt, wetting))
        return float(limit)

    def rate(
        self, t0: float, t1: float
    ) -> tuple[tuple[int, int, int, int], FloatArray] | None:
        """Cell box and rates of ``(h, hu, hv)`` for the step ``[t0, t1]``, or None.

        A vent that opens during the step counts only for the time it is open, so an
        idle step on a dry grid cannot release material early.
        """
        active = [v for v in self.vents if v[0].rate(t1) > 0 and v[0].start < t1]
        if not active:
            return None
        boxes = np.array([box for _, box, _ in active])
        j0, i0 = (int(v) for v in boxes[:, (0, 2)].min(axis=0))
        j1, i1 = (int(v) for v in boxes[:, (1, 3)].max(axis=0))
        strongest = np.zeros((9, j1 - j0, i1 - i0))
        total = np.zeros_like(strongest)
        momentum = np.zeros((2, *strongest.shape))
        for s, (a, b, c, d), nodes in active:
            part = (slice(None), slice(a - j0, b - j0), slice(c - i0, d - i0))
            opened = (t1 - max(t0, s.start)) / (t1 - t0)
            depth = nodes * (s.rate(t1) * opened)
            np.maximum(strongest[part], depth, out=strongest[part])
            total[part] += depth
            for q, velocity in zip(momentum, heading(s), strict=True):
                q[part] += depth * velocity
        share = np.divide(strongest, total, out=np.zeros_like(total), where=total > 0)
        rates = np.concatenate((strongest[None], momentum * share)).sum(axis=1)
        return (j0, j1, i0, i1), rates


@dataclass
class _Footprint:
    source: FluxSource
    window: tuple[slice, slice]
    profile: FloatArray  # paraboloid shape with peak 1
    ux: float
    uy: float


class FluxSources:
    """Applies flux sources exactly over arbitrary time steps.

    The depth added during ``[t0, t1]`` is
    ``influx · profile · emission(t0, t1)``, with the rate integrated exactly, so
    the injected volume does not depend on how the time steps fall.
    """

    def __init__(self, grid: Grid, sources: Sequence[FluxSource], dtype: np.dtype):
        """Pre-compute each source's footprint on the grid."""
        self.dx = grid.dx
        self.footprints: list[_Footprint] = []
        for s in sources:
            axes = s.radius, s.radius_minor, s.orientation_deg
            ex, ey = ellipse_extent(*axes)
            i0 = max(int(np.floor((s.x - ex - grid.x0) / grid.dx)), 0)
            i1 = min(int(np.ceil((s.x + ex - grid.x0) / grid.dx)) + 1, grid.nx)
            j0 = max(int(np.floor((s.y - ey - grid.y0) / grid.dx)), 0)
            j1 = min(int(np.ceil((s.y + ey - grid.y0) / grid.dx)) + 1, grid.ny)
            if i0 >= i1 or j0 >= j1:
                continue
            prof = paraboloid(grid.x[i0:i1], grid.y[j0:j1], s.x, s.y, 1.0, *axes)
            ux, uy = heading(s)
            self.footprints.append(
                _Footprint(
                    source=s,
                    window=(slice(j0, j1), slice(i0, i1)),
                    profile=prof.astype(dtype),
                    ux=ux,
                    uy=uy,
                )
            )

    def __bool__(self) -> bool:
        """Whether any source touches the grid."""
        return bool(self.footprints)

    def footprint_volume(self) -> float:
        """Discrete total volume all sources will inject [m³]."""
        return sum(
            float(f.profile.sum(dtype=np.float64))
            * self.dx**2
            * f.source.influx
            * f.source.emission(f.source.start, f.source.end)
            for f in self.footprints
        )

    def apply(
        self, h: FloatArray, hu: FloatArray, hv: FloatArray, t0: float, t1: float
    ) -> float:
        """Add source material for the interval ``[t0, t1]`` in place.

        Args:
            h: Full-grid depth.
            hu: Full-grid x-momentum.
            hv: Full-grid y-momentum.
            t0: Interval start [s].
            t1: Interval end [s].

        Returns:
            Volume added [m³].
        """
        added = 0.0
        for f in self.footprints:
            dt_on = f.source.emission(t0, t1)
            if dt_on <= 0.0:
                continue
            dh = f.profile * (f.source.influx * dt_on)
            h[f.window] += dh
            if f.ux or f.uy:
                hu[f.window] += dh * f.ux
                hv[f.window] += dh * f.uy
            added += float(dh.sum(dtype=np.float64)) * self.dx**2
        return added
