"""System health endpoint: snapshot shape, caching, regenerable cache clearing."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from titan3d.core import cpu
from tests.test_api import make_settings
from titan3d.api.main import create_app
from titan3d.api.controllers import system_controller


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(create_app(make_settings("system"))) as c:
        yield c


def test_snapshot_shape(client: TestClient) -> None:
    r = client.get("/api/v1/system")
    assert r.status_code == 200
    s = r.json()
    assert s["condition"] in ("normal", "warning", "critical")
    assert [x["key"] for x in s["resources"]] == ["disk", "memory", "cpu"]
    for res in s["resources"]:
        assert 0.0 <= res["fraction"] <= 1.0
        assert res["thresholds"]["warning"] < res["thresholds"]["critical"]
    keys = {sv["key"] for sv in s["services"]}
    assert {"sqlite", "queue", "numba", "dems", "native_titan2d"} <= keys
    sqlite = next(sv for sv in s["services"] if sv["key"] == "sqlite")
    rows = s["titan2d"]
    assert [r["key"] for r in rows] == ["docker", "engine", "image", "toolchain"]
    native = next(sv for sv in s["services"] if sv["key"] == "native_titan2d")
    assert (native["status"] == "normal") == all(r["ok"] for r in rows)
    assert sqlite["response_ms"] is not None and sqlite["status"] == "normal"
    assert {st["key"] for st in s["storage"]} == {
        "runs",
        "dems",
        "caches",
        "database",
        "logs",
        "backups",
    }
    assert s["output_dir"] == s["data_dir"]
    assert s["cache_seconds"] == 300


def test_reading_is_reused_until_refresh(client: TestClient) -> None:
    a = client.get("/api/v1/system").json()["measured_at"]
    b = client.get("/api/v1/system").json()["measured_at"]
    assert a == b
    assert client.get("/api/v1/system", params={"refresh": True}).status_code == 200


def test_clear_caches_removes_only_regenerable_files(client: TestClient) -> None:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    run = settings.runs_dir / "fake-run"
    dem = settings.dems_dir / "fake-dem"
    run.mkdir(parents=True, exist_ok=True)
    dem.mkdir(parents=True, exist_ok=True)
    (run / "bundle_640.json.gz").write_bytes(b"x" * 1000)
    (run / "max_depth.tif").write_bytes(b"keep")
    (dem / "preview_512.json.gz").write_bytes(b"y" * 500)
    (dem / "mosaic.tif").write_bytes(b"keep")
    out = client.post("/api/v1/system/caches/clear").json()
    assert out["files"] >= 2 and out["bytes"] >= 1500
    assert not (run / "bundle_640.json.gz").exists()
    assert not (dem / "preview_512.json.gz").exists()
    assert (run / "max_depth.tif").exists() and (dem / "mosaic.tif").exists()


@pytest.mark.parametrize("problem", [None, "Docker is not running"])
def test_capabilities(client: TestClient, monkeypatch, problem) -> None:
    monkeypatch.setattr(cpu, "cpu_total", lambda: 20)
    monkeypatch.setattr(system_controller, "cpu_total", lambda: 20)
    monkeypatch.setattr(system_controller, "native_runtime_problem", lambda _: problem)
    out = client.get("/api/v1/capabilities").json()
    assert out["cpu"] == {"total": 20, "limit": 18, "default": 18}
    engines = {e["key"]: (e["available"], e["reason"]) for e in out["engines"]}
    assert engines == {
        "titan2d-method": (True, None),
        "titan2d": (not problem, problem),
    }
