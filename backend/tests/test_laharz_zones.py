"""Energy cone, starting points and flows, against the original LaharZ 2.1.4."""

import os
import inspect

import numpy as np
import pytest

from titan3d.laharz import zones
from titan3d.laharz.zones import (
    COEFFICIENTS,
    Diagonal,
    inundate,
    energy_cone,
    highest_point,
    starting_points,
)
from tests.laharz_reference_cases import (
    CASES,
    NODATA,
    LOCAL_CASES,
    COEFFICIENTS as LAHARZ_COEFFICIENTS,
    Terrain,
    case,
    folder,
    unpack,
    load_terrain,
)


def reference(name: str) -> tuple[Terrain, dict[str, np.ndarray]]:
    if name in LOCAL_CASES:
        if not os.environ.get("TITAN3D_REAL_DEM"):
            pytest.skip("set TITAN3D_REAL_DEM=1 to use the real Semeru tiles")
        if not (folder(name) / f"{name}.npz").exists():
            pytest.skip(
                "local reference not built (build_laharz_reference.py --demnas)"
            )
    t = load_terrain(case(name)["terrain"])
    gap = t.dem == NODATA
    t = t._replace(
        dem=np.where(gap, np.nan, t.dem), filled=np.where(gap, np.nan, t.filled)
    )
    with np.load(folder(name) / f"{name}.npz") as z:
        return t, dict(z)


@pytest.mark.parametrize("name", [*CASES, *LOCAL_CASES])
def test_cone_and_points_equal_laharz(name: str) -> None:
    t, saved = reference(name)
    options = case(name)
    apex = highest_point(t.dem, 0, 0, max(t.dem.shape))
    cone = energy_cone(t.filled, apex, t.dx, options["hl"])
    np.testing.assert_array_equal(cone.zone, unpack(saved["zone"], t.dem.shape))
    np.testing.assert_array_equal(cone.edge, unpack(saved["edge"], t.dem.shape))
    points = starting_points(t.filled, cone.edge, t.streams, options["sea"])
    expected = list(dict.fromkeys(map(tuple, saved["points"].tolist())))
    assert points == expected


@pytest.mark.parametrize("name", [*CASES, *LOCAL_CASES])
def test_flows_equal_laharz(name: str) -> None:
    t, saved = reference(name)
    options = case(name)
    expected = unpack(saved["flows"], t.dem.shape)
    scratch = np.zeros(t.dem.shape, bool)
    for i, point in enumerate(saved["chosen"].tolist()):
        for j, volume in enumerate(options["volumes"]):
            ours = inundate(
                t.dem,
                t.flow,
                tuple(point),
                volume,
                COEFFICIENTS[options["flow_type"]],
                t.dx,
                sea=options["sea"],
                diagonal="laharz",
                scratch=scratch,
            )
            np.testing.assert_array_equal(ours.mask(t.dem.shape), expected[i, j])
            assert ours.area == ours.cells.size * t.dx**2
            assert (ours.area > ours.area_limit) == (ours.stop == "area")
    assert not scratch.any()


def test_coefficients_are_those_of_laharz() -> None:
    assert COEFFICIENTS == LAHARZ_COEFFICIENTS


def valley(angle: str, n: int = 201, dx: float = 5.0) -> tuple[np.ndarray, np.ndarray]:
    """A straight V-shaped channel, side slopes 0.2, and its flow directions."""
    r, c = np.indices((n, n)) - n // 2
    across, down, code = {
        "south": (c * dx, r * dx, 6),
        "south-east": ((r - c) * dx / 2**0.5, (r + c) * dx / 2**0.5, 7),
        "south-west": ((r + c) * dx / 2**0.5, (r - c) * dx / 2**0.5, 5),
    }[angle]
    dem = 5000 + 0.2 * np.abs(across) - 0.01 * down
    return dem, np.full(dem.shape, code, np.uint8)


