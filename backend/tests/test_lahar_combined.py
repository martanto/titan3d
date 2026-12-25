"""A Titan3D run and a lahar on one map."""

import json
import zlib
import base64
from typing import Any
from pathlib import Path
from collections.abc import Iterator

import numpy as np
import pytest
import rasterio
from rasterio.warp import transform_geom
from rasterio.features import rasterize
from fastapi.testclient import TestClient

from tests.test_api import wait_for, make_settings
from titan3d.api.main import create_app
from titan3d.core.grid import Grid
from titan3d.core.lahar import LaharError
from tests.test_lahar_api import API, body, finished
from tests.test_lahar_run import COLIMA
from tests.test_lahar_link import X0, Y0, CRS, flow, lahar_grid
from titan3d.core.lahar_link import link_depth, share_outside
from tests.test_lahar_deposit import body as linked_body, add_flow
from titan3d.core.lahar_combined import (
    combine,
    class_areas,
    combined_kml,
    areas_by_size,
    combined_bundle,
    combined_geojson,
    combined_warnings,
)


# ---------------------------------------------------------------- the areas
def small() -> tuple[Grid, Any, list[np.ndarray], list[float]]:
    """A flow of 3 × 4 cells and two lahars that leave it, on one 20 m grid."""
    grid = Grid(np.zeros((10, 12)), 20.0, X0, Y0, CRS)
    h = np.zeros((10, 12))
    h[4:7, 2:6] = 1.0
    h[9, 0] = 0.04  # with h_max = 0.08 m, too shallow to count
    flat = np.arange(120).reshape(10, 12)
    return grid, flow(h), [flat[5, 4:11], flat[5, 5:8]], [1000.0, 100.0]


def test_classes_and_areas():
    grid, f, cells, sizes = small()
    both = combine(f, grid, cells, sizes)
    expected = np.zeros((10, 12))
    expected[4:7, 2:6] = 1
    expected[5, 4:11] = [3, 3, 2, 2, 2, 2, 2]
    np.testing.assert_array_equal(both.classes, expected)
    # The smallest volume wins, whatever the order of the lahars.
    assert both.size[5, 4:11].tolist() == [1000, 100, 100, 100, 1000, 1000, 1000]
    assert both.depth[5, 3] == pytest.approx(2) and both.outside == 0
    cell = 400 / 1e6
    assert class_areas(both.classes, 20.0) == pytest.approx(
        {
            "flow_only_km2": 10 * cell,
            "lahar_only_km2": 5 * cell,
            "both_km2": 2 * cell,
        }
    )
    first, second = areas_by_size(both, 20.0, cells, sizes, "volume_m3")
    assert (first["volume_m3"], second["volume_m3"]) == (100, 1000)
    assert first["both_km2"] == pytest.approx(cell)
    assert first["lahar_only_km2"] == pytest.approx(2 * cell)
    assert first["flow_only_km2"] == pytest.approx(11 * cell)
    assert second["lahar_only_km2"] == pytest.approx(5 * cell)


def test_lahars_of_one_size_that_overlap_count_once():
    grid, f, cells, _ = small()
    both = combine(f, grid, cells, [5.0, 5.0])
    (only,) = areas_by_size(both, 20.0, cells, [5.0, 5.0], "volume_m3")
    assert {k: v for k, v in only.items() if k != "volume_m3"} == class_areas(
        both.classes, 20.0
    )


@pytest.mark.parametrize("dx", [5.0, 8.3, 20.0, 33.0])
def test_the_flow_keeps_its_area(dx):
    y, x = np.mgrid[:60, :80] * 20.0
    f = flow(np.maximum(8 - ((x - 700) / 150) ** 2 - ((y - 600) / 120) ** 2, 0))
    depth = link_depth(f, lahar_grid(dx))
    area = (f.h_max > 0.1).sum() * 400
    assert (depth > 0.1).sum() * dx**2 == pytest.approx(area, rel=0.01)


