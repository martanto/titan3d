"""Vents and Voellmy friction in the Titan2D method."""

import math
from dataclasses import replace

import numpy as np
import pytest
from pydantic import ValidationError

from titan3d.core.grid import Grid
from titan3d.core.params import (
    Backend,
    Rheology,
    FlowParams,
    FluxSource,
    PileSource,
    VentProfile,
    DepthGradient,
    Titan2DMethodParams,
    PouliquenForterreParams,
)
from titan3d.core.sources import SampledVents, reference_pile_state
from titan3d.core.scenario import Scenario, run_scenario
from titan3d.core.titan2d_method import Titan2DScale
from titan3d.api.schemas.scenario import ScenarioRequest
from titan3d.core.titan2d_method_solver import Titan2DMethodSolver


SCALE = Titan2DScale(100, 4)
VOELLMY = FlowParams(
    rheology="voellmy",
    mu=0.2,
    xi=500,
    earth_pressure="hydrostatic",
    backend=Backend.NUMPY,
)
COULOMB = FlowParams(phi_bed_deg=27, phi_int_deg=37, backend=Backend.NUMPY)


POULIQUEN = replace(
    VOELLMY,
    rheology=Rheology.POULIQUEN_FORTERRE,
    pouliquen=PouliquenForterreParams(24, 38, 27, 0.65, 0.5),
)
CORRECTED = replace(
    POULIQUEN,
    pouliquen=replace(POULIQUEN.pouliquen, depth_gradient=DepthGradient.CORRECTED),
)
LAWS = [COULOMB, VOELLMY, POULIQUEN, CORRECTED]
NAMES = ["coulomb", "voellmy", "pouliquen-forterre", "pouliquen-corrected"]


