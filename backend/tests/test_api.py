"""End-to-end API tests: DEM upload → simulation in a worker process → downloads."""

import io
import time
import zlib
import base64
import shutil
from typing import Any, get_args
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable, Iterator

import numpy as np
import pytest
import rasterio
from fastapi.testclient import TestClient
from rasterio.transform import from_bounds

from tests.conftest import DATABASE_BACKENDS, mysql_options
from tests.test_dem import write_tile
from titan3d.config import Settings
from titan3d.api.main import create_app
from titan3d.api.routes import simulations
from titan3d.api.workers import example_data
from titan3d.db.database import Database
from titan3d.db.migration import drop
from titan3d.api.controllers import simulation_controller


TESTS = Path(__file__).resolve().parent


def wait_for(fn: Callable[[], Any], timeout: float = 180.0, every: float = 0.3) -> Any:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(every)
    raise TimeoutError("condition not met")


def make_settings(tag: str, **kw: Any) -> Settings:
    data = TESTS / f"out_api_{tag}"
    shutil.rmtree(data, ignore_errors=True)
    return Settings(
        output_dir=data,
        frontend_dist=TESTS / "out_no_frontend",
        log_level="WARNING",
        **kw,
    )


@pytest.fixture(scope="module", params=DATABASE_BACKENDS)
def client(request) -> Iterator[TestClient]:
    options = (
        mysql_options() if request.param == "mysql" else {"db_connection": "sqlite"}
    )
    settings = make_settings(
        f"main_{request.param}", app_env="local", app_debug=True, **options
    )
    db = Database(settings)
    if request.param == "mysql":
        drop(db, settings)
    try:
        with TestClient(create_app(settings)) as c:
            yield c
    finally:
        if request.param == "mysql":
            drop(db, settings)
        db.dispose()


def tile_bytes(west: float) -> bytes:
    p = TESTS / f"out_upload_{west}.tif"
    write_tile(p, west, -8.01, 100, None)
    return p.read_bytes()


def scenario(dem_id: str, **kw: Any) -> dict[str, Any]:
    s: dict[str, Any] = {
        "name": "API test",
        "dem_id": dem_id,
        "piles": [{"lon": 112.92, "lat": -8.07, "height": 30.0, "radius": 400.0}],
        "domain": {"west_km": 3.0, "east_km": 3.0, "south_km": 3.0, "north_km": 3.0},
        "material": {"phi_bed_deg": 18.0},
        "numerics": {"dx": 100.0, "backend": "numpy"},
        "t_end": 20.0,
        "output_every": 5.0,
    }
    s.update(kw)
    return s


