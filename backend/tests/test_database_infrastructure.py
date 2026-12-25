"""Database administration, portability and environment guard regressions."""

import json
import sqlite3
import shutil
from pathlib import Path

import pytest
import sqlalchemy as sa
from click.testing import CliRunner
from pydantic import ValidationError

from titan3d.cli import main
from titan3d.config import Settings, FileSettings
from titan3d.db.database import Database
from titan3d.db import migration, transfer
from titan3d.db.repositories import DemRepository, JobRepository
from tests.conftest import MYSQL_ENABLED, DATABASE_BACKENDS, mysql_options


def isolated(out_path, name: str) -> Path:
    path = out_path(name)
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path


def settings_for(root: Path, **kwargs) -> Settings:
    return Settings(_env_file=None, output_dir=root, **kwargs)


def populate(db: Database) -> None:
    migration.migrate(db)
    root = db.output_root
    tiles = root / "dems/d1/tiles"
    tiles.mkdir(parents=True)
    (tiles / "original.tif").write_bytes(b"tile")
    (tiles.parent / "mosaic.tif").write_bytes(b"mosaic")
    run = root / "runs/z"
    run.mkdir(parents=True)
    (run / "run.log").write_text("simulation", encoding="utf-8")
    dems = DemRepository(db)
    dems.create("d1", "Test", "upload", ["dems/d1/tiles/original.tif"])
    dems.set_ready("d1", "dems/d1/mosaic.tif", {"shape": [1, 1]})
    jobs = JobRepository(db)
    jobs.create("z", "First", "d1", {}, 30.0)
    jobs.create("a", "Second", "d1", {}, 30.0, "z")
    assert jobs.queued() == ["z", "a"]
    jobs.claim("z", 123)
    jobs.add_frame("z", 0, {"t": 0})
    jobs.add_frame("z", 0, {"t": 1})
    jobs.update_progress("z", {"sim_t": 29.123456789123, "frames": 1})
    jobs.finish("z", "completed")


def assert_populated(db: Database) -> None:
    jobs = JobRepository(db)
    assert jobs.page()[0][0].id == "a"
    assert jobs.get("a").parent_job_id == "z"
    assert jobs.get("z").sim_t == pytest.approx(29.123456789123, abs=1e-12)
    assert jobs.frames("z") == [{"t": 1}]
    assert DemRepository(db).get("d1").mosaic_path == "dems/d1/mosaic.tif"
    assert (db.output_root / "runs/z/run.log").read_text(
        encoding="utf-8"
    ) == "simulation"


def test_conditional_mysql_config(out_path, monkeypatch):
    root = isolated(out_path, "database_config")
    assert (
        settings_for(root, db_connection="sqlite", db_port="unused").db_connection
        == "sqlite"
    )
    with pytest.raises(ValidationError):
        settings_for(root, db_connection="mysql", db_port=0)
    secret = "a@b:/%#secret"
    settings = settings_for(
        root,
        db_connection="mysql",
        db_database="dev",
        db_username="user",
        db_password=secret,
    )
    assert secret not in repr(settings)
    db = Database(settings)
    assert db.url.password == secret
    assert secret not in db.target
    db.dispose()
    file = root / "other.env"
    file.write_text(
        f"DB_CONNECTION=sqlite\nTITAN3D_OUTPUT_DIR={root.as_posix()}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DB_CONNECTION", "mysql")
    assert FileSettings(_env_file=file).db_connection == "sqlite"


@pytest.mark.parametrize("command", ["drop", "fresh", "rollback"])
@pytest.mark.parametrize(
    "environment,debug",
    [
        ("local", False),
        ("staging", False),
        ("staging", True),
        ("production", False),
        ("production", True),
    ],
)
def test_destructive_denied_before_connection(monkeypatch, command, environment, debug):
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.setenv("APP_DEBUG", str(debug))
    monkeypatch.setenv("DB_CONNECTION", "sqlite")

    def forbidden(*args):
        raise AssertionError("Database constructed before checking the guard")

    monkeypatch.setattr("titan3d.db.cli.Database", forbidden)
    result = CliRunner().invoke(main, ["database", command, "--yes"])
    assert result.exit_code != 0
    assert "Requires APP_ENV=local and APP_DEBUG=True" in result.output


