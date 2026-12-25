"""Lahar jobs: preview, submit, inspect, cancel, duplicate, download."""

import gzip
import json
import uuid
import shutil
import threading
from pathlib import Path

from pydantic import ValidationError

from titan3d.config import Settings
from titan3d.core.dem import DemError
from titan3d.api.errors import Conflict, NotFound, Unprocessable, ServiceUnavailable
from titan3d.core.lahar import LaharError
from titan3d.core.lahar_link import FLOW_FILE, FlowResult, read_flow
from titan3d.db.repositories import DemRecord, JobRecord
from titan3d.api.schemas.lahar import (
    LaharOut,
    LaharPage,
    LaharCreated,
    LaharRequest,
    LaharSummary,
    LaharProgressOut,
    LaharPreviewRequest,
)
from titan3d.api.schemas.simulation import GridOut, JobStatus
from titan3d.api.workers.dispatcher import Dispatcher
from titan3d.api.workers.lahar_runner import (
    lahar_places,
    lahar_spacing,
    build_lahar_bundle,
)
from titan3d.api.workers.lahar_preview import preview_lahar
from titan3d.api.controllers.dem_controller import DemController
from titan3d.api.controllers.job_controller import JobController


PREVIEW_WAIT_S = 60.0
"""How long a preview waits for the one before it."""


