"""Lahars that the deposit of a Titan3D run feeds, from the points to the API."""

import json
from typing import Any
from pathlib import Path
from dataclasses import replace
from collections.abc import Iterator

import numpy as np
import pytest
import rasterio
from click.testing import CliRunner
from fastapi.testclient import TestClient

from titan3d.cli import main
from tests.test_api import wait_for, make_settings
from titan3d.api.main import create_app
from titan3d.core.grid import Grid
from titan3d.core.lahar import LaharError, find_channels
from tests.test_lahar_api import finished
from tests.test_lahar_run import COLIMA, request
from titan3d.core.lahar_link import (
    FlowResult,
    LinkedDeposit,
    read_flow,
    link_warnings,
    raise_terrain,
    deposit_starts,
    deposit_releases,
)
from titan3d.laharz.hydrology import last_exits
from titan3d.api.schemas.lahar import LaharRequest
from titan3d.api.workers.lahar_runner import execute_lahar
from titan3d.api.schemas.scenario_yaml import lahar_to_yaml, lahar_from_yaml


API = "/api/v1/lahars"
DX = 10.0


# ------------------------------------------------------- points and volumes
def valleys() -> Grid:
    """Two valleys that run south and never meet, with a ridge at column 30."""
    y, x = np.mgrid[:80, :61]
    across = np.abs(np.abs(x - 30) - 15)
    return Grid(500 + 2.0 * y + 3.0 * across, DX, crs="EPSG:32749")


def reaching(rows: range, columns: range, stream: int, exit_row: int) -> int:
    """Cells whose water meets the stream at or above the exit, counted by hand.

    Every step goes one row down and one column towards the stream.
    """
    return sum(r - abs(c - stream) >= exit_row for r in rows for c in columns)


def deposit(grid: Grid, *boxes: tuple[slice, slice]) -> LinkedDeposit:
    """One metre of material in each box ``[rows, columns]``, row 0 in the south."""
    h = np.zeros((grid.ny, grid.nx))
    for box in boxes:
        h[box] = 1.0
    volume = h.sum() * DX**2
    return LinkedDeposit(h, h * 2, volume, volume, volume)


def test_one_point_where_each_stream_leaves():
    grid = valleys()
    channels = find_channels(grid, 100)
    both = deposit(grid, (slice(40, 60), slice(5, 56)))
    starts = deposit_starts(grid, channels, both)
    assert [(s.name, s.cell) for s in starts] == [("1", (40, 15)), ("2", (40, 45))]
    assert all(s.on_stream for s in starts)
    # Water from the slopes beside an exit joins the stream below it.
    west = reaching(range(40, 60), range(5, 31), 15, 40)
    east = reaching(range(40, 60), range(31, 56), 45, 40)
    assert sum(s.deposit_m3 for s in starts) == pytest.approx((west + east) * DX**2)


def test_a_stream_that_leaves_twice_counts_once():
    grid = valleys()
    channels = find_channels(grid, 100)
    west = slice(5, 26)
    twice = deposit(grid, (slice(50, 60), west), (slice(20, 30), west))
    (start,) = deposit_starts(grid, channels, twice)
    assert start.cell == (20, 15)
    cells = reaching(range(50, 60), range(5, 26), 15, 20)
    assert cells == 210  # all of the upper part
    cells += reaching(range(20, 30), range(5, 26), 15, 20)
    assert start.deposit_m3 == pytest.approx(cells * DX**2)


def test_holes_in_the_flow_are_no_exit():
    grid = valleys()
    channels = find_channels(grid, 100)
    ring = deposit(grid, (slice(20, 60), slice(5, 26)))
    ring.depth[35:40, 12:19] = ring.h_max[35:40, 12:19] = 0
    (start,) = deposit_starts(grid, channels, ring)
    assert start.cell == (20, 15)


def test_a_flow_that_reaches_the_edge_has_no_exit():
    grid = valleys()
    channels = find_channels(grid, 100)
    linked = deposit(grid, (slice(0, 60), slice(5, 26)), (slice(40, 60), slice(35, 56)))
    starts = deposit_starts(grid, channels, linked)
    assert [s.cell for s in starts] == [(40, 45)]
    flow = result(valleys())
    (text,) = link_warnings(flow, linked, starts)
    assert text.startswith("82% of the deposit drains to no starting point")


