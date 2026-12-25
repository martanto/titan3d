"""Child-process entry point: runs one job of either kind.

Wires progress, cancellation and the final status of a job to the database.
"""

import os
import sys
import time
import traceback
from typing import Any

from loguru import logger

from titan3d.config import Settings
from titan3d.logging import setup_logging
from titan3d.core.dem import DemError
from titan3d.db.database import Database
from titan3d.core.scenario import Progress, RunCancelled
from titan3d.core.lahar_link import FLOW_FILE, FlowResult
from titan3d.db.repositories import (
    DemRecord,
    JobRecord,
    DemRepository,
    JobRepository,
)
from titan3d.api.schemas.lahar import LaharRequest
from titan3d.api.workers.runner import execute_run
from titan3d.api.schemas.scenario import ScenarioRequest
from titan3d.api.workers.lahar_runner import execute_lahar


POLL_S = 1.0
"""Time between two looks at the database for a request to cancel."""


class _Job:
    """One job with its DEM and its callbacks to the database."""

    def __init__(
        self, settings: Settings, jobs: JobRepository, job: JobRecord, dem: DemRecord
    ):
        self.settings, self.jobs, self.job, self.dem = settings, jobs, job, dem
        self.run_dir = settings.runs_dir / job.id
        self._checked = 0.0
        self._cancelled = False

    def should_cancel(self) -> bool:
        now = time.monotonic()
        if now - self._checked >= POLL_S:
            self._checked = now
            self._cancelled = self.jobs.cancel_requested(self.job.id)
        return self._cancelled

    def started(self, prov: dict[str, Any], grid: dict[str, Any]) -> None:
        self.jobs.set_started(self.job.id, prov, grid)

    def update(self, **values: Any) -> None:
        self.jobs.update_progress(self.job.id, values)


def _run_flow(run: _Job) -> None:
    req = ScenarioRequest.model_validate(run.job.scenario)
    frames_logged = 0

    def on_progress(p: Progress) -> None:
        nonlocal frames_logged
        values: dict[str, Any] = {
            "sim_t": p.sim_t,
            "steps": p.steps,
            "frames": p.frames,
            "elapsed_s": p.elapsed_s,
            "eta_s": p.eta_s,
        }
        if p.latest is not None:
            s = p.latest
            values |= {
                "hmax": s.hmax,
                "umax": s.umax,
                "runout": s.runout,
                "area": s.area,
                "vol_in_domain": s.vol,
                "vol_out": s.vol_out,
                "released_m3": s.released_m3,
            }
            if p.frames > frames_logged:
                run.jobs.add_frame(run.job.id, p.frames - 1, s.to_dict())
                frames_logged = p.frames
        run.update(**values)

    summary = execute_run(
        req,
        run.settings.resolve_path(run.dem.mosaic_path or ""),
        run.run_dir,
        dem_info=run.dem.info,
        dem_name=run.dem.name,
        on_started=run.started,
        on_progress=on_progress,
        should_cancel=run.should_cancel,
        settings=run.settings,
        material=run.settings.dems_dir / run.dem.id / "material.tif"
        if req.material.bed_classes
        else None,
    )
    run.update(
        sim_t=req.t_end, frames=summary["frames"], steps=summary["steps"], eta_s=0.0
    )


def _run_lahar(run: _Job) -> None:
    req = LaharRequest.model_validate(run.job.scenario)
    started = time.monotonic()
    written = float("-inf")

    def on_progress(done: float, elapsed: float, eta: float | None) -> None:
        nonlocal written
        now = time.monotonic()
        if now - written >= POLL_S:  # a small lahar takes only milliseconds
            written = now
            run.update(sim_t=done, elapsed_s=elapsed, eta_s=eta)

    execute_lahar(
        req,
        run.settings.resolve_path(run.dem.mosaic_path or ""),
        run.run_dir,
        dem_info=run.dem.info,
        dem_name=run.dem.name,
        on_started=run.started,
        on_progress=on_progress,
        should_cancel=run.should_cancel,
        source=FlowResult.load(run.run_dir / FLOW_FILE) if req.source else None,
    )
    run.update(sim_t=1.0, elapsed_s=time.monotonic() - started, eta_s=0.0)


def worker_main(job_id: str, settings: Settings) -> None:
    """Run one job using its own database engine."""
    run_dir = settings.runs_dir / job_id
    run_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(settings.log_level, run_dir / "run.log")
    database = Database(settings)
    jobs, dems = JobRepository(database), DemRepository(database)
    job = jobs.get(job_id)
    if job is None:
        logger.error("job {} not found", job_id)
        database.dispose()
        return
    jobs.set_pid(job_id, os.getpid())
    try:
        dem = dems.get(job.dem_id)
        if dem is None or dem.status != "ready" or not dem.mosaic_path:
            raise DemError(f"DEM '{job.dem_id}' is not ready.")
        logger.info("{} job {} started: {}", job.kind, job_id, job.name)
        (_run_lahar if job.kind == "lahar" else _run_flow)(
            _Job(settings, jobs, job, dem)
        )
        jobs.finish(job_id, "completed")
        logger.info("job {} completed", job_id)
    except RunCancelled:
        jobs.finish(job_id, "cancelled")
        logger.warning("job {} cancelled", job_id)
    except Exception as exc:  # noqa: BLE001 - every failure must be recorded
        logger.error("job {} failed: {}\n{}", job_id, exc, traceback.format_exc())
        jobs.finish(job_id, "failed", f"{type(exc).__name__}: {exc}")
        sys.exit(1)
    finally:
        database.dispose()
