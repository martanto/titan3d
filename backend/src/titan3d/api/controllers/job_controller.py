"""What simulations and lahars share: records, files, cancelling and deleting."""

import shutil
from typing import Any, ClassVar
from pathlib import Path

from titan3d.config import Settings
from titan3d.core.dem import DemError, load_domain
from titan3d.core.grid import Grid
from titan3d.api.errors import Conflict, NotFound, Unprocessable
from titan3d.db.repositories import JobKind, DemRecord, JobRecord, JobRepository
from titan3d.api.schemas.scenario import DomainIn
from titan3d.api.workers.dispatcher import Dispatcher
from titan3d.api.controllers.dem_controller import DemController


class JobController:
    """Jobs of one kind. A job of another kind does not exist here."""

    kind: ClassVar[JobKind]
    noun: ClassVar[str]
    artifacts: ClassVar[dict[str, str]]
    """Media type of each file that can be downloaded."""

    def __init__(self, settings: Settings, dems: DemController, dispatcher: Dispatcher):
        self.settings = settings
        self.dems = dems
        self.dispatcher = dispatcher
        self.repo = JobRepository(dems.repo.database)

    def run_dir(self, job_id: str) -> Path:
        """Artifact directory of a job."""
        return self.settings.runs_dir / job_id

    def record(self, job_id: str) -> JobRecord:
        """Job or :class:`NotFound`."""
        rec = self.repo.get(job_id)
        if rec is None or rec.kind != self.kind:
            raise NotFound(f"{self.noun} '{job_id}' not found.")
        return rec

    def stored_request(self, rec: JobRecord) -> dict[str, Any] | None:
        """Settings of a job, to compare with those of a new one."""
        return rec.scenario

    def submitted(
        self,
        external_ref: str | None,
        request: dict[str, Any],
        parent_job_id: str | None,
    ) -> JobRecord | None:
        """Job already submitted under this reference; it must be the same request.

        Simulations and lahars share the references: each serves one job.
        """
        rec = self.repo.by_external_ref(external_ref) if external_ref else None
        same = (self.kind, request, parent_job_id)
        if rec and (
            rec.kind != self.kind
            or (rec.kind, self.stored_request(rec), rec.parent_job_id) != same
        ):
            noun = "lahar" if rec.kind == "lahar" else "simulation"
            raise Conflict(
                f"external_ref '{external_ref}' already belongs to {noun} "
                f"'{rec.id}', which is a different request. Use a new external_ref."
            )
        return rec

    def files(self, rec: JobRecord) -> list[str]:
        """Names of the files that exist for a job."""
        if rec.status == "queued":
            return []
        folder = self.run_dir(rec.id)
        return [name for name in self.artifacts if (folder / name).exists()]

    def mosaic(self, rec: DemRecord) -> Path:
        """Stitched GeoTIFF of a DEM."""
        return self.settings.resolve_path(rec.mosaic_path or "")

    def coarse_grid(
        self, dem: DemRecord, anchor: tuple[float, float], domain: DomainIn, dx: float
    ) -> Grid:
        """Quick look at the area with at most 96 cells per side.

        Raises:
            Unprocessable: If the DEM does not cover it.
        """
        west, east, south, north = domain.extents_km
        coarse = max((west + east) * 1000 / 96, (south + north) * 1000 / 96, dx)
        try:
            return load_domain(
                self.mosaic(dem), anchor, (west, east, south, north), coarse
            )
        except DemError as exc:
            raise Unprocessable(str(exc)) from exc

    def request_cancel(self, job_id: str) -> JobRecord:
        """Cancel a queued job or ask a running one to stop."""
        self.record(job_id)
        self.repo.request_cancel(job_id)
        return self.record(job_id)

    def delete(self, job_id: str) -> None:
        """Delete a job and its artifacts (stopping it first if running)."""
        rec = self.record(job_id)
        if rec.status in ("queued", "running"):
            self.repo.request_cancel(job_id)
            self.dispatcher.kill(job_id)
            self.repo.finish(job_id, "cancelled", "Deleted while running")
        self.repo.delete(job_id)
        shutil.rmtree(self.run_dir(job_id), ignore_errors=True)

    def completed_dir(self, job_id: str) -> Path:
        """Artifact directory of a completed job, else :class:`Conflict`."""
        rec = self.record(job_id)
        if rec.status != "completed":
            raise Conflict(
                f"{self.noun} is {rec.status}; results exist only when completed."
            )
        return self.run_dir(job_id)

    def artifact_path(self, job_id: str, name: str) -> tuple[Path, str]:
        """Path and media type of a downloadable artifact."""
        self.record(job_id)
        if name not in self.artifacts:
            raise NotFound(f"Unknown artifact '{name}'.")
        path = self.run_dir(job_id) / name
        if not path.exists():
            raise NotFound(f"'{name}' is not available for this {self.noun.lower()}.")
        return path, self.artifacts[name]
