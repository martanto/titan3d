"""Chance maps: the calculation, its files and its settings."""

import gzip
import json
import zlib
import base64
from types import SimpleNamespace
from pathlib import Path

import numpy as np
import pytest
import rasterio
from pydantic import ValidationError
from rasterio.warp import transform_geom
from rasterio.features import rasterize

from titan3d.core.lahar import Release, run_flows
from tests.test_lahar_run import COLIMA, request
from titan3d.core.scenario import RunCancelled
from titan3d.core.lahar_chance import (
    LEVELS,
    ChanceMaps,
    chance_maps,
    thread_count,
    whole_percent,
)
from titan3d.laharz.uncertainty import coefficient_factors
from titan3d.api.workers.lahar_runner import (
    lahar_grid,
    plan_lahar,
    execute_lahar,
    find_channels,
    lahar_warnings,
    build_lahar_bundle,
)
from titan3d.api.schemas.scenario_yaml import lahar_from_yaml


LAHAR = (0.05, 200.0)
CHANCE = {"uncertainty": {"samples": 50}}


@pytest.fixture(scope="module")
def terrain():
    req = request()
    grid = lahar_grid(req, COLIMA)
    channels = find_channels(grid)
    return grid, channels, plan_lahar(req, grid, channels).releases


def test_without_scatter_the_chance_is_the_zone(terrain) -> None:
    grid, channels, releases = terrain
    maps = chance_maps(grid, channels, releases, LAHAR, np.ones((50, 2)))
    flows = run_flows(grid, channels, releases, LAHAR)
    assert list(maps.counts) == [1e3, 1e4]
    for size, counts in maps.counts.items():
        covered = np.zeros(counts.shape, bool)
        for f in flows:
            if f.size == size:
                covered.ravel()[f.zone.cells] = True
        assert np.array_equal(counts, 50 * covered)
        assert np.array_equal(maps.reached(size, 95), covered)
    assert maps.cut_off == [float(not f.zone.complete) for f in flows]


def test_threads_change_nothing_and_points_keep_their_largest_chance(terrain) -> None:
    grid, channels, releases = terrain
    factors = coefficient_factors(50, "lahar")

    def run(some: list[Release], threads: int) -> ChanceMaps:
        return chance_maps(grid, channels, some, LAHAR, factors, threads=threads)

    one, many = run(releases, 1), run(releases, 6)
    assert one.cut_off == many.cut_off
    single = [run([r], 1).counts[r.size] for r in releases]
    for size in one.counts:
        assert np.array_equal(one.counts[size], many.counts[size])
        own = [c for c, r in zip(single, releases, strict=True) if r.size == size]
        assert np.array_equal(one.counts[size], np.max(own, axis=0))
        assert 0 < one.reached(size, 95).sum() < one.reached(size, 5).sum()


def test_cancel_and_errors_stop_the_threads(terrain) -> None:
    grid, channels, releases = terrain
    factors = coefficient_factors(1000, "lahar")
    with pytest.raises(RunCancelled):
        chance_maps(
            grid, channels, releases, LAHAR, factors, should_cancel=lambda: True
        )
    with pytest.raises(ValueError, match="must be > 0"):
        chance_maps(grid, channels, releases, LAHAR, 0 * factors)


def test_percent_never_hides_a_sample_or_reaches_a_level_early() -> None:
    counts = np.array([0, 1, 9, 10, 199, 200], np.uint16)
    assert whole_percent(counts, 200).tolist() == [0, 1, 4, 5, 99, 100]
    assert whole_percent(np.array([1, 1000], np.uint16), 1000).tolist() == [1, 100]


def test_threads_fit_in_memory() -> None:
    assert thread_count(1, 100) == 1
    assert 1 <= thread_count(500, 25_000_000) <= 13
    assert thread_count(500, 10**10) == 1