def test_a_flow_that_is_partly_or_fully_outside():
    f = flow(np.full((50, 50), 2.0))  # 1 km wide, from X0 - 10 to X0 + 990
    half = lahar_grid(10.0, west=X0 + 490)
    assert share_outside(f, half) == pytest.approx(0.5, abs=0.02)
    (text,) = combined_warnings(combine(f, half, [np.array([0])], [1.0]), 0, 1)
    assert text.startswith("50% of the area of the Titan3D flow lies outside")
    with pytest.raises(LaharError, match="did not reach the area"):
        combine(f, lahar_grid(10.0, west=X0 + 5000), [np.array([0])], [1.0])


def test_needs_no_deposit_only_a_flow():
    """A flow that ran through the area and out of it leaves nothing behind."""
    f = flow(np.zeros((50, 50)), h_max=np.full((50, 50), 2.0, np.float32))
    assert combine(f, lahar_grid(20.0), [np.array([0])], [1.0]).depth.max() == 2


def test_exports_lie_on_the_grid():
    grid, f, cells, sizes = small()
    both = combine(f, grid, cells, sizes)
    meta = {
        "lahar": {"title": "Rain <1>"},
        "simulation": {"title": "Collapse & flow"},
        "threshold_m": 0.1,
        "note": "Note",
        "areas": class_areas(both.classes, 20.0),
    }
    zones = combined_geojson(grid, both.classes, meta)
    w, _, _, n = grid.bounds
    place = rasterio.transform.from_origin(w, n, 20.0, 20.0)
    codes = {"flow_only": 1, "lahar_only": 2, "both": 3}
    shapes = [
        (
            transform_geom("EPSG:4326", CRS, z["geometry"]),
            codes[z["properties"]["class"]],
        )
        for z in zones["features"]
    ]
    burnt = rasterize(shapes, (10, 12), transform=place)
    np.testing.assert_array_equal(burnt[::-1], both.classes)
    kml = combined_kml(zones)
    assert "<name>Collapse &amp; flow and Rain &lt;1&gt;</name>" in kml
    assert kml.count("<Placemark>") == 3 and "#both" in kml
    # A thinned display cell shows the highest class in it.
    data = combined_bundle(both.depth, both.classes, meta, 6)
    shown = np.frombuffer(zlib.decompress(base64.b64decode(data["classes"])), "u1")
    assert (data["meta"]["ny"], data["meta"]["nx"], data["meta"]["stride"]) == (5, 6, 2)
    assert shown.reshape(5, 6)[2].tolist() == [0, 1, 3, 2, 2, 2]


# ---------------------------------------------------------------- the API
@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(create_app(make_settings("combined", app_env="local"))) as c:
        yield c


@pytest.fixture(scope="module")
def dem(client: TestClient) -> str:
    files = [("files", ("colima.tif", COLIMA.read_bytes(), "image/tiff"))]
    dem_id = client.post("/api/v1/dems", files=files).json()["id"]
    wait_for(lambda: client.get(f"/api/v1/dems/{dem_id}").json()["status"] == "ready")
    return dem_id


@pytest.fixture(scope="module")
def lahar(client: TestClient, dem: str) -> str:
    run = finished(client, client.post(API, json=body(dem)).json()["id"])
    assert run["status"] == "completed"
    return run["id"]


def folder_of(client: TestClient, job_id: str) -> Path:
    return client.app.state.settings.runs_dir / job_id / "combined"