def test_health(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_database_system_health(client: TestClient) -> None:
    settings = client.app.state.settings
    response = client.get("/api/v1/system")
    assert response.status_code == 200
    result = response.json()
    service = next(
        item for item in result["services"] if item["key"] == settings.db_connection
    )
    assert service["status"] in ("normal", "warning")
    assert service["response_ms"] is not None
    assert result["output_dir"] == str(settings.output_dir)
    assert result["app_env"] == settings.app_env
    wait_for(lambda: client.get("/api/v1/health/ready").status_code == 200)
    queue = client.get("/api/v1/queue")
    assert queue.status_code == 200
    assert queue.json()["dispatcher_ready"] is True
    assert queue.json()["worker_slots"] == settings.max_concurrent_runs
    if settings.db_connection == "mysql":
        assert not settings.db_path.exists()
        assert "database" not in {item["key"] for item in result["storage"]}


def test_fresh_start_has_no_dems(client: TestClient) -> None:
    assert client.get("/api/v1/dems").json() == []


def test_unusable_builtin_dems_are_retired_on_start() -> None:
    settings = make_settings("retire")
    with TestClient(create_app(settings)) as c:
        repo = c.app.state.dems.repo
        for dem_id in ("failed", "stuck", "ready", "used"):
            repo.create(dem_id, dem_id, "builtin", [])
            (settings.dems_dir / dem_id).mkdir()
        repo.create("upload", "upload", "upload", [])
        repo.set_failed("failed", "MemoryError")
        repo.set_failed("upload", "broken")
        repo.set_ready("ready", "dems/ready/mosaic.tif", {})
        c.app.state.dispatcher.jobs.create("job", "job", "used", {}, 1.0)
        c.app.state.dispatcher.jobs.request_cancel("job")
    with TestClient(create_app(settings)) as c:
        repo = c.app.state.dems.repo
        assert {r.id: r.status for r in repo.list_all()} == {
            "ready": "ready",
            "used": "failed",
            "upload": "failed",
        }
        assert not (settings.dems_dir / "failed").exists()
        assert (settings.dems_dir / "ready").exists()
        assert c.delete("/api/v1/dems/ready").status_code == 204


def test_upload_rejects_non_tiff_extension(client: TestClient) -> None:
    r = client.post(
        "/api/v1/dems", files=[("files", ("notes.txt", b"hello", "text/plain"))]
    )
    assert r.status_code == 400


def test_upload_invalid_tiff_fails_stitching(client: TestClient) -> None:
    r = client.post(
        "/api/v1/dems", files=[("files", ("broken.tif", b"nope", "image/tiff"))]
    )
    assert r.status_code == 202
    dem_id = r.json()["id"]
    dem = wait_for(
        lambda: (
            (d := client.get(f"/api/v1/dems/{dem_id}").json())["status"] != "processing"
            and d
        )
    )
    assert dem["status"] == "failed" and "not a readable GeoTIFF" in dem["error"]


@pytest.fixture(scope="module")
def uploaded(client: TestClient) -> str:
    files = [
        ("files", ("west.tif", tile_bytes(112.82), "image/tiff")),
        ("files", ("east.tif", tile_bytes(112.92), "image/tiff")),
    ]
    r = client.post("/api/v1/dems", files=files, data={"name": "Two tiles"})
    assert r.status_code == 202, r.text
    dem_id = r.json()["id"]
    wait_for(lambda: client.get(f"/api/v1/dems/{dem_id}").json()["status"] == "ready")
    return dem_id


def test_multi_file_upload_and_preview(client: TestClient, uploaded: str) -> None:
    dem = client.get(f"/api/v1/dems/{uploaded}").json()
    assert dem["name"] == "Two tiles" and dem["files"] == ["west.tif", "east.tif"]
    assert dem["info"]["tiles"] == 2
    prev = client.get(
        f"/api/v1/dems/{uploaded}/preview", params={"max_cells": 64}
    ).json()
    assert prev["meta"]["crs"] == "EPSG:32749"
    assert max(prev["meta"]["nx"], prev["meta"]["ny"]) <= 64
    assert prev["meta"]["summit"]["z"] > 3000
    assert base64.b64decode(prev["terrain"]) and prev["valid"]


def test_yaml_export_import_and_estimate(client: TestClient, uploaded: str) -> None:
    s = scenario(uploaded)
    r = client.post("/api/v1/scenarios/export", json=s)
    assert r.status_code == 200 and r.headers["content-type"].startswith(
        "application/x-yaml"
    )
    r2 = client.post(
        "/api/v1/scenarios/import",
        files={"file": ("s.yaml", r.content, "application/x-yaml")},
    )
    out = r2.json()
    assert out["ok"] and out["scenario"]["piles"][0]["radius"] == 400.0
    bad = client.post(
        "/api/v1/scenarios/import",
        files={"file": ("s.yaml", b"numerics: {dx: 1}", "x")},
    )
    assert not bad.json()["ok"]
    est = client.post("/api/v1/scenarios/estimate", json=s).json()
    assert est["grid_shape"] == [60, 60] and est["runtime_class"] == "seconds"
    assert client.get("/api/v1/scenarios/presets").json()["standard"] == 20.0


def test_domain_outside_coverage_is_rejected(client: TestClient, uploaded: str) -> None:
    s = scenario(
        uploaded, domain={"west_km": 3, "east_km": 3, "south_km": 8, "north_km": 3}
    )
    r = client.post("/api/v1/simulations", json=s)
    assert r.status_code == 422 and "no elevation data" in r.json()["detail"]


def test_amr_yaml_worker_outputs_and_georeferencing(
    client: TestClient, uploaded: str
) -> None:
    request = scenario(
        uploaded,
        model="pitman-le",
        t_end=5,
        numerics={"dx": 100, "backend": "numpy", "amr": True},
    )
    request["piles"][0]["solid_fraction"] = 0.7
    request["material"]["two_phase"] = {
        "reference_length_m": 4000,
        "reference_height_m": 100,
    }
    exported = client.post("/api/v1/scenarios/export", json=request)
    imported = client.post(
        "/api/v1/scenarios/import",
        files={"file": ("amr.yaml", exported.content, "application/x-yaml")},
    ).json()
    assert imported["ok"] and imported["scenario"]["numerics"]["amr"]
    response = client.post("/api/v1/simulations", json=imported["scenario"])
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    job = wait_for(
        lambda: (
            (j := client.get(f"/api/v1/simulations/{job_id}").json())["status"]
            in ("completed", "failed")
            and j
        )
    )
    assert job["status"] == "completed", job.get("error")
    mesh = job["provenance"]["mesh"]
    assert (
        mesh["type"] == "adaptive"
        and mesh["finest_dx_m"] == 100
        and mesh["coarsest_dx_m"] == 200
    )
    bundle = client.get(f"/api/v1/simulations/{job_id}/result").json()
    assert bundle["meta"]["provenance"]["mesh"] == mesh
    output = client.get(f"/api/v1/simulations/{job_id}/files/max_depth.tif")
    with rasterio.open(io.BytesIO(output.content)) as src:
        assert src.crs.to_string() == job["grid"]["crs"]
        assert src.res == (100, 100)
        assert src.width == job["grid"]["nx"] and src.height == job["grid"]["ny"]


def material_bytes(codes: np.ndarray) -> bytes:
    """A map over the uploaded DEM; row 0 is in the north."""
    path = TESTS / "out_material.tif"
    rows, cols = codes.shape
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=rows,
        width=cols,
        count=1,
        dtype="uint8",
        crs="EPSG:4326",
        transform=from_bounds(112.8, -8.2, 113.1, -8.0, cols, rows),
        nodata=0,
    ) as dst:
        dst.write(codes.astype(np.uint8), 1)
    return path.read_bytes()


