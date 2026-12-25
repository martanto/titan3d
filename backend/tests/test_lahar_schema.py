"""Validation of lahar requests."""

import pytest
from pydantic import ValidationError

from titan3d.api.schemas.lahar import LaharRequest


SOURCE = {"simulation_id": "s"}
HERE = {"center_lon": 112.923, "center_lat": -8.108}
CONE = {"lon": 112.923, "lat": -8.108}
POINT = {"name": "East", "lon": 113.0, "lat": -8.1}


def request(**changes) -> LaharRequest:
    return LaharRequest.model_validate(
        {"dem_id": "d", "energy_cone": CONE, "domain": {}} | changes
    )


def test_defaults_are_the_agreed_ones():
    r = request()
    assert (r.diagonal, r.flow_directions, r.dx) == ("corrected", "laharz", None)
    assert (r.stream_threshold, r.sea_level_m, r.level_step_m) == (1000, 0, 1)
    assert r.volumes_m3 == [1e5, 1e6, 1e7]
    assert r.coefficients == (0.05, 200)
    assert r.anchor == (112.923, -8.108)
    assert LaharRequest.model_validate_json(r.model_dump_json()) == r


def test_points_need_no_cone_and_a_centre_moves_the_domain():
    r = request(energy_cone=None, points=[POINT])
    assert r.anchor == (113.0, -8.1)
    r = request(domain={"center_lon": 112.0, "center_lat": -8.0})
    assert r.anchor == (112.0, -8.0)


def test_a_deposit_replaces_points_and_volumes():
    r = request(energy_cone=None, domain=HERE, source=SOURCE)
    assert (r.volumes_m3, r.points, r.energy_cone) == ([], [], None)
    s = r.source
    assert (s.fractions, s.bulking_factor) == ([0.1, 0.25, 0.5], 1)
    assert (s.min_volume_m3, s.add_deposit_to_terrain) == (10_000, False)
    assert LaharRequest.model_validate_json(r.model_dump_json()) == r
    with pytest.raises(ValidationError, match="and volumes_m3"):
        request(energy_cone=None, domain=HERE, source=SOURCE, volumes_m3=[1e5])


def test_coefficients():
    assert request(flow_type="debris").coefficients == (0.1, 20)
    assert request(flow_type="pyroclastic").coefficients == (0.05, 35)
    assert request(flow_type="custom", c1=0.2, c2=50).coefficients == (0.2, 50)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"energy_cone": None}, "at least one starting point"),
        ({"points": [POINT, POINT]}, "its own name"),
        ({"volumes_m3": [1e5, 1e5]}, "only once"),
        ({"volumes_m3": []}, "at least 1"),
        ({"volumes_m3": [1, 2, 3, 4, 5, 6, 7]}, "at most 6"),
        ({"volumes_m3": [0]}, "greater than 0"),
        ({"volumes_m3": [float("nan")]}, "volumes_m3"),
        ({"flow_type": "custom", "c1": 0.1}, "both c1 and c2"),
        ({"c1": 0.1, "c2": 20}, "both c1 and c2"),
        ({"domain": {"center_lon": 112.0}}, "or neither"),
        ({"dx": 1}, "dx"),
        ({"source": SOURCE, "domain": HERE}, "leave out energy_cone"),
        ({"source": SOURCE, "energy_cone": None}, "center_lon and domain.center_lat"),
        ({"source": SOURCE | {"fractions": [0.1, 0.1]}, "energy_cone": None,
          "domain": HERE}, "only once in fractions"),
        ({"source": SOURCE | {"fractions": [1.1]}}, "less than or equal to 1"),
        ({"source": SOURCE | {"bulking_factor": 0.5}}, "greater than or equal to 1"),
        ({"t_end": 10}, "Extra inputs"),
    ],
)
def test_rejected(changes, message):
    with pytest.raises(ValidationError, match=message):
        request(**changes)
