"""Click commands for schema changes, diagnostics, and offline catalog operations."""

import re
from pathlib import Path
from zipfile import BadZipFile
from contextlib import contextmanager
from collections.abc import Generator

import click
from sqlalchemy.exc import SQLAlchemyError
from alembic.util.exc import CommandError

from titan3d.db import transfer as data_transfer, migration
from titan3d.config import Settings, FileSettings
from titan3d.db.tokens import TTL_DAYS, MAX_TTL_DAYS, TokenRecord, TokenRepository
from titan3d.db.database import Database


@click.group("database")
def database() -> None:
    """Manage the configured SQLite or MySQL database."""


@contextmanager
def _db(*, destructive: bool = False) -> Generator[tuple[Database, Settings]]:
    db = None
    try:
        settings = Settings()
        if destructive:
            migration.require_destructive(settings)
        db = Database(settings)
        yield db, settings
    except (ValueError, RuntimeError, OSError, CommandError, BadZipFile) as exc:
        raise click.ClickException(str(exc)) from exc
    except SQLAlchemyError as exc:
        raise click.ClickException(
            f"Database operation failed ({type(exc).__name__}). Check connectivity and schema."
        ) from exc
    finally:
        if db is not None:
            db.dispose()


def _confirm(db: Database, settings: Settings, action: str, yes: bool) -> None:
    click.echo(
        f"{action}: {db.target} (APP_ENV={settings.app_env}, APP_DEBUG={settings.app_debug})"
    )
    if not yes:
        click.confirm("Continue?", abort=True)


@database.command("migrate")
def migrate() -> None:
    """Apply pending schema migrations."""
    with _db() as (db, _):
        with db.exclusive():
            migration.migrate(db)
        click.echo(f"Database migrated: {db.target}")


@database.command("status")
def status() -> None:
    """Display the database's current and expected revision."""
    with _db() as (db, _):
        click.echo(f"Database: {db.target}")
        click.echo(f"Current: {', '.join(migration.current(db)) or 'uninitialized'}")
        click.echo(f"Head: {', '.join(migration.head())}")


@database.command("history")
def history() -> None:
    """List available migration revisions."""
    for item in migration.scripts().walk_revisions():
        click.echo(f"{item.revision}  {item.doc}")


@database.command("revision")
@click.option("-m", "--message", required=True)
@click.option(
    "--autogenerate", is_flag=True, help="Compare the current schema with metadata."
)
def revision(message: str, autogenerate: bool) -> None:
    """Create an Alembic migration revision."""
    with _db() as (db, _):
        migration.revision(db, message, autogenerate)


@database.command("check")
def check() -> None:
    """Check connectivity and schema version."""
    with _db() as (db, _):
        migration.check(db)
        click.echo(f"Database ready: {db.target}")


@database.command("drop")
@click.option("--yes", is_flag=True, help="Skip interactive confirmation.")
def drop(yes: bool) -> None:
    """Drop Titan3D tables and migration history (local debug only)."""
    with _db(destructive=True) as (db, settings):
        _confirm(db, settings, "Drop Titan3D application tables", yes)
        with db.exclusive():
            migration.drop(db, settings)
        click.echo("Application tables dropped. Output files preserved.")


@database.command("fresh")
@click.option("--yes", is_flag=True, help="Skip interactive confirmation.")
def fresh(yes: bool) -> None:
    """Drop and recreate application tables (local debug only)."""
    with _db(destructive=True) as (db, settings):
        _confirm(db, settings, "Recreate Titan3D application tables", yes)
        with db.exclusive():
            migration.drop(db, settings)
            migration.migrate(db)
        click.echo("Application tables recreated. Output files preserved.")


@database.command("rollback")
@click.option("--yes", is_flag=True, help="Skip interactive confirmation.")
def rollback(yes: bool) -> None:
    """Revert the latest migration (local debug only)."""
    with _db(destructive=True) as (db, settings):
        _confirm(db, settings, "Roll back latest migration", yes)
        with db.exclusive():
            migration.rollback(db, settings)
        click.echo("Migration rolled back.")


