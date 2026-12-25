"""Deposit of a Titan3D run on the grid of a lahar."""

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from titan3d.core.dem import lonlat_to_xy, xy_to_lonlat
from titan3d.core.grid import Grid
from titan3d.core.lahar import LaharError
from titan3d.core.lahar_link import FlowResult, link_flow, read_flow, link_warnings


CRS = "EPSG:32749"
X0, Y0 = 712000.0, 9102000.0


def flow(deposit: np.ndarray, dx: float = 20.0, **changes) -> FlowResult:
    values = {
        "deposit": deposit.astype(np.float32),
        "h_max": (deposit * 2).astype(np.float32),
        "dx": dx,
        "x0": X0,
        "y0": Y0,
        "crs": CRS,
        "time_s": 600.0,
        "moving": 0.0,
        "solids_only": False,
        "title": "Run",
        "dem": "DEM",
    }
    return FlowResult(**values | changes)


def mound(ny: int = 60, nx: int = 80, dx: float = 20.0) -> np.ndarray:
    """A lopsided heap, so that a flipped or shifted result shows."""
    y, x = np.mgrid[:ny, :nx] * dx
    heap = 8 - ((x - 500) / 150) ** 2 - ((y - 800) / 80) ** 2
    return np.maximum(heap, 0) + (np.hypot(x - 900, y - 300) < 60) * 3.0


def lahar_grid(dx: float, *, west=X0 - 503, south=Y0 - 707, km=(4.0, 3.0)) -> Grid:
    nx, ny = (int(k * 1000 / dx) for k in km)
    return Grid(np.zeros((ny, nx)), dx, west + dx / 2, south + dx / 2, CRS)


def centre(h: np.ndarray, g) -> tuple[float, float]:
    ny, nx = h.shape
    x, y = g.x0 + np.arange(nx) * g.dx, g.y0 + np.arange(ny) * g.dx
    return (h.sum(0) @ x) / h.sum(), (h.sum(1) @ y) / h.sum()


@pytest.mark.parametrize("dx", [5.0, 8.3, 15.0, 20.0, 33.0, 100.0])
def test_keeps_volume_and_place(dx):
    f, g = flow(mound()), lahar_grid(dx)
    linked = link_flow(f, g)
    assert linked.source_volume == pytest.approx(mound().sum() * 400, rel=1e-5)
    assert linked.volume == pytest.approx(linked.source_volume, rel=2e-3)
    assert linked.outside < 1e-9
    assert linked.depth.shape == linked.h_max.shape == (g.ny, g.nx)
    assert centre(linked.depth, g) == pytest.approx(centre(f.deposit, f), abs=2)
    assert linked.depth.min() >= 0
    assert (linked.depth <= linked.h_max + 1e-9).all()


def test_same_grid_changes_nothing():
    h = mound()
    g = Grid(np.zeros(h.shape), 20.0, X0, Y0, CRS)
    np.testing.assert_allclose(link_flow(flow(h), g).depth, h, atol=1e-5)


@pytest.mark.parametrize("dx", [5.0, 8.3, 20.0, 45.0, 100.0])
def test_keeps_the_volume_of_a_few_cells(dx):
    h = np.zeros((40, 40))
    h[20, 18:23] = 1, 2, 3, 2, 1
    linked = link_flow(flow(h), lahar_grid(dx))
    assert linked.volume == pytest.approx(9 * 400, rel=0.01)


def test_material_at_the_edge_of_the_run_stays():
    h = np.zeros((40, 40))
    h[:, 0] = h[0] = 2.0
    linked = link_flow(flow(h), lahar_grid(8.3))
    assert linked.volume == pytest.approx(79 * 2 * 400, rel=0.01)