def test_material_map_upload_run_and_lock(client: TestClient, uploaded: str) -> None:
    url = f"/api/v1/dems/{uploaded}/material"

    def put(data: bytes, name: str = "classes.tif"):
        return client.put(url, files={"file": (name, data, "image/tiff")})

    assert client.delete(url).status_code == 404
    assert put(b"x", "classes.txt").status_code == 400
    assert put(b"nope").status_code == 422
    assert "whole numbers" in put(material_bytes(np.full((4, 4), 200))).json()["detail"]
    request = scenario(uploaded, t_end=2, output_every=1)
    request["material"]["bed_classes"] = [
        {"code": 1, "name": "Lava", "phi_bed_deg": 25.0},
        {"code": 40, "name": "Channel", "phi_bed_deg": 12.0},
    ]
    refused = client.post("/api/v1/simulations", json=request)
    assert refused.status_code == 422 and "no material map" in refused.text

    preview = f"/api/v1/dems/{uploaded}/preview"
    assert "classes" not in client.get(preview, params={"max_cells": 64}).json()
    codes = np.repeat([[1], [40]], 10, axis=1)  # north 1, south 40
    dem = put(material_bytes(codes)).json()
    material = dem["info"]["material"]
    assert set(material["shares"]) == {"1", "40"} and dem["material_jobs"] == 0
    assert sum(material["shares"].values()) + material["unclassified"] == pytest.approx(
        1
    )
    shown = client.get(preview, params={"max_cells": 64}).json()
    seen = np.frombuffer(zlib.decompress(base64.b64decode(shown["classes"])), np.uint8)
    seen = seen.reshape(shown["meta"]["ny"], shown["meta"]["nx"])
    assert seen[-3, 30] == 1 and seen[2, 30] == 40  # row 0 is in the south

    unknown = {**request, "material": {"bed_classes": [{"code": 7, "phi_bed_deg": 9}]}}
    refused = client.post("/api/v1/simulations", json=unknown)
    assert refused.status_code == 422 and "no class 7" in refused.text
    created = client.post("/api/v1/simulations", json=request)
    assert created.status_code == 202, created.text
    job_id = created.json()["id"]
    assert put(material_bytes(codes)).status_code == 409
    job = wait_for(
        lambda: (
            (j := client.get(f"/api/v1/simulations/{job_id}").json())["status"]
            in ("completed", "failed")
            and j
        )
    )
    assert job["status"] == "completed", job.get("error")
    assert job["provenance"]["material_sha256"] == material["sha256"]
    meta = client.get(f"/api/v1/simulations/{job_id}/result").json()["meta"]
    assert [c["name"] for c in meta["bed_classes"]] == ["Lava", "Channel"]
    assert client.delete(url).status_code == 409
    assert client.delete(f"/api/v1/simulations/{job_id}").status_code == 204
    assert client.delete(url).json()["info"]["material"] is None


