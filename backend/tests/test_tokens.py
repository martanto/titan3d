"""Access tokens: who gets in, renewal without lock-out, and the CLI."""

import shutil
import secrets
from typing import Any
from datetime import timedelta
from collections.abc import Iterator

import pytest
import sqlalchemy as sa
from click.testing import CliRunner
from fastapi.testclient import TestClient

from titan3d.cli import main
from titan3d.config import Settings
from titan3d.api.main import create_app, create_api_app
from titan3d.db import tokens as tokens_module, migration, transfer
from titan3d.db.schema import tokens as table
from titan3d.db.tokens import TokenError, TokenRepository
from titan3d.db.database import Database
from tests.conftest import DATABASE_BACKENDS, mysql_options
from tests.test_api import make_settings


@pytest.fixture(params=DATABASE_BACKENDS)
def database(request, out_path) -> Iterator[Database]:
    options = (
        mysql_options() if request.param == "mysql" else {"db_connection": "sqlite"}
    )
    root = out_path("tokens")
    shutil.rmtree(root, ignore_errors=True)
    settings = Settings(
        _env_file=None, output_dir=root, app_env="local", app_debug=True, **options
    )
    db = Database(settings)
    migration.drop(db, settings)
    migration.migrate(db)
    try:
        yield db
    finally:
        migration.drop(db, settings)
        db.dispose()


@pytest.fixture
def clock(monkeypatch):
    """Move the time of the token module forward."""
    real, offset = tokens_module._now, [timedelta()]
    monkeypatch.setattr(tokens_module, "_now", lambda: real() + offset[0])

    def forward(**kw: Any) -> None:
        offset[0] += timedelta(**kw)

    return forward


def test_only_the_hash_is_stored(database: Database) -> None:
    secret, rec = TokenRepository(database).create("signals")
    with database.read() as c:
        stored = [str(v) for v in c.execute(sa.select(table)).one()]
    assert not any(secret in v or secret.removeprefix("titan3d_") in v for v in stored)
    assert len(secret) > 40 and secret not in repr(rec)


def test_expiry_and_revoking(database: Database, clock) -> None:
    repo = TokenRepository(database)
    secret, _ = repo.create("signals", 2)
    assert repo.authenticate(secret).name == "signals"
    assert repo.authenticate(secret + "x") is None and repo.authenticate("") is None
    with pytest.raises(TokenError, match="already has a valid token"):
        repo.create("signals")
    clock(days=1, hours=23)
    assert repo.authenticate(secret)
    clock(hours=2)
    assert repo.authenticate(secret) is None and not repo.any_valid()
    again, _ = repo.create("signals")
    other, _ = repo.create("other")
    assert repo.revoke("signals") == 1 and repo.revoke("signals") == 0
    assert repo.authenticate(again) is None and repo.authenticate(other)


def test_renewal_survives_a_lost_answer(database: Database, clock) -> None:
    repo = TokenRepository(database)
    old, rec = repo.create("signals", 60)
    lost, _ = repo.renew(rec)
    clock(days=3)
    assert repo.authenticate(old), "the old token must work until the new one is used"
    new, new_rec = repo.renew(rec)
    assert new_rec.ttl_days == 60
    assert repo.authenticate(lost) is None, "the lost replacement is cancelled"
    assert repo.authenticate(new) and repo.authenticate(old)
    with pytest.raises(TokenError, match="already replaced"):
        repo.renew(rec)
    clock(hours=23)
    assert repo.authenticate(old) and repo.authenticate(new)
    clock(hours=2)
    assert repo.authenticate(old) is None and repo.authenticate(new)
    third, _ = repo.renew(repo.authenticate(new))
    assert [t.expired for t in repo.list()] == [False, False]  # expired one removed
    assert repo.authenticate(third)


def test_overlap_never_extends_a_token(database: Database, clock) -> None:
    repo = TokenRepository(database)
    old, rec = repo.create("signals", 1)
    clock(hours=23)
    new, _ = repo.renew(rec)
    assert repo.authenticate(new)
    clock(hours=2)
    assert repo.authenticate(old) is None


def test_refresh_by_an_administrator(database: Database, clock) -> None:
    repo = TokenRepository(database)
    with pytest.raises(TokenError, match="no token"):
        repo.refresh("signals")
    first, _ = repo.create("signals", 1)
    clock(days=5)
    unused, _ = repo.refresh("signals", 10)  # also for an expired token
    second, rec = repo.refresh("signals", 20)
    assert rec.ttl_days == 20
    assert repo.authenticate(unused) is None and repo.authenticate(first) is None
    assert repo.authenticate(second)