def flat(n=41, dx=2.0) -> Grid:
    return Grid(np.zeros((n, n)), dx, -(n // 2) * dx, -(n // 2) * dx)


def test_vent_quadrature_matches_pile_quadrature():
    grid = flat()
    vent = FluxSource(0.7, -1.1, 9, 3, duration=10, profile=VentProfile.CONSTANT)
    (j0, j1, i0, i1), rates = SampledVents(grid, [vent]).rate(4, 5)
    depth = np.zeros_like(grid.b)
    depth[j0:j1, i0:i1] = rates[0]
    pile = reference_pile_state(grid, [PileSource(0.7, -1.1, 3, 9)])[0]
    np.testing.assert_allclose(depth, pile, atol=1e-14)


def test_vent_rate_decays_and_ends():
    vent = FluxSource(0, 0, 9, 4, start=2, duration=8)
    assert [vent.rate(t) for t in (1.9, 2, 6, 10, 10.1)] == [0, 4, 2, 0, 0]
    assert replace(vent, profile=VentProfile.CONSTANT).rate(9) == 4


def test_overlapping_vents_use_the_strongest_with_mean_velocity():
    grid = flat()
    east = FluxSource(0, 0, 9, 3, duration=10, speed=8, direction_deg=90)
    north = replace(east, influx=1, speed=4, direction_deg=0)
    single = SampledVents(grid, [east]).rate(0, 1)[1]
    both = SampledVents(grid, [east, north]).rate(0, 1)[1]
    np.testing.assert_allclose(both[0], single[0])
    np.testing.assert_allclose(both[1], single[0] * 3 * 8 / 4)
    np.testing.assert_allclose(both[2], single[0] * 1 * 4 / 4)


@pytest.mark.parametrize("params", LAWS, ids=NAMES)
def test_vent_only_run_balances_volume(params):
    """Starts dry, waits for the vent, then keeps the volume that was released."""
    grid = flat()
    vent = FluxSource(0, 0, 10, 2, start=1, duration=3)
    solver = Titan2DMethodSolver(grid, params, SCALE, [vent])
    state = solver.initial_state(np.zeros_like(grid.b))
    for frame in solver.run(state, 5, 0.5):
        if frame.t <= 1:
            assert not frame.h.any()
        if params is VOELLMY:
            # Coulomb has no stopping rule, so it amplifies round-off near rest.
            np.testing.assert_allclose(frame.h, frame.h[::-1], atol=1e-10)
    assert solver.volume(state.h) + state.vol_out == pytest.approx(state.vol_source)
    assert state.vol_source == pytest.approx(vent.volume, rel=0.05)
    assert solver.max_mass_residual < 1e-9
    assert len(solver.dt_history) < 500


def test_slow_vent_does_not_stall():
    vent = FluxSource(0, 0, 10, 0.002, duration=600)
    solver = Titan2DMethodSolver(flat(), COULOMB, SCALE, [vent])
    state = solver.initial_state(np.zeros((41, 41)))
    for _ in solver.run(state, 30, 30):
        pass
    assert len(solver.dt_history) < 2000
    assert state.vol_source == pytest.approx(vent.released(30), rel=0.02)


def test_vent_direction_and_speed():
    vent = FluxSource(0, 0, 10, 3, duration=2, speed=5, direction_deg=90)
    solver = Titan2DMethodSolver(flat(), COULOMB, SCALE, [vent])
    state = solver.initial_state(np.zeros((41, 41)))
    solver.step(state, 0.1)
    wet = state.h > 0
    np.testing.assert_allclose(state.hu[wet] / state.h[wet], 5)
    np.testing.assert_allclose(state.hv[wet], 0, atol=1e-12)


def test_voellmy_forces_and_componentwise_stopping():
    slope = 0.3
    x = np.arange(9) * 2.0
    grid = Grid(np.broadcast_to(slope * x, (9, 9)).copy(), 2.0)
    params = replace(VOELLMY, curvature=False)
    solver = Titan2DMethodSolver(grid, params, SCALE)
    state = solver.initial_state(np.full((9, 9), 2.0))
    state.hu[:] = -6.0
    state.hv[:] = 8.0
    update = solver.operators(state)
    centre = (4, 4)
    gz = 9.8 / math.hypot(1, slope)
    vx, vy, speed = -3.0, 4.0, 5.0
    assert (update.k == 1).all()
    assert not update.forces.shear.any()
    for axis, v in enumerate((vx, vy)):
        expected = 0.2 * gz * 2 * v / speed, 9.8 * speed * v / 500
        got = update.forces.basal, update.forces.turbulence
        for force, value in zip(got, expected):
            assert force[(axis, *centre)] == pytest.approx(value)

    # A slow cross-slope component stops; the downslope one keeps moving.
    state.hu[:], state.hv[:] = -6.0, 1e-3
    solver.step(state, 0.05)
    assert state.hv[centre] == pytest.approx(
        1e-3 - 0.05 * 0.2 * gz * 2 * 5e-4 / 3, rel=1e-2
    )
    state.hu[:], state.hv[:] = 0.0, 0.02
    state.h[:] = 2.0
    solver.step(state, 0.05)
    assert state.hv[centre] == 0
    assert state.hu[centre] == pytest.approx(-0.05 * gz * slope * 2)


@pytest.mark.parametrize("speed", [0.0, 0.5, 1.5, 12.0])
@pytest.mark.parametrize("backend", list(Backend))
def test_pouliquen_forterre_forces(speed, backend):
    """Titan2D's formula by hand: at rest, below and above the Froude limit."""
    x = np.arange(9) * 2.0
    grid = Grid(np.broadcast_to(0.3 * x, (9, 9)).copy(), 2.0)
    params = replace(POULIQUEN, curvature=False, backend=backend)
    solver = Titan2DMethodSolver(grid, params, SCALE)
    h = np.broadcast_to(2 + 0.05 * x, (9, 9)).copy()
    state = solver.initial_state(h, np.stack((-0.6 * speed * h, 0.8 * speed * h)))
    update = solver.operators(state)
    centre, depth, gz = (4, 4), h[4, 4], 9.8 / math.hypot(1, 0.3)
    mu1, mu2, mu3 = (math.tan(math.radians(a)) for a in (24, 38, 27))
    froude = speed / math.sqrt(gz * depth)
    if speed == 12.0:
        assert froude > 0.65
        mu = mu1 + (mu2 - mu1) / (1 + depth * 0.65 / (0.5 * froude))
    else:
        assert froude < 0.65
        mu = mu3 + (mu2 - mu1) / (1 + depth / 0.5)
        mu += (froude / 0.65) ** 0.001 * (mu1 - mu3)
    assert (update.k == 1).all()
    assert not update.forces.turbulence.any()
    for axis, direction in enumerate((-0.6, 0.8)):
        basal = direction * mu * gz * depth if speed else 0
        assert update.forces.basal[(axis, *centre)] == pytest.approx(basal)
    # Titan2D adds the depth gradient that the fluxes already contain.
    assert update.forces.shear[(0, *centre)] == pytest.approx(gz * depth * 0.05)
    assert update.forces.shear[(1, *centre)] == pytest.approx(0)
    corrected = replace(params, pouliquen=CORRECTED.pouliquen)
    once = Titan2DMethodSolver(grid, corrected, SCALE).operators(state)
    assert not once.forces.shear.any()
    np.testing.assert_array_equal(once.forces.basal, update.forces.basal)


@pytest.mark.parametrize("backend", list(Backend))
def test_corrected_pouliquen_with_constant_friction_is_voellmy(backend):
    """Equal angles leave Coulomb-like friction, which Voellmy has without turbulence."""
    x = np.arange(41) * 2.0 - 40
    grid = Grid(0.45 * x[None] + 0.1 * x[:, None], 2.0, -40, -40)
    h = reference_pile_state(grid, [PileSource(10, -6, 4, 12)])[0]
    flat_law = PouliquenForterreParams(20, 20 + 1e-12, 20, 0.65, 0.5)
    laws = [
        replace(VOELLMY, mu=math.tan(math.radians(20)), xi=1e15),
        replace(
            CORRECTED,
            pouliquen=replace(flat_law, depth_gradient=DepthGradient.CORRECTED),
        ),
        replace(POULIQUEN, pouliquen=flat_law),
    ]
    results = []
    for law in laws:
        solver = Titan2DMethodSolver(grid, replace(law, backend=backend), SCALE)
        state = solver.initial_state(h)
        for _ in solver.run(state, 3, 3):
            pass
        results.append(state.h)
    voellmy, corrected, twice = results
    np.testing.assert_allclose(corrected, voellmy, atol=1e-9)
    assert abs(twice - voellmy).max() > 0.1


def test_corrected_pouliquen_matches_the_exact_dam_break():
    """Ritter's solution without friction; Titan2D's force acts as twice the gravity."""
    errors = []
    for n in (200, 400):
        dx, t, h0 = 400 / n, 4.0, 10.0
        x = (np.arange(n) + 0.5) * dx - 200
        rows = n // 2  # open sides: the middle row must not feel them
        grid = Grid(np.zeros((rows, n)), dx, x[0], 0.0)
        depth = np.broadcast_to(np.where(x < 0, h0, 0.0), (rows, n)).copy()
        tiny = PouliquenForterreParams(1e-9, 2e-9, 1e-9, 0.65, 0.5)
        for gradient, g in (
            (DepthGradient.CORRECTED, 9.8),
            (DepthGradient.TITAN2D, 19.6),
        ):
            law = replace(tiny, depth_gradient=gradient)
            solver = Titan2DMethodSolver(
                grid,
                replace(POULIQUEN, pouliquen=law, backend=Backend.NUMBA),
                SCALE,
            )
            state = solver.initial_state(depth)
            for _ in solver.run(state, t, t):
                pass
            c = math.sqrt(g * h0)
            fan = (2 * c - x / t) ** 2 / (9 * g)
            exact = np.where(x < -c * t, h0, np.where(x < 2 * c * t, fan, 0.0))
            inside = abs(x) < 120
            errors.append(abs(state.h[rows // 2] - exact)[inside].mean() / h0)
    assert max(errors[:2]) < 0.012
    assert errors[2] < 0.7 * errors[0]
    assert errors[3] < 0.7 * errors[1]


@pytest.mark.parametrize("params", LAWS, ids=NAMES)
def test_numba_matches_numpy(params):
    x = np.arange(41) * 2.0 - 40
    grid = Grid(0.2 * x[None] + 0.003 * x[:, None] ** 2, 2.0, -40, -40)
    vents = [
        FluxSource(0, 0, 9, 3, start=0.3, duration=2, speed=4, direction_deg=200),
        FluxSource(8, 4, 7, 2, duration=2, profile=VentProfile.CONSTANT),
    ]
    h = reference_pile_state(grid, [PileSource(10, -6, 4, 8)])[0]
    runs = []
    for backend in Backend:
        solver = Titan2DMethodSolver(
            grid, replace(params, backend=backend), SCALE, vents
        )
        state = solver.initial_state(h)
        for _ in solver.run(state, 3, 1):
            pass
        runs.append(state)
    a, b = runs
    assert a.step == b.step
    for name in ("h", "hu", "hv"):
        np.testing.assert_allclose(getattr(a, name), getattr(b, name), atol=1e-9)
    assert a.vol_source == pytest.approx(b.vol_source)


def test_schema_and_scenario_accept_vents_and_voellmy(out_path):
    data = {
        "piles": [],
        "flux_sources": [{"profile": "constant"}],
        "material": {"rheology": "voellmy", "earth_pressure": "hydrostatic"},
        "numerics": {"length_scale_m": 100},
    }
    assert ScenarioRequest.model_validate(data).numerics.engine == "titan2d-method"
    with pytest.raises(ValidationError, match="hydrostatic"):
        ScenarioRequest.model_validate(data | {"material": {"rheology": "voellmy"}})

    vent = FluxSource(0, 0, 10, 2, duration=2)
    params = replace(VOELLMY, titan2d_method=Titan2DMethodParams(100))
    result = run_scenario(
        Scenario(flat(), params, [], [vent], t_end=3, output_every=1),
        out_path("titan2d-method-vent"),
    )
    assert result.titan2d_method["profile"] == "titan2d-4.2.0-uniform-voellmy"
    assert result.titan2d_method["height_m"] == pytest.approx(vent.volume ** (1 / 3))
    assert result.stats[-1].vol + result.stats[-1].vol_out == pytest.approx(1)