class LaharController(JobController):
    """Business logic for lahar endpoints."""

    kind = "lahar"
    noun = "Lahar"
    artifacts = {
        "zones.tif": "image/tiff",
        "zones.geojson": "application/geo+json",
        "zones.kml": "application/vnd.google-earth.kml+xml",
        "points.geojson": "application/geo+json",
        "proximal_zone.geojson": "application/geo+json",
        "streams.tif": "image/tiff",
        "summary.json": "application/json",
        "lahar.yaml": "application/x-yaml",
        "run.log": "text/plain",
    }

    def __init__(self, settings: Settings, dems: DemController, dispatcher: Dispatcher):
        super().__init__(settings, dems, dispatcher)
        self._previewing = threading.Lock()

    # ------------------------------------------------------------ mapping
    @staticmethod
    def request_of(rec: JobRecord) -> LaharRequest:
        """Settings of a job, or :class:`Unprocessable` if this version cannot read them."""
        try:
            return LaharRequest.model_validate(rec.scenario)
        except ValidationError as exc:
            raise Unprocessable(
                f"Lahar '{rec.id}' was saved by an incompatible version of titan3d. "
                "Its files are kept until you delete it."
            ) from exc

    @staticmethod
    def _progress(rec: JobRecord) -> LaharProgressOut:
        return LaharProgressOut(
            fraction=rec.progress, elapsed_s=rec.elapsed_s, eta_s=rec.eta_s
        )

    def to_out(self, rec: JobRecord) -> LaharOut:
        """Response model for a job record."""
        return LaharOut(
            id=rec.id,
            name=rec.name,
            dem_id=rec.dem_id,
            status=rec.status,
            progress=self._progress(rec),
            parent_job_id=rec.parent_job_id,
            created_at=rec.created_at,
            started_at=rec.started_at,
            finished_at=rec.finished_at,
            error=rec.error,
            cancel_requested=rec.cancel_requested,
            request=self.request_of(rec),
            provenance=rec.provenance,
            grid=GridOut.model_validate(rec.grid) if rec.grid else None,
            artifacts=self.files(rec),
        )

    def _summary(self, rec: JobRecord) -> LaharSummary:
        """List entry; also for runs that another version of titan3d saved."""
        try:
            req = self.request_of(rec)
        except Unprocessable:
            req = None
        grid = rec.grid
        return LaharSummary(
            id=rec.id,
            name=rec.name,
            dem_id=rec.dem_id,
            status=rec.status,
            progress=self._progress(rec),
            parent_job_id=rec.parent_job_id,
            created_at=rec.created_at,
            started_at=rec.started_at,
            finished_at=rec.finished_at,
            error=rec.error,
            cancel_requested=rec.cancel_requested,
            flow_type=req.flow_type if req else None,
            volumes_m3=req.volumes_m3 if req else None,
            fractions=req.source.fractions if req and req.source else None,
            simulation_id=req.source.simulation_id if req and req.source else None,
            dx=grid["dx"] if grid else None,
            grid_shape=(grid["ny"], grid["nx"]) if grid else None,
        )

    # ------------------------------------------------------------ queries
    def page(self, limit: int, offset: int, statuses: list[JobStatus]) -> LaharPage:
        """One page of lahars, newest first."""
        records, total = self.repo.page(limit, offset, statuses, kind=self.kind)
        return LaharPage(
            items=[self._summary(rec) for rec in records],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get(self, job_id: str) -> LaharOut:
        """One lahar with progress."""
        return self.to_out(self.record(job_id))

    # ------------------------------------------------------------ commands
    def _check(
        self, req: LaharPreviewRequest
    ) -> tuple[DemRecord, float, tuple[int, int]]:
        """DEM, spacing and grid of a request that this server accepts."""
        dem = self.dems.ready(req.dem_id)
        dx = lahar_spacing(req, self.mosaic(dem))
        ny, nx = req.domain.grid_shape(dx)
        limit = self.settings.max_lahar_cells
        if ny * nx > limit:
            raise Unprocessable(
                f"The grid has {ny * nx:,} cells of {dx:g} m; this server allows "
                f"{limit:,} for a lahar. Use a smaller area or a larger grid spacing."
            )
        try:
            lahar_places(req, self.coarse_grid(dem, req.anchor, req.domain, dx))
        except DemError as exc:
            raise Unprocessable(str(exc)) from exc
        return dem, dx, (ny, nx)

    def _flow(self, req: LaharPreviewRequest) -> FlowResult | None:
        """Result of the Titan3D run that feeds a lahar."""
        if req.source is None:
            return None
        rec = self.repo.get(req.source.simulation_id)
        if rec is None or rec.kind != "flow":
            raise NotFound(f"Simulation '{req.source.simulation_id}' not found.")
        if rec.status != "completed":
            raise Conflict(
                f"Simulation is {rec.status}; only a completed one can feed a lahar."
            )
        try:
            return read_flow(self.run_dir(rec.id))
        except LaharError as exc:
            raise Unprocessable(str(exc)) from exc

    def preview(self, req: LaharPreviewRequest, max_cells: int) -> bytes:
        """Gzipped bundle with the streams and starting points of a request.

        One preview at a time: a large one needs more than 1 GB of memory.
        """
        dem, _, _ = self._check(req)
        flow = self._flow(req)
        if not self._previewing.acquire(timeout=PREVIEW_WAIT_S):
            raise ServiceUnavailable(
                "Another preview is still being calculated. Try again in a moment."
            )
        try:
            data = preview_lahar(
                req, self.mosaic(dem), self.dems.dem_dir(dem.id), max_cells, flow
            )
        except (DemError, LaharError) as exc:
            raise Unprocessable(str(exc)) from exc
        finally:
            self._previewing.release()
        return gzip.compress(json.dumps(data, separators=(",", ":")).encode(), 6)

    def create(
        self, req: LaharRequest, parent_job_id: str | None = None
    ) -> LaharCreated:
        """Validate and queue a lahar.

        A lahar keeps its own copy of the Titan3D result, so it can wait, run and run
        again after that run is deleted.
        """
        _, dx, shape = self._check(req)
        job_id = uuid.uuid4().hex[:12]
        folder = self.run_dir(job_id)
        kept = self.run_dir(parent_job_id) / FLOW_FILE if parent_job_id else None
        try:
            if req.source is not None and kept is not None and kept.exists():
                folder.mkdir(parents=True)
                shutil.copyfile(kept, folder / FLOW_FILE)
            elif (flow := self._flow(req)) is not None:
                folder.mkdir(parents=True)
                flow.save(folder / FLOW_FILE)
            rec = self.repo.create(
                job_id,
                req.name,
                req.dem_id,
                req.model_dump(mode="json"),
                t_end=1.0,  # a lahar has no simulated time: sim_t is the finished share
                parent_job_id=parent_job_id,
                kind=self.kind,
            )
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        assert rec is not None  # only an external_ref can be taken
        self.dispatcher.wake()
        return LaharCreated(
            id=rec.id,
            status=rec.status,
            dx=dx,
            grid_shape=shape,
            estimated_cells=shape[0] * shape[1],
        )

    def duplicate(self, job_id: str) -> LaharCreated:
        """Queue a new lahar with the same settings."""
        rec = self.record(job_id)
        return self.create(self.request_of(rec), rec.id)

    def cancel(self, job_id: str) -> LaharOut:
        """Cancel a queued lahar or ask a running one to stop."""
        return self.to_out(self.request_cancel(job_id))

    # ----------------------------------------------------------- downloads
    def result_path(self, job_id: str, max_cells: int) -> Path:
        """Viewer bundle of a completed lahar (built on demand per detail level)."""
        return build_lahar_bundle(self.completed_dir(job_id), max_cells)
