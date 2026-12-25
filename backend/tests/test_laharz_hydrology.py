"""Filling, flow directions and streams of the lahar package."""

import os
import ast
import sys
import subprocess
from pathlib import Path

import numpy as np
import pytest

import titan3d.laharz
from titan3d.laharz.hydrology import (
    _WAITING,
    COL_STEP,
    ROW_STEP,
    fill,
    _fill,
    streams,
    drainage,
    accumulate,
    nearest_stream,
    flow_directions,
)
from tests.laharz_reference_cases import (
    NODATA,
    THRESHOLD,
    folder,
    richdem,
    load_terrain,
)


METHODS = ("laharz", "steepest")


def rough(ny: int = 60, nx: int = 80) -> np.ndarray:
    """Whole-metre random heights: many pits, flats and equal neighbours."""
    return np.random.default_rng(1).integers(0, 12, (ny, nx)).astype(float)


@pytest.mark.parametrize("terrain", ["colima", "semeru", "demnas"])
def test_default_streams_equal_laharz(terrain: str) -> None:
    """Every direction and stream cell equals what LaharZ makes with RichDEM."""
    if terrain == "demnas" and not (folder("demnas") / "demnas-richdem.npz").exists():
        pytest.skip("local Semeru reference not built (build_laharz_reference.py)")
    if terrain == "demnas" and not os.environ.get("TITAN3D_REAL_DEM"):
        pytest.skip("set TITAN3D_REAL_DEM=1 to use the real Semeru tiles")
    flow, stream = richdem(terrain)
    ours = drainage(load_terrain(terrain).dem)
    np.testing.assert_array_equal(ours.flow, flow)
    np.testing.assert_array_equal(streams(ours.upstream, THRESHOLD), stream)


def test_steepest_slope_against_plain_python() -> None:
    """The reference builder has its own D8; only equal slopes may differ."""
    expected = load_terrain("semeru")
    ours = drainage(expected.dem, "steepest")
    np.testing.assert_array_equal(ours.filled, expected.filled)

    def slope(flow: np.ndarray) -> np.ndarray:
        r, c = np.indices(flow.shape)
        below = expected.filled[r + ROW_STEP[flow], c + COL_STEP[flow]]
        length = np.maximum(np.hypot(ROW_STEP[flow], COL_STEP[flow]), 1)
        return (expected.filled - below) / length

    np.testing.assert_allclose(slope(ours.flow), slope(expected.flow), rtol=1e-12)


@pytest.mark.parametrize("method", METHODS)
def test_water_reaches_the_border_once(method: str) -> None:
    ours = drainage(rough(), method)
    inner = ours.flow[1:-1, 1:-1]
    assert (inner > 0).all() and (ours.flow[0] == 0).all()
    ends = ours.flow == 0
    # Without a cycle, all cells arrive at the ends.
    assert ours.upstream[ends].sum() == ours.flow.size
    r, c = np.nonzero(ours.flow)
    code = ours.flow[r, c]
    assert (
        ours.filled[r + ROW_STEP[code], c + COL_STEP[code]] < ours.filled[r, c]
    ).all()


def test_fill_raises_only_pits() -> None:
    dem = rough()
    filled = fill(dem)
    assert (filled >= dem).all()
    np.testing.assert_array_equal(fill(filled), filled)
    # A pit inside a pit fills to the outer rim, not to the inner one.
    bowl = np.full((9, 9), 10.0)
    bowl[1:-1, 1:-1], bowl[3:6, 3:6], bowl[4, 4] = 4.0, 6.0, 1.0
    np.testing.assert_allclose(fill(bowl), 10.0, atol=1e-9)


def test_fill_does_not_depend_on_the_room_in_the_heap() -> None:
    dem = rough()
    small, large = (_fill(dem, np.empty(n, _WAITING)) for n in (8, dem.size + 8))
    np.testing.assert_array_equal(small, large)


def test_tilted_plane() -> None:
    plane = np.tile(np.arange(8.0), (6, 1))
    ours = drainage(plane, "steepest")
    assert (ours.flow[1:-1, 1:-1] == 4).all()  # west, down the slope
    np.testing.assert_array_equal(ours.upstream[2], [7, 6, 5, 4, 3, 2, 1, 1])


def test_the_two_methods_differ_on_diagonals() -> None:
    dem = np.full((3, 3), 20.0)
    dem[1, 1], dem[1, 2], dem[2, 2] = 10.0, 8.0, 7.5  # 2 m east, 2.5 m south-east
    assert flow_directions(dem)[1, 1] == 7
    assert flow_directions(dem, "steepest")[1, 1] == 8
    with pytest.raises(ValueError, match="Unknown"):
        flow_directions(dem, "other")  # ty: ignore[invalid-argument-type]


def test_gaps_take_water_out() -> None:
    dem = load_terrain("colima-nodata").dem
    dem = np.where(dem == NODATA, np.nan, dem)
    ours = drainage(dem)
    gap = np.isnan(dem)
    np.testing.assert_array_equal(np.isnan(ours.filled), gap)
    assert (ours.flow[gap] == 0).all() and (ours.upstream[gap] == 0).all()
    ends = (ours.flow == 0) & ~gap
    assert ours.upstream[ends].sum() == (~gap).sum()


def test_weights_count_the_deposit_upstream() -> None:
    flow = drainage(rough()).flow
    deposit = np.random.default_rng(2).random(flow.shape)
    total = accumulate(flow, deposit)
    assert total[flow == 0].sum() == pytest.approx(deposit.sum())
    assert (total >= deposit).all()
    with pytest.raises(ValueError, match="shape"):
        accumulate(flow, deposit[1:])


def test_nearest_stream() -> None:
    stream = np.zeros((20, 30), bool)
    stream[5, 7] = stream[15, 25] = True
    assert nearest_stream(stream, 6, 9, 5) == (5, 7)
    assert nearest_stream(stream, 5, 7, 0) == (5, 7)
    assert nearest_stream(stream, 0, 0, 5) is None
    assert nearest_stream(stream, 2, 4, 4) is None  # in the box, but 4.2 cells away


def test_package_stands_alone() -> None:
    """Laharz needs no part of Titan3D, so it can run without it."""
    allowed = {"numpy", "numba", *sys.stdlib_module_names}
    for path in Path(titan3d.laharz.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0
                names = [node.module or ""]
            for name in names:
                assert (
                    name.startswith("titan3d.laharz") or name.split(".")[0] in allowed
                )
    code = (
        "import sys, titan3d.laharz.hydrology\n"
        "print([m for m in sys.modules if m.startswith('titan3d.')"
        " and not m.startswith('titan3d.laharz')])"
    )
    loaded = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert loaded.stdout.strip() == "[]"
