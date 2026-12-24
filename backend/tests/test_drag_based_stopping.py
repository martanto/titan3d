"""Titan2D's optional drag-based stopping rule for Coulomb friction."""

import numpy as np
import pytest
from pydantic import ValidationError

from titan3d.core.grid import Grid
from titan3d.core.params import (
    Backend,
    FlowParams,
    PileSource,
    StoppingRule,
    Titan2DMethodParams,
)
from titan3d.core.sources import reference_pile_state
from titan3d.core.scenario import Scenario, NativeTitan2DParams
from titan3d.core.titan2d_method import Titan2DScale
from titan3d.api.schemas.scenario import ScenarioRequest
from titan3d.api.workers.native_titan2d import native_input
from titan3d.core.titan2d_method_solver import Titan2DMethodSolver


TITAN2D_RULES = (StoppingRule.NONE, StoppingRule.DRAG_BASED)
X, Y = np.meshgrid(np.arange(-40.0, 41), np.arange(-40.0, 41))
PILE = PileSource(0, 0, 4, 12)


def run(stopping, backend=Backend.NUMBA, slope=0.1, t_end=20.0):
    grid = Grid(-slope * X, 1.0, -40.0, -40.0)
    params = FlowParams(
        phi_bed_deg=25,
        phi_int_deg=35,
        stopping=stopping,
        backend=backend,
        titan2d_method=Titan2DMethodParams(),
    )
    solver = Titan2DMethodSolver(
        grid, params, Titan2DScale.from_release(80, None, PILE.volume)
    )
    h, *momentum = reference_pile_state(grid, [PILE])
    *_, last = solver.run(solver.initial_state(h, np.stack(momentum)), t_end, t_end)
    return solver, last


def test_rule_zeroes_a_component_that_friction_overcomes() -> None:
    """One step of uniform flow on a slope of 0.1, away from the boundary."""
    results = {}
    for rule in TITAN2D_RULES:
        for speed in (0.01, 5.0):
            grid = Grid(-0.1 * X, 1.0, -40.0, -40.0)
            params = FlowParams(
                phi_bed_deg=25, stopping=rule, titan2d_method=Titan2DMethodParams()
            )
            solver = Titan2DMethodSolver(grid, params, Titan2DScale(80, 5))
            h = np.full_like(X, 2.0)
            state = solver.initial_state(h, np.stack((-speed * h, 0 * h)))
            solver.step(state, 0.05)
            results[rule, speed] = state.hu[40, 40]
    # Without the rule, friction overshoots and reverses the slow flow.
    assert results[StoppingRule.NONE, 0.01] > 0
    assert results[StoppingRule.DRAG_BASED, 0.01] == 0
    assert results[StoppingRule.DRAG_BASED, 5.0] == results[StoppingRule.NONE, 5.0] < 0


def test_rule_slows_the_creep_but_does_not_hold_the_flow() -> None:
    """As in Titan2D: friction is zero at rest, so a stopped cell moves again."""
    solver, free = run(StoppingRule.NONE)
    _, stopped = run(StoppingRule.DRAG_BASED)
    centre = [float((s.h * X).sum() / s.h.sum()) for s in (free, stopped)]
    assert 0 < centre[1] < 0.95 * centre[0]
    still = np.hypot(stopped.hu, stopped.hv)[stopped.h > solver.scale.dry_depth] == 0
    assert 0 < still.mean() < 1
    assert solver.volume(stopped.h) == pytest.approx(solver.volume(free.h), rel=1e-6)


def test_rule_does_not_change_a_fast_flow_much() -> None:
    _, free = run(StoppingRule.NONE, slope=1.0, t_end=2.0)
    _, stopped = run(StoppingRule.DRAG_BASED, slope=1.0, t_end=2.0)
    assert stopped.hu.sum() == pytest.approx(free.hu.sum(), rel=0.02)


def test_backends_agree() -> None:
    a, b = (run(StoppingRule.DRAG_BASED, k, t_end=3.0)[1] for k in Backend)
    np.testing.assert_allclose(a.h, b.h, atol=1e-9)


def test_schema_and_original_engine_input() -> None:
    material = {"stopping": "drag-based"}
    for engine in ("titan2d-method", "titan2d"):
        ScenarioRequest.model_validate(
            {"material": material, "numerics": {"engine": engine}}
        )
    two_phase = {"model": "pitman-le", "piles": [{"solid_fraction": 0.7}]}
    with pytest.raises(ValidationError, match="Stopping rules are for single-phase"):
        ScenarioRequest.model_validate(two_phase | {"material": material})
    for rule in TITAN2D_RULES:
        scenario = Scenario(
            grid=Grid(np.zeros((9, 9)), 1.0, 0.0, 0.0),
            params=FlowParams(stopping=rule),
            piles=[PILE],
            native_titan2d=NativeTitan2DParams(),
        )
        used = 'stopping_criteria="DragBased"' in native_input(scenario, None)
        assert used == (rule == StoppingRule.DRAG_BASED)
