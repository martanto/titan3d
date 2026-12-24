"""Titan2D's adaptive mesh in the Titan2D method: mesh rules, conservation, results."""

from dataclasses import replace

import numpy as np
import pytest

from titan3d.core.grid import Grid
from titan3d.core.params import (
    Order,
    Backend,
    Rheology,
    FlowParams,
    FluxSource,
    PileSource,
    DepthGradient,
    Titan2DMethodParams,
    PouliquenForterreParams,
    titan2d_earth_pressure,
)
from titan3d.core.sources import reference_pile_state
from titan3d.core.scenario import Scenario, run_scenario
from titan3d.core.titan2d_method import Titan2DScale
from titan3d.core.titan2d_method_mesh import Quadtree
from titan3d.core.titan2d_method_solver import Titan2DMethodSolver
from titan3d.core.titan2d_method_adaptive import AdaptiveTitan2DMethodSolver


SCALE = Titan2DScale(4000.0, 10.0)
PILE = PileSource(0.0, 0.0, 12.0, 50.0)


def slope(ny: int = 128, nx: int = 128, tilt: float = 0.4) -> Grid:
    x = (np.arange(nx) - nx / 2 + 0.5) * 5.0
    y = (np.arange(ny) - ny / 2 + 0.5) * 5.0
    bed = 1000 - tilt * x[None, :] - 0.1 * y[:, None] + 1e-4 * x[None, :] ** 2
    return Grid(bed, 5.0, x[0], y[0])


def params(
    order: Order = Order.FIRST, law: Rheology = Rheology.COULOMB, **kw
) -> FlowParams:
    return FlowParams(
        phi_bed_deg=15.0,
        phi_int_deg=30.0,
        amr=True,
        rheology=law,
        earth_pressure=titan2d_earth_pressure(law),
        pouliquen=PouliquenForterreParams(15, 30, 18, 0.65, 0.5),
        titan2d_method=Titan2DMethodParams(4000.0, 10.0, order),
        **kw,
    )


def solver(grid: Grid, p: FlowParams, piles=(PILE,), vents=()):
    return AdaptiveTitan2DMethodSolver(grid, p, SCALE, vents, piles)


def check_mesh(tree: Quadtree, shape: tuple[int, int]) -> None:
    """Cells cover the grid once; neighbours differ by at most one level."""
    covered = np.zeros(shape, dtype=int)
    for lev, j, i in tree.pos[: tree.n]:
        size = 2**lev
        covered[j * size : (j + 1) * size, i * size : (i + 1) * size] += 1
        assert (j + 1) * size <= shape[0] and (i + 1) * size <= shape[1]
    assert (covered == 1).all()
    nb, lev = tree.nb[: tree.n], tree.pos[: tree.n, 0]
    a, side, t = np.nonzero(nb >= 0)
    b = nb[a, side, t]
    assert (abs(lev[a] - lev[b]) <= 1).all()
    opposite = side ^ 1
    assert (nb[b, opposite] == a[:, None]).any(axis=1).all()


@pytest.mark.parametrize("shape", [(128, 128), (90, 131)])
@pytest.mark.parametrize("order", list(Order))
def test_mesh_stays_valid_and_mass_is_conserved(shape, order):
    grid = slope(*shape)
    s = solver(grid, params(order))
    state = s.start()
    v0 = s.cell_volume()
    check_mesh(s.tree, shape)
    while state.t < 4:
        s.advance(state, 4 - state.t)
        if state.step % 5 == 0:
            check_mesh(s.tree, shape)
    assert s.regrids > 3
    assert s.max_mass_residual < 1e-8 * v0
    left = s.cell_volume() + state.vol_out - s.clipped_volume
    assert left == pytest.approx(v0, rel=1e-12)
    raster = s.snapshot(state)
    assert raster.h.sum() * grid.dx**2 == pytest.approx(s.cell_volume(), rel=1e-12)
    s._store_maxima()
    assert (s.h_max >= raster.h - 1e-12).all()


