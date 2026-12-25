"""Cross-sections: the same fill as the zones, checked against an exact valley."""

from typing import Any
from pathlib import Path

import numpy as np
import pytest

from titan3d.core.grid import Grid
from titan3d.core.lahar import Flow, Start, Release, Channels, LaharError
from titan3d.laharz.zones import ACROSS, inundate
from tests.test_laharz_zones import valley
from titan3d.laharz.hydrology import Drainage
from titan3d.core.lahar_section import (
    LINE_NAMES,
    Channel,
    cross_section,
    load_channels,
    nearest_place,
    save_channels,
)


N, DX = 401, 2.5
WIDE = (1.0, 1e4)
VOLUMES = [1e3, 1e4]
STARTS = {"south": (80, 200), "south-east": (80, 80), "south-west": (80, 320)}


def saved(tmp: Path, angle: str, coefficients: Any = WIDE, **options: Any) -> Any:
    """Grid, saved channels and covered cells of lahars in a V-shaped valley."""
    dem, codes = valley(angle, N, DX)
    grid = Grid(
        b=dem[::-1].copy(), dx=DX, x0=500_000.0, y0=9_100_000.0, crs="EPSG:32749"
    )
    water = Drainage(dem, codes, np.ones(dem.shape, np.int32))
    channels = Channels(dem, water, np.ones(dem.shape, bool))
    r, c = STARTS[angle]
    start = Start("A", (N - 1 - r, c), 0.0, 1.0, True)
    flows = []
    for volume in VOLUMES:
        zone = inundate(dem, codes, (r, c), volume, coefficients, DX, level_step=0.1, **options)  # fmt: skip
        row, col = np.divmod(zone.cells, N)
        flows.append(Flow(Release(start, volume), zone._replace(cells=(N - 1 - row) * N + col)))  # fmt: skip
    save_channels(tmp, grid, channels, flows)
    return grid, load_channels(tmp), flows


def sections(grid: Grid, kept: Any, flows: list[Flow], at: int, coefficients: Any = WIDE, **options: Any) -> Any:  # fmt: skip
    covered = np.concatenate([f.zone.cells for f in flows])
    return cross_section(
        grid, kept.channels[0], at, VOLUMES, covered, coefficients, level_step=0.1, **options
    )  # fmt: skip


@pytest.mark.parametrize("angle", list(STARTS))
def test_width_and_area_in_an_exact_valley(tmp_path: Path, angle: str) -> None:
    """Area A in a V with side slope s is 2 sqrt(A / s) wide."""
    grid, kept, flows = saved(tmp_path, angle)
    assert kept.volumes.tolist() == VOLUMES and kept.way.tolist() == [0, 0]
    lines = sections(grid, kept, flows, at=100)
    across = lines[0]
    assert across["across"] and [x["across"] for x in lines[1:]] == [False, False]
    expected = {"south": "west-east", "south-east": "southwest-northeast", "south-west": "northwest-southeast"}  # fmt: skip
    assert across["name"] == expected[angle]
    assert len({x["name"] for x in lines}) == 3
    middle = across["distance_m"].index(0)
    bed = across["elevation_m"][middle]
    assert bed == min(across["elevation_m"])
    for volume, level in zip(VOLUMES, across["levels"], strict=True):
        exact = volume ** (2 / 3)
        assert level["status"] == "filled"
        assert level["limit_m2"] == pytest.approx(exact, rel=1e-3)
        assert level["area_m2"] == pytest.approx(exact, rel=0.1)
        assert level["width_m"] == pytest.approx(2 * (exact / 0.2) ** 0.5, rel=0.1)
        assert level["level_m"] - bed == pytest.approx((0.2 * exact) ** 0.5, rel=0.1)
        # the ground under the surface lies below it, and that beside it does not
        for x, z in zip(across["distance_m"], across["elevation_m"], strict=True):
            assert (z < level["level_m"]) == (level["from_m"] < x < level["to_m"])


