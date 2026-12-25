"""Lahars through the API and the command line, on a server without any Titan3D run."""

import gzip
import json
import zlib
import base64
from typing import Any, get_args
from pathlib import Path
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from titan3d.cli import main
from tests.test_api import wait_for, make_settings
from titan3d.api.main import create_app
from titan3d.api.routes import lahars
from titan3d.api.workers import lahar_preview
from tests.test_lahar_run import AREA, COLIMA, request
from tests.test_lahar_points import wkb, geom, package
from titan3d.api.controllers import lahar_controller
from titan3d.api.schemas.lahar import LaharRequest
from titan3d.api.schemas.scenario_yaml import lahar_to_yaml
from titan3d.api.controllers.lahar_controller import LaharController


API = "/api/v1/lahars"
WIDE = {"energy_cone": None, "points": []}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(create_app(make_settings("lahars", app_env="local"))) as c:
        yield c


@pytest.fixture(scope="module")
def dem(client: TestClient) -> str:
    files = [("files", ("colima.tif", COLIMA.read_bytes(), "image/tiff"))]
    dem_id = client.post("/api/v1/dems", files=files).json()["id"]
    wait_for(lambda: client.get(f"/api/v1/dems/{dem_id}").json()["status"] == "ready")
    return dem_id


def body(dem_id: str, **changes: Any) -> dict[str, Any]:
    return request(dem_id=dem_id).model_dump(mode="json") | changes


def finished(client: TestClient, job_id: str) -> dict[str, Any]:
    def done() -> dict[str, Any] | None:
        run = client.get(f"{API}/{job_id}").json()
        return run if run["status"] not in ("queued", "running") else None

    return wait_for(done)


@pytest.fixture(scope="module")
def run(client: TestClient, dem: str) -> dict[str, Any]:
    r = client.post(API, json=body(dem))
    assert r.status_code == 202, r.text
    created = r.json()
    assert (created["dx"], created["grid_shape"]) == (5, [560, 560])
    assert created["estimated_cells"] == 560**2
    return finished(client, created["id"])


def cached(client: TestClient) -> list[Path]:
    folder = client.app.state.settings.dems_dir
    return sorted(folder.glob(f"*/{lahar_preview.CHANNEL_CACHE}"))


def test_run_to_the_files(client: TestClient, run: dict[str, Any]) -> None:
    assert (run["status"], run["error"]) == ("completed", None)
    assert run["progress"]["fraction"] == 1
    assert run["grid"]["dx"] == 5 and "LaharZ 2.1.4" in run["provenance"]["method"]
    assert run["request"]["energy_cone"]["hl"] == 0.6
    # Every name in the route, the controller and the run is the same.
    names = list(LaharController.artifacts)
    assert names == list(get_args(lahars.LaharArtifact))
    names = [n for n in names if not n.startswith("probability")]
    assert names == run["artifacts"]
    for name in names:
        r = client.get(f"{API}/{run['id']}/files/{name}")
        assert r.status_code == 200 and r.content
        assert r.headers["content-type"].startswith(LaharController.artifacts[name])
    assert client.get(f"{API}/{run['id']}/files/max_depth.tif").status_code == 422
    result = client.get(f"{API}/{run['id']}/result", params={"max_cells": 140}).json()
    assert result["meta"]["nx"] == 140
    assert len(result["flows"]) == len(result["meta"]["flows"]) > 20