def test_a_lahar_and_a_run_that_are_not_linked(
    client: TestClient, dem: str, lahar: str, monkeypatch
) -> None:
    add_flow(client, dem, "flowone")
    url = f"{API}/{lahar}/combined/flowone"
    r = client.get(url, params={"max_cells": 1600})
    assert r.status_code == 200, r.text
    data, meta = r.json(), r.json()["meta"]
    assert not meta["feeds_lahar"] and meta["simulation"]["dem"] == "Other DEM"
    result = client.get(f"{API}/{lahar}/result", params={"max_cells": 1600}).json()
    for name in ("nx", "ny", "stride"):
        assert meta[name] == result["meta"][name]
    assert [a["volume_m3"] for a in meta["areas_by_size"]] == [1000, 10000]
    for area, zone in zip(
        meta["areas_by_size"], result["meta"]["volumes"], strict=True
    ):
        total = area["lahar_only_km2"] + area["both_km2"]
        assert total == pytest.approx(zone["area_km2"], abs=2e-4)

    classes = np.frombuffer(zlib.decompress(base64.b64decode(data["classes"])), "u1")
    with rasterio.open(folder_of(client, lahar) / "flowone" / "combined.tif") as src:
        assert src.count == 3 and src.descriptions[0].startswith("Class: 1 flow only")
        assert src.nodata == 0 and src.tags()["simulation"] == "Collapse"
        with rasterio.open(folder_of(client, lahar).parent / "zones.tif") as zones:
            assert src.transform == zones.transform
            np.testing.assert_array_equal(src.read(3), zones.read(1))
        np.testing.assert_array_equal(classes, src.read(1)[::-1].ravel())

    for name in ("tif", "geojson", "kml", "json"):
        r = client.get(f"{url}/files/combined.{name}")
        assert r.status_code == 200 and r.content
        assert f"{lahar}_flowone_combined.{name}" in r.headers["content-disposition"]
    assert client.get(f"{url}/files/zones.tif").status_code == 422

    # The map stays on disk until the caches are cleared.
    with monkeypatch.context() as m:
        m.setattr("titan3d.api.workers.lahar_combined.combine", None)
        assert client.get(url, params={"max_cells": 1600}).json() == data
    client.post("/api/v1/system/caches/clear")
    assert not any(p.is_file() for p in folder_of(client, lahar).rglob("*"))
    assert client.get(url, params={"max_cells": 1600}).json() == data

    assert client.delete("/api/v1/simulations/flowone").status_code == 204
    assert client.get(url).status_code == 404


def test_the_run_that_feeds_a_lahar_may_be_gone(client: TestClient, dem: str) -> None:
    add_flow(client, dem, "flowtwo")
    run = finished(
        client, client.post(API, json=linked_body(dem, "flowtwo")).json()["id"]
    )
    assert client.delete("/api/v1/simulations/flowtwo").status_code == 204
    r = client.get(f"{API}/{run['id']}/combined/flowtwo")
    assert r.status_code == 200, r.text
    meta = r.json()["meta"]
    assert meta["feeds_lahar"]
    assert [a["fraction"] for a in meta["areas_by_size"]] == [0.1, 0.25, 0.5]
    assert meta["areas"]["both_km2"] > 0
    with rasterio.open(
        folder_of(client, run["id"]) / "flowtwo" / "combined.tif"
    ) as src:
        assert set(np.unique(src.read(3))) == {0, 10, 25, 50}


def test_refused(client: TestClient, dem: str, lahar: str) -> None:
    jobs = client.app.state.dispatcher.jobs
    runs = client.app.state.settings.runs_dir
    for path in ("combined/nothing", f"combined/{lahar}", "combined/nothing/files/combined.tif"):  # fmt: skip
        assert client.get(f"{API}/{lahar}/{path}").status_code == 404, path
    jobs.create("flowstop", "Stopped", dem, {}, 60.0)
    r = client.get(f"{API}/{lahar}/combined/flowstop")
    jobs.request_cancel("flowstop")
    assert r.status_code == 409 and "only a completed one" in r.json()["detail"]
    add_flow(client, dem, "flowfar")
    assert client.get(f"{API}/flowfar/combined/flowfar").status_code == 404
    with np.load(runs / "flowfar" / "grid.npz") as z:
        far = dict(z) | {"x0": z["x0"] + 50_000}
    np.savez(runs / "flowfar" / "grid.npz", **far)
    r = client.get(f"{API}/{lahar}/combined/flowfar")
    assert r.status_code == 422 and "did not reach the area" in r.json()["detail"]
    assert not (folder_of(client, lahar) / "flowfar").exists()
    assert not (folder_of(client, lahar) / "flowfar.tmp").exists()
    (runs / "flowfar" / "stats.json").write_text(json.dumps([{"t": 0}] * 9))
    r = client.get(f"{API}/{lahar}/combined/flowfar")
    assert r.status_code == 422 and "0008.npz" in r.json()["detail"]