def width_across(angle: str, diagonal: Diagonal = "corrected") -> float:
    """Mean width of the flow across the valley, in the middle of its length [m]."""
    n, dx = 401, 2.5
    dem, flow = valley(angle, n, dx)
    start = {"south": (80, 200), "south-east": (80, 80), "south-west": (80, 320)}
    # A wide area limit, so that the flow runs through the middle of the terrain, and
    # small level steps, because LaharZ's 1 m makes the section jump by whole steps.
    ours = inundate(
        dem, flow, start[angle], 1e4, (1.0, 1e4), dx, level_step=0.1, diagonal=diagonal
    )
    r, c = np.indices(dem.shape) - n // 2
    along = {"south": r, "south-east": r + c, "south-west": r - c}[angle]
    row = dx if angle == "south" else dx / 2**0.5  # between two lines across
    cells = (ours.mask(dem.shape) & (np.abs(along) <= 20)).sum()
    return float(cells * dx**2 / (41 * row))


def test_corrected_sections_do_not_depend_on_direction() -> None:
    """A V-shaped section of area A and side slope s is 2 sqrt(A / s) wide."""
    exact = 2 * (1e4 ** (2 / 3) / 0.2) ** 0.5
    for angle in ("south", "south-east", "south-west"):
        assert width_across(angle) == pytest.approx(exact, rel=0.05)


def test_laharz_sections_depend_on_direction() -> None:
    """Why ``corrected`` exists: LaharZ floods diagonal channels too narrowly.

    On straight ones its diagonal lines reach a little too far.
    """
    straight = width_across("south", "laharz")
    assert 1.02 < straight / width_across("south") < 1.10
    for angle in ("south-east", "south-west"):
        assert width_across(angle, "laharz") < 0.9 * width_across(angle)


def test_stop_reasons() -> None:
    dem, flow = valley("south")
    start, lahar = (40, 100), COEFFICIENTS["lahar"]
    done = inundate(dem, flow, start, 1e3, COEFFICIENTS["debris"], 5.0)
    assert done.stop == "area" and done.complete
    assert done.length > 0 and done.cells[0] == 40 * 201 + 100

    left = inundate(dem, flow, start, 1e5, lahar, 5.0)
    assert left.stop == "edge" and not left.complete

    sea = float(dem[80, 100])
    wet = inundate(dem, flow, start, 1e5, lahar, 5.0, sea=sea)
    assert wet.stop == "sea" and wet.length == 40 * 5.0
    assert dem.ravel()[wet.cells].min() > sea

    dem[80] = np.nan
    gap = inundate(dem, flow, start, 1e5, lahar, 5.0)
    assert gap.stop == "edge" and np.isfinite(dem.ravel()[gap.cells]).all()


def test_flow_cut_at_the_side_is_not_complete() -> None:
    dem, flow = valley("south")
    ours = inundate(dem[:, 98:], flow[:, 98:], (40, 2), 1e4, (0.5, 50.0), 5.0)
    assert ours.stop == "area" and ours.cut_sections > 0 and not ours.complete


def test_larger_volumes_cover_more() -> None:
    dem, flow = valley("south-east")
    small, large = (
        inundate(dem, flow, (40, 40), v, COEFFICIENTS["debris"], 5.0)
        for v in (1e3, 5e3)
    )
    assert large.area > small.area and large.length > small.length


def test_extra_height_widens_the_cone() -> None:
    r, c = np.indices((101, 101)) - 50
    dem = 1000 - 0.3 * np.hypot(r, c) * 10
    assert energy_cone(dem, (50, 50), 10.0, 0.4).zone.sum() == 1
    raised = energy_cone(dem, (50, 50), 10.0, 0.4, extra_height=20.0)
    assert np.hypot(r, c)[raised.zone].max() == pytest.approx(20, abs=1)
    assert raised.edge.any()


def test_wrong_input_is_refused() -> None:
    dem, flow = valley("south")
    lahar = COEFFICIENTS["lahar"]
    with pytest.raises(ValueError, match="> 0"):
        inundate(dem, flow, (40, 100), 0.0, lahar, 5.0)
    with pytest.raises(ValueError, match="outside"):
        inundate(dem, flow, (-1, 100), 1e3, lahar, 5.0)
    with pytest.raises(ValueError, match="circle"):
        flow[41, 100] = 2
        inundate(dem, flow, (40, 100), 1e6, (0.05, 1e4), 5.0)
    with pytest.raises(ValueError, match="gap"):
        energy_cone(np.full((3, 3), np.nan), (1, 1), 5.0)


def test_defaults_are_the_chosen_ones() -> None:
    assert (
        inspect.signature(zones.inundate).parameters["diagonal"].default == "corrected"
    )
    assert inspect.signature(energy_cone).parameters["hl"].default == 0.2