def test_points_from_a_file(client: TestClient) -> None:
    url = f"{API}/points"
    file = {"file": ("p.csv", b"name,lon,lat\nA,-103.62,19.51\n", "text/csv")}
    r = client.post(url, files=file)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "points": [{"name": "A", "lon": -103.62, "lat": 19.51}],
        "needs": None, "layer": None, "layers": [], "skipped": 0,
    }  # fmt: skip
    utm = {"file": ("p.csv", b"x,y\n644000,2158000\n", "text/csv")}
    asked = client.post(url, files=utm).json()
    assert (asked["points"], asked["needs"]) == ([], "epsg")
    known = client.post(url, files=utm, data={"epsg": 32613}).json()
    assert known["needs"] is None and known["points"][0]["name"] == "Point 1"
    row = [("A", geom(wkb(-103.62, 19.51)))]
    two = package({"a": ("POINT", 4326, row), "b": ("POINT", 4326, row * 2)})
    gpkg = {"file": ("p.gpkg", two)}
    asked = client.post(url, files=gpkg).json()
    assert (asked["points"], asked["needs"]) == ([], "layer")
    assert asked["layers"] == [{"name": "a", "features": 1}, {"name": "b", "features": 2}]  # fmt: skip
    chosen = client.post(url, files=gpkg, data={"layer": "b"}).json()
    assert [p["name"] for p in chosen["points"]] == ["A", "A 2"]
    r = client.post(url, files={"file": ("p.csv", b"a,b\n1,2")})
    assert r.status_code == 422 and "name the columns" in r.json()["detail"]
    r = client.post(url, files={"file": ("p.csv", bytes(10 * 2**20 + 1))})
    assert r.status_code == 413


def test_settings_as_yaml(client: TestClient) -> None:
    settings = body("dem-elsewhere", name="Lahar 火山", uncertainty={"samples": 50})
    r = client.post(f"{API}/export", json=settings)
    assert r.status_code == 200, r.text
    assert 'filename="Lahar___.yaml"' in r.headers["content-disposition"]

    def load(data: bytes) -> dict[str, Any]:
        r = client.post(f"{API}/import", files={"file": ("lahar.yaml", data)})
        assert r.status_code == 200, r.text
        return r.json()

    # the terrain is not on this server, and the settings still come back
    out = load(r.content)
    assert (out["ok"], out["errors"]) == (True, [])
    want = LaharRequest.model_validate(settings).model_dump(mode="json")
    assert out["lahar"] == want
    out = load(r.content.replace(b"stream_threshold: 1000", b"stream_threshold: 0"))
    assert (out["ok"], out["lahar"]) == (False, None)
    assert [e["loc"] for e in out["errors"]] == ["stream_threshold"]
    for data, problem in ((b"a: [", "not valid YAML"), (b"- 1", "mapping"), (b"[" * 9000, "YAML"), (b"piles: []", "simulation")):  # fmt: skip
        (error,) = load(data)["errors"]
        assert error["loc"] == "(file)" and problem in error["msg"]
    r = client.post(f"{API}/import", files={"file": ("l.yaml", b"\xff")})
    assert r.status_code == 400


def test_cross_section(client: TestClient, run: dict[str, Any]) -> None:
    url = f"{API}/{run['id']}/section"
    meta = client.get(f"{API}/{run['id']}/result").json()["meta"]
    assert meta["sections"] is True
    flow = max(meta["flows"], key=lambda f: f["length_km"])
    ask = {"point": flow["point"], "distance_km": 0}
    first = client.get(url, params=ask).json()
    start = next(p for p in meta["points"] if p["name"] == flow["point"])
    assert (first["x"], first["y"], first["distance_km"]) == (start["x"], start["y"], 0)
    assert first["moved_m"] is None and flow["point"] in first["points"]
    assert first["length_km"] == pytest.approx(flow["length_km"], abs=0.01)
    assert [n["across"] for n in first["lines"]] == [True, False, False]
    levels = first["lines"][0]["levels"]
    assert [v["volume_m3"] for v in levels] == [1e3, 1e4]
    longest = [1e3, 1e4].index(flow["volume_m3"])  # not always the largest volume
    assert levels[longest]["limit_m2"] == flow["section_limit_m2"]
    # a place far down the channel leads to the same cell as its distance
    last = client.get(url, params=ask | {"distance_km": 1e6}).json()
    assert last["distance_km"] == last["length_km"]
    place = {"lon": last["lon"], "lat": last["lat"]}
    near = client.get(url, params=place).json()
    assert (near["x"], near["y"], near["moved_m"]) == (last["x"], last["y"], 0)
    for bad in (
        {},
        {"lon": 1},
        {"distance_km": 1},
        place | ask,
        place | {"point": "?"},
    ):
        assert client.get(url, params=bad).status_code == 422, bad
    kept = client.app.state.settings.runs_dir / run["id"] / "channels.npz"
    kept.rename(kept.with_suffix(".old"))
    r = client.get(url, params=ask)
    kept.with_suffix(".old").rename(kept)
    assert r.status_code == 409 and "Run it again" in r.json()["detail"]
    assert client.get(f"{API}/none/section", params=ask).status_code == 404


