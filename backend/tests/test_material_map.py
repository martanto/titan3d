"""Material map: bed friction per surface class."""

import math
from pathlib import Path
from dataclasses import replace

import numpy as np
import pytest
import rasterio
from pydantic import ValidationError
from click.testing import CliRunner
from rasterio.transform import from_origin

from titan3d.cli import main
from titan3d.core.dem import DemError, prepare_material, load_surface_classes
from titan3d.core.grid import Grid, level_count
from titan3d.core.params import (
    Order,
    Backend,
    FlowModel,
    PileShape,
    FlowParams,
    PileSource,
    StoppingRule,
    NativeTitan2DParams,
    Titan2DMethodParams,
)
from titan3d.core.sources import reference_pile_state
from titan3d.core.scenario import Scenario
from titan3d.api.workers.runner import build_scenario
from titan3d.core.titan2d_method import Titan2DScale
from titan3d.api.schemas.scenario import ScenarioRequest
from titan3d.api.schemas.scenario_yaml import scenario_to_yaml
from titan3d.api.workers.native_titan2d import native_input, write_material_map
from titan3d.core.titan2d_method_solver import Titan2DMethodSolver
from titan3d.core.titan2d_method_adaptive import AdaptiveTitan2DMethodSolver


CRS = "EPSG:32749"
N, DX = 64, 10.0


