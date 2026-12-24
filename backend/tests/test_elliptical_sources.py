"""Elliptical piles and vents, and the initial velocity of piles."""

import re
import math

import numpy as np
import pytest
from pydantic import ValidationError

from titan3d.core.grid import Grid
from titan3d.core.params import (
    Backend,
    PileShape,
    FlowParams,
    FluxSource,
    PileSource,
    ellipse_extent,
)
from titan3d.core.sources import (
    FluxSources,
    SampledVents,
    pile_state,
    reference_pile_state,
)
from titan3d.core.pitman_le import phase_initial_state
from titan3d.core.titan2d_method import Titan2DScale
from titan3d.api.schemas.scenario import PileIn, FluxSourceIn, ScenarioRequest
from titan3d.core.titan2d_method_solver import Titan2DMethodSolver


GRID = Grid(np.zeros((81, 101)), 1.0, -50.0, -40.0)
ELLIPSE = {"radius": 30.0, "radius_minor": 10.0, "orientation_deg": 60.0}
BUILDERS = (pile_state, reference_pile_state)


@pytest.mark.parametrize("shape", list(PileShape))
@pytest.mark.parametrize("build", BUILDERS)
def test_pile_volume_and_orientation(build, shape) -> None:
    pile = PileSource(0, 0, 4, shape=shape, **ELLIPSE)
    h, hu, hv = build(GRID, [pile])
    factor = 1 if shape == PileShape.CYLINDER else 0.5
    assert pile.volume == pytest.approx(factor * math.pi * 30 * 10 * 4)
    assert h.sum() == pytest.approx(pile.volume, rel=0.01)
    assert not hu.any() and not hv.any()

    # The long axis points 60° clockwise from north.
    X, Y = np.meshgrid(GRID.x, GRID.y)
    east, north = np.linalg.eigh(np.cov(X.ravel(), Y.ravel(), aweights=h.ravel()))[1][
        :, 1
    ]
    assert math.degrees(math.atan2(east, north)) % 180 == pytest.approx(60, abs=0.5)


@pytest.mark.parametrize("build", BUILDERS)
def test_equal_radii_match_a_circle(build) -> None:
    circle = build(GRID, [PileSource(0.3, -0.7, 4, 15)])
    same = PileSource(0.3, -0.7, 4, 15, radius_minor=15, orientation_deg=33)
    np.testing.assert_allclose(build(GRID, [same]), circle, atol=1e-12)


def test_extent_encloses_the_ellipse_tightly() -> None:
    ex, ey = ellipse_extent(*ELLIPSE.values())
    t = np.linspace(0, 2 * np.pi, 20_001)
    s, c = np.sin(np.radians(60)), np.cos(np.radians(60))
    x = 30 * np.cos(t) * s + 10 * np.sin(t) * c
    y = 30 * np.cos(t) * c - 10 * np.sin(t) * s
    assert (ex, ey) == pytest.approx((x.max(), y.max()), rel=1e-6)


def test_vents_release_the_elliptical_volume() -> None:
    vent = FluxSource(0, 0, influx=2, duration=4, **ELLIPSE)
    assert vent.volume == pytest.approx(math.pi * 30 * 10 * 2 * 4 / 4)
    exact = FluxSources(GRID, [vent], np.dtype(float)).footprint_volume()
    assert exact == pytest.approx(vent.volume, rel=0.01)
    sampled = SampledVents(GRID, [vent]).rate(0, 1e-9)
    assert sampled is not None
    full_rate = math.pi * 30 * 10 * 2 / 2
    assert sampled[1][0].sum() == pytest.approx(full_rate, rel=0.01)


@pytest.mark.parametrize("build", BUILDERS)
def test_pile_velocity_uses_the_azimuth(build) -> None:
    moving = PileSource(-20, 0, 4, 10, speed=8, direction_deg=90)
    resting = PileSource(25, 0, 4, 10)
    h, hu, hv = build(GRID, [moving, resting])
    wet = h > 0
    west = wet & (GRID.x < 0)
    np.testing.assert_allclose(hu[west], 8 * h[west])
    np.testing.assert_allclose(hv, 0, atol=1e-12)
    # Upstream would drop this momentum, because the last pile is elsewhere.
    assert not hu[wet & (GRID.x > 10)].any()


def test_overlapping_piles_share_their_velocity() -> None:
    piles = [
        PileSource(0, 0, 4, 10, speed=6, direction_deg=0),
        PileSource(0, 0, 2, 10),
    ]
    for build in BUILDERS:
        h, _, hv = build(GRID, piles)
        np.testing.assert_allclose(hv[h > 0], 4 * h[h > 0])


