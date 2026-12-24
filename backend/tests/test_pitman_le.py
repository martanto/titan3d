"""Independent checks of original Pitman–Le state, drag and finite volumes."""

from pathlib import Path

import numpy as np
import pytest

from titan3d.core.grid import Grid
from titan3d.core.params import (
    Backend,
    FlowModel,
    Precision,
    FlowParams,
    FluxSource,
    EarthPressure,
    TwoPhaseParams,
)
from titan3d.core.amr_mesh import LeafMesh
from tests.pitman_le_colima import load_checkpoint, save_checkpoint
from titan3d.core.pitman_le import PitmanLeSolver, phase_raster
from titan3d.core.pitman_le_numerics import (
    apply_drag,
    hyperbolic,
    wave_bounds,
    phase_velocities,
    longitudinal_coefficients,
)


def params(**kw):
    return FlowParams(
        model=FlowModel.PITMAN_LE,
        backend=Backend.NUMPY,
        earth_pressure=EarthPressure.HYDROSTATIC,
        curvature=False,
        **kw,
    )


@pytest.mark.parametrize("dt", [0.1, 0.05, 0.025])
def test_drag_exact_and_invariant(dt):
    # A deliberately weak drag so nontrivial slip remains.
    material = TwoPhaseParams(diameter=0.2, viscosity=0.001)
    u = np.array([[1.4], [0.6], [1.4 * 4], [0.0], [2 * 6], [0.0]])
    q = material.rho_s * u[2:4] + material.rho_f * u[4:6]
    r = material.ratio
    rate = (
        material.gravity
        * (1 - r)
        / material.terminal_velocity
        * (1 + 1.4 / (r * 2))
        / 0.3**2
    )
    for _ in range(round(5 / dt)):
        apply_drag(u, dt, material, 1e-3)
    vs, _, vf, _ = phase_velocities(u, 1e-3).ravel()
    assert vf - vs == pytest.approx(2 * np.exp(-5 * rate), rel=1e-10)
    np.testing.assert_allclose(
        material.rho_s * u[2:4] + material.rho_f * u[4:6], q, rtol=1e-12
    )


def test_wave_bound_and_hyperbolic_guard():
    rng = np.random.default_rng(42)
    hs = rng.uniform(0.1, 5, 100)
    hf = rng.uniform(0.1, 3, 100)
    s, w = rng.normal(0, 5, (2, 100))
    u = np.stack((hs, hf, hs * s, np.zeros(100), (hs + hf) * w, np.zeros(100)))
    k = np.ones(100)
    direction = np.zeros(100, dtype=int)
    _, phi, f, sn, wn, a, b, c = longitudinal_coefficients(
        u, k, direction, 9.8, 1200 / 2700, 1e-3
    )
    low, high = wave_bounds(u, k, direction, 9.8, 1200 / 2700, 1e-3)
    accepted = hyperbolic(u, k, direction, 9.8, 1200 / 2700, 1e-3)
    for j in range(100):
        jac = np.array(
            [
                [0, 0, 1, 0],
                [-f[j] * wn[j], phi[j] * wn[j], 0, f[j]],
                [a[j], b[j], 2 * sn[j], 0],
                [c[j], c[j], 0, 2 * wn[j]],
            ]
        )
        eig = np.linalg.eigvals(jac)
        assert (eig.real >= low[j] - 1e-9).all() and (eig.real <= high[j] + 1e-9).all()
        assert accepted[j] == bool((np.abs(eig.imag) < 1e-8).all())
    assert accepted.any() and not accepted.all()


def test_hydrostatic_rest():
    y, x = np.mgrid[:20, :24]
    bed = 0.3 * np.exp(-((x - 12) ** 2 + (y - 10) ** 2) / 60)
    h = 2 - bed
    solver = PitmanLeSolver(Grid(bed, 1), params())
    state = solver.initial_state(np.stack((0.7 * h, 0.3 * h)))
    initial = state.u.copy()
    for _ in range(20):
        solver.step(state, solver.max_dt(state))
    np.testing.assert_allclose(state.u, initial, atol=1e-9)