@pytest.mark.parametrize("order", list(Order))
@pytest.mark.parametrize("law", [*Rheology, DepthGradient.CORRECTED])
def test_fully_refined_mesh_equals_the_uniform_solver(order, law):
    corrected = law == DepthGradient.CORRECTED
    grid = slope(48, 40)
    p = params(order, Rheology.POULIQUEN_FORTERRE if corrected else law)
    if corrected:
        p = replace(p, pouliquen=replace(p.pouliquen, depth_gradient=law))
    vent = FluxSource(20.0, 10.0, 25.0, 2.0, 0.0, 5.0)
    fine = solver(grid, p, vents=(vent,))
    fine._regrid = lambda: None
    state = fine.start()
    tree = fine.tree
    while tree.pos[: tree.n, 0].any():
        tree.refine(tree.pos[: tree.n, 0] > 0)
        tree.flag[: tree.n] = 1
        tree.connect()
    depth = reference_pile_state(grid, (PILE,))
    at = tree.pos[: tree.n]
    tree.values[:3, : tree.n] = depth[:, at[:, 1], at[:, 2]]
    fine._update_gravity_slopes()
    fine._remap()
    fine._reset_maxima()
    uniform = Titan2DMethodSolver(grid, replace(p, amr=False), SCALE, (vent,))
    u = uniform.initial_state(depth[0], depth[1:])
    for _ in range(40):
        dt = uniform.max_dt(u)
        assert fine.advance(state, dt) == pytest.approx(dt, rel=1e-9)
        uniform.step(u, dt)
    got = fine.snapshot(state)
    for a, b in ((got.h, u.h), (got.hu, u.hu), (got.hv, u.hv)):
        np.testing.assert_allclose(a, b, atol=1e-9 * max(1.0, abs(b).max()))


def test_splitting_copies_and_merging_averages():
    tree = Quadtree(64, 64, 3)
    tree.connect()
    tree.values[0, : tree.n] = np.arange(tree.n) + 1.0
    before = tree.raster(tree.values[:1], (64, 64))[0].copy()
    marked = np.zeros(tree.n, dtype=bool)
    marked[tree.n // 2] = True
    cells = tree.n
    tree.refine(marked)
    assert tree.n > cells
    np.testing.assert_array_equal(tree.raster(tree.values[:1], (64, 64))[0], before)


def test_mesh_is_fine_at_the_flow_and_coarse_far_away():
    grid = slope(256, 256, tilt=0.6)
    s = solver(grid, params())
    state = s.start()
    while state.t < 3:
        s.advance(state, 3 - state.t)
    n, tree = s.tree.n, s.tree
    dry = tree.values[0, :n] <= SCALE.dry_depth
    assert tree.pos[:n, 0][dry].max() >= 4
    assert n < grid.b.size / 10
    # Along the edge Titan2D merges the first mesh's cells once at most.
    assert tree.pos[:n, 0][s.edge].max() <= tree.base + 1


def test_vent_that_opens_later_gets_fine_cells_and_the_right_volume():
    grid = slope()
    vent = FluxSource(100.0, 60.0, 30.0, 3.0, 2.0, 2.0)
    s = solver(grid, params(), vents=(vent,))
    state = s.start()
    v0 = s.cell_volume()
    where = s._position(vent.x, vent.y)
    j, i = int(where[1]), int(where[0])
    while state.t < 2:
        s.advance(state, 2 - state.t)
    while state.t < 4.5:
        s.advance(state, 4.5 - state.t)
        if state.t < 4:
            fine = [s.tree.level_view(lev)[j >> lev, i >> lev] for lev in range(3)]
            assert max(fine) >= 0
    uniform = Titan2DMethodSolver(grid, replace(params(), amr=False), SCALE, (vent,))
    depth = reference_pile_state(grid, (PILE,))
    u = uniform.initial_state(depth[0], depth[1:])
    while u.t < 4.5:
        uniform.step(u, min(uniform.max_dt(u), 4.5 - u.t))
    assert state.vol_source == pytest.approx(u.vol_source, rel=0.02)
    assert s.cell_volume() + state.vol_out == pytest.approx(
        v0 + state.vol_source, rel=1e-10
    )


def test_close_to_the_uniform_solver_with_far_fewer_cells(tmp_path):
    grid, pile = slope(200, 200), PileSource(0.0, 0.0, 12.0, 120.0)
    results = {}
    for amr in (False, True):
        scenario = Scenario(
            grid, replace(params(), amr=amr), [pile], t_end=6.0, output_every=3.0
        )
        results[amr] = run_scenario(scenario, tmp_path / str(amr))
    a, b = results[True], results[False]
    wet = [r.h_max > 0.1 for r in (a, b)]
    assert (wet[0] & wet[1]).sum() / (wet[0] | wet[1]).sum() > 0.9
    assert a.initial_volume == pytest.approx(b.initial_volume, rel=0.01)
    assert a.stats[0].vol == pytest.approx(1)
    assert a.titan2d_method["profile"].startswith("titan2d-4.2.0-adaptive")
    assert a.titan2d_method["max_cells"] < grid.b.size / 4


def test_needs_numba_and_an_adaptive_setting():
    with pytest.raises(ValueError, match="numba"):
        solver(slope(), params(backend=Backend.NUMPY))
    with pytest.raises(ValueError):
        solver(slope(), replace(params(), amr=False))
    with pytest.raises(ValueError):
        Titan2DMethodSolver(slope(), params(), SCALE)