def slope_grid(angle: float = 25.0, codes: np.ndarray | None = None) -> Grid:
    """A plane that falls to the east, with class 1 south and class 2 north."""
    x = np.arange(N) * DX
    bed = np.broadcast_to(1000 - math.tan(math.radians(angle)) * x, (N, N)).copy()
    if codes is None:
        codes = np.ones((N, N), dtype=np.uint8)
        codes[N // 2 :] = 2
    levels = tuple(codes[:: 2**k, :: 2**k] for k in range(level_count(N, N) + 1))
    return Grid(bed, DX, surface_classes=levels)


def solve(grid: Grid, params: FlowParams, piles, t_end: float = 6.0):
    scale = Titan2DScale.from_release(200.0, 10.0, sum(p.volume for p in piles))
    if params.amr:
        solver = AdaptiveTitan2DMethodSolver(grid, params, scale, (), piles)
        first = solver.start()
    else:
        solver = Titan2DMethodSolver(grid, params, scale)
        h, *momentum = reference_pile_state(grid, piles)
        first = solver.initial_state(h, np.stack(momentum))
    return list(solver.run(first, t_end, t_end))[-1], solver


PILES = [
    PileSource(x=200, y=y, height=5, radius=60, shape=PileShape.CYLINDER)
    for y in (160, 480)
]
VARIANTS = [
    {},
    {"titan2d_method": Titan2DMethodParams(order=Order.SECOND)},
    {"stopping": StoppingRule.STATIC_FRICTION},
    {
        "titan2d_method": Titan2DMethodParams(order=Order.SECOND),
        "stopping": StoppingRule.STATIC_FRICTION,
    },
    {"stopping": StoppingRule.DRAG_BASED},
]


@pytest.mark.parametrize("change", VARIANTS)
@pytest.mark.parametrize("amr", [False, True])
def test_equal_angles_give_exactly_the_result_without_a_map(change, amr) -> None:
    plain = FlowParams(phi_bed_deg=20, amr=amr, **change)
    mapped = replace(plain, phi_bed_deg=30, bed_classes=((1, 20.0), (2, 20.0)))
    a, b = (solve(slope_grid(), p, PILES)[0] for p in (plain, mapped))
    for name in ("h", "hu", "hv"):
        np.testing.assert_array_equal(getattr(a, name), getattr(b, name))


@pytest.mark.parametrize("change", VARIANTS)
def test_numba_matches_numpy(change) -> None:
    params = FlowParams(phi_bed_deg=20, bed_classes=((1, 12.0), (2, 30.0)), **change)
    # Rounding noise grows on rough ground when the flow nearly stops, with or
    # without a map: compare before that, and off the piles' axes of symmetry,
    # where the sideways momentum is nothing but noise.
    piles = [replace(p, x=p.x + 1.7, y=p.y + 2.3) for p in PILES]
    a, b = (
        solve(slope_grid(), replace(params, backend=backend), piles, 3.0)[0]
        for backend in (Backend.NUMPY, Backend.NUMBA)
    )
    for name in ("h", "hu", "hv"):
        np.testing.assert_allclose(getattr(a, name), getattr(b, name), atol=1e-9)


@pytest.mark.parametrize("amr", [False, True])
def test_rough_ground_holds_what_smooth_ground_lets_slide(amr) -> None:
    params = FlowParams(
        phi_bed_deg=20,
        amr=amr,
        stopping=StoppingRule.STATIC_FRICTION,
        bed_classes=((1, 12.0), (2, 34.0)),
    )
    end, _ = solve(slope_grid(angle=20), params, PILES, t_end=10)
    x = np.arange(N) * DX
    south, north = (
        float((h * x).sum() / h.sum()) for h in (end.h[: N // 2], end.h[N // 2 :])
    )
    assert south > 230  # both start at 200 m
    assert north < 215


def test_ground_without_a_listed_class_uses_the_general_angle() -> None:
    codes = np.zeros((N, N), dtype=np.uint8)
    codes[N // 2 :] = 7
    mapped = FlowParams(phi_bed_deg=20, bed_classes=((1, 5.0),))
    a, _ = solve(slope_grid(codes=codes), mapped, PILES)
    b, _ = solve(slope_grid(), FlowParams(phi_bed_deg=20), PILES)
    np.testing.assert_array_equal(a.h, b.h)


def test_the_solver_needs_the_map() -> None:
    grid = replace(slope_grid(), surface_classes=())
    with pytest.raises(ValueError, match="material map"):
        solve(grid, FlowParams(bed_classes=((1, 20.0),)), PILES)
    with pytest.raises(ValueError, match="Coulomb"):
        FlowParams(model=FlowModel.PITMAN_LE, bed_classes=((1, 20.0),))


# ------------------------------------------------------------------ raster
def write(path: Path, data: np.ndarray, west, north, res, crs=CRS, **kw) -> Path:
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=data.shape[0],
        width=data.shape[1],
        count=1,
        dtype=data.dtype,
        crs=crs,
        transform=from_origin(west, north, res, res),
        **kw,
    ) as dst:
        dst.write(data, 1)
    return path


WEST, NORTH = 700000.0, 9100000.0


@pytest.fixture
def dem(tmp_path: Path) -> Path:
    column = 2000 - 2.0 * np.arange(200, dtype=np.float32)
    bed = np.broadcast_to(column, (200, 200)).copy()
    return write(tmp_path / "dem.tif", bed, WEST, NORTH, 10.0)


def quarters() -> np.ndarray:
    """Codes by map quarter, row 0 in the north: 1 NW, 2 NE, 30 SW, no class SE."""
    codes = np.zeros((200, 200), dtype=np.uint8)
    codes[:100, :100], codes[:100, 100:], codes[100:, :100] = 1, 2, 30
    return codes


def test_prepared_map_keeps_codes_places_and_shares(tmp_path, dem) -> None:
    raw = write(tmp_path / "raw.tif", quarters(), WEST, NORTH, 10.0, nodata=0)
    info = prepare_material(raw, dem, tmp_path / "out.tif")
    assert info.shares == {1: 0.25, 2: 0.25, 30: 0.25}
    assert info.unclassified == 0.25
    grid = Grid(np.zeros((100, 100)), 20.0, WEST + 10, NORTH - 1990, CRS)
    classes = load_surface_classes(tmp_path / "out.tif", grid, 2)
    assert [c.shape for c in classes] == [(100, 100), (50, 50), (25, 25)]
    for c in classes:  # row 0 is in the south
        assert (c[-1, 0], c[-1, -1], c[0, 0], c[0, -1]) == (1, 2, 30, 0)


def test_other_crs_adds_no_codes(tmp_path, dem) -> None:
    from rasterio.warp import transform_bounds

    w, s, e, n = transform_bounds(CRS, "EPSG:4326", WEST, NORTH - 2000, WEST + 2000, NORTH)  # fmt: skip
    codes = np.where(np.indices((90, 90)).sum(axis=0) % 2, 10, 90).astype(np.int16)
    res = max(e - w, n - s) / 90
    raw = write(tmp_path / "raw.tif", codes, w, n, res, "EPSG:4326", nodata=-1)
    info = prepare_material(raw, dem, tmp_path / "out.tif")
    assert set(info.shares) == {10, 90}


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (np.full((200, 200), 1.5, dtype=np.float32), "whole numbers"),
        (np.full((200, 200), 101, dtype=np.uint8), "whole numbers"),
        (np.full((200, 200), -3, dtype=np.int16), "whole numbers"),
        (np.zeros((200, 200), dtype=np.uint8), "no classes"),
    ],
)
def test_unusable_maps_are_rejected(tmp_path, dem, data, message) -> None:
    raw = write(tmp_path / "raw.tif", data, WEST, NORTH, 10.0)
    with pytest.raises(DemError, match=message):
        prepare_material(raw, dem, tmp_path / "out.tif")


def test_map_elsewhere_is_rejected(tmp_path, dem) -> None:
    raw = write(tmp_path / "raw.tif", quarters(), WEST + 50_000, NORTH, 10.0)
    with pytest.raises(DemError, match="no classes"):
        prepare_material(raw, dem, tmp_path / "out.tif")


def test_original_engine_gets_grass_files_without_gaps(tmp_path, dem) -> None:
    raw = write(tmp_path / "raw.tif", quarters(), WEST, NORTH, 10.0, nodata=0)
    prepare_material(raw, dem, tmp_path / "out.tif")
    params = FlowParams(phi_bed_deg=20, bed_classes=((30, 25.0), (1, 15.0)))
    scenario = Scenario(slope_grid(), params, list(PILES))
    mounts = write_material_map(tmp_path / "out.tif", scenario, tmp_path / "grass")
    cell = np.fromfile(tmp_path / "grass" / "cell", dtype=np.uint8).reshape(200, 200)
    # 30 is class 1, 1 is class 2; the unlisted 2 and "no class" are class 3.
    assert (cell[0, 0], cell[0, -1], cell[-1, 0], cell[-1, -1]) == (2, 3, 1, 3)
    header = (tmp_path / "grass" / "cellhd").read_text().splitlines()
    assert header[0].startswith("proj:")
    assert float(header[2].split(":")[1]) == NORTH
    assert (tmp_path / "grass" / "cats").read_text().endswith("3:Mat3\n")
    assert sum("terrain.tif_Mat,readonly" in m for m in mounts) == 3


# ---------------------------------------------------------------- scenario
def classes(**material) -> dict:
    return {"material": {"bed_classes": [{"code": 1, "phi_bed_deg": 20}]} | material}


def test_scenario_checks() -> None:
    ScenarioRequest.model_validate(classes())
    for data, message in (
        (classes(rheology="voellmy", earth_pressure="hydrostatic"), "Coulomb"),
        (classes(phi_int_deg=19, phi_bed_deg=18), "internal"),
        (classes(bed_classes=[{"code": 1, "phi_bed_deg": 20}] * 2), "only once"),
        (classes(bed_classes=[{"code": 0, "phi_bed_deg": 20}]), "greater than"),
    ):
        with pytest.raises(ValidationError, match=message):
            ScenarioRequest.model_validate(data)


def test_original_input_names_every_class() -> None:
    params = FlowParams(phi_bed_deg=20, bed_classes=((30, 25.0), (1, 15.0)))
    scenario = Scenario(
        slope_grid(), params, list(PILES), native_titan2d=NativeTitan2DParams()
    )
    script = native_input(scenario, None)
    assert "use_gis_matmap=True" in script
    assert "{'Mat1': 25.0, 'Mat2': 15.0, 'Mat3': 20}" in script


def test_missing_map_is_reported_before_the_run(tmp_path, dem) -> None:
    with pytest.raises(DemError, match="no material map"):
        build_scenario(ScenarioRequest.model_validate(classes()), dem)
    config = tmp_path / "s.yaml"
    text = scenario_to_yaml(ScenarioRequest.model_validate(classes()))
    config.write_text(text, encoding="utf-8")
    args = ["run", "-c", str(config), "--dem", str(dem), "-o", str(tmp_path / "o")]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 2
    assert "--material" in result.output
    assert not (tmp_path / "o").exists()
