"""Static friction: the Titan2D method's option that holds material at rest."""

from dataclasses import replace

import numpy as np
import pytest
from pydantic import ValidationError

from titan3d.core.grid import Grid
from titan3d.core.params import (
    Order,
    Backend,
    Rheology,
    FlowParams,
    FluxSource,
    PileSource,
    StoppingRule,
    EarthPressure,
    Titan2DMethodParams,
)
from titan3d.core.sources import reference_pile_state
from titan3d.core.scenario import Scenario, NativeTitan2DParams
from titan3d.core.titan2d_method import Titan2DScale
from titan3d.api.schemas.scenario import ScenarioRequest
from titan3d.api.workers.native_titan2d import native_input
from titan3d.core.titan2d_method_solver import Titan2DMethodSolver
from titan3d.core.titan2d_method_adaptive import AdaptiveTitan2DMethodSolver


HOLD = StoppingRule.STATIC_FRICTION
X, Y = np.meshgrid(np.arange(-48.0, 48), np.arange(-48.0, 48))
FLAT_PILE = PileSource(0, 0, 1.5, 16)  # steepest surface 0.19 + 0.1 < tan 25°
STEEP_PILE = PileSource(0, 0, 6, 12)  # must slump first
VOELLMY = {
    "rheology": Rheology.VOELLMY,
    "mu": 0.4,
    "earth_pressure": EarthPressure.HYDROSTATIC,
}


def run(
    pile,
    t_end,
    rule=HOLD,
    slope=0.1,
    order=Order.FIRST,
    amr=False,
    backend=Backend.NUMBA,
    vents=(),
    every=None,
    **material,
):
    grid = Grid(-slope * X, 1.0, -48.0, -48.0)
    params = FlowParams(
        **{"phi_bed_deg": 25, "phi_int_deg": 35} | material,
        stopping=rule,
        backend=backend,
        amr=amr,
        titan2d_method=Titan2DMethodParams(order=order),
    )
    scale = Titan2DScale.from_release(80, None, STEEP_PILE.volume)
    piles = [pile] if pile else []
    if amr:
        solver = AdaptiveTitan2DMethodSolver(grid, params, scale, vents, piles)
        start = solver.start()
    else:
        solver = Titan2DMethodSolver(grid, params, scale, vents)
        h, *momentum = reference_pile_state(grid, piles)
        start = solver.initial_state(h, np.stack(momentum))
    return solver, list(solver.run(start, t_end, every or t_end))


def speed(state):
    return float(np.hypot(state.hu, state.hv).max())


@pytest.mark.parametrize("order", Order)
@pytest.mark.parametrize("amr", [False, True])
def test_pile_on_a_flatter_slope_does_not_move(order, amr) -> None:
    solver, states = run(FLAT_PILE, 10.0, order=order, amr=amr, every=5.0)
    # The adaptive mesh averages the depths once, when it first merges cells.
    np.testing.assert_array_equal(states[-1].h, states[1].h)
    if not amr:
        np.testing.assert_array_equal(states[-1].h, states[0].h)
    assert solver.u_max.max() == 0


def test_voellmy_pile_is_held() -> None:
    _, states = run(FLAT_PILE, 10.0, **VOELLMY)
    np.testing.assert_array_equal(states[-1].h, states[0].h)


def test_without_the_rule_the_same_pile_creeps() -> None:
    for rule in (StoppingRule.NONE, StoppingRule.DRAG_BASED):
        _, states = run(FLAT_PILE, 10.0, rule)
        assert np.abs(states[-1].h - states[0].h).max() > 0.05


@pytest.mark.parametrize("order", Order)
@pytest.mark.parametrize("amr", [False, True])
def test_steep_pile_slumps_and_then_stays(order, amr) -> None:
    solver, states = run(STEEP_PILE, 40.0, order=order, amr=amr, every=32.0)
    first, middle, last = states
    assert np.abs(middle.h - first.h).max() > 1
    assert speed(last) == 0
    np.testing.assert_array_equal(last.h, middle.h)
    assert last.h.sum() == pytest.approx(first.h.sum(), rel=1e-3)
    assert solver.max_mass_residual < 1e-9


@pytest.mark.parametrize("amr", [False, True])
def test_pile_on_a_steeper_slope_accelerates_as_expected(amr) -> None:
    """Friction also opposes the first motion, so the centre moves as a block."""
    _, states = run(FLAT_PILE, 1.0, slope=0.8, amr=amr)
    centre = [float((s.h * X).sum() / s.h.sum()) for s in states]
    gz = 9.8 / np.hypot(1, 0.8)
    expected = 0.5 * gz * (0.8 - np.tan(np.radians(25)))
    assert centre[1] - centre[0] == pytest.approx(expected, rel=0.1)


def test_fast_flow_is_unchanged() -> None:
    pile = replace(STEEP_PILE, speed=10.0)
    (_, free), (_, held) = (
        run(pile, 1.0, rule, slope=1.0) for rule in (StoppingRule.NONE, HOLD)
    )
    assert held[-1].hu.sum() == pytest.approx(free[-1].hu.sum(), rel=0.02)
    assert np.abs(held[-1].h - free[-1].h).sum() < 0.005 * free[-1].h.sum()


def test_symmetry_and_backends() -> None:
    (_, a), (_, b) = (run(STEEP_PILE, 3.0, slope=0, backend=k) for k in Backend)
    np.testing.assert_allclose(a[-1].h, b[-1].h, atol=1e-9)
    inner = a[-1].h[1:, 1:]
    np.testing.assert_allclose(inner, inner[::-1, ::-1], atol=1e-9)


@pytest.mark.parametrize("amr", [False, True])
def test_vent_deposit_comes_to_rest_with_its_volume(amr) -> None:
    vent = FluxSource(0, 0, 8, 1.0, 0.0, 5.0)
    solver, states = run(None, 30.0, vents=[vent], amr=amr)
    assert speed(states[-1]) == 0
    assert states[-1].h.sum() == pytest.approx(states[-1].vol_source, rel=1e-3)
    assert solver.u_max.max() < 20  # no momentum stored in dry cells


def test_schema_and_original_engine() -> None:
    material = {"stopping": "static-friction"}
    ScenarioRequest.model_validate({"material": material})
    with pytest.raises(ValidationError, match="no static friction"):
        ScenarioRequest.model_validate(
            {"material": material, "numerics": {"engine": "titan2d"}}
        )
    scenario = Scenario(
        grid=Grid(np.zeros((9, 9)), 1.0, 0.0, 0.0),
        params=FlowParams(stopping=HOLD),
        piles=[FLAT_PILE],
        native_titan2d=NativeTitan2DParams(),
    )
    with pytest.raises(ValueError, match="no static friction"):
        native_input(scenario, None)