@pytest.mark.parametrize("angle", list(STARTS))
@pytest.mark.parametrize("diagonal", ["corrected", "laharz"])
def test_every_section_belongs_to_the_zone(tmp_path: Path, angle: str, diagonal: Any) -> None:  # fmt: skip
    grid, kept, flows = saved(tmp_path, angle, diagonal=diagonal)
    for at in (0, 57, 150):
        j0, i0 = divmod(int(kept.channels[0].cells[at]), N)
        for line in sections(grid, kept, flows, at, diagonal=diagonal):
            (xa, ya), (xb, yb) = line["ends"]
            assert xa < xb or (xa == xb and ya > yb)
            step = np.array([xb - xa, yb - ya]) / (len(line["distance_m"]) - 1) / DX
            for flow, level in zip(flows, line["levels"], strict=True):
                if level["level_m"] is None:
                    continue
                zone = set(flow.zone.cells.tolist())
                ends = [round(level[k] / line["spacing_m"]) for k in ("from_m", "to_m")]
                n = np.arange(ends[0] + (ends[0] < level["from_m"] / line["spacing_m"]), ends[1] + 1)  # fmt: skip
                n = [k for k in n if level["from_m"] < k * line["spacing_m"] < level["to_m"]]  # fmt: skip
                cells = {int((j0 + k * step[1]) * N + i0 + k * step[0]) for k in n}
                assert cells <= zone


def test_a_lahar_that_ended_and_one_that_ends_here(tmp_path: Path) -> None:
    small = (1.0, 100.0)
    grid, kept, flows = saved(tmp_path, "south", small)
    first, second = (f.zone.steps for f in flows)
    assert first < second == kept.channels[0].cells.size
    lines = sections(grid, kept, flows, first, small)
    assert [x["status"] for x in lines[0]["levels"]] == ["before", "filled"]
    assert lines[0]["levels"][0]["width_m"] is None
    last = sections(grid, kept, flows, second - 1, small)
    assert "area" in {x["levels"][1]["status"] for x in last}


def test_a_section_that_the_terrain_edge_cuts(tmp_path: Path) -> None:
    grid, kept, flows = saved(tmp_path, "south", (200.0, 1e6))
    line = sections(grid, kept, flows, 10, (200.0, 1e6))[0]
    assert line["levels"][1]["status"] == "edge"
    assert min(line["distance_m"]) == -200 * DX


def test_high_walls_end_the_line(tmp_path: Path) -> None:
    grid, kept, flows = saved(tmp_path, "south")
    before = sections(grid, kept, flows, 100)[0]
    grid.b[:, :160] += 500.0
    after = sections(grid, kept, flows, 100)[0]
    assert after["levels"] == before["levels"]
    assert after["distance_m"][0] == -41 * DX > before["distance_m"][0]
    assert after["distance_m"][-1] == before["distance_m"][-1]


def test_the_nearest_channel(tmp_path: Path) -> None:
    grid = Grid(b=np.zeros((50, 50)), dx=10.0, x0=0.0, y0=0.0, crs=None)
    long = Channel(np.arange(40, 0, -1) * 50 + 20, np.full(40, 6, np.uint8))
    joins = Channel(np.array([30 * 50 + 21, *(np.arange(29, 0, -1) * 50 + 20)]), np.array([5] + [6] * 29, np.uint8))  # fmt: skip
    assert nearest_place(grid, [long, joins], 203, 352) == (0, 5)
    # below the junction, the one whose starting point is closer
    assert nearest_place(grid, [long, joins], 260, 100) == (1, 20)
    assert joins.distance(10.0)[:3].tolist() == pytest.approx([0, 14.142, 24.142], abs=1e-3)  # fmt: skip


def test_a_run_without_channels(tmp_path: Path) -> None:
    with pytest.raises(LaharError, match="Run it again"):
        load_channels(tmp_path)


def test_names_of_lines_match_the_kernel() -> None:
    assert len(LINE_NAMES) == 4 and sorted(ACROSS.tolist()) == [0, 1, 2, 3]