@database.command("backup")
@click.option("-o", "--out", type=click.Path(path_type=Path, dir_okay=False))
def backup(out: Path | None) -> None:
    """Back up the stopped application's database and DEM/run files."""
    with _db() as (db, _):
        click.echo(f"Backup written: {data_transfer.backup(db, out)}")


@database.command("restore")
@click.argument("archive", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def restore(archive: Path) -> None:
    """Restore an archive into an empty database and artifact directory."""
    with _db() as (db, _):
        click.echo(f"Restored: {data_transfer.restore(db, archive)}")


@database.command("transfer")
@click.option(
    "--source-env",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
@click.option(
    "--target-env",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
def transfer(source_env: Path, target_env: Path) -> None:
    """Copy records between two stopped installations using separate settings files."""
    source = target = None
    try:
        source = Database(FileSettings(_env_file=source_env))
        target = Database(FileSettings(_env_file=target_env))
        click.echo(f"Transfer {source.target} -> {target.target}")
        click.echo(f"Transferred: {data_transfer.transfer(source, target)}")
    except (ValueError, RuntimeError, OSError, SQLAlchemyError) as exc:
        raise click.ClickException(
            f"Transfer failed: {exc if not isinstance(exc, SQLAlchemyError) else type(exc).__name__}"
        ) from exc
    finally:
        for db in (source, target):
            if db is not None:
                db.dispose()


@database.command("migrate-output")
@click.option(
    "--from",
    "old_root",
    required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
)
@click.option(
    "--to", "new_root", required=True, type=click.Path(file_okay=False, path_type=Path)
)
def migrate_output(old_root: Path, new_root: Path) -> None:
    """Copy legacy SQLite storage to a new output directory."""
    try:
        click.echo(f"Migrated: {data_transfer.migrate_output(old_root, new_root)}")
    except (ValueError, RuntimeError, OSError, SQLAlchemyError) as exc:
        raise click.ClickException(
            f"Migration failed: {exc if not isinstance(exc, SQLAlchemyError) else type(exc).__name__}"
        ) from exc


@click.group("token")
def token() -> None:
    """Manage the access tokens of API clients. Works while the server runs."""


def _name(_ctx: click.Context, _param: click.Parameter, value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", value):
        raise click.BadParameter("Use 1 to 64 letters, digits, '.', '_' or '-'.")
    return value


_ttl = click.option(
    "--ttl",
    type=click.IntRange(1, MAX_TTL_DAYS),
    default=TTL_DAYS,
    show_default=True,
    help="Lifetime in days. The client's own renewals keep it.",
)


@contextmanager
def _tokens() -> Generator[TokenRepository]:
    with _db() as (db, _):
        migration.check(db)
        yield TokenRepository(db)


def _show(secret: str, rec: TokenRecord) -> None:
    # Only the token goes to stdout, so a script can store it.
    click.echo(
        f"Token '{rec.name}', valid until {rec.expires_at}. "
        "Copy it now; it is not shown again.",
        err=True,
    )
    click.echo(secret)


@token.command("create")
@click.option(
    "--name", required=True, callback=_name, help="Client that uses it, e.g. signals."
)
@_ttl
def token_create(name: str, ttl: int) -> None:
    """Create a token and print it once."""
    with _tokens() as tokens:
        _show(*tokens.create(name, ttl))


@token.command("list")
def token_list() -> None:
    """Show names, dates and last use; never the tokens."""
    with _tokens() as tokens:
        records = tokens.list()
    if not records:
        click.echo("No tokens.")
    for t in records:
        state = "expired" if t.expired else "valid until"
        click.echo(
            f"{t.name}  {state} {t.expires_at}  created {t.created_at}  "
            f"last used {t.last_used_at or 'never'}"
        )


@token.command("refresh")
@click.argument("name", callback=_name)
@_ttl
def token_refresh(name: str, ttl: int) -> None:
    """Replace a token. The old one works until 24 hours after the new one's first use."""
    with _tokens() as tokens:
        _show(*tokens.refresh(name, ttl))


@token.command("revoke")
@click.argument("name", callback=_name)
def token_revoke(name: str) -> None:
    """End the tokens of a client at once."""
    with _tokens() as tokens:
        if not tokens.revoke(name):
            raise click.ClickException(f"There is no token '{name}'.")
    click.echo(f"Token '{name}' revoked.")
