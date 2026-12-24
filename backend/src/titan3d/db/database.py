"""Process-local SQLAlchemy engine and transaction handling."""

from typing import Any
from hashlib import sha256
from pathlib import Path
from contextlib import contextmanager
from collections.abc import Generator

import sqlalchemy as sa
from filelock import Timeout, FileLock
from sqlalchemy import event
from sqlalchemy.pool import NullPool
from sqlalchemy.engine import URL, Connection

from titan3d.config import Settings


class Database:
    """One engine per application or worker, shared by its repositories."""

    def __init__(self, settings: Settings | Path):
        self.settings = settings
        if isinstance(settings, Path) or settings.db_connection == "sqlite":
            self.path = settings if isinstance(settings, Path) else settings.db_path
            self.url = URL.create("sqlite+pysqlite", database=str(self.path.resolve()))
            self.engine = sa.create_engine(
                self.url, poolclass=NullPool, connect_args={"timeout": 30.0}
            )
            event.listen(self.engine, "connect", self._sqlite_config)
        else:
            self.path = None
            mysql = settings.mysql_config
            self.url = URL.create(
                "mysql+pymysql",
                username=mysql.username,
                password=mysql.password.get_secret_value(),
                host=mysql.host,
                port=mysql.port,
                database=mysql.database,
                query={"charset": "utf8mb4"},
            )
            self.engine = sa.create_engine(
                self.url,
                pool_pre_ping=True,
                pool_recycle=1800,
                isolation_level="READ COMMITTED",
                hide_parameters=True,
            )

    @staticmethod
    def _sqlite_config(dbapi: Any, _record: Any) -> None:
        cursor = dbapi.cursor()
        try:
            cursor.execute("PRAGMA journal_mode = WAL")
            cursor.execute("PRAGMA synchronous = NORMAL")
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.execute("PRAGMA busy_timeout = 30000")
        finally:
            cursor.close()

    @property
    def target(self) -> str:
        """A credential-free connection target for CLI and diagnostics."""
        if self.path is not None:
            return str(self.path)
        return f"MySQL {self.url.host}:{self.url.port}/{self.url.database}"

    @contextmanager
    def read(self) -> Generator[Connection]:
        with self.engine.connect() as conn:
            yield conn

    @contextmanager
    def write(self) -> Generator[Connection]:
        with self.engine.connect() as conn:
            if self.path is not None:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                conn.begin()
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def dispose(self) -> None:
        self.engine.dispose()

    @property
    def output_root(self) -> Path:
        if isinstance(self.settings, Path):
            return self.settings.resolve().parent
        return self.settings.output_dir

    @contextmanager
    def exclusive(self, lock_output: bool = True) -> Generator[None]:
        """Coordinate a single dispatcher and offline maintenance operations."""
        from contextlib import nullcontext

        self.output_root.mkdir(parents=True, exist_ok=True)
        lock = (
            FileLock(str(self.output_root / ".titan3d.lock"), timeout=0)
            if lock_output
            else nullcontext()
        )
        try:
            with lock:
                if self.path is not None:
                    yield
                    return
                name = (
                    "titan3d:"
                    + sha256(str(self.url.database).encode()).hexdigest()[:48]
                )
                with self.engine.connect() as conn:
                    acquired = conn.execute(
                        sa.text("SELECT GET_LOCK(:name, 0)"), {"name": name}
                    ).scalar_one()
                    if acquired != 1:
                        raise RuntimeError(
                            "Database is in use by another Titan3D instance."
                        )
                    try:
                        yield
                    finally:
                        conn.execute(
                            sa.text("SELECT RELEASE_LOCK(:name)"), {"name": name}
                        )
        except Timeout as exc:
            raise RuntimeError(
                "Output directory is in use. Stop the Titan3D server and workers."
            ) from exc


def as_database(value: Database | Settings | Path) -> Database:
    return value if isinstance(value, Database) else Database(value)


def init_db(value: Database | Settings | Path) -> None:
    """Bring an empty or versioned database to the current Alembic revision."""
    from titan3d.db.migration import migrate

    db = as_database(value)
    try:
        migrate(db)
    finally:
        if not isinstance(value, Database):
            db.dispose()