def test_exits_never_share_a_catchment():
    rng = np.random.default_rng(3)
    y, x = np.mgrid[:90, :90]
    grid = Grid(300 + y * 1.5 + rng.random((90, 90)) * 12, DX, crs="EPSG:32749")
    channels = find_channels(grid, 20)
    h = (rng.random((90, 90)) < 0.4) * rng.random((90, 90))
    volume = h.sum() * DX**2
    linked = LinkedDeposit(h, h, volume, volume, volume)
    starts = deposit_starts(grid, channels, linked)
    assert len(starts) > 5
    assert sum(s.deposit_m3 for s in starts) <= volume * (1 + 1e-12)
    stream = np.ones((90, 90), bool)
    everywhere = last_exits(channels.drainage.flow, stream, stream)
    assert not everywhere.any()  # the water leaves only over the border


def test_volumes_and_the_minimum():
    grid = valleys()
    channels = find_channels(grid, 100)
    linked = deposit(
        grid, (slice(40, 60), slice(5, 26)), (slice(40, 45), slice(40, 51))
    )
    big, small = 31_000, 2_500
    starts = deposit_starts(grid, channels, linked)
    assert [s.deposit_m3 for s in starts] == pytest.approx([big, small])
    releases = deposit_releases(starts, [0.1, 0.5], 1.5, 0)
    assert [r.volume for r in releases] == pytest.approx(
        [big * 0.15, big * 0.75, small * 0.15, small * 0.75]
    )
    assert [r.fraction for r in releases] == [0.1, 0.5, 0.1, 0.5]
    # At the limit counts; below it, the lahar and then the whole point go.
    at_limit = deposit_releases(starts, [0.1, 0.5], 1.5, big * 0.15)
    assert [r.fraction for r in at_limit] == [0.1, 0.5]
    (only,) = deposit_starts(grid, channels, linked, min_deposit=3000)
    assert (only.name, only.deposit_m3) == ("1", pytest.approx(big))
    assert deposit_starts(grid, channels, linked, sea=9000) == []


def test_a_dam_of_deposit_turns_the_stream():
    grid = valleys()
    dam = deposit(grid, (slice(38, 42), slice(0, 30)), (slice(38, 80), slice(0, 2)))
    dam.depth[dam.depth > 0] = 60.0
    before = find_channels(grid, 100)
    raised = raise_terrain(grid, dam)
    after = find_channels(raised, 100)
    assert np.array_equal(grid.b, valleys().b)  # the DEM itself stays
    assert (raised.b - grid.b).max() == pytest.approx(60, abs=1e-3)
    row = grid.ny - 1 - 20  # below the dam
    west, east = before.drainage.upstream[row, 15], before.drainage.upstream[row, 45]
    assert after.drainage.upstream[row, 15] < west / 2
    assert after.drainage.upstream[row, 45] > east * 1.4


# ------------------------------------------------------------ a whole lahar
def result(grid: Grid, **changes: Any) -> FlowResult:
    """A cap of 2 m on the highest ground of a grid."""
    j, i = np.unravel_index(np.nanargmax(grid.b), grid.b.shape)
    y, x = np.mgrid[: grid.ny, : grid.nx]
    h = 2.0 * (np.hypot(y - j, x - i) * grid.dx < 500)
    values = {
        "deposit": h.astype(np.float32),
        "h_max": h.astype(np.float32),
        "dx": grid.dx,
        "x0": grid.x0,
        "y0": grid.y0,
        "crs": grid.crs or "",
        "time_s": 60.0,
        "moving": 0.0,
        "solids_only": False,
        "title": "Collapse",
        "dem": "Other DEM",
    }
    return FlowResult(**values | changes)


def colima_flow() -> FlowResult:
    with rasterio.open(COLIMA) as src:
        b, dx = src.read(1)[::-1].astype(float), src.res[0]
        x0, y0 = src.bounds.left + dx / 2, src.bounds.bottom + dx / 2
        return result(Grid(b, dx, x0, y0, src.crs.to_string()))


def linked_request(simulation_id: str = "sim", **source: Any) -> LaharRequest:
    data = request().model_dump(exclude={"energy_cone", "volumes_m3"})
    given = {"simulation_id": simulation_id, "min_volume_m3": 1000} | source
    return LaharRequest.model_validate(data | {"source": given})


