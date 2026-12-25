"""Offline portable catalog transfers and consistent artifact backups."""

import json
import shutil
import zipfile
from typing import Any
from pathlib import Path, PurePosixPath
from datetime import UTC, datetime
from tempfile import TemporaryDirectory

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from titan3d.db.schema import dems, jobs, job_frames
from titan3d.db.database import Database
from titan3d.db.migration import head, check, migrate


TABLES = (dems, jobs, job_frames)
ARTIFACT_DIRS = ("dems", "runs")
Records = dict[str, list[dict[str, Any]]]


def read_records(db: Database, *, legacy: bool = False) -> Records:
    """Read a stopped application's catalog in dependency and queue order."""
    if not legacy:
        check(db)
    with db.read() as conn:
        if legacy:
            version = conn.exec_driver_sql(
                "SELECT value FROM meta WHERE key = 'schema_version'"
            ).scalar_one()
            if version != "1":
                raise RuntimeError(f"Unsupported legacy schema version: {version}")
            return {
                "dems": [
                    dict(row)
                    for row in conn.exec_driver_sql("SELECT * FROM dems").mappings()
                ],
                "jobs": [
                    dict(row, external_ref=None, kind="flow")
                    for row in conn.exec_driver_sql(
                        "SELECT rowid AS sequence, * FROM jobs ORDER BY rowid"
                    ).mappings()
                ],
                "job_frames": [
                    dict(row)
                    for row in conn.exec_driver_sql(
                        "SELECT * FROM job_frames"
                    ).mappings()
                ],
            }
        return {
            table.name: [dict(row) for row in conn.execute(sa.select(table)).mappings()]
            for table in TABLES
        }


def normalize_paths(records: Records, root: Path) -> None:
    """Convert legacy managed absolute paths to portable output-relative paths."""
    root = root.resolve()

    def normalize(value: str) -> str:
        path = Path(value)
        # Older installations could save working-directory-relative paths.
        if not path.is_absolute() and not (root / path).exists() and path.exists():
            path = path.resolve()
        if path.is_absolute() and path.is_relative_to(root):
            return path.relative_to(root).as_posix()
        return str(path) if path.is_absolute() else value

    for row in records["dems"]:
        if row["mosaic_path"]:
            mosaic = Path("dems") / row["id"] / "mosaic.tif"
            row["mosaic_path"] = (
                mosaic.as_posix()
                if (root / mosaic).is_file()
                else normalize(row["mosaic_path"])
            )
        if row["files_json"] is not None:
            files = []
            for value in json.loads(row["files_json"]):
                tile = Path("dems") / row["id"] / "tiles" / Path(value).name
                files.append(
                    tile.as_posix()
                    if row["source"] == "upload" and (root / tile).is_file()
                    else normalize(value)
                )
            row["files_json"] = json.dumps(files)


def _insert_records(conn: Connection, records: Records) -> None:
    if set(records) != {table.name for table in TABLES}:
        raise ValueError("Invalid catalog table set.")
    for table in TABLES:
        if conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one():
            raise RuntimeError(
                f"Destination table {table.name} already contains records."
            )
        expected = set(table.c.keys())
        if any(set(row) != expected for row in records[table.name]):
            raise ValueError(f"Invalid catalog columns for {table.name}.")
    for row in (*records["dems"], *records["jobs"]):
        identifier = row["id"]
        if (
            not isinstance(identifier, str)
            or not identifier
            or identifier in (".", "..")
            or any(char in identifier for char in "/\\:")
        ):
            raise ValueError("Invalid catalog identifier.")
    if records["dems"]:
        conn.execute(dems.insert(), records["dems"])
    # Parent jobs can occur later in the input. Insert them before assigning links.
    for row in sorted(records["jobs"], key=lambda item: item["sequence"]):
        values = dict(
            row, parent_job_id=None, cancel_requested=bool(row["cancel_requested"])
        )
        conn.execute(jobs.insert().values(**values))
    for row in records["jobs"]:
        if row["parent_job_id"] is not None:
            conn.execute(
                jobs.update()
                .where(jobs.c.id == row["id"])
                .values(parent_job_id=row["parent_job_id"])
            )
    if records["job_frames"]:
        conn.execute(job_frames.insert(), records["job_frames"])
    for table in TABLES:
        count = conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()
        if count != len(records[table.name]):
            raise RuntimeError(f"Catalog verification failed for {table.name}.")


def _empty_artifacts(root: Path, directories: tuple[str, ...]) -> None:
    for name in directories:
        dest = root / name
        if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
            raise RuntimeError(f"Destination directory is populated: {dest}")


def _install(
    db: Database,
    records: Records,
    staged: Path | None = None,
    directories: tuple[str, ...] = ARTIFACT_DIRS,
) -> None:
    """Commit records and staged files together, undoing file moves on failure."""
    if staged is not None:
        _empty_artifacts(db.output_root, directories)
    migrate(db)
    moved: list[tuple[Path, Path]] = []
    try:
        with db.write() as conn:
            _insert_records(conn, records)
            if staged is not None:
                for name in directories:
                    source = staged / name
                    if not source.exists():
                        continue
                    dest = db.output_root / name
                    if dest.exists():
                        dest.rmdir()
                    source.rename(dest)
                    moved.append((source, dest))
    except BaseException:
        for source, dest in reversed(moved):
            dest.rename(source)
        raise


def _copy_artifacts(source: Path, target: Path, directories: tuple[str, ...]) -> None:
    for name in directories:
        path = source / name
        if path.exists():
            shutil.copytree(path, target / name)