def test_colima_example_is_added_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def fetch(folder: Path) -> None:
        calls.append(folder)
        if len(calls) == 1:
            raise ValueError("Could not download the example")
        folder.mkdir(parents=True)
        (folder / example_data.DEM).write_bytes(tile_bytes(112.92))
        codes = np.repeat([[1], [3]], 10, axis=1)
        (folder / example_data.MATERIAL).write_bytes(material_bytes(codes))

    monkeypatch.setattr(example_data, "fetch_colima", fetch)
    failed = client.post("/api/v1/dems/examples/colima")
    assert failed.status_code == 502 and "download" in failed.json()["detail"]
    first = client.post("/api/v1/dems/examples/colima").json()
    assert first["status"] == "ready"
    assert set(first["info"]["material"]["shares"]) == {"1", "3"}
    again = client.post("/api/v1/dems/examples/colima").json()
    assert again["id"] == first["id"] and len(calls) == 2


def test_titan2d_method_worker_and_provenance(
    client: TestClient, uploaded: str
) -> None:
    request = scenario(
        uploaded,
        t_end=2,
        output_every=1,
        numerics={
            "dx": 100,
            "backend": "numpy",
            "engine": "titan2d-method",
        },
    )
    request["piles"][0]["shape"] = "cylinder"
    request["material"]["earth_pressure"] = "savage-hutter"
    request["material"]["phi_bed_deg"] = 27
    request["material"]["phi_int_deg"] = 37
    exported = client.post("/api/v1/scenarios/export", json=request)
    assert exported.status_code == 200, exported.text
    imported = client.post(
        "/api/v1/scenarios/import",
        files={"file": ("coulomb.yaml", exported.content, "application/x-yaml")},
    ).json()
    assert imported["ok"]
    response = client.post("/api/v1/simulations", json=imported["scenario"])
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    job = wait_for(
        lambda: (
            (j := client.get(f"/api/v1/simulations/{job_id}").json())["status"]
            in ("completed", "failed")
            and j
        )
    )
    assert job["status"] == "completed", job.get("error")
    profile = job["provenance"]["titan2d_method"]
    assert profile["profile"] == "titan2d-4.2.0-uniform-coulomb"
    assert profile["dry_depth_m"] == pytest.approx(profile["height_m"] * 1e-4)
    assert (
        job["provenance"]["terrain_geometry"]["method"] == "native GIS Horn derivatives"
    )
    bundle = client.get(f"/api/v1/simulations/{job_id}/result").json()
    assert bundle["meta"]["titan2d_method"]["profile"] == profile["profile"]
    assert bundle["meta"]["sources"][0]["shape"] == "cylinder"
    assert bundle["meta"]["titan2d_method"]["max_step_mass_residual_m3"] < 1e-4


@pytest.mark.parametrize("reference_profile", [False, True])
def test_pitman_le_worker_bundle_and_phase_budget(
    client: TestClient, uploaded: str, reference_profile: bool
) -> None:
    request = scenario(uploaded, model="pitman-le", t_end=2, output_every=1)
    assert client.post("/api/v1/scenarios/estimate", json=request).status_code == 422
    request["piles"][0]["solid_fraction"] = 0.7
    request["material"]["earth_pressure"] = "hydrostatic"
    if reference_profile:
        request["material"]["two_phase"] = {
            "reference_length_m": 4000,
            "reference_height_m": 100,
        }
    estimate = client.post("/api/v1/scenarios/estimate", json=request).json()
    assert estimate["phase_released_m3"]["solid"] / estimate[
        "released_m3"
    ] == pytest.approx(0.7)
    exported = client.post("/api/v1/scenarios/export", json=request)
    imported = client.post(
        "/api/v1/scenarios/import",
        files={"file": ("phase.yaml", exported.content, "application/x-yaml")},
    ).json()
    assert imported["ok"] and imported["scenario"]["model"] == "pitman-le"
    response = client.post("/api/v1/simulations", json=imported["scenario"])
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    job = wait_for(
        lambda: (
            (j := client.get(f"/api/v1/simulations/{job_id}").json())["status"]
            in ("completed", "failed")
            and j
        )
    )
    assert job["status"] == "completed", job.get("error")
    assert job["provenance"]["model"] == "pitman-le"
    assert job["provenance"]["terrain_geometry"]["method"] == (
        "native GIS Horn derivatives"
        if reference_profile
        else "resampled finite differences"
    )
    phases = job["progress"]["phase"]
    for name in ("solid", "fluid"):
        assert phases[f"{name}_volume_m3"] + phases[f"{name}_out_m3"] == pytest.approx(
            phases[f"{name}_released_m3"], rel=1e-6
        )
    bundle = client.get(f"/api/v1/simulations/{job_id}/result").json()
    assert bundle["meta"]["model"] == "pitman-le"
    assert set(bundle["phase_fields"]) == {
        "solid_depth",
        "fluid_depth",
        "solid_speed",
        "fluid_speed",
        "solid_fraction",
    }
    for name in (
        "max_solid_depth.tif",
        "max_fluid_speed.tif",
        "final_solid_fraction.tif",
    ):
        assert name in job["artifacts"]
        assert (
            client.get(f"/api/v1/simulations/{job_id}/files/{name}").status_code == 200
        )