def test_run_to_the_files(out_path):
    folder, flow = out_path("lahar_deposit"), colima_flow()
    req = linked_request()
    summary = execute_lahar(req, COLIMA, folder, source=flow)
    source, points, flows = (summary[k] for k in ("source", "points", "flows"))
    assert (source["title"], source["dem"]) == ("Collapse", "Other DEM")
    assert source["deposit_in_area_m3"] == pytest.approx(flow.volume, rel=0.01)
    total = sum(p["deposit_m3"] for p in points)
    assert source["deposit_upstream_m3"] == pytest.approx(total, abs=1)
    assert 0 < total <= source["deposit_in_area_m3"]
    assert summary["energy_cone"] is None and len(points) > 2
    upstream = {p["name"]: p["deposit_m3"] for p in points}
    for f in flows:
        volume = upstream[f["point"]] * f["fraction"]
        assert f["volume_m3"] == pytest.approx(volume, abs=0.2)
        assert volume > 999
        assert f["section_limit_m2"] == pytest.approx(
            0.05 * volume ** (2 / 3), abs=0.06
        )
    rows = summary["volumes"]
    assert [r["fraction"] for r in rows] == [0.1, 0.25, 0.5]
    assert sum(r["volume_m3"] for r in rows) == pytest.approx(
        sum(f["volume_m3"] for f in flows), abs=1
    )
    with rasterio.open(folder / "zones.tif") as src:
        zones = src.read(1)
        assert "[%]" in src.tags()["meaning"]
    assert set(np.unique(zones)) == {0, 10, 25, 50}
    assert (zones == 10).sum() * 25e-6 == pytest.approx(rows[0]["area_km2"], abs=1e-4)
    assert (zones > 0).sum() * 25e-6 >= rows[2]["area_km2"] - 1e-4
    kml = (folder / "zones.kml").read_text("utf-8")
    assert "<name>25% of the deposit</name>" in kml
    text = (folder / "lahar.yaml").read_text("utf-8")
    assert "--dem PATH --flow RUN_FOLDER" in text and lahar_from_yaml(text) == req


def test_deposit_on_the_terrain(out_path):
    flow = colima_flow()
    grids = []
    for name, added in (("lahar_deposit", False), ("lahar_raised", True)):
        folder = out_path(name)
        req = linked_request(add_deposit_to_terrain=added)
        execute_lahar(req, COLIMA, folder, source=flow)
        with np.load(folder / "grid.npz") as z:
            grids.append(z["b"].astype(float))
    difference = grids[1] - grids[0]
    assert difference.max() == pytest.approx(2, abs=0.01)
    assert difference.sum() * 25 == pytest.approx(flow.volume, rel=0.01)


def test_unusable_deposits(out_path):
    folder, flow = out_path("lahar_raised"), colima_flow()
    with pytest.raises(LaharError, match="lower minimum volume"):
        execute_lahar(linked_request(min_volume_m3=1e9), COLIMA, folder, source=flow)
    with pytest.raises(LaharError, match="outside the area"):
        far = replace(flow, x0=flow.x0 + 50_000)
        execute_lahar(linked_request(), COLIMA, folder, source=far)
    with pytest.raises(LaharError, match="is missing"):
        execute_lahar(linked_request(), COLIMA, folder)


# ----------------------------------------------------- API and command line
def write_flow(folder: Path) -> None:
    """The files of a completed Titan3D run that a lahar reads."""
    f = colima_flow()
    (folder / "frames").mkdir(parents=True, exist_ok=True)
    np.savez(folder / "grid.npz", dx=f.dx, x0=f.x0, y0=f.y0, crs=np.array(f.crs))
    np.savez(folder / "maxima.npz", h_max=f.h_max)
    np.savez(folder / "frames" / "0000.npz", h=f.deposit, speed=f.deposit * 0)
    (folder / "stats.json").write_text(json.dumps([{"t": f.time_s}]))
    (folder / "meta.json").write_text(json.dumps({"title": f.title, "dem": f.dem}))


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(create_app(make_settings("deposit", app_env="local"))) as c:
        yield c


@pytest.fixture(scope="module")
def dem(client: TestClient) -> str:
    files = [("files", ("colima.tif", COLIMA.read_bytes(), "image/tiff"))]
    dem_id = client.post("/api/v1/dems", files=files).json()["id"]
    wait_for(lambda: client.get(f"/api/v1/dems/{dem_id}").json()["status"] == "ready")
    return dem_id


def add_flow(client: TestClient, dem_id: str, job_id: str) -> None:
    """A completed Titan3D run, without the time to calculate one."""
    jobs = client.app.state.dispatcher.jobs
    write_flow(client.app.state.settings.runs_dir / job_id)
    jobs.create(job_id, "Collapse", dem_id, {}, 60.0)
    assert jobs.claim(job_id, pid=0)
    jobs.finish(job_id, "completed")