def test_kinds_do_not_mix(client: TestClient, run: dict[str, Any]) -> None:
    lahar, sims = run["id"], "/api/v1/simulations"
    page = client.get(API).json()
    assert page["total"] == 1 and page["items"][0]["id"] == lahar
    item = page["items"][0]
    assert (item["flow_type"], item["volumes_m3"]) == ("lahar", [1e3, 1e4])
    assert (item["dx"], item["grid_shape"]) == (5, [560, 560])
    assert client.get(API, params={"status": "failed"}).json()["items"] == []
    assert client.get(sims).json()["total"] == 0
    for method, path in (
        ("GET", ""), ("GET", "/frames"), ("GET", "/frames/0/map"), ("GET", "/result"),
        ("GET", "/files/run.log"), ("POST", "/cancel"), ("POST", "/duplicate"),
        ("DELETE", ""),
    ):  # fmt: skip
        r = client.request(method, f"{sims}/{lahar}{path}")
        assert r.status_code == 404, path
        assert r.json()["detail"] == f"Simulation '{lahar}' not found."
    jobs = client.app.state.dispatcher.jobs
    jobs.create("flowjob", "Flow", run["dem_id"], {}, 1.0)
    jobs.request_cancel("flowjob")
    for method, path in (
        ("GET", ""), ("GET", "/result"), ("GET", "/files/run.log"),
        ("POST", "/cancel"), ("POST", "/duplicate"), ("DELETE", ""),
    ):  # fmt: skip
        assert client.request(method, f"{API}/flowjob{path}").status_code == 404, path
    assert client.get(API).json()["total"] == 1
    jobs.delete("flowjob")