@pytest.mark.parametrize(
    "field,value",
    [
        ("amr_buffer", 0),
        ("amr_regrid_every", 0),
        ("amr_gradient", 0),
        ("amr_coarsen_delay", 17),
    ],
)
def test_api_rejects_invalid_amr_controls(
    client: TestClient, field: str, value: object
) -> None:
    request = scenario("semeru", numerics={"amr": True, field: value})
    assert client.post("/api/v1/scenarios/estimate", json=request).status_code == 422


def test_unreadable_saved_run_does_not_break_the_list(
    client: TestClient, uploaded: str
) -> None:
    client.app.state.dispatcher.jobs.create(
        "oldrun", "old", uploaded, {"numerics": {"coulomb_reference": None}}, 1.0
    )
    client.app.state.dispatcher.jobs.request_cancel("oldrun")
    listed = client.get("/api/v1/simulations").json()["items"]
    old = next(j for j in listed if j["id"] == "oldrun")
    assert old["name"] == "old" and old["status"] == "cancelled"
    assert old["engine"] is None and old["dx"] is None
    response = client.get("/api/v1/simulations/oldrun")
    assert response.status_code == 422 and "incompatible version" in response.text
    assert client.delete("/api/v1/simulations/oldrun").status_code in (200, 204)


def test_run_of_the_removed_solver_opens_but_cannot_be_repeated(
    client: TestClient, uploaded: str
) -> None:
    saved = {
        "piles": [{}],
        "material": {"earth_pressure": "hydrostatic"},
        "numerics": {"engine": "titan3d", "precision": "float32", "cfl": 0.3},
    }
    jobs = client.app.state.dispatcher.jobs
    jobs.create("titan3drun", "titan3d run", uploaded, saved, 1.0)
    jobs.request_cancel("titan3drun")
    listed = {j["id"]: j for j in client.get("/api/v1/simulations").json()["items"]}
    assert listed["titan3drun"]["engine"] == "titan3d"
    response = client.post("/api/v1/simulations/titan3drun/duplicate")
    assert response.status_code == 422 and "cannot repeat" in response.text
    assert client.post("/api/v1/simulations", json=saved).status_code == 422
    client.delete("/api/v1/simulations/titan3drun")