@pytest.mark.parametrize(
    ("env", "auth", "expected"),
    [
        ("local", None, False),
        ("staging", None, True),
        ("production", None, True),
        ("production", "none", False),
        ("local", "token", True),
    ],
)
def test_default_rule(env: str, auth: Any, expected: bool) -> None:
    settings = Settings(_env_file=None, app_env=env, api_auth=auth)
    assert settings.token_auth_enabled is expected


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_api_needs_a_valid_token(clock) -> None:
    settings = make_settings("token", api_auth="token")
    settings.frontend_dist = settings.data_dir / "dist"
    settings.frontend_dist.mkdir(parents=True)
    (settings.frontend_dist / "index.html").write_text("Titan3D UI")
    with TestClient(create_app(settings)) as c:
        repo: TokenRepository = c.app.state.tokens
        closed = ("/", "/setup", "/api/v1/dems", "/api/v1/docs", "/api/v1/openapi.json")
        closed += ("/api/v1/token", "/api/v1/health/", "/api/v1/unknown")

        def refused(headers: dict[str, str]) -> None:
            for path in closed:
                r = c.get(path, headers=headers, follow_redirects=False)
                assert r.status_code == 401, path
                assert r.headers["www-authenticate"].startswith("Bearer")
                assert "detail" in r.json()
            assert c.get("/api/v1/health", headers=headers).status_code == 200

        refused({})  # no token exists yet
        secret, _ = repo.create("signals", 90)
        refused({})
        refused(bearer("wrong"))
        refused({"Authorization": f"Basic {secret}"})
        assert c.get("/api/v1/dems", headers=bearer(secret)).status_code == 200
        assert c.get("/", headers=bearer(secret)).text == "Titan3D UI"

        info = c.get("/api/v1/token", headers=bearer(secret)).json()
        assert info["name"] == "signals" and set(info) == {
            "name",
            "created_at",
            "expires_at",
        }
        clock(days=61)
        renewed = c.post("/api/v1/token/refresh", headers=bearer(secret))
        assert renewed.status_code == 200
        assert renewed.headers["cache-control"] == "no-store"
        new = renewed.json()
        assert new["expires_at"] > info["expires_at"]
        assert c.get("/api/v1/dems", headers=bearer(new["token"])).status_code == 200
        assert (
            c.post("/api/v1/token/refresh", headers=bearer(secret)).status_code == 409
        )
        clock(days=91)
        refused(bearer(secret))
        refused(bearer(new["token"]))
        final, _ = repo.create("signals")
        assert c.get("/api/v1/dems", headers=bearer(final)).status_code == 200
        repo.revoke("signals")  # takes effect without a restart
        refused(bearer(final))


def test_password_and_token_together() -> None:
    settings = make_settings(
        "token_basic",
        app_env="local",
        api_auth="token",
        basic_auth_user="pvmbg",
        basic_auth_password="s3cret",
    )
    with TestClient(create_api_app(settings)) as c:
        secret, _ = c.app.state.tokens.create("signals")
        assert c.get("/api/v1/dems", auth=("pvmbg", "s3cret")).status_code == 200
        assert c.get("/api/v1/dems", headers=bearer(secret)).status_code == 200
        assert c.get("/api/v1/token", auth=("pvmbg", "s3cret")).status_code == 401
        assert c.get("/api/v1/dems").status_code == 401


def test_token_routes_without_protection() -> None:
    with TestClient(create_api_app(make_settings("token_open", app_env="local"))) as c:
        assert c.get("/api/v1/dems").status_code == 200
        assert c.get("/api/v1/token").status_code == 401
        secret, _ = c.app.state.tokens.create("signals")
        assert c.get("/api/v1/token", headers=bearer(secret)).status_code == 200


def test_cli(out_path, monkeypatch) -> None:
    root = out_path("tokens_cli")
    shutil.rmtree(root, ignore_errors=True)
    monkeypatch.setenv("DB_CONNECTION", "sqlite")
    monkeypatch.setenv("TITAN3D_OUTPUT_DIR", str(root))
    runner = CliRunner()

    def run(*args: str, code: int = 0) -> Any:
        result = runner.invoke(main, ["token", *args])
        assert result.exit_code == code, result.output
        return result

    assert "database migrate" in run("create", "--name", "signals", code=1).output
    assert runner.invoke(main, ["database", "migrate"]).exit_code == 0
    assert "No tokens" in run("list").output
    db = Database(Settings(output_dir=root, db_connection="sqlite"))
    try:
        repo = TokenRepository(db)
        with db.exclusive():  # as while the server runs
            created = run("create", "--name", "signals", "--ttl", "5")
            secret = created.stdout.strip()
            assert "valid until" in created.stderr and secret not in created.stderr
            assert repo.authenticate(secret).ttl_days == 5
            assert "valid token" in run("create", "--name", "signals", code=1).output
            listed = run("list").output
            assert "signals" in listed and secret not in listed
            new = run("refresh", "signals").stdout.strip()
            assert repo.authenticate(new).ttl_days == 90
            run("revoke", "signals")
            assert repo.authenticate(new) is None
        run("revoke", "signals", code=1)
        run("create", "--name", "a b", code=2)
        run("create", "--name", "signals", "--ttl", "0", code=2)
    finally:
        db.dispose()


def test_backups_leave_tokens_out(out_path) -> None:
    root = out_path("tokens_backup")
    shutil.rmtree(root, ignore_errors=True)
    db = Database(root / "titan3d.db")
    try:
        migration.migrate(db)
        TokenRepository(db).create(f"signals-{secrets.token_hex(2)}")
        assert set(transfer.read_records(db)) == {"dems", "jobs", "job_frames"}
    finally:
        db.dispose()
