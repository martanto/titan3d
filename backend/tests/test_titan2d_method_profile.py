"""Compatibility configuration, initial geometry, and normal scenario entry point."""

import math

import numpy as np
import pytest
from pydantic import ValidationError

from titan3d.core.grid import Grid
from titan3d.core.params import (
    Backend,
    PileShape,
    FlowParams,
    PileSource,
    Titan2DMethodParams,
    Precision,
)
from titan3d.core.sources import pile_state, reference_pile_state
from titan3d.core.scenario import Scenario, run_scenario
from titan3d.core.titan2d_method_solver import Titan2DMethodSolver
from titan3d.api.schemas.scenario import ScenarioRequest
from titan3d.core.titan2d_method import Titan2DScale
from titan3d.api.schemas.scenario_yaml import scenario_to_yaml, scenario_from_yaml


def test_reference_pile_nine_weighted_nodes_and_overlap():
    grid = Grid(np.zeros((3, 3)), 1, -1, -1)
    pile = PileSource(0, 0, 4, 0.4, shape=PileShape.CYLINDER)
    h = reference_pile_state(grid, [pile, pile])[0]
    expected = np.zeros_like(h)
    expected[1, 1] = 1
    np.testing.assert_array_equal(h, expected)
    assert pile.volume == pytest.approx(math.pi * 0.4**2 * 4)


def reference_request():
    return {
        "piles": [{"height": 30, "radius": 55, "shape": "cylinder"}],
        "material": {"phi_bed_deg": 27, "phi_int_deg": 37},
        "numerics": {"dx": 5, "engine": "titan2d-method"},
    }


def test_reference_yaml_roundtrip_and_baseline_defaults():
    req = ScenarioRequest.model_validate(reference_request())
    assert req.released_volume_m3() == pytest.approx(math.pi * 55**2 * 30)
    assert scenario_from_yaml(scenario_to_yaml(req)) == req
    assert ScenarioRequest().piles[0].shape == PileShape.PARABOLOID


@pytest.mark.parametrize(
    "key,value",
    [
        ("precision", "float32"),
        ("h_dry", 0.01),
        ("cfl", 0.2),
        ("engine", "titan3d"),
    ],
)
def test_reference_schema_rejects_inconsistent_controls(key, value):
    data = reference_request()
    data["numerics"][key] = value
    with pytest.raises(ValidationError):
        ScenarioRequest.model_validate(data)


def test_reference_scenario_matches_direct_solver(out_path):
    grid = Grid(np.zeros((41, 41)), 2, -40, -40)
    p = FlowParams(
        phi_bed_deg=27,
        phi_int_deg=37,
        backend=Backend.NUMPY,
        titan2d_method=Titan2DMethodParams(100, 4),
    )
    pile = PileSource(0, 0, 5, 5, shape=PileShape.CYLINDER)
    scenario = Scenario(grid, p, [pile], t_end=2, output_every=1)
    result = run_scenario(scenario, out_path("coulomb-reference-scenario"))
    direct = Titan2DMethodSolver(grid, p, Titan2DScale(100, 4))
    state = direct.initial_state(reference_pile_state(grid, [pile])[0])
    for index, s in enumerate(direct.run(state, 2, 1)):
        np.testing.assert_array_equal(
            result.load_frame(index)[0], s.h.astype(np.float32)
        )
    assert result.titan2d_method is not None
    assert result.titan2d_method["profile"] == "titan2d-4.2.0-uniform-coulomb"
    assert result.titan2d_method["dry_depth_m"] == pytest.approx(4e-4)
    assert result.stats[-1].vol + result.stats[-1].vol_out == pytest.approx(1)


def test_reference_direct_solver_rejects_unverified_precision():
    grid = Grid(np.zeros((3, 3)), 2)
    with pytest.raises(ValueError, match="float64"):
        Titan2DMethodSolver(
            grid, FlowParams(precision=Precision.FLOAT32), Titan2DScale(100, 4)
        )