def test_mass_and_sources():
    grid = Grid(np.zeros((24, 30)), 2)
    source = FluxSource(
        30, 24, 5, 1, duration=1.3, speed=1, direction_deg=90, solid_fraction=0.7
    )
    solver = PitmanLeSolver(grid, params(), [source])
    state = solver.initial_state(np.zeros((2, 24, 30)))
    final = list(solver.run(state, 5, 1))[-1]
    np.testing.assert_allclose(
        solver.volume(final) + final.out, final.source, rtol=1e-6
    )
    assert final.source[0] / final.source.sum() == pytest.approx(0.7)
    assert final.u[:2].min() >= 0 and np.isfinite(final.u).all()
    assert solver.mass_error.max() < 1e-6


def test_phase_prolongation():
    g = Grid(np.array([[0.0, 1.0], [2.0, 3.0]]), 1)
    mesh = LeafMesh(g, np.zeros((1, 1), dtype=bool))
    u = np.array([[0.7], [0.3], [1.4], [0.0], [3.0], [0.0]])
    raster = phase_raster(mesh, u)
    np.testing.assert_allclose([mesh.restrict(a) for a in raster], u, atol=1e-12)
    assert (raster[:2] >= 0).all()


@pytest.mark.parametrize(
    "precision,tolerance", [(Precision.FLOAT64, 1e-6), (Precision.FLOAT32, 1e-5)]
)
def test_mixed_phase_outflow_budget(precision, tolerance):
    grid = Grid(np.zeros((10, 20)), 5)
    depths = np.stack((np.full(grid.b.shape, 1.4), np.full(grid.b.shape, 0.6)))
    velocity = np.zeros((4, *grid.b.shape))
    velocity[[0, 2]] = 0.5
    solver = PitmanLeSolver(grid, params(precision=precision))
    state = solver.initial_state(depths, velocity)
    final = list(solver.run(state, 5, 5))[-1]
    assert (final.out > 0).all()
    assert solver.mass_error.max() <= tolerance
    assert np.isfinite(final.u).all() and (final.u[:2] >= 0).all()


def test_numba_and_fully_refined_parity():
    from dataclasses import replace

    grid = Grid(np.zeros((20, 24)), 2)
    h = np.maximum(
        1 - ((grid.x[None, :] - 20) ** 2 + (grid.y[:, None] - 18) ** 2) / 36, 0
    )
    depths = np.stack((0.7 * h, 0.3 * h))
    p = params()
    solvers = [
        PitmanLeSolver(grid, p),
        PitmanLeSolver(grid, replace(p, backend=Backend.NUMBA)),
        PitmanLeSolver(
            grid, replace(p, amr=True), fixed_refinement=np.ones((10, 12), bool)
        ),
    ]
    states = [s.initial_state(depths) for s in solvers]
    for _ in range(8):
        dt = min(s.max_dt(st) for s, st in zip(solvers, states, strict=True))
        for s, st in zip(solvers, states, strict=True):
            s.step(st, dt)
    for state in states[1:]:
        np.testing.assert_allclose(state.u, states[0].u, atol=1e-9, rtol=1e-5)
    assert solvers[1].backend == Backend.NUMBA


def test_dynamic_amr_phase_budget():
    grid = Grid(np.zeros((24, 30)), 2)
    h = np.maximum(
        2 - ((grid.x[None, :] - 28) ** 2 + (grid.y[:, None] - 20) ** 2) / 48, 0
    )
    solver = PitmanLeSolver(grid, params(amr=True))
    state = solver.initial_state(np.stack((0.7 * h, 0.3 * h)))
    initial = solver.volume(state)
    final = list(solver.run(state, 4, 2))[-1]
    np.testing.assert_allclose(solver.volume(final) + final.out, initial, rtol=1e-6)
    assert solver.mesh is not None and solver.mesh.ncoarse > 0
    assert (final.u[:2] >= 0).all()