def test_counts_only_the_deposit_inside_the_lahar_area():
    h = np.full((50, 50), 2.0)  # 1 km wide, from X0 - 10 to X0 + 990
    f = flow(h)
    linked = link_flow(f, lahar_grid(10.0, west=X0 + 490))
    assert linked.outside == pytest.approx(0.5, abs=0.01)
    assert linked.volume == pytest.approx(f.volume / 2, rel=0.01)
    (text,) = link_warnings(f, linked)
    assert text.startswith("50% of the deposit lies outside")
    for west in (X0 + 5000, X0 - 9000):
        with pytest.raises(LaharError, match="outside the area of the lahar"):
            link_flow(f, lahar_grid(10.0, west=west))


def test_a_grid_in_the_next_utm_zone():
    west = lonlat_to_xy(CRS, 113.95, -8.1)
    f = flow(mound(), x0=west[0], y0=west[1])
    x, y = lonlat_to_xy("EPSG:32750", 113.95, -8.1)
    g = Grid(np.zeros((400, 400)), 10.0, x - 1000, y - 1000, "EPSG:32750")
    linked = link_flow(f, g)
    assert linked.volume == pytest.approx(f.volume, rel=0.01)
    here = xy_to_lonlat("EPSG:32750", *centre(linked.depth, g))
    assert here == pytest.approx(xy_to_lonlat(CRS, *centre(f.deposit, f)), abs=2e-5)


def test_warns_about_a_flow_that_still_moves():
    f = flow(mound(), moving=0.19)
    (text,) = link_warnings(f, link_flow(f, lahar_grid(20.0)))
    assert "at 600 s, 19% of its volume was faster than 0.1 m/s" in text
    f = flow(mound(), moving=0.005)
    assert not link_warnings(f, link_flow(f, lahar_grid(20.0)))


def test_no_deposit():
    with pytest.raises(LaharError, match="left no deposit"):
        link_flow(flow(np.zeros((20, 20))), lahar_grid(20.0))


def write_run(folder: Path, state: dict[str, np.ndarray]) -> Path:
    """The files of a completed run that a lahar reads."""
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "frames").mkdir(parents=True)
    h = state["h"]
    np.savez(folder / "grid.npz", b=h, dx=20.0, x0=X0, y0=Y0, crs=np.array(CRS))
    np.savez(folder / "maxima.npz", h_max=h * 2, u_max=h)
    np.savez(folder / "frames" / "0000.npz", h=h * 9, speed=h)
    np.savez(folder / "frames" / "0001.npz", **state)
    (folder / "stats.json").write_text(json.dumps([{"t": 0.0}, {"t": 30.0}]))
    (folder / "meta.json").write_text(json.dumps({"title": "Run", "dem": "DEM"}))
    return folder


@pytest.fixture
def folder() -> Path:
    return Path(__file__).parent / "out_lahar_link"


def test_reads_the_last_state(folder):
    h = np.zeros((20, 20), np.float32)
    h[5, 5:9] = 1.0
    speed = np.zeros_like(h)
    speed[5, 5] = 0.2
    f = read_flow(write_run(folder, {"h": h, "speed": speed}))
    assert (f.volume, f.time_s, f.moving) == (1600.0, 30.0, 0.25)
    assert (f.title, f.dem, f.solids_only) == ("Run", "DEM", False)
    np.testing.assert_array_equal(f.h_max, h * 2)
    f.save(folder / "copy.npz")
    again = FlowResult.load(folder / "copy.npz")
    for name, value in vars(f).items():
        np.testing.assert_array_equal(getattr(again, name), value)
        assert np.ndim(value) or type(getattr(again, name)) is type(value)


def test_two_phase_flow_leaves_its_solids(folder):
    h = np.ones((20, 20), np.float32)
    state = {
        "h": h,
        "speed": h * 0,
        "solid_depth": h * 0.6,
        "solid_speed": h,
        "fluid_depth": h * 0.4,
    }
    f = read_flow(write_run(folder, state))
    assert f.solids_only and f.moving == 1.0
    assert f.volume == pytest.approx(0.6 * 160_000)


def test_needs_a_completed_run(folder):
    run = write_run(folder, {"h": np.ones((9, 9)), "speed": np.ones((9, 9))})
    (run / "maxima.npz").unlink()
    with pytest.raises(LaharError, match=r"no maxima\.npz.*completed run"):
        read_flow(run)