def transfer(source: Database, target: Database) -> dict[str, int]:
    """Transfer a catalog, copying its artifacts when the output root changes."""
    if source.url == target.url:
        raise ValueError("Source and destination databases must differ.")
    same_root = source.output_root == target.output_root
    if not same_root and (
        source.output_root.is_relative_to(target.output_root)
        or target.output_root.is_relative_to(source.output_root)
    ):
        raise ValueError(
            "Use the same output directory or separate, non-nested directories."
        )
    with source.exclusive(), target.exclusive(lock_output=not same_root):
        records = read_records(source)
        normalize_paths(records, source.output_root)
        if same_root:
            _install(target, records)
        else:
            _empty_artifacts(target.output_root, ARTIFACT_DIRS)
            with TemporaryDirectory(dir=target.output_root) as folder:
                stage = Path(folder)
                _copy_artifacts(source.output_root, stage, ARTIFACT_DIRS)
                _install(target, records, stage)
    return {name: len(rows) for name, rows in records.items()}


def migrate_output(old_root: Path, new_root: Path) -> dict[str, int]:
    """Copy a legacy SQLite installation into a fresh output directory."""
    old_root, new_root = old_root.resolve(), new_root.resolve()
    if (
        old_root == new_root
        or new_root.is_relative_to(old_root)
        or old_root.is_relative_to(new_root)
    ):
        raise ValueError(
            "Select separate, non-nested source and destination directories."
        )
    if not (old_root / "titan3d.db").is_file():
        raise ValueError(f"No SQLite database found at {old_root / 'titan3d.db'}")
    source = Database(old_root / "titan3d.db")
    target = Database(new_root / "titan3d.db")
    try:
        with source.exclusive(), target.exclusive():
            with source.read() as conn:
                legacy = "meta" in sa.inspect(conn).get_table_names()
            records = read_records(source, legacy=legacy)
            normalize_paths(records, old_root)
            dirs = (*ARTIFACT_DIRS, "logs")
            _empty_artifacts(new_root, dirs)
            with TemporaryDirectory(dir=new_root) as folder:
                stage = Path(folder)
                _copy_artifacts(old_root, stage, dirs)
                _install(target, records, stage, dirs)
        return {name: len(rows) for name, rows in records.items()}
    finally:
        source.dispose()
        target.dispose()


def backup(db: Database, destination: Path | None = None) -> Path:
    """Write a portable ZIP containing the catalog and managed DEM/run artifacts."""
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    destination = (
        destination or db.output_root / "backups" / f"titan3d-{stamp}.zip"
    ).resolve()
    if destination.exists():
        raise FileExistsError(destination)
    if any(
        destination.is_relative_to(db.output_root / folder) for folder in ARTIFACT_DIRS
    ):
        raise ValueError(
            "Backup destination must be outside the DEM and run directories."
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    with db.exclusive():
        records = read_records(db)
        normalize_paths(records, db.output_root)
        with TemporaryDirectory(dir=destination.parent) as folder:
            temporary = Path(folder) / "backup.zip"
            with zipfile.ZipFile(
                temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1
            ) as archive:
                archive.writestr(
                    "catalog.json",
                    json.dumps(
                        {
                            "format": 1,
                            "revision": head(),
                            "records": records,
                        },
                        ensure_ascii=False,
                    ),
                )
                for name in ARTIFACT_DIRS:
                    directory = db.output_root / name
                    for path in directory.rglob("*"):
                        if path.is_file():
                            archive.write(
                                path,
                                "artifacts/"
                                + path.relative_to(db.output_root).as_posix(),
                            )
            temporary.rename(destination)
    return destination


def restore(db: Database, archive_path: Path) -> dict[str, int]:
    """Restore an archive into a fresh catalog and empty managed directories."""
    with db.exclusive(), zipfile.ZipFile(archive_path) as archive:
        if archive.namelist().count("catalog.json") != 1:
            raise ValueError("Archive must contain exactly one catalog.json.")
        catalog = json.loads(archive.read("catalog.json"))
        if (
            not isinstance(catalog, dict)
            or catalog.get("format") != 1
            or tuple(catalog.get("revision", ())) != head()
        ):
            raise ValueError("Unsupported backup format or schema revision.")
        records = catalog.get("records")
        if not isinstance(records, dict):
            raise ValueError("Invalid backup catalog.")
        _empty_artifacts(db.output_root, ARTIFACT_DIRS)
        with TemporaryDirectory(dir=db.output_root) as folder:
            stage = Path(folder)
            seen: set[str] = set()
            for entry in archive.infolist():
                if entry.filename == "catalog.json":
                    continue
                path = PurePosixPath(entry.filename)
                if (
                    len(path.parts) < 3
                    or path.parts[0] != "artifacts"
                    or path.parts[1] not in ARTIFACT_DIRS
                    or ".." in path.parts
                    or "\\" in entry.filename
                    or entry.is_dir()
                ):
                    raise ValueError(f"Unexpected backup entry: {entry.filename}")
                dest = stage.joinpath(*path.parts[1:]).resolve()
                key = str(dest).casefold()
                if not dest.is_relative_to(stage.resolve()) or key in seen:
                    raise ValueError(
                        f"Unsafe or duplicate backup entry: {entry.filename}"
                    )
                seen.add(key)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, dest.open("xb") as target:
                    shutil.copyfileobj(source, target)
            _install(db, records, stage)
    return {name: len(rows) for name, rows in records.items()}