def test_repeated_submission_returns_the_same_run(
    client: TestClient, uploaded: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    url, ref = "/api/v1/simulations", {"external_ref": "signals-1"}
    request = scenario(uploaded, name="Retry")
    first = client.post(url, json=request, params=ref)
    assert first.status_code == 202, first.text
    job_id = first.json()["id"]
    assert client.get(f"{url}/{job_id}").json()["external_ref"] == "signals-1"

    # A retry must work even when the server would now refuse the request.
    def refuse(*args: Any) -> None:
        raise AssertionError("A known request was validated again")

    with monkeypatch.context() as patch:
        patch.setattr(
            simulation_controller.SimulationController, "validate_domain", refuse
        )
        again = client.post(url, json=request, params=ref)
        assert again.status_code == 200 and again.json()["id"] == job_id

    other = client.post(url, json=request | {"t_end": 30.0}, params=ref)
    assert other.status_code == 409 and job_id in other.text
    duplicate = f"{url}/{job_id}/duplicate"
    assert client.post(duplicate, params=ref).status_code == 409
    ref2 = {"external_ref": "signals-2"}
    created = client.post(duplicate, params=ref2)
    repeated = client.post(duplicate, params=ref2)
    assert (created.status_code, repeated.status_code) == (202, 200)
    assert created.json()["id"] == repeated.json()["id"]
    for bad in ("", "a b", "a/b", "x" * 129):
        params = {"external_ref": bad}
        assert client.post(url, json=request, params=params).status_code == 422

    for run in (job_id, created.json()["id"]):
        client.post(f"{url}/{run}/cancel")
        wait_for(
            lambda run=run: (
                client.get(f"{url}/{run}").json()["status"] not in ("queued", "running")
            )
        )
        assert client.delete(f"{url}/{run}").status_code == 204
    freed = client.post(url, json=request, params=ref)
    assert freed.status_code == 202 and freed.json()["id"] != job_id
    client.post(f"{url}/{freed.json()['id']}/cancel")


def test_parallel_submissions_create_one_run(client: TestClient, uploaded: str) -> None:
    request = scenario(uploaded, name="Parallel")
    with ThreadPoolExecutor(8) as pool:
        answers = list(
            pool.map(
                lambda _: client.post(
                    "/api/v1/simulations",
                    json=request,
                    params={"external_ref": "parallel"},
                ),
                range(8),
            )
        )
    assert sorted(r.status_code for r in answers) == [200] * 7 + [202]
    ids = {r.json()["id"] for r in answers}
    assert len(ids) == 1
    client.post(f"/api/v1/simulations/{ids.pop()}/cancel")


def test_grid_limit(
    client: TestClient, uploaded: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = client.app.state.settings
    limits = client.get("/api/v1/capabilities").json()["limits"]
    assert limits == {
        "max_cells": 5_000_000,
        "max_lahar_cells": 25_000_000,
        "max_run_hours": 6,
    }
    request = scenario(uploaded)  # 60 x 60 cells
    preflight = "/api/v1/scenarios/estimate?preflight=true"
    monkeypatch.setattr(settings, "max_cells", 3600)
    assert client.post(preflight, json=request).status_code == 200
    created = client.post("/api/v1/simulations", json=request).json()["id"]
    client.post(f"/api/v1/simulations/{created}/cancel")
    monkeypatch.setattr(settings, "max_cells", 3599)
    native = request | {"numerics": {"engine": "titan2d", "dx": 100.0}}
    for response in (
        client.post(preflight, json=request),
        client.post(preflight, json=native),
        client.post("/api/v1/simulations", json=request),
        client.post(f"/api/v1/simulations/{created}/duplicate"),
    ):
        assert response.status_code == 422
        assert "3,600 cells; this server allows 3,599" in response.text


def test_list_pages_and_filters(client: TestClient, completed: str) -> None:
    dem_id = client.get(f"/api/v1/simulations/{completed}").json()["dem_id"]
    jobs = client.app.state.dispatcher.jobs
    url = "/api/v1/simulations"
    before = client.get(url).json()["total"]
    for k in range(5):
        jobs.create(f"page{k}", f"Page {k}", dem_id, {}, 1.0, external_ref=f"page-{k}")
        jobs.request_cancel(f"page{k}")
    whole = client.get(url, params={"limit": 200}).json()
    assert whole["total"] == before + 5 == len(whole["items"])
    ids = [j["id"] for j in whole["items"]]
    assert ids[:5] == [f"page{k}" for k in (4, 3, 2, 1, 0)]
    paged = []
    for offset in range(0, whole["total"], 2):
        page = client.get(url, params={"limit": 2, "offset": offset}).json()
        assert page["total"] == whole["total"] and page["offset"] == offset
        paged += [j["id"] for j in page["items"]]
    assert paged == ids

    found = client.get(url, params={"external_ref": "page-3"}).json()
    assert [j["id"] for j in found["items"]] == ["page3"] and found["total"] == 1
    assert client.get(url, params={"external_ref": "none"}).json()["items"] == []
    done = client.get(url, params={"status": "completed"}).json()
    assert completed in {j["id"] for j in done["items"]}
    both = client.get(url, params={"status": ["completed", "cancelled"]}).json()
    assert both["total"] > done["total"]
    assert {j["status"] for j in both["items"]} == {"completed", "cancelled"}

    run = next(j for j in done["items"] if j["id"] == completed)
    assert run["grid_shape"] == [60, 60] and run["dx"] == 100.0
    assert run["engine"] == "titan2d-method" and run["model"] == "single-phase"
    assert not {"scenario", "provenance", "artifacts"} & set(run)
    for bad in ({"limit": 0}, {"limit": 201}, {"offset": -1}, {"status": "done"}):
        assert client.get(url, params=bad).status_code == 422
    for k in range(5):
        client.delete(f"{url}/page{k}")


def decoded(bundle: dict[str, Any], name: str) -> np.ndarray:
    raw = np.frombuffer(zlib.decompress(base64.b64decode(bundle[name])), np.uint8)
    values = raw.reshape(-1, bundle["meta"]["ny"], bundle["meta"]["nx"]) / 255
    return (
        values**2 * bundle["meta"]["hmax"]
        if name != "speed"
        else values * bundle["meta"]["vmax"]
    )


def test_frame_map_matches_the_result(client: TestClient, completed: str) -> None:
    url = f"/api/v1/simulations/{completed}"
    result = client.get(f"{url}/result").json()
    for k in range(5):
        response = client.get(f"{url}/frames/{k}/map")
        assert response.headers["cache-control"].startswith("private")
        one = response.json()
        assert set(one) == set(result)
        assert one["terrain"] == result["terrain"]
        assert one["stats"] == [result["stats"][k]]
        meta = one["meta"]
        assert meta["nframes"] == 1 and meta["frame"] == k and meta["t"] == k * 5.0
        assert meta["partial"] is True and "partial" not in result["meta"]
        for name, top in (("depth", "hmax"), ("speed", "vmax")):
            step = 2 * result["meta"][top] / 255
            whole = decoded(result, name)[k]
            assert np.allclose(decoded(one, name)[0], whole, atol=step)
    missing = client.get(f"{url}/frames/5/map")
    assert missing.status_code == 404 and "has 5 so far" in missing.text
    assert client.get(f"{url}/frames/-1/map").status_code == 422
    assert client.get("/api/v1/simulations/nope/frames/0/map").status_code == 404


@pytest.mark.parametrize("model", ["single-phase", "pitman-le"])
def test_frame_map_of_a_running_and_a_cancelled_run(
    client: TestClient, uploaded: str, model: str
) -> None:
    request = scenario(uploaded, name="Long", model=model, t_end=3000.0)
    if model == "pitman-le":
        request["output_every"] = 2.0
        request["piles"][0]["solid_fraction"] = 0.7
        request["material"]["two_phase"] = {
            "reference_length_m": 4000,
            "reference_height_m": 100,
        }
    created = client.post("/api/v1/simulations", json=request)
    assert created.status_code == 202, created.text
    url = f"/api/v1/simulations/{created.json()['id']}"
    running = wait_for(
        lambda: (j := client.get(url).json())["progress"]["frames"] >= 2 and j
    )
    # The two-phase solver may stop early by itself; its maps must stay available.
    ends = ("cancelled",) if model == "single-phase" else ("cancelled", "failed")
    assert running["status"] in ("running", *ends[1:])
    assert client.get(f"{url}/result").status_code == 409
    live = client.get(f"{url}/frames/1/map")
    assert live.status_code == 200, live.text
    client.post(f"{url}/cancel")
    ended = wait_for(
        lambda: (j := client.get(url).json())["status"] != "running" and j
    )
    assert ended["status"] in ends
    assert client.get(f"{url}/frames/1/map").json() == live.json()
    last = ended["progress"]["frames"] - 1
    assert client.get(f"{url}/frames/{last}/map").status_code == 200
    phases = {"solid_depth", "fluid_depth", "solid_speed", "fluid_speed"}
    phases |= {"solid_fraction"}
    assert set(live.json().get("phase_fields", {})) == (
        phases if model == "pitman-le" else set()
    )
    client.app.state.simulations.run_dir(ended["id"]).joinpath("grid.npz").unlink()
    old = client.get(f"{url}/frames/1/map")
    assert old.status_code == 404 and "earlier version" in old.text
    client.delete(url)


def test_unknown_dem(client: TestClient) -> None:
    assert client.post("/api/v1/simulations", json=scenario("nope")).status_code == 404


@pytest.fixture(scope="module")
def completed(client: TestClient, uploaded: str) -> str:
    r = client.post("/api/v1/simulations", json=scenario(uploaded))
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    job = wait_for(
        lambda: (
            (j := client.get(f"/api/v1/simulations/{job_id}").json())["status"]
            in ("completed", "failed", "interrupted")
            and j
        )
    )
    assert job["status"] == "completed", job.get("error")
    return job_id


def test_simulation_completes_with_progress_and_provenance(
    client: TestClient, completed: str
) -> None:
    job = client.get(f"/api/v1/simulations/{completed}").json()
    p = job["progress"]
    assert p["fraction"] == 1.0 and p["frames"] == 5 and p["steps"] > 0
    assert job["grid"]["nx"] == 60 and job["grid"]["crs"] == "EPSG:32749"
    prov = job["provenance"]
    assert prov["backend"] == "numpy" and len(prov["dem_sha256"]) == 64
    assert {"max_depth.tif", "inundation.geojson", "scenario.yaml"} <= set(
        job["artifacts"]
    )
    frames = client.get(f"/api/v1/simulations/{completed}/frames").json()
    assert [f["t"] for f in frames] == [0.0, 5.0, 10.0, 15.0, 20.0]
    assert any(
        j["id"] == completed for j in client.get("/api/v1/simulations").json()["items"]
    )


def test_every_listed_artifact_can_be_downloaded() -> None:
    assert set(get_args(simulations.Artifact)) == set(simulation_controller.ARTIFACTS)


def test_result_bundle_and_downloads(client: TestClient, completed: str) -> None:
    b = client.get(f"/api/v1/simulations/{completed}/result").json()
    assert b["meta"]["nframes"] == 5 and b["meta"]["crs"] == "EPSG:32749"
    assert b["meta"]["sources"][0]["kind"] == "pile"
    small = client.get(
        f"/api/v1/simulations/{completed}/result", params={"max_cells": 128}
    ).json()
    assert small["meta"]["nx"] == 60  # grid already smaller than the limit

    tif = client.get(f"/api/v1/simulations/{completed}/files/max_depth.tif")
    assert tif.status_code == 200
    with rasterio.open(io.BytesIO(tif.content)) as src:
        assert src.crs.to_string() == "EPSG:32749"
        assert float(np.nanmax(src.read(1))) > 1.0
    gj = client.get(f"/api/v1/simulations/{completed}/files/inundation.geojson").json()
    assert gj["features"] and gj["properties"]["area_km2"] > 0
    lon, lat = gj["features"][0]["geometry"]["coordinates"][0][0]
    assert 112.8 < lon < 113.0 and -8.2 < lat < -8.0
    kml = client.get(f"/api/v1/simulations/{completed}/files/inundation.kml").text
    assert "<Polygon>" in kml
    yml = client.get(f"/api/v1/simulations/{completed}/files/scenario.yaml").text
    assert "API test" in yml
    assert (
        client.get(f"/api/v1/simulations/{completed}/files/secret.txt").status_code
        == 422
    )


def test_duplicate_cancel_and_delete(
    client: TestClient, completed: str, uploaded: str
) -> None:
    r = client.post(f"/api/v1/simulations/{completed}/duplicate")
    assert r.status_code == 202
    dup = r.json()["id"]
    assert client.get(f"/api/v1/simulations/{dup}").json()["parent_job_id"] == completed
    client.post(f"/api/v1/simulations/{dup}/cancel")
    final = wait_for(
        lambda: (
            (j := client.get(f"/api/v1/simulations/{dup}").json())["status"]
            in ("cancelled", "completed")
            and j
        )
    )
    assert final["status"] in ("cancelled", "completed")
    assert client.get(f"/api/v1/simulations/{dup}/result").status_code in (200, 409)
    assert client.delete(f"/api/v1/dems/{uploaded}").status_code == 409
    assert client.delete(f"/api/v1/simulations/{dup}").status_code == 204
    assert client.get(f"/api/v1/simulations/{dup}").status_code == 404


def test_basic_auth() -> None:
    settings = make_settings(
        "auth", basic_auth_user="pvmbg", basic_auth_password="s3cret"
    )
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/v1/health").status_code == 200
        assert c.get("/api/v1/dems").status_code == 401
        assert c.get("/api/v1/dems", auth=("pvmbg", "wrong")).status_code == 401
        assert c.get("/api/v1/dems", auth=("pvmbg", "s3cret")).status_code == 200
        challenges = c.get("/api/v1/dems").headers.get_list("www-authenticate")
        assert any(v.startswith("Basic") for v in challenges)


def test_native_preflight_blocks_unavailable_runtime(client, uploaded, monkeypatch):
    monkeypatch.setattr(
        simulation_controller,
        "native_runtime_problem",
        lambda *args, **kwargs: "Native runtime unavailable: start Docker",
    )
    request = scenario(uploaded, numerics={"dx": 100, "engine": "titan2d"})
    # Cost estimates remain available to API clients; the UI opts into preflight.
    assert client.post("/api/v1/scenarios/estimate", json=request).status_code == 200
    response = client.post("/api/v1/scenarios/estimate?preflight=true", json=request)
    assert response.status_code == 422
    assert "start Docker" in response.text
    response = client.post("/api/v1/simulations", json=request)
    assert response.status_code == 422
    assert "start Docker" in response.text