def test_cli_migration_and_drop(out_path, monkeypatch):
    root = isolated(out_path, "database_cli")
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.setenv("APP_DEBUG", "True")
    monkeypatch.setenv("DB_CONNECTION", "sqlite")
    monkeypatch.setenv("TITAN3D_OUTPUT_DIR", str(root))
    runner = CliRunner()
    assert runner.invoke(main, ["database", "check"]).exit_code != 0
    assert not (root / "titan3d.db").exists()
    assert runner.invoke(main, ["database", "migrate"]).exit_code == 0
    assert runner.invoke(main, ["database", "check"]).exit_code == 0
    assert "0004_job_kind" in runner.invoke(main, ["database", "status"]).output
    db = Database(settings_for(root, db_connection="sqlite"))
    with db.write() as conn:
        conn.exec_driver_sql("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    (root / "keep.txt").write_text("keep", encoding="utf-8")
    assert runner.invoke(main, ["database", "drop"], input="n\n").exit_code != 0
    migration.check(db)
    while migration.current(db):
        assert runner.invoke(main, ["database", "rollback", "--yes"]).exit_code == 0
    assert runner.invoke(main, ["database", "fresh", "--yes"]).exit_code == 0
    migration.check(db)
    assert runner.invoke(main, ["database", "drop", "--yes"]).exit_code == 0
    with db.read() as conn:
        assert sa.inspect(conn).get_table_names() == ["unrelated"]
    assert (root / "keep.txt").exists()
    db.dispose()


def test_staging_requires_explicit_migration(out_path):
    settings = settings_for(
        isolated(out_path, "database_staging"),
        db_connection="sqlite",
        app_env="staging",
        app_debug=False,
    )
    db = Database(settings)
    with pytest.raises(RuntimeError, match="database migrate"):
        migration.prepare(db, settings)
    assert not settings.db_path.exists()
    migration.migrate(db)
    migration.prepare(db, settings)
    db.dispose()


@pytest.mark.parametrize("backend", DATABASE_BACKENDS)
def test_catalog_of_1_0_1_upgrades_with_its_runs(out_path, backend):
    """Revision 0001 is the schema of versions 1.0.0 and 1.0.1."""
    options = mysql_options() if backend == "mysql" else {"db_connection": "sqlite"}
    settings = settings_for(
        isolated(out_path, "database_1_0_1"), app_env="local", app_debug=True, **options
    )
    db = Database(settings)
    try:
        migration.drop(db, settings)
        populate(db)
        while migration.current(db) != ("0001_initial",):
            migration.rollback(db, settings)
        with pytest.raises(RuntimeError, match="outdated"):
            migration.check(db)
        migration.migrate(db)
        assert_populated(db)
        jobs = JobRepository(db)
        assert jobs.get("z").external_ref is None
        assert jobs.get("z").kind == "flow"
        assert jobs.create("n", "New", "d1", {}, 1.0, external_ref="r1").id == "n"
        assert jobs.create("m", "New", "d1", {}, 1.0, external_ref="r1") is None
    finally:
        migration.drop(db, settings)
        db.dispose()


def test_revision_and_maintenance_lock(out_path, monkeypatch):
    root = isolated(out_path, "database_revision")
    db = Database(settings_for(root, db_connection="sqlite"))
    second = Database(settings_for(root, db_connection="sqlite"))
    try:
        migration.migrate(db)
        with db.exclusive():
            with pytest.raises(RuntimeError, match="in use"):
                with second.exclusive():
                    pytest.fail("Two installations acquired the same output lock")
        scripts = root / "migrations"
        shutil.copytree(migration.SCRIPTS, scripts)
        monkeypatch.setattr(migration, "SCRIPTS", scripts)
        before = len(list((scripts / "versions").glob("*.py")))
        migration.revision(db, "no schema changes", True)
        assert len(list((scripts / "versions").glob("*.py"))) == before + 1
        migration.migrate(db)
        migration.check(db)
    finally:
        db.dispose()
        second.dispose()


def test_backup_restore_and_transfer(out_path):
    source = Database(
        settings_for(isolated(out_path, "backup_source"), db_connection="sqlite")
    )
    target = Database(
        settings_for(isolated(out_path, "backup_target"), db_connection="sqlite")
    )
    other = Database(
        settings_for(isolated(out_path, "transfer_target"), db_connection="sqlite")
    )
    try:
        populate(source)
        archive = transfer.backup(source)
        assert archive.is_relative_to(source.output_root / "backups")
        assert transfer.restore(target, archive) == {
            "dems": 1,
            "jobs": 2,
            "job_frames": 1,
        }
        assert_populated(target)
        with pytest.raises(RuntimeError, match="populated"):
            transfer.restore(target, archive)
        transfer.transfer(source, other)
        assert_populated(other)
        assert_populated(source)
    finally:
        for db in (source, target, other):
            db.dispose()


@pytest.mark.skipif(
    not MYSQL_ENABLED, reason="Dedicated MySQL test database not configured"
)
def test_mysql_transfer_and_backup(out_path):
    source = Database(
        settings_for(isolated(out_path, "mysql_source"), db_connection="sqlite")
    )
    mysql = settings_for(
        source.output_root,
        app_env="local",
        app_debug=True,
        **mysql_options(),
    )
    target = Database(mysql)
    restored = Database(
        settings_for(isolated(out_path, "mysql_restored"), db_connection="sqlite")
    )
    returned = Database(
        settings_for(isolated(out_path, "mysql_returned"), db_connection="sqlite")
    )
    try:
        migration.drop(target, mysql)
        populate(source)
        transfer.transfer(source, target)
        assert_populated(target)
        archive = transfer.backup(target)
        transfer.restore(restored, archive)
        assert_populated(restored)
        transfer.transfer(target, returned)
        assert_populated(returned)
        while migration.current(target):
            migration.rollback(target, mysql)
        migration.migrate(target)
        assert JobRepository(target).queued() == []
    finally:
        migration.drop(target, mysql)
        for db in (source, target, restored, returned):
            db.dispose()


def test_legacy_output_migration(out_path):
    old = isolated(out_path, "legacy_output")
    new = isolated(out_path, "legacy_moved")
    # Build a realistic unversioned v1 catalog. Remove only the new sequence column.
    db = Database(old / "titan3d.db")
    populate(db)
    db.dispose()
    with sqlite3.connect(old / "titan3d.db") as conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("CREATE TABLE legacy_jobs AS SELECT * FROM jobs")
        conn.execute("ALTER TABLE legacy_jobs DROP COLUMN sequence")
        conn.execute("DROP TABLE jobs")
        conn.execute("ALTER TABLE legacy_jobs RENAME TO jobs")
        conn.execute("DROP TABLE titan3d_alembic_version")
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT INTO meta VALUES ('schema_version', '1')")
        conn.execute(
            "UPDATE dems SET mosaic_path=?, files_json=?",
            (
                str(old / "dems/d1/mosaic.tif"),
                json.dumps([str(old / "dems/d1/tiles/original.tif")]),
            ),
        )
    transfer.migrate_output(old, new)
    migrated = Database(new / "titan3d.db")
    try:
        assert_populated(migrated)
        assert (old / "dems/d1/mosaic.tif").exists()
        assert (old / "titan3d.db").exists()
    finally:
        migrated.dispose()
