"""Lahar jobs: preview, submit, inspect, cancel, duplicate, download."""

import gzip
import json
import uuid
import shutil
import threading
from typing import Any
from pathlib import Path
from functools import partial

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
    PointLayerOut,
    LaharImportOut,
    LaharPointsOut,
    LaharSectionOut,
    LaharProgressOut,
    LaharPreviewRequest,
)
from titan3d.core.lahar_points import NeedsCrs, PointFileError, read_points
from titan3d.core.lahar_section import NO_CHANNELS, CHANNEL_FILE
from titan3d.api.schemas.scenario import PointIn
from titan3d.api.schemas.simulation import GridOut, JobStatus
from titan3d.api.workers.dispatcher import Dispatcher
from titan3d.api.workers.lahar_runner import (
    lahar_places,
    lahar_spacing,
    build_lahar_bundle,
)
from titan3d.api.schemas.scenario_yaml import lahar_to_yaml, lahar_from_yaml
from titan3d.api.workers.lahar_preview import preview_lahar
from titan3d.api.workers.lahar_section import lahar_section
from titan3d.api.workers.lahar_combined import (
    COMBINED_FILES,
    build_combined,
    build_combined_bundle,
)
from titan3d.api.controllers.dem_controller import DemController
from titan3d.api.controllers.job_controller import JobController
from titan3d.api.controllers.scenario_controller import import_errors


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
        "probability.tif": "image/tiff",
        "probability.geojson": "application/geo+json",
        "summary.json": "application/json",
        "lahar.yaml": "application/x-yaml",
        "run.log": "text/plain",
    }

    def __init__(self, settings: Settings, dems: DemController, dispatcher: Dispatcher):
        super().__init__(settings, dems, dispatcher)
        self._previewing = threading.Lock()
        self._combining = threading.Lock()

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

    def stored_request(self, rec: JobRecord) -> dict[str, Any] | None:
        """The same with today's fields: an older version may have saved fewer."""
        try:
            return self.request_of(rec).model_dump(mode="json")
        except Unprocessable:
            return None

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
            external_ref=rec.external_ref,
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
            external_ref=rec.external_ref,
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
    def page(
        self,
        limit: int,
        offset: int,
        statuses: list[JobStatus],
        external_ref: str | None = None,
    ) -> LaharPage:
        """One page of lahars, newest first."""
        records, total = self.repo.page(
            limit, offset, statuses, external_ref, self.kind
        )
        return LaharPage(
            items=[self._summary(rec) for rec in records],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get(self, job_id: str) -> LaharOut:
        """One lahar with progress."""
        return self.to_out(self.record(job_id))

    # ------------------------------------------------------------ settings
    @staticmethod
    def points(data: bytes, epsg: int | None, layer: str | None) -> LaharPointsOut:
        """Starting points of an uploaded file, which the server does not keep."""
        try:
            file = read_points(data, epsg, layer)
        except NeedsCrs:
            return LaharPointsOut(
                points=[], needs="epsg", layer=layer, layers=[], skipped=0
            )
        except PointFileError as exc:
            raise Unprocessable(str(exc)) from exc
        return LaharPointsOut(
            points=[PointIn(name=n, lon=x, lat=y) for n, x, y in file.points],
            needs=None if file.points else "layer",
            layer=file.layer,
            layers=[PointLayerOut(name=n, features=k) for n, k in file.layers],
            skipped=file.skipped,
        )

    @staticmethod
    def export_yaml(req: LaharRequest) -> str:
        """Commented YAML of the settings."""
        return lahar_to_yaml(req)

    @staticmethod
    def import_yaml(text: str) -> LaharImportOut:
        """Parse YAML, returning field-level errors instead of raising.

        The DEM and the Titan3D run may be missing here; submitting checks them.
        """
        try:
            return LaharImportOut(ok=True, lahar=lahar_from_yaml(text))
        except ValueError as exc:
            return LaharImportOut(ok=False, errors=import_errors(exc))

    # ------------------------------------------------------------ commands
    def _size(
        self, req: LaharPreviewRequest
    ) -> tuple[DemRecord, float, tuple[int, int]]:
        """DEM, spacing and grid of a request."""
        dem = self.dems.ready(req.dem_id)
        dx = lahar_spacing(req, self.mosaic(dem))
        return dem, dx, req.domain.grid_shape(dx)

    def _check(
        self, req: LaharPreviewRequest
    ) -> tuple[DemRecord, float, tuple[int, int]]:
        """The same, for a request that this server accepts."""
        dem, dx, (ny, nx) = self._size(req)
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
        self._check_simulation(req.source.simulation_id)
        try:
            return read_flow(self.run_dir(req.source.simulation_id))
        except LaharError as exc:
            raise Unprocessable(str(exc)) from exc

    def _check_simulation(self, simulation_id: str) -> None:
        """Only a completed Titan3D run has a result to use."""
        rec = self.repo.get(simulation_id)
        if rec is None or rec.kind != "flow":
            raise NotFound(f"Simulation '{simulation_id}' not found.")
        if rec.status != "completed":
            raise Conflict(
                f"Simulation is {rec.status}; only a completed one has a result to use."
            )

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
        self,
        req: LaharRequest,
        parent_job_id: str | None = None,
        external_ref: str | None = None,
    ) -> tuple[LaharCreated, bool]:
        """Validate and queue a lahar; return it and whether it is new.

        A lahar keeps its own copy of the Titan3D result, so it can wait, run and run
        again after that run is deleted. A client that repeats a request with the same
        ``external_ref`` gets the lahar of its first request, also after that.
        """
        request = req.model_dump(mode="json")
        if rec := self.submitted(external_ref, request, parent_job_id):
            return self._created(rec, *self._size(req)[1:]), False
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
                request,
                t_end=1.0,  # a lahar has no simulated time: sim_t is the finished share
                parent_job_id=parent_job_id,
                external_ref=external_ref,
                kind=self.kind,
            )
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        if rec is None:  # the same request arrived twice at the same moment
            shutil.rmtree(folder, ignore_errors=True)
            rec = self.submitted(external_ref, request, parent_job_id)
            if rec is None:
                raise Conflict("The lahar with this external_ref was just deleted.")
            return self._created(rec, dx, shape), False
        self.dispatcher.wake()
        return self._created(rec, dx, shape), True

    @staticmethod
    def _created(rec: JobRecord, dx: float, shape: tuple[int, int]) -> LaharCreated:
        return LaharCreated(
            id=rec.id,
            status=rec.status,
            dx=dx,
            grid_shape=shape,
            estimated_cells=shape[0] * shape[1],
        )

    def duplicate(
        self, job_id: str, external_ref: str | None = None
    ) -> tuple[LaharCreated, bool]:
        """Queue a new lahar with the same settings; see :meth:`create`."""
        rec = self.record(job_id)
        return self.create(self.request_of(rec), rec.id, external_ref)

    def cancel(self, job_id: str) -> LaharOut:
        """Cancel a queued lahar or ask a running one to stop."""
        return self.to_out(self.request_cancel(job_id))

    # ----------------------------------------------------------- downloads
    def result_path(self, job_id: str, max_cells: int) -> Path:
        """Viewer bundle of a completed lahar (built on demand per detail level)."""
        return build_lahar_bundle(self.completed_dir(job_id), max_cells)

    def section(
        self,
        job_id: str,
        point: str | None,
        place: tuple[float | None, float | None],
        distance_km: float | None,
    ) -> LaharSectionOut:
        """Cross-sections at a place on, or a distance along, the channel of a lahar."""
        lon, lat = place
        at = (lon, lat) if lon is not None and lat is not None else None
        if (lon is None) != (lat is None) or (at is None) == (distance_km is None):
            raise Unprocessable("Give either lon and lat, or distance_km.")
        if at is None and point is None:
            raise Unprocessable("distance_km needs point, the starting point.")
        folder = self.completed_dir(job_id)
        if not (folder / CHANNEL_FILE).exists():
            raise Conflict(NO_CHANNELS)
        req = self.request_of(self.record(job_id))
        try:
            with self._combining:  # a large grid needs much memory: one at a time
                data = lahar_section(folder, req, point, at, distance_km)
        except LaharError as exc:
            raise Unprocessable(str(exc)) from exc
        return LaharSectionOut.model_validate(data)

    def _combined_dir(self, job_id: str, simulation_id: str) -> Path:
        """Files of the map with a Titan3D run; the caller holds ``_combining``."""
        folder = self.completed_dir(job_id)
        source = self.request_of(self.record(job_id)).source
        # The lahar has its own copy of the run that feeds it, which may be deleted
        kept = folder / FLOW_FILE
        own = source is not None and source.simulation_id == simulation_id
        if own and kept.exists():
            read = partial(FlowResult.load, kept)
        else:
            self._check_simulation(simulation_id)
            read = partial(read_flow, self.run_dir(simulation_id))
        try:
            return build_combined(folder, simulation_id, read)
        except LaharError as exc:
            raise Unprocessable(str(exc)) from exc

    def combined_path(self, job_id: str, simulation_id: str, max_cells: int) -> Path:
        """Viewer bundle of a lahar together with a Titan3D run."""
        with self._combining:  # a large grid needs much memory: one at a time
            folder = self._combined_dir(job_id, simulation_id)
            return build_combined_bundle(folder, max_cells)

    def combined_file(
        self, job_id: str, simulation_id: str, name: str
    ) -> tuple[Path, str]:
        """Path and media type of a file of that map."""
        with self._combining:
            folder = self._combined_dir(job_id, simulation_id)
        return folder / name, COMBINED_FILES[name]
