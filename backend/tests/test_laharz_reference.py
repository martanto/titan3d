"""The saved results of the original LaharZ cover what the comparison must test."""

import numpy as np
import pytest

from tests.laharz_reference_cases import (
    DATA,
    CASES,
    NODATA,
    COEFFICIENTS,
    case,
    unpack,
    load_terrain,
)


def saved(name: str) -> dict[str, np.ndarray]:
    with np.load(DATA / f"{name}.npz") as z:
        return dict(z)


def flows(name: str) -> np.ndarray:
    return unpack(saved(name)["flows"], load_terrain(case(name)["terrain"]).dem.shape)


@pytest.mark.parametrize("name", CASES)
def test_flows_start_on_streams(name: str) -> None:
    terrain, result = load_terrain(case(name)["terrain"]), saved(name)
    rows, cols = result["chosen"].T
    assert terrain.streams[rows, cols].all()
    marked = flows(name)
    assert marked.shape[:2] == (len(rows), len(case(name)["volumes"]))
    for i, (row, col) in enumerate(result["chosen"]):
        assert marked[i, :, row, col].all()


def test_flows_follow_every_direction() -> None:
    terrain = load_terrain("colima")
    channels = flows("colima-lahar").any((0, 1)) & terrain.streams
    assert set(np.unique(terrain.flow[channels])) >= set(range(1, 9))


def test_some_flows_reach_their_area() -> None:
    """The original stops once the area is above c2 V^(2/3)."""
    area = flows("colima-debris").sum((-1, -2)) * load_terrain("colima").dx ** 2
    limit = COEFFICIENTS["debris"][1] * np.array(case("colima-debris")["volumes"]) ** (
        2 / 3
    )
    assert (area > limit).any() and (area <= limit).any()


def test_flows_stop_at_the_sea() -> None:
    dem, marked = load_terrain("colima").dem, flows("colima-sea").any((0, 1))
    assert dem[marked].min() > case("colima-sea")["sea"]
    assert dem[flows("colima-lahar").any((0, 1))].min() < case("colima-sea")["sea"]


def test_flows_meet_the_gap_in_the_dem() -> None:
    gap = load_terrain("colima-nodata").dem == NODATA
    beside = np.zeros_like(gap)
    for axis in (0, 1):
        for step in (-1, 1):
            beside |= np.roll(gap, step, axis)
    marked = flows("colima-nodata")
    assert (marked & beside).any((-1, -2)).sum() >= 4
    assert not (marked & gap).any()