def test_run_to_the_files(out_path) -> None:
    folder: Path = out_path("lahar_chance")
    seen: list[float] = []
    req = request(**CHANCE)
    summary = execute_lahar(
        req, COLIMA, folder, on_progress=lambda done, elapsed, eta: seen.append(done)
    )
    assert seen == sorted(seen) and seen[-1] <= 1
    assert lahar_from_yaml((folder / "lahar.yaml").read_text("utf-8")) == req

    info = summary["uncertainty"]
    assert (info["samples"], info["published"]) == (50, True)
    assert (info["section_factor"], info["area_factor"]) == (2.21, 1.91)
    assert len(info["cut_off"]) == len(summary["flows"])
    text = " ".join(summary["warnings"])
    assert "of the lahars behind the chance reach the edge" in text

    with rasterio.open(folder / "probability.tif") as src:
        bands, place, crs = src.read(), src.transform, src.crs.to_string()
        assert src.descriptions == ("1,000 m³", "10,000 m³")
        assert src.nodata == 0 and "if one of this volume starts" in src.tags()["note"]
    with rasterio.open(folder / "zones.tif") as src:
        assert (src.transform, src.crs.to_string()) == (place, crs)
    assert 0 < bands.max() <= 100
    fc = json.loads((folder / "probability.geojson").read_text("utf-8"))
    assert len(fc["features"]) == 2 * len(LEVELS)
    for f in fc["features"]:
        p = f["properties"]
        k = [1e3, 1e4].index(p["volume_m3"])
        assert info["sizes"][k]["volume_m3"] == p["volume_m3"]
        level = LEVELS.index(p["chance_percent"])
        expected = bands[k] >= p["chance_percent"] - 1e-3
        assert expected.sum() * 25 / 1e6 == pytest.approx(p["area_km2"], abs=1e-4)
        assert info["sizes"][k]["area_km2"][level] == p["area_km2"]
        shape = transform_geom("EPSG:4326", crs, f["geometry"])
        burnt = rasterize([shape], out_shape=expected.shape, transform=place)
        assert np.array_equal(burnt == 1, expected)

    with gzip.open(build_lahar_bundle(folder, 140), "rt", encoding="utf-8") as file:
        data = json.load(file)
    assert len(data["chance"]) == len(data["meta"]["volumes"]) == 2
    for band, text in zip(bands, data["chance"], strict=True):
        shown = np.frombuffer(zlib.decompress(base64.b64decode(text)), np.uint8)
        blocks = band[::-1].reshape(140, 4, 140, 4).max(axis=(1, 3))
        assert np.array_equal(shown.reshape(140, 140), np.floor(blocks + 1e-3))


def test_without_uncertainty_nothing_is_added(out_path) -> None:
    folder = out_path("lahar_no_chance")
    summary = execute_lahar(request(), COLIMA, folder)
    assert summary["uncertainty"] is None
    assert not list(folder.glob("probability*"))
    with gzip.open(build_lahar_bundle(folder), "rt", encoding="utf-8") as file:
        assert json.load(file)["chance"] is None


def test_no_warning_when_no_sample_is_cut_off() -> None:
    plan = SimpleNamespace(starts=[], cone=None, releases=[])

    def texts(cut_off: list[float]) -> str:
        maps = ChanceMaps(200, {}, cut_off)
        grid = SimpleNamespace(dx=5.0)
        return " ".join(lahar_warnings(request(), grid, plan, [], maps))

    assert "behind the chance" not in texts([0.0, 0.0])
    assert "20% of the lahars" in texts([0.0, 0.4])
    assert "Less than 1% of the lahars" in texts([0.0, 0.005])


@pytest.mark.parametrize("flow", [{"flow_type": "pyroclastic"},
                                  {"flow_type": "custom", "c1": 0.1, "c2": 50}])  # fmt: skip
def test_types_without_published_scatter_need_factors(flow: dict) -> None:
    with pytest.raises(ValidationError, match="No scatter is published"):
        request(**flow, **CHANCE)
    own = {"section_factor": 2.0, "area_factor": 1.5}
    req = request(**flow, uncertainty=own)
    assert req.uncertainty.samples == 200 and req.uncertainty.factors == (2.0, 1.5)
    assert request(**flow).uncertainty is None


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"section_factor": 2}, "Set both section_factor and area_factor"),
        ({"section_factor": 0.5, "area_factor": 2}, "greater than or equal to 1"),
        ({"samples": 49}, "greater than or equal to 50"),
        ({"samples": 1001}, "less than or equal to 1000"),
    ],
)
def test_rejected(changes: dict, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        request(uncertainty=changes)