@pytest.mark.parametrize("adaptive", [False, True])
def test_active_window_matches_full_domain(adaptive):
    class FullDomainSolver(PitmanLeSolver):
        def _amr_window(self, s, margin):
            return slice(0, self.grid.ny), slice(0, self.grid.nx)

        def _active_window(self, s, margin=1):
            return slice(0, self.grid.ny), slice(0, self.grid.nx)

    grid = Grid(np.zeros((81, 85)), 2)
    h = np.maximum(
        1 - ((grid.x[None, :] - 62) ** 2 + (grid.y[:, None] - 70) ** 2) / 36, 0
    )
    depths = np.stack((0.7 * h, 0.3 * h))
    source = FluxSource(65, 70, 3, 0.2, start=1.1, duration=1.2, solid_fraction=0.7)
    p = params(amr=adaptive)
    solvers = [PitmanLeSolver(grid, p, [source]), FullDomainSolver(grid, p, [source])]
    states = [solver.initial_state(depths) for solver in solvers]
    for solver, state in zip(solvers, states, strict=True):
        solver.max_dt(state)
    initial_window = solvers[0].window
    assert (
        initial_window is not None
        and initial_window[0].stop - initial_window[0].start < grid.ny
    )
    while states[0].t < 5 - 1e-9:
        dt = min(
            5 - states[0].t,
            *(
                solver.max_dt(state)
                for solver, state in zip(solvers, states, strict=True)
            ),
        )
        for solver, state in zip(solvers, states, strict=True):
            solver.step(state, dt)
    assert solvers[0].window != initial_window
    np.testing.assert_allclose(states[0].u, states[1].u, rtol=1e-9, atol=1e-10)
    np.testing.assert_allclose(states[0].out, states[1].out, atol=1e-10)
    np.testing.assert_allclose(states[0].source, states[1].source, atol=1e-10)
    for name in solvers[0].phase_max:
        np.testing.assert_allclose(
            solvers[0].phase_max[name],
            solvers[1].phase_max[name],
            rtol=1e-9,
            atol=1e-10,
        )


def test_temporal_convergence_pure_fluid():
    # A smooth, fully wet planar shallow-water limit isolates time-step error
    # from dry-front treatment and from the two-phase hyperbolicity restriction.
    grid = Grid(np.zeros((8, 40)), 10)
    h = np.broadcast_to(1 + 0.1 * np.exp(-(((grid.x - 200) / 30) ** 2)), grid.b.shape)
    depths = np.stack((np.zeros_like(h), h))
    solutions = []
    for cfl in (0.4, 0.2, 0.1, 0.05):
        solver = PitmanLeSolver(grid, params(cfl=cfl))
        state = solver.initial_state(depths)
        final = list(solver.run(state, 20, 20))[-1]
        assert solver.mass_error.max() < 1e-6
        solutions.append(final.u[1])
    errors = [np.linalg.norm(h - solutions[-1]) for h in solutions[:-1]]
    assert errors[0] > errors[1] > errors[2] > 0


@pytest.mark.parametrize("adaptive", [False, True])
def test_benchmark_checkpoint_resume(adaptive):
    grid = Grid(np.zeros((25, 29)), 2)
    h = np.maximum(
        1 - ((grid.x[None, :] - 28) ** 2 + (grid.y[:, None] - 24) ** 2) / 36, 0
    )
    p = params(amr=adaptive)
    solver = PitmanLeSolver(grid, p)
    state = solver.initial_state(np.stack((0.7 * h, 0.3 * h)))
    list(solver.run(state, 2, 1))
    path = Path(__file__).parent / "out_pitman_le" / f"checkpoint-test-{adaptive}.npz"
    path.parent.mkdir(exist_ok=True)
    save_checkpoint(path, solver, state, "test")

    restored_solver = PitmanLeSolver(grid, p)
    with pytest.raises(ValueError, match="configuration"):
        load_checkpoint(path, restored_solver, "different")
    restored = load_checkpoint(path, restored_solver, "test")
    np.testing.assert_array_equal(restored.u, state.u)
    assert restored.t == state.t and restored.step == state.step
    list(solver.run(state, 4, 1))
    list(restored_solver.run(restored, 4, 1))
    np.testing.assert_array_equal(restored.u, state.u)
    np.testing.assert_array_equal(restored_solver.mass_error, solver.mass_error)
    for name in solver.phase_max:
        np.testing.assert_array_equal(
            restored_solver.phase_max[name], solver.phase_max[name]
        )