def body(dem_id: str, simulation_id: str, **source: Any) -> dict[str, Any]:
    data = linked_request(simulation_id, **source).model_dump(mode="json")
    return data | {"dem_id": dem_id}


def test_api_keeps_the_deposit_after_the_simulation_is_gone(
    client: TestClient, dem: str
) -> None:
    add_flow(client, dem, "flowdone")
    first = body(dem, "flowdone")
    r = client.post(f"{API}/preview", json=first)
    assert r.status_code == 200, r.text
    shown = r.json()["meta"]
    ref = {"external_ref": "linked"}
    r = client.post(API, json=first, params=ref)
    assert r.status_code == 202, r.text
    run = finished(client, r.json()["id"])
    assert (run["status"], run["error"]) == ("completed", None)
    summary = client.get(f"{API}/{run['id']}/files/summary.json").json()
    assert shown["problem"] is None and shown["points"] == summary["points"]
    assert shown["source"] == summary["source"]
    item = client.get(API).json()["items"][0]
    assert (item["simulation_id"], item["volumes_m3"]) == ("flowdone", [])
    assert item["fractions"] == [0.1, 0.25, 0.5]

    assert client.delete("/api/v1/simulations/flowdone").status_code == 204
    assert client.post(API, json=first).status_code == 404
    again = client.post(API, json=first, params=ref)  # a retry needs no simulation
    assert (again.status_code, again.json()["id"]) == (200, run["id"])
    copy = client.post(f"{API}/{run['id']}/duplicate")
    assert copy.status_code == 202, copy.text
    again = finished(client, copy.json()["id"])
    assert again["status"] == "completed"
    second = client.get(f"{API}/{again['id']}/files/summary.json").json()
    assert second["flows"] == summary["flows"]


def test_preview_with_the_deposit_on_the_terrain(client: TestClient, dem: str) -> None:
    add_flow(client, dem, "flowtwo")
    plain = client.post(f"{API}/preview", json=body(dem, "flowtwo")).json()
    raised = body(dem, "flowtwo", add_deposit_to_terrain=True)
    shown = client.post(f"{API}/preview", json=raised).json()
    assert shown["terrain"] != plain["terrain"]
    assert client.post(f"{API}/preview", json=raised).json() == shown  # from the cache
    run = finished(client, client.post(API, json=raised).json()["id"])
    summary = client.get(f"{API}/{run['id']}/files/summary.json").json()
    assert shown["meta"]["points"] == summary["points"]
    none = body(dem, "flowtwo", min_volume_m3=1e9)
    meta = client.post(f"{API}/preview", json=none).json()["meta"]
    assert meta["points"] == [] and "lower minimum volume" in meta["problem"]


def test_refused_simulations(client: TestClient, dem: str) -> None:
    jobs = client.app.state.dispatcher.jobs
    runs = client.app.state.settings.runs_dir
    before = set(runs.iterdir())
    for path in (API, f"{API}/preview"):
        r = client.post(path, json=body(dem, "nothing"))
        assert r.status_code == 404
        assert r.json()["detail"] == "Simulation 'nothing' not found."
    jobs.create("flowstop", "Stopped", dem, {}, 60.0)
    jobs.request_cancel("flowstop")
    r = client.post(API, json=body(dem, "flowstop"))
    assert r.status_code == 409 and "only a completed one" in r.json()["detail"]
    jobs.create("alahar", "Lahar", dem, {}, 1.0, kind="lahar")
    jobs.request_cancel("alahar")
    assert client.post(API, json=body(dem, "alahar")).status_code == 404
    assert set(runs.iterdir()) == before  # nothing is left behind


def test_command_line(out_path) -> None:
    folder = out_path("lahar_deposit_cli")
    flow = folder / "flow"
    write_flow(flow)
    assert read_flow(flow).volume == pytest.approx(colima_flow().volume)
    config = folder / "in.yaml"
    config.write_text(lahar_to_yaml(linked_request()), encoding="utf-8")
    args = ["lahar", "run", "-c", str(config), "--dem", str(COLIMA), "-o", str(folder)]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 1 and "Use --flow together" in result.output
    result = CliRunner().invoke(main, [*args, "--flow", str(flow)])
    assert result.exit_code == 0, result.output
    assert json.loads((folder / "summary.json").read_text("utf-8"))["flows"]
