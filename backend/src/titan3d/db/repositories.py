"""Typed, backend-independent repository operations."""

import json
from typing import Any, Literal
from pathlib import Path
from datetime import UTC, datetime, timedelta
from dataclasses import dataclass
from collections.abc import Mapping, Collection

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from titan3d.config import Settings
from titan3d.db.schema import dems, jobs, job_frames
from titan3d.db.database import Database, as_database


DemSource = Literal["builtin", "upload"]
DemStatus = Literal["processing", "ready", "failed"]
JobStatus = Literal[
    "queued", "running", "completed", "failed", "cancelled", "interrupted"
]
JobKind = Literal["flow", "lahar"]
ACTIVE = ("queued", "running")
FINISHED = ("completed", "failed", "cancelled", "interrupted")


def now_iso() -> str:
    """Current UTC time as ISO-8601 with seconds."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def _loads(text: str | None) -> Any:
    return None if text is None else json.loads(text)


@dataclass(frozen=True)
class DemRecord:
    """A registered DEM."""

    id: str
    name: str
    source: DemSource
    status: DemStatus
    mosaic_path: str | None
    files: list[str]
    info: dict[str, Any] | None
    error: str | None
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, r: Mapping[str, Any]) -> "DemRecord":
        return cls(
            id=r["id"],
            name=r["name"],
            source=r["source"],
            status=r["status"],
            mosaic_path=r["mosaic_path"],
            files=_loads(r["files_json"]) or [],
            info=_loads(r["info_json"]),
            error=r["error"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )


class DemRepository:
    """CRUD for the dems table."""

    def __init__(self, database: Database | Settings | Path):
        self.database = as_database(database)

    def create(
        self, dem_id: str, name: str, source: str, files: list[str]
    ) -> DemRecord:
        ts = now_iso()
        with self.database.write() as c:
            c.execute(
                dems.insert().values(
                    id=dem_id,
                    name=name,
                    source=source,
                    status="processing",
                    files_json=json.dumps(files),
                    created_at=ts,
                    updated_at=ts,
                )
            )
        rec = self.get(dem_id)
        assert rec is not None
        return rec

    def get(self, dem_id: str) -> DemRecord | None:
        with self.database.read() as c:
            row = (
                c.execute(sa.select(dems).where(dems.c.id == dem_id)).mappings().first()
            )
        return None if row is None else DemRecord.from_row(row)

    def list_all(self) -> list[DemRecord]:
        with self.database.read() as c:
            rows = (
                c.execute(
                    sa.select(dems).order_by(
                        (dems.c.source == "builtin").desc(), dems.c.created_at.desc()
                    )
                )
                .mappings()
                .all()
            )
        return [DemRecord.from_row(row) for row in rows]

    def _update(self, dem_id: str, **values: Any) -> None:
        with self.database.write() as c:
            c.execute(
                dems.update()
                .where(dems.c.id == dem_id)
                .values(updated_at=now_iso(), **values)
            )

    def set_processing(self, dem_id: str) -> None:
        self._update(dem_id, status="processing", error=None)

    def relocate_paths(self, old_root: Path, new_root: Path) -> int:
        """Rebase legacy absolute paths during an offline move."""
        old_root, new_root = old_root.resolve(), new_root.resolve()

        def rebase(value: str) -> str:
            path = Path(value)
            if path.is_absolute() and path.is_relative_to(old_root):
                return str(new_root / path.relative_to(old_root))
            return value

        changed = 0
        with self.database.write() as c:
            rows = (
                c.execute(sa.select(dems.c.id, dems.c.mosaic_path, dems.c.files_json))
                .mappings()
                .all()
            )
            for row in rows:
                mosaic = row["mosaic_path"]
                files = _loads(row["files_json"]) or []
                moved_mosaic = rebase(mosaic) if mosaic else mosaic
                moved_files = [rebase(file) for file in files]
                if moved_mosaic == mosaic and moved_files == files:
                    continue
                c.execute(
                    dems.update()
                    .where(dems.c.id == row["id"])
                    .values(
                        mosaic_path=moved_mosaic, files_json=json.dumps(moved_files)
                    )
                )
                changed += 1
        return changed

    def set_ready(self, dem_id: str, mosaic_path: str, info: dict[str, Any]) -> None:
        self._update(
            dem_id,
            status="ready",
            mosaic_path=mosaic_path,
            info_json=json.dumps(info),
            error=None,
        )

    def set_info(self, dem_id: str, info: dict[str, Any]) -> None:
        self._update(dem_id, info_json=json.dumps(info))

    def set_failed(self, dem_id: str, error: str) -> None:
        self._update(dem_id, status="failed", error=error)

    def delete(self, dem_id: str) -> None:
        with self.database.write() as c:
            c.execute(dems.delete().where(dems.c.id == dem_id))

    def job_count(self, dem_id: str) -> int:
        with self.database.read() as c:
            return int(
                c.execute(
                    sa.select(sa.func.count())
                    .select_from(jobs)
                    .where(jobs.c.dem_id == dem_id)
                ).scalar_one()
            )

    def material_job_count(self, dem_id: str) -> int:
        """Simulations of this DEM that use its material map."""
        with self.database.read() as c:
            rows = c.execute(
                sa.select(jobs.c.scenario_json).where(jobs.c.dem_id == dem_id)
            ).scalars()
            return sum(
                bool((_loads(row) or {}).get("material", {}).get("bed_classes"))
                for row in rows
            )

    def counts(self) -> dict[str, int]:
        with self.database.read() as c:
            return dict(
                c.execute(
                    sa.select(dems.c.status, sa.func.count()).group_by(dems.c.status)
                ).all()
            )


@dataclass(frozen=True)
class JobRecord:
    """A simulation or lahar job and its latest progress."""

    id: str
    name: str
    dem_id: str
    status: JobStatus
    scenario: dict[str, Any]
    provenance: dict[str, Any] | None
    grid: dict[str, Any] | None
    parent_job_id: str | None
    pid: int | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    heartbeat_at: str | None
    sim_t: float
    t_end: float
    steps: int
    frames: int
    elapsed_s: float
    eta_s: float | None
    hmax: float | None
    umax: float | None
    runout: float | None
    area: float | None
    vol_in_domain: float | None
    vol_out: float | None
    released_m3: float | None
    error: str | None
    cancel_requested: bool
    external_ref: str | None
    kind: JobKind

    @classmethod
    def from_row(cls, r: Mapping[str, Any]) -> "JobRecord":
        d = dict(r)
        d.pop("sequence", None)
        d["scenario"] = json.loads(d.pop("scenario_json"))
        d["provenance"] = _loads(d.pop("provenance_json"))
        d["grid"] = _loads(d.pop("grid_json"))
        d["cancel_requested"] = bool(d["cancel_requested"])
        return cls(**d)

    @property
    def progress(self) -> float:
        if self.status == "completed":
            return 1.0
        return min(self.sim_t / self.t_end, 1.0) if self.t_end > 0 else 0.0


PROGRESS_FIELDS = (
    "sim_t",
    "steps",
    "frames",
    "elapsed_s",
    "eta_s",
    "hmax",
    "umax",
    "runout",
    "area",
    "vol_in_domain",
    "vol_out",
    "released_m3",
)


class JobRepository:
    """CRUD and atomic state transitions for jobs."""

    def __init__(self, database: Database | Settings | Path):
        self.database = as_database(database)

    def _one(self, job_id: str) -> Mapping[str, Any] | None:
        with self.database.read() as c:
            return (
                c.execute(sa.select(jobs).where(jobs.c.id == job_id)).mappings().first()
            )

    def create(
        self,
        job_id: str,
        name: str,
        dem_id: str,
        scenario: dict[str, Any],
        t_end: float,
        parent_job_id: str | None = None,
        external_ref: str | None = None,
        kind: JobKind = "flow",
    ) -> JobRecord | None:
        """Queue a job, or return ``None`` when another job has this ``external_ref``."""
        values = {
            "id": job_id,
            "name": name,
            "dem_id": dem_id,
            "status": "queued",
            "scenario_json": json.dumps(scenario),
            "t_end": t_end,
            "parent_job_id": parent_job_id,
            "external_ref": external_ref,
            "kind": kind,
            "created_at": now_iso(),
        }
        try:
            with self.database.write() as c:
                c.execute(jobs.insert().values(**values))
        except IntegrityError:
            if external_ref is None or self.by_external_ref(external_ref) is None:
                raise
            return None
        return self.get(job_id)

    def get(self, job_id: str) -> JobRecord | None:
        row = self._one(job_id)
        return None if row is None else JobRecord.from_row(row)

    def by_external_ref(self, external_ref: str) -> JobRecord | None:
        """Job that the client submitted under its own ID."""
        with self.database.read() as c:
            row = (
                c.execute(sa.select(jobs).where(jobs.c.external_ref == external_ref))
                .mappings()
                .first()
            )
        return None if row is None else JobRecord.from_row(row)

    def page(
        self,
        limit: int = 50,
        offset: int = 0,
        statuses: Collection[str] = (),
        external_ref: str | None = None,
        kind: JobKind = "flow",
    ) -> tuple[list[JobRecord], int]:
        """Newest jobs of one kind first, and how many match in total."""
        where = [jobs.c.kind == kind]
        if statuses:
            where.append(jobs.c.status.in_(statuses))
        if external_ref is not None:
            where.append(jobs.c.external_ref == external_ref)
        with self.database.read() as c:
            total = c.execute(
                sa.select(sa.func.count()).select_from(jobs).where(*where)
            ).scalar_one()
            rows = (
                c.execute(
                    sa.select(jobs)
                    .where(*where)
                    .order_by(jobs.c.created_at.desc(), jobs.c.sequence.desc())
                    .limit(limit)
                    .offset(offset)
                )
                .mappings()
                .all()
            )
        return [JobRecord.from_row(row) for row in rows], int(total)

    def queued(self) -> list[str]:
        with self.database.read() as c:
            return list(
                c.execute(
                    sa.select(jobs.c.id)
                    .where(jobs.c.status == "queued")
                    .order_by(jobs.c.created_at, jobs.c.sequence)
                ).scalars()
            )

    def running(self) -> list[JobRecord]:
        with self.database.read() as c:
            rows = (
                c.execute(sa.select(jobs).where(jobs.c.status == "running"))
                .mappings()
                .all()
            )
        return [JobRecord.from_row(row) for row in rows]

    def claim(self, job_id: str, pid: int) -> bool:
        ts = now_iso()
        with self.database.write() as c:
            result = c.execute(
                jobs.update()
                .where(jobs.c.id == job_id, jobs.c.status == "queued")
                .values(status="running", pid=pid, started_at=ts, heartbeat_at=ts)
            )
            return result.rowcount == 1

    def _update(self, job_id: str, **values: Any) -> None:
        with self.database.write() as c:
            c.execute(jobs.update().where(jobs.c.id == job_id).values(**values))

    def set_pid(self, job_id: str, pid: int) -> None:
        self._update(job_id, pid=pid)

    def set_started(
        self, job_id: str, provenance: dict[str, Any], grid: dict[str, Any]
    ) -> None:
        self._update(
            job_id,
            provenance_json=json.dumps(provenance),
            grid_json=json.dumps(grid),
            heartbeat_at=now_iso(),
        )

    def update_progress(self, job_id: str, values: dict[str, Any]) -> None:
        self._update(
            job_id,
            heartbeat_at=now_iso(),
            **{k: values[k] for k in PROGRESS_FIELDS if k in values},
        )

    def add_frame(self, job_id: str, k: int, stats: dict[str, Any]) -> None:
        data = json.dumps(stats)
        with self.database.write() as c:
            if c.dialect.name == "sqlite":
                stmt = sqlite_insert(job_frames).values(
                    job_id=job_id, k=k, stats_json=data
                )
                c.execute(
                    stmt.on_conflict_do_update(
                        index_elements=["job_id", "k"], set_={"stats_json": data}
                    )
                )
            else:
                stmt = mysql_insert(job_frames).values(
                    job_id=job_id, k=k, stats_json=data
                )
                c.execute(stmt.on_duplicate_key_update(stats_json=data))

    def frames(self, job_id: str) -> list[dict[str, Any]]:
        with self.database.read() as c:
            rows = (
                c.execute(
                    sa.select(job_frames.c.stats_json)
                    .where(job_frames.c.job_id == job_id)
                    .order_by(job_frames.c.k)
                )
                .scalars()
                .all()
            )
        return [json.loads(row) for row in rows]

    def frame(self, job_id: str, k: int) -> dict[str, Any] | None:
        """Statistics of one saved state; its file exists before this record does."""
        with self.database.read() as c:
            row = c.execute(
                sa.select(job_frames.c.stats_json).where(
                    job_frames.c.job_id == job_id, job_frames.c.k == k
                )
            ).scalar_one_or_none()
        return json.loads(row) if row else None

    def latest_frame(self, job_id: str) -> dict[str, Any] | None:
        with self.database.read() as c:
            row = c.execute(
                sa.select(job_frames.c.stats_json)
                .where(job_frames.c.job_id == job_id)
                .order_by(job_frames.c.k.desc())
                .limit(1)
            ).scalar_one_or_none()
        return json.loads(row) if row else None

    def finish(self, job_id: str, status: str, error: str | None = None) -> None:
        assert status in FINISHED
        with self.database.write() as c:
            c.execute(
                jobs.update()
                .where(jobs.c.id == job_id, jobs.c.status.in_(ACTIVE))
                .values(status=status, error=error, finished_at=now_iso(), pid=None)
            )

    def request_cancel(self, job_id: str) -> str | None:
        with self.database.write() as c:
            status = c.execute(
                sa.select(jobs.c.status).where(jobs.c.id == job_id).with_for_update()
            ).scalar_one_or_none()
            if status == "queued":
                c.execute(
                    jobs.update()
                    .where(jobs.c.id == job_id)
                    .values(status="cancelled", finished_at=now_iso())
                )
                return "cancelled"
            if status == "running":
                c.execute(
                    jobs.update()
                    .where(jobs.c.id == job_id)
                    .values(cancel_requested=True)
                )
            return status

    def cancel_requested(self, job_id: str) -> bool:
        row = self._one(job_id)
        return bool(row and row["cancel_requested"])

    def mark_stale_interrupted(self, max_age_s: float) -> list[str]:
        cutoff = (datetime.now(UTC) - timedelta(seconds=max_age_s)).isoformat(
            timespec="seconds"
        )
        with self.database.write() as c:
            ids = list(
                c.execute(
                    sa.select(jobs.c.id)
                    .where(
                        jobs.c.status == "running",
                        sa.or_(
                            jobs.c.heartbeat_at.is_(None), jobs.c.heartbeat_at < cutoff
                        ),
                    )
                    .with_for_update()
                ).scalars()
            )
            if ids:
                c.execute(
                    jobs.update()
                    .where(jobs.c.id.in_(ids))
                    .values(
                        status="interrupted",
                        finished_at=now_iso(),
                        pid=None,
                        error="Worker stopped without finishing (server restart?)",
                    )
                )
        return ids

    def mark_all_running_interrupted(self) -> list[str]:
        return self.mark_stale_interrupted(max_age_s=-1e9)

    def delete(self, job_id: str) -> None:
        with self.database.write() as c:
            c.execute(jobs.delete().where(jobs.c.id == job_id))

    def counts(self) -> dict[str, int]:
        with self.database.read() as c:
            return dict(
                c.execute(
                    sa.select(jobs.c.status, sa.func.count()).group_by(jobs.c.status)
                ).all()
            )

    def failed_since(self, since: str) -> int:
        with self.database.read() as c:
            return int(
                c.execute(
                    sa.select(sa.func.count())
                    .select_from(jobs)
                    .where(
                        jobs.c.status.in_(("failed", "interrupted")),
                        sa.func.coalesce(jobs.c.finished_at, jobs.c.created_at)
                        >= since,
                    )
                ).scalar_one()
            )
