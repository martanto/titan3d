"""Alembic commands shared by the CLI and application startup."""

from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.migration import MigrationContext

from titan3d.config import COMMAND, Settings
from titan3d.db.schema import metadata
from titan3d.db.database import Database


VERSION_TABLE = "titan3d_alembic_version"
SCRIPTS = Path(__file__).parent / "migrations"


def config() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(SCRIPTS))
    return cfg


def scripts() -> ScriptDirectory:
    return ScriptDirectory.from_config(config())


def current(db: Database) -> tuple[str, ...]:
    if db.path is not None and not db.path.exists():
        return ()
    with db.read() as conn:
        return MigrationContext.configure(
            conn, opts={"version_table": VERSION_TABLE}
        ).get_current_heads()


def head() -> tuple[str, ...]:
    return tuple(scripts().get_heads())


def check(db: Database) -> None:
    _check_legacy_location(db)
    actual = current(db)
    if set(actual) != set(head()):
        raise RuntimeError(
            f"Database schema is missing or outdated. Run: {COMMAND} database migrate"
        )
    with db.read() as conn:
        missing = set(metadata.tables) - set(sa.inspect(conn).get_table_names())
        if missing:
            raise RuntimeError(
                f"Database schema is missing tables: {', '.join(sorted(missing))}"
            )
        conn.execute(sa.select(sa.literal(1)))


def migrate(db: Database) -> None:
    _check_legacy_location(db)
    if db.path is not None:
        db.path.parent.mkdir(parents=True, exist_ok=True)
    cfg = config()
    with db.engine.begin() as conn:
        existing = set(sa.inspect(conn).get_table_names())
        if existing.intersection(metadata.tables) and VERSION_TABLE not in existing:
            raise RuntimeError(
                "Unversioned Titan3D tables detected. Use database migrate-output to copy "
                "the legacy data directory to a new output directory."
            )
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    check(db)


def _check_legacy_location(db: Database) -> None:
    if isinstance(db.settings, Settings) and db.path is not None:
        legacy = db.settings.legacy_data_root
        if legacy is not None:
            raise RuntimeError(
                f"Existing SQLite data found at {legacy}. Run database migrate-output "
                f'--from "{legacy}" --to "{db.output_root}" before starting.'
            )


def prepare(db: Database, settings: Settings) -> None:
    if settings.app_env == "local":
        migrate(db)
    else:
        check(db)


def require_destructive(settings: Settings) -> None:
    if settings.app_env != "local" or not settings.app_debug:
        raise PermissionError("Requires APP_ENV=local and APP_DEBUG=True.")


def drop(db: Database, settings: Settings) -> None:
    require_destructive(settings)
    if db.path is not None and not db.path.exists():
        return
    with db.engine.begin() as conn:
        existing = set(sa.inspect(conn).get_table_names())
        # Only application-owned tables. Foreign-key dependencies drop in reverse order.
        if (
            set(metadata.tables).intersection(existing)
            and VERSION_TABLE not in existing
        ):
            raise RuntimeError(
                "Unversioned tables detected. Migrate legacy data before dropping."
            )
        metadata.drop_all(conn, checkfirst=True)
        if VERSION_TABLE in existing:
            sa.Table(VERSION_TABLE, sa.MetaData(), autoload_with=conn).drop(conn)


def rollback(db: Database, settings: Settings) -> None:
    require_destructive(settings)
    if not current(db):
        return
    cfg = config()
    with db.engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, "-1")


def revision(db: Database, message: str, autogenerate: bool) -> None:
    cfg = config()
    if autogenerate:
        check(db)
        with db.engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.revision(cfg, message=message, autogenerate=True)
    else:
        command.revision(cfg, message=message)
