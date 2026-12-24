"""API deployment modes and operational endpoints."""

from unittest.mock import patch

import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from titan3d.cli import main
from titan3d.config import get_settings
from titan3d.api.main import create_app, create_api_app
from tests.test_api import make_settings, wait_for


@pytest.mark.parametrize("api_only", [False, True])
def test_serving_modes(api_only):
    settings = make_settings(f"mode_{api_only}")
    settings.frontend_dist = settings.data_dir / "dist"
    settings.frontend_dist.mkdir(parents=True)
    (settings.frontend_dist / "index.html").write_text("Titan3D UI")
    app = (create_api_app if api_only else create_app)(settings)
    with TestClient(app) as client:
        root = client.get("/")
        assert root.status_code == (404 if api_only else 200)
        if not api_only:
            assert root.text == "Titan3D UI"
            assert client.get("/setup").status_code == 200
        for path in ("/api", "/api/health", "/api/v2/health"):
            result = client.get(path)
            assert result.status_code == 404
            assert result.json()["detail"] == "Not Found"
            assert client.post(path).status_code == 404
        assert client.get("/api/v1/unknown").status_code == 404
        assert client.get("/api/v1/docs").status_code == 200
        schema = client.get("/api/v1/openapi.json").json()
        assert schema["info"]["version"] == "v1"
        system = client.get("/api/v1/system").json()
        assert ("API only" if api_only else "Built UI") in system["environment"]


def test_readiness_queue_and_recovery(monkeypatch):
    with TestClient(create_api_app(make_settings("readiness"))) as client:
        wait_for(lambda: client.get("/api/v1/health/ready").status_code == 200)
        health = client.get("/api/v1/health").json()
        assert health["api_version"] == "v1"
        dispatcher = client.app.state.dispatcher
        queue = client.get("/api/v1/queue").json()
        assert queue["status"] == "normal"
        assert queue["queued"] == queue["running"] == queue["failed"] == 0
        assert queue["available_slots"] == queue["worker_slots"] == 1
        assert queue["dispatcher_ready"]

        def fail():
            raise SQLAlchemyError("test database error")

        with monkeypatch.context() as m:
            m.setattr(dispatcher, "tick", fail)
            wait_for(lambda: client.get("/api/v1/health/ready").status_code == 503)
            assert client.get("/api/v1/health").status_code == 200
            assert client.get("/api/v1/queue").json()["status"] == "critical"
        wait_for(lambda: client.get("/api/v1/health/ready").status_code == 200)
        with monkeypatch.context() as m:
            m.setattr(dispatcher.jobs, "counts", fail)
            assert client.get("/api/v1/queue").status_code == 503


def test_trusted_hosts_cors_and_auth():
    settings = make_settings(
        "access",
        trusted_hosts=["api.example.org", "192.168.1.10"],
        app_cors_origin=["https://dashboard.example.org"],
        basic_auth_user="test",
        basic_auth_password="pass",
    )
    with TestClient(
        create_api_app(settings), base_url="http://api.example.org"
    ) as client:
        assert (
            client.get("/api/v1/health", headers={"Host": "evil.example"}).status_code
            == 400
        )
        assert (
            client.get(
                "/api/v1/health", headers={"Host": "192.168.1.10:8000"}
            ).status_code
            == 200
        )
        wait_for(lambda: client.get("/api/v1/health/ready").status_code == 200)
        origin = "https://dashboard.example.org"
        headers = {"Origin": origin, "Access-Control-Request-Method": "GET"}
        assert client.options("/api/v1/queue", headers=headers).status_code == 200
        rejected = client.options(
            "/api/v1/queue", headers={**headers, "Origin": "https://other.example.org"}
        )
        assert rejected.status_code == 400
        unauth = client.get("/api/v1/queue", headers={"Origin": origin})
        assert unauth.status_code == 401
        assert unauth.headers["access-control-allow-origin"] == origin
        assert client.get("/api/v1/queue", auth=("test", "pass")).status_code == 200
        assert client.get("/api/health").status_code == 404


def test_wildcard_defaults():
    with TestClient(create_api_app(make_settings("wildcard"))) as client:
        response = client.get(
            "/api/v1/health",
            headers={"Host": "any.example.org", "Origin": "https://any.example.org"},
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "*"
        assert "access-control-allow-credentials" not in response.headers


@pytest.mark.parametrize(
    ("args", "factory"),
    [
        (["serve"], "titan3d.api.main:create_app"),
        (["api", "serve"], "titan3d.api.main:create_api_app"),
    ],
)
def test_cli_serving(args, factory, monkeypatch):
    monkeypatch.setenv("TITAN3D_HOST", "127.0.0.2")
    monkeypatch.setenv("TITAN3D_PORT", "8123")
    get_settings.cache_clear()
    try:
        with patch("uvicorn.run") as run:
            assert CliRunner().invoke(main, args).exit_code == 0
            run.assert_called_once_with(
                factory, factory=True, host="127.0.0.2", port=8123, reload=False
            )
        with patch("uvicorn.run") as run:
            result = CliRunner().invoke(
                main, [*args, "--host", "0.0.0.0", "--port", "8124", "--reload"]
            )
            assert result.exit_code == 0
            run.assert_called_once_with(
                factory, factory=True, host="0.0.0.0", port=8124, reload=True
            )
    finally:
        get_settings.cache_clear()
