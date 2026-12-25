"""Launches queued jobs as worker processes and reaps finished ones."""

import time
import asyncio
import multiprocessing as mp
from multiprocessing.process import BaseProcess

from loguru import logger

from titan3d.config import Settings
from titan3d.db.database import Database
from titan3d.db.repositories import JobRepository
from titan3d.api.workers.worker import worker_main
from titan3d.api.workers.native_titan2d import cleanup_native_container


class Dispatcher:
    """Runs at most ``settings.max_concurrent_runs`` worker processes.

    Workers are daemonic ``spawn`` processes: they stop with the server, and any
    job left ``running`` is marked ``interrupted`` on the next start.
    """

    def __init__(
        self, settings: Settings, poll_s: float = 1.0, database: Database | None = None
    ):
        self.settings = settings
        self.jobs = JobRepository(database or settings)
        self.poll_s = poll_s
        self.procs: dict[str, BaseProcess] = {}
        self._launched: dict[str, float] = {}
        self._ctx = mp.get_context("spawn")
        self._task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._last_success: float | None = None

    # ------------------------------------------------------------- lifecycle
    def recover(self) -> None:
        """Mark jobs orphaned by a previous server process as interrupted."""
        ids = self.jobs.mark_all_running_interrupted()
        for jid in ids:
            cleanup_native_container(self.settings.runs_dir / jid)
        if ids:
            logger.warning("marked {} orphaned job(s) interrupted: {}", len(ids), ids)

    def start(self) -> None:
        """Start the polling loop on the running event loop."""
        self._last_success = None
        self._task = asyncio.create_task(self._loop(), name="titan3d-dispatcher")

    @property
    def ready(self) -> bool:
        """Whether the dispatcher has recently polled the database successfully."""
        last_success = self._last_success
        return (
            self._task is not None
            and not self._task.done()
            and last_success is not None
            and time.monotonic() - last_success <= max(5.0, 5 * self.poll_s)
        )

    async def stop(self) -> None:
        """Stop polling and terminate running workers."""
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        for jid, proc in self.procs.items():
            if proc.is_alive():
                logger.warning("terminating worker for job {}", jid)
                proc.terminate()
                proc.join(5)
            cleanup_native_container(self.settings.runs_dir / jid)
            self.jobs.finish(
                jid, "interrupted", "Server stopped while the job was running"
            )
        self.procs.clear()
        self._launched.clear()

    def wake(self) -> None:
        """Check the queue now instead of waiting for the next poll."""
        self._wake.set()

    async def _loop(self) -> None:
        while True:
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - keep dispatching after transient errors
                self._last_success = None
                logger.exception("dispatcher tick failed")
            else:
                self._last_success = time.monotonic()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self.poll_s)
            except TimeoutError:
                pass
            self._wake.clear()

    # ------------------------------------------------------------------ work
    def tick(self) -> None:
        """Reap finished workers, stop overlong ones, recover orphans, launch queued jobs."""
        for jid, proc in list(self.procs.items()):
            if proc.is_alive():
                if not self._over_time(jid):
                    continue
                hours = self.settings.max_run_hours
                logger.warning("stopping job {}: over the limit of {:g} h", jid, hours)
                self.kill(jid)
                # Leaves the status alone if the run finished in the meantime.
                self.jobs.finish(
                    jid,
                    "failed",
                    f"Stopped after {hours:g} h, the time limit of this server",
                )
            proc.join(0)
            rec = self.jobs.get(jid)
            if rec is not None and rec.status == "running":
                cleanup_native_container(self.settings.runs_dir / jid)
                self.jobs.finish(
                    jid, "failed", f"Worker exited unexpectedly (code {proc.exitcode})"
                )
            del self.procs[jid]
            self._launched.pop(jid, None)
        for rec in self.jobs.running():
            if rec.id not in self.procs:
                cleanup_native_container(self.settings.runs_dir / rec.id)
                self.jobs.finish(
                    rec.id, "interrupted", "No worker process for this job"
                )
        free = self.settings.max_concurrent_runs - len(self.procs)
        for jid in self.jobs.queued()[: max(free, 0)]:
            if not self.jobs.claim(jid, pid=0):
                continue
            proc = self._ctx.Process(
                target=worker_main,
                args=(
                    jid,
                    self.settings,
                ),
                name=f"titan3d-job-{jid}",
                daemon=True,
            )
            proc.start()
            self.procs[jid] = proc
            self._launched[jid] = time.monotonic()
            logger.info("launched job {} (pid {})", jid, proc.pid)

    def _over_time(self, job_id: str) -> bool:
        limit = self.settings.max_run_hours * 3600
        return limit > 0 and time.monotonic() - self._launched[job_id] > limit

    def kill(self, job_id: str) -> bool:
        """Terminate a worker immediately (hard cancel)."""
        proc = self.procs.get(job_id)
        if proc is None or not proc.is_alive():
            cleanup_native_container(self.settings.runs_dir / job_id)
            return False
        proc.terminate()
        proc.join(5)
        cleanup_native_container(self.settings.runs_dir / job_id)
        return True