def test_repeated_submission_returns_the_same_lahar(
    client: TestClient, dem: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref, data = {"external_ref": "signals-1"}, body(dem, name="Retry")
    first = client.post(API, json=data, params=ref)
    assert first.status_code == 202, first.text
    job_id = first.json()["id"]
    assert client.get(f"{API}/{job_id}").json()["external_ref"] == "signals-1"
    page = client.get(API, params=ref).json()
    assert [(i["id"], i["external_ref"]) for i in page["items"]] == [
        (job_id, "signals-1")
    ]
    assert client.get(API, params={"external_ref": "none"}).json()["total"] == 0

    # A retry must work even when the server would now refuse the request.
    with monkeypatch.context() as patch:
        patch.setattr(client.app.state.settings, "max_lahar_cells", 1)
        again = client.post(API, json=data, params=ref)
        assert again.status_code == 200, again.text
        same = ("id", "dx", "grid_shape", "estimated_cells")
        assert [again.json()[k] for k in same] == [first.json()[k] for k in same]
        assert client.post(API, json=data).status_code == 422

    other = client.post(API, json=data | {"volumes_m3": [2000.0]}, params=ref)
    assert other.status_code == 409 and f"lahar '{job_id}'" in other.text
    duplicate = f"{API}/{job_id}/duplicate"
    assert client.post(duplicate, params=ref).status_code == 409
    ref2 = {"external_ref": "signals-2"}
    created = client.post(duplicate, params=ref2)
    repeated = client.post(duplicate, params=ref2)
    assert (created.status_code, repeated.status_code) == (202, 200)
    assert created.json()["id"] == repeated.json()["id"]
    for bad in ("", "a b", "a/b", "x" * 129):
        params = {"external_ref": bad}
        assert client.post(API, json=data, params=params).status_code == 422

    for lahar in (job_id, created.json()["id"]):
        finished(client, lahar)
        assert client.delete(f"{API}/{lahar}").status_code == 204
    freed = client.post(API, json=data, params=ref)
    assert freed.status_code == 202 and freed.json()["id"] != job_id
    finished(client, freed.json()["id"])
    client.delete(f"{API}/{freed.json()['id']}")


def test_repeats_a_request_that_an_older_version_saved(
    client: TestClient, dem: str
) -> None:
    ref, data = {"external_ref": "from-1.2.1"}, body(dem, name="Older")
    saved = {k: v for k, v in data.items() if k != "uncertainty"}
    jobs = client.app.state.dispatcher.jobs
    jobs.create(
        "older", "Older", dem, saved, 1.0, external_ref="from-1.2.1", kind="lahar"
    )
    jobs.request_cancel("older")
    for sent in (saved, data):
        again = client.post(API, json=sent, params=ref)
        assert (again.status_code, again.json()["id"]) == (200, "older"), again.text
    other = client.post(API, json=data | {"uncertainty": {}}, params=ref)
    assert other.status_code == 409
    jobs.delete("older")
    jobs.create(
        "gone", "Gone", dem, {"gone": 1}, 1.0, external_ref="from-1.2.1", kind="lahar"
    )
    jobs.request_cancel("gone")
    assert client.post(API, json=data, params=ref).status_code == 409
    jobs.delete("gone")


def test_chance_files_through_the_api(client: TestClient, dem: str) -> None:
    created = client.post(API, json=body(dem, uncertainty={"samples": 50}))
    lahar = finished(client, created.json()["id"])
    assert lahar["status"] == "completed", lahar["error"]
    assert lahar["artifacts"] == list(LaharController.artifacts)
    for name in ("probability.tif", "probability.geojson"):
        r = client.get(f"{API}/{lahar['id']}/files/{name}")
        assert r.status_code == 200 and r.content
    client.delete(f"{API}/{lahar['id']}")


def test_reference_serves_one_job_of_either_kind(client: TestClient, dem: str) -> None:
    ref = {"external_ref": "shared"}
    jobs = client.app.state.dispatcher.jobs
    jobs.create("flowref", "Flow", dem, {}, 1.0, external_ref="shared")
    jobs.request_cancel("flowref")
    r = client.post(API, json=body(dem), params=ref)
    assert r.status_code == 409 and "simulation 'flowref'" in r.text
    assert client.get(API, params=ref).json()["total"] == 0
    jobs.delete("flowref")


def test_parallel_submissions_create_one_lahar(client: TestClient, dem: str) -> None:
    settings, data = client.app.state.settings, body(dem, name="Parallel")
    with ThreadPoolExecutor(8) as pool:
        answers = list(
            pool.map(
                lambda _: client.post(
                    API, json=data, params={"external_ref": "parallel"}
                ),
                range(8),
            )
        )
    assert sorted(r.status_code for r in answers) == [200] * 7 + [202]
    ids = {r.json()["id"] for r in answers}
    assert len(ids) == 1
    job_id = ids.pop()
    finished(client, job_id)
    known = {i["id"] for i in client.get(API).json()["items"]}
    assert {p.name for p in settings.runs_dir.iterdir()} <= known
    client.delete(f"{API}/{job_id}")


def test_duplicate_cancel_and_delete(client: TestClient, run: dict[str, Any]) -> None:
    copy = client.post(f"{API}/{run['id']}/duplicate")
    assert copy.status_code == 202
    again = finished(client, copy.json()["id"])
    assert again["parent_job_id"] == run["id"] and again["request"] == run["request"]
    cancelled = client.post(f"{API}/{again['id']}/cancel").json()
    assert cancelled["status"] == "completed"  # a finished lahar stays as it is
    r = client.delete(f"/api/v1/dems/{run['dem_id']}")
    assert r.status_code == 409 and "lahars use this DEM" in r.json()["detail"]
    folder = client.app.state.settings.runs_dir / again["id"]
    assert folder.exists()
    assert client.delete(f"{API}/{again['id']}").status_code == 204
    assert not folder.exists()
    assert client.get(f"{API}/{again['id']}").status_code == 404


def test_result_waits_until_completed(client: TestClient, run: dict[str, Any]) -> None:
    bad = client.post(API, json=run["request"] | {"stream_threshold": 9_000_000})
    failed = finished(client, bad.json()["id"])
    assert failed["status"] == "failed" and "No stream leaves" in failed["error"]
    r = client.get(f"{API}/{failed['id']}/result")
    assert r.status_code == 409 and r.json()["detail"].startswith("Lahar is failed")
    client.delete(f"{API}/{failed['id']}")


def test_an_unreadable_lahar_stays_in_the_list(client: TestClient, dem: str) -> None:
    jobs = client.app.state.dispatcher.jobs
    jobs.create("oldlahar", "Old", dem, {"gone": 1}, 1.0, kind="lahar")
    jobs.request_cancel("oldlahar")
    items = {i["id"]: i for i in client.get(API).json()["items"]}
    assert items["oldlahar"]["volumes_m3"] is None
    assert client.get(f"{API}/oldlahar").status_code == 422
    assert client.delete(f"{API}/oldlahar").status_code == 204


@pytest.mark.parametrize(
    ("changes", "text"),
    [
        (WIDE, "at least one starting point"),
        ({"points": [{"name": "Far", "lon": 1.0, "lat": 1.0}]}, "'Far' at"),
        ({"domain": AREA | {"west_km": 20}}, "no elevation data"),
    ],
)
def test_refused(client: TestClient, dem: str, changes: dict, text: str) -> None:
    r = client.post(API, json=body(dem, **changes))
    assert r.status_code == 422 and text in r.text


def test_lahars_have_their_own_grid_limit(
    client: TestClient, dem: str, monkeypatch
) -> None:
    limits = client.get("/api/v1/capabilities").json()["limits"]
    assert (limits["max_cells"], limits["max_lahar_cells"]) == (5_000_000, 25_000_000)
    settings = client.app.state.settings
    monkeypatch.setattr(settings, "max_lahar_cells", 300_000)
    for path in (API, f"{API}/preview"):
        r = client.post(path, json=body(dem))
        assert r.status_code == 422
        assert "313,600 cells of 5 m" in r.json()["detail"]
    assert client.post(f"{API}/preview", json=body(dem, dx=10)).status_code == 200
    assert client.post(API, json=body("nowhere")).status_code == 404


# --------------------------------------------------------------- preview
def preview(client: TestClient, settings: dict[str, Any]) -> dict[str, Any]:
    r = client.post(f"{API}/preview", json=settings, params={"max_cells": 1600})
    assert r.status_code == 200, r.text
    return r.json()


def test_preview_shows_what_the_run_uses(
    client: TestClient, run: dict[str, Any], monkeypatch
) -> None:
    client.post("/api/v1/system/caches/clear")
    first = preview(client, run["request"])
    (path,) = cached(client)
    summary = client.get(f"{API}/{run['id']}/files/summary.json").json()
    meta = first["meta"]
    assert meta["points"] == summary["points"]
    assert meta["energy_cone"] == summary["energy_cone"]
    assert meta["grid"] == run["grid"] and meta["problem"] is None
    assert meta["stream_threshold_km2"] == 0.025
    result = client.get(f"{API}/{run['id']}/result", params={"max_cells": 1600}).json()
    for part in ("terrain", "streams", "proximal"):
        assert first[part] == result[part]

    # The second one reads the streams and gives the same answer, for any threshold.
    def search(*_: Any) -> None:
        raise AssertionError("searched again")

    with monkeypatch.context() as m:
        m.setattr(lahar_preview, "find_channels", search)
        assert preview(client, run["request"]) == first
        fewer = preview(client, run["request"] | {"stream_threshold": 5000})
        assert 0 < len(fewer["meta"]["points"]) < len(meta["points"])
        none = preview(client, run["request"] | {"stream_threshold": 9_000_000})
    assert none["meta"]["points"] == []
    assert none["meta"]["problem"].startswith("No stream leaves")

    # Damage costs only time.
    path.write_bytes(b"broken")
    assert preview(client, run["request"]) == first
    before = client.get("/api/v1/system", params={"refresh": True}).json()["storage"]
    assert next(s for s in before if s["key"] == "caches")["files"] >= 1
    client.post("/api/v1/system/caches/clear")
    assert cached(client) == []


def test_preview_without_points_shows_the_streams(client: TestClient, dem: str) -> None:
    data = preview(client, body(dem, **WIDE))
    assert (data["meta"]["points"], data["meta"]["energy_cone"]) == ([], None)
    assert data["meta"]["problem"] is None and data["proximal"] is None
    streams = np.frombuffer(zlib.decompress(base64.b64decode(data["streams"])), "u1")
    assert 0 < streams.sum() < streams.size / 10
    nowhere = body(dem, **WIDE) | {"domain": {}}
    r = client.post(f"{API}/preview", json=nowhere)
    assert r.status_code == 422 and "domain.center_lon" in r.text


def test_only_the_last_areas_are_kept(client: TestClient, dem: str) -> None:
    client.post("/api/v1/system/caches/clear")
    for dx in (20, 25, 30, 35):
        preview(client, body(dem, dx=dx))
    assert len(cached(client)) == lahar_preview.KEEP == 3
    client.post("/api/v1/system/caches/clear")


def test_one_preview_at_a_time(client: TestClient, dem: str, monkeypatch) -> None:
    monkeypatch.setattr(lahar_controller, "PREVIEW_WAIT_S", 0.05)
    with client.app.state.lahars._previewing:
        r = client.post(f"{API}/preview", json=body(dem, dx=20))
    assert r.status_code == 503 and "Another preview" in r.json()["detail"]
    wet = body(dem, dx=20, sea_level_m=9000)
    wet |= {"points": [{"name": "A", "lon": wet["energy_cone"]["lon"], "lat": wet["energy_cone"]["lat"]}]}  # fmt: skip
    r = client.post(f"{API}/preview", json=wet)
    assert r.status_code == 422 and "lies in the sea" in r.json()["detail"]
    preview(client, body(dem, dx=20))  # an error frees the place


# ---------------------------------------------------------- command line
def test_command_line(out_path) -> None:
    folder = out_path("lahar_cli")
    folder.mkdir(exist_ok=True)
    config = folder / "in.yaml"
    config.write_text(lahar_to_yaml(request(dx=10)), encoding="utf-8")
    assert "lahar run --config this-file.yaml --dem PATH" in config.read_text("utf-8")
    args = ["lahar", "run", "-c", str(config), "--dem", str(COLIMA), "-o", str(folder)]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 0, result.output
    assert "100%" not in result.output and " 90%" in result.output
    summary = json.loads((folder / "summary.json").read_text("utf-8"))
    assert summary["grid"]["dx"] == 10 and summary["flows"]
    with gzip.open(folder / "bundle_640.json.gz") as f:
        assert json.load(f)["meta"]["title"] == "Colima <test>"

    config.write_text(lahar_to_yaml(request(stream_threshold=9_000_000)), "utf-8")
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 1 and "Error: No stream leaves" in result.output
    config.write_text("volumes_m3: []", "utf-8")
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 1 and "volumes_m3" in result.output