def test_both_phases_start_with_the_pile_velocity() -> None:
    pile = PileSource(0, 0, 4, 10, 0.6, speed=5, direction_deg=180)
    depths, velocities = phase_initial_state(GRID, [pile], np.dtype(float))
    wet = depths.sum(axis=0) > 0
    np.testing.assert_allclose(velocities[1][wet], -5)
    np.testing.assert_allclose(velocities[3][wet], -5)
    np.testing.assert_allclose(velocities[[0, 2]], 0, atol=1e-12)


@pytest.mark.parametrize("backend", list(Backend))
def test_solver_carries_the_initial_velocity(backend) -> None:
    """Without friction on a flat bed, the mass centre keeps its velocity."""
    pile = PileSource(-10, 0, 2, 12, speed=10, direction_deg=90)
    params = FlowParams(phi_bed_deg=0, phi_int_deg=0, backend=backend)
    scale = Titan2DScale.from_release(100, None, pile.volume)
    solver = Titan2DMethodSolver(GRID, params, scale)
    h, *momentum = reference_pile_state(GRID, [pile])
    state = solver.initial_state(h, np.stack(momentum))
    assert solver.u_max.max() == pytest.approx(10)
    *_, last = solver.run(state, 1.0, 1.0)
    centre = float((last.h.sum(axis=0) * GRID.x).sum() / last.h.sum())
    assert centre == pytest.approx(0.0, abs=0.15)
    assert last.hu.sum() == pytest.approx(momentum[0].sum(), rel=1e-3)


def test_schema_and_original_engine_input(monkeypatch) -> None:
    pile = PileIn(height=4, speed=7, direction_deg=315, **ELLIPSE)
    vent = FluxSourceIn(influx=2, duration=4, **ELLIPSE)
    assert pile.volume_m3 == pytest.approx(math.pi * 30 * 10 * 4 / 2)
    assert vent.volume_m3 == pytest.approx(math.pi * 30 * 10 * 2 * 4 / 4)

    from titan3d.core.scenario import Scenario, NativeTitan2DParams
    from titan3d.api.workers.native_titan2d import native_input

    source = PileSource(1, 2, 4, speed=7, direction_deg=315, **ELLIPSE)
    text = native_input(
        Scenario(
            grid=GRID,
            params=FlowParams(),
            piles=[source],
            native_titan2d=NativeTitan2DParams(),
        ),
        None,
    )
    # Titan2D angles run counter-clockwise from east.
    assert re.search(
        r"radii=\[30.0, 10.0\], orientation=30.0, Vmagnitude=7, Vdirection=135.0", text
    )
    two = {"piles": [pile, PileIn()], "numerics": {"engine": "titan2d"}}
    with pytest.raises(ValidationError, match="several piles"):
        ScenarioRequest.model_validate(two)
    assert ScenarioRequest.model_validate({"piles": [pile, PileIn()]})


def test_original_needs_a_release_at_the_start():
    late = {"piles": [], "flux_sources": [{"start": 2}]}
    original = {"numerics": {"engine": "titan2d"}}
    with pytest.raises(ValidationError, match="nothing is released at 0 s"):
        ScenarioRequest.model_validate(late | original)
    for change in (
        {"piles": [PileIn()]},
        {"flux_sources": [{"start": 2}, {"start": 0}]},
    ):
        assert ScenarioRequest.model_validate(late | original | change)
    assert ScenarioRequest.model_validate(late)


@pytest.mark.parametrize("adaptive", [False, True])
def test_python_engine_waits_for_a_late_vent(adaptive, tmp_path):
    from titan3d.core.scenario import run_scenario
    from titan3d.api.workers.runner import build_scenario
    from tests.titan2d_reference_cases import SEMERU, request, terrain

    case = "semeru-voellmy-vent"
    data = request(case, "titan2d-method", 20.0).model_dump()
    data["numerics"]["amr"] = adaptive
    vent = SEMERU | {"radius": 55, "influx": 5, "duration": 2}
    volumes = []
    for start in (0, 2):
        data |= {"flux_sources": [vent | {"start": start}], "t_end": start + 3.0}
        scenario = build_scenario(ScenarioRequest.model_validate(data), terrain(case))
        stats = run_scenario(scenario, tmp_path / str(start)).stats
        flowing = [s.hmax > 0 for s in stats]
        assert flowing == [False] * (start + 1) + [True] * 3
        volumes.append(stats[-1].vol * stats[-1].released_m3)
    assert volumes[1] == pytest.approx(volumes[0], rel=0.01)


@pytest.mark.parametrize("speed", [20.0, 60.0])
def test_first_step_of_a_moving_vent_stays_within_half_a_cell(speed) -> None:
    vent = FluxSource(0, 0, 30, 5.0, 0.0, 12.0, speed=speed, direction_deg=225)
    dt = SampledVents(GRID, [vent]).first_dt(0.0, 1e-4, 9.8)
    assert 0 < dt * speed <= 0.5 * GRID.dx
