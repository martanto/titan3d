"""Simulation jobs: submit, inspect, cancel, duplicate, download."""

import gzip
import json
import math
import uuid
import shutil
from typing import Any
from pathlib import Path

from pydantic import ValidationError

from titan3d.config import Settings
from titan3d.core.dem import DemError, load_domain, lonlat_to_xy
from titan3d.api.errors import Conflict, NotFound, Unprocessable
from titan3d.core.params import FlowModel
from titan3d.db.repositories import DemRecord, JobRecord, JobRepository
from titan3d.api.workers.runner import run_cpus, frame_map, build_bundle, build_scenario
from titan3d.api.schemas.scenario import Engine, StoredScenario, ScenarioRequest
from titan3d.api.schemas.simulation import (
    GridOut,
    JobStatus,
    ProgressOut,
    RuntimeClass,
    FrameStatsOut,
    SimulationOut,
    SimulationPage,
    ScenarioEstimate,
    SimulationCreated,
    SimulationSummary,
)
from titan3d.api.workers.dispatcher import Dispatcher
from titan3d.api.workers.native_titan2d import (
    native_dem_region,
    native_request_region,
    native_runtime_problem,
)
from titan3d.api.controllers.dem_controller import DemController


ARTIFACTS = {
    "max_depth.tif": "image/tiff",
    "max_speed.tif": "image/tiff",
    "max_solid_depth.tif": "image/tiff",
    "max_fluid_depth.tif": "image/tiff",
    "max_solid_speed.tif": "image/tiff",
    "max_fluid_speed.tif": "image/tiff",
    "final_solid_fraction.tif": "image/tiff",
    "measurements.csv": "text/csv",
    "inundation.geojson": "application/geo+json",
    "inundation.kml": "application/vnd.google-earth.kml+xml",
    "scenario.yaml": "application/x-yaml",
    "summary.json": "application/json",
    "run.log": "text/plain",
    "native.log": "text/plain",
    "native-input.py": "text/plain",
    "native-manifest.json": "application/json",
}

# Throughput of the Numba backend measured on the development machine
# (cell-steps per second) and the share of the domain typically active.
_CELL_STEPS_PER_S = {"numba": 6.0e6, "numpy": 0.5e6}
_ACTIVE_FRACTION = 0.3
_TYPICAL_SPEED = 60.0  # m/s, for the time-step estimate


def _phase_volumes(req: ScenarioRequest) -> dict[str, float] | None:
    if req.model != FlowModel.PITMAN_LE:
        return None
    solid = req.solid_volume_m3()
    return {"solid": solid, "fluid": req.released_volume_m3() - solid}


def estimate(req: ScenarioRequest) -> ScenarioEstimate:
    """Rough cost of a scenario (grid size, memory, runtime class)."""
    ny, nx = req.grid_shape()
    cells = ny * nx
    n = req.numerics
    if n.engine == Engine.TITAN2D:
        return ScenarioEstimate(
            grid_shape=(ny, nx),
            cells=cells,
            memory_mb=round(cells * 8 * 8 / 1e6, 1),
            released_m3=req.released_volume_m3(),
            frames=math.ceil(req.t_end / req.output_every) + 1,
            runtime_class="depends on native AMR",
            phase_released_m3=_phase_volumes(req),
        )
    # The Titan2D method uses a fixed Courant number of 0.25.
    cfl = 0.25 if req.uses_titan2d_method else n.cfl
    dt = cfl * n.dx / _TYPICAL_SPEED
    steps = req.t_end / dt
    rate = _CELL_STEPS_PER_S[n.backend.value]
    arrays = 16
    if req.model == FlowModel.PITMAN_LE:
        # Conservative first-order estimate pending measured throughput.
        rate = 100_000
        steps *= 4
        arrays = 48
    seconds = cells * _ACTIVE_FRACTION * steps / rate
    cls: RuntimeClass = (
        "seconds"
        if seconds < 60
        else "minutes"
        if seconds < 600
        else "tens of minutes"
        if seconds < 3600
        else "hours"
    )
    bytes_per = 4 if n.precision.value == "float32" else 8
    return ScenarioEstimate(
        grid_shape=(ny, nx),
        cells=cells,
        memory_mb=round(cells * bytes_per * arrays / 1e6, 1),
        released_m3=req.released_volume_m3(),
        frames=int(req.t_end / req.output_every) + 1,
        runtime_class=cls,
        phase_released_m3=_phase_volumes(req),
    )


class SimulationController:
    """Business logic for simulation endpoints."""

    def __init__(self, settings: Settings, dems: DemController, dispatcher: Dispatcher):
        self.settings = settings
        self.dems = dems
        self.dispatcher = dispatcher
        self.repo = JobRepository(dems.repo.database)

    # ------------------------------------------------------------ mapping
    def run_dir(self, job_id: str) -> Path:
        """Artifact directory of a job."""
        return self.settings.runs_dir / job_id

    @staticmethod
    def scenario_of(rec: JobRecord) -> StoredScenario:
        """Scenario of a job, or :class:`Unprocessable` if this version cannot read it."""
        try:
            return StoredScenario.model_validate(rec.scenario)
        except ValidationError as exc:
            raise Unprocessable(
                f"Simulation '{rec.id}' was saved by an incompatible version of titan3d. "
                "Its files are kept until you delete it."
            ) from exc

    def to_out(self, rec: JobRecord) -> SimulationOut:
        """Response model for a job record."""
        d = self.run_dir(rec.id)
        artifacts = (
            [n for n in ARTIFACTS if (d / n).exists()] if rec.status != "queued" else []
        )
        scenario = self.scenario_of(rec)
        latest = (
            self.repo.latest_frame(rec.id)
            if scenario.model == FlowModel.PITMAN_LE and rec.frames
            else None
        )
        return SimulationOut(
            id=rec.id,
            name=rec.name,
            dem_id=rec.dem_id,
            status=rec.status,
            scenario=scenario,
            progress=self._progress(rec, latest.get("phase") if latest else None),
            provenance=rec.provenance,
            grid=GridOut.model_validate(rec.grid) if rec.grid else None,
            parent_job_id=rec.parent_job_id,
            external_ref=rec.external_ref,
            created_at=rec.created_at,
            started_at=rec.started_at,
            finished_at=rec.finished_at,
            error=rec.error,
            cancel_requested=rec.cancel_requested,
            artifacts=artifacts,
        )

    @staticmethod
    def _progress(rec: JobRecord, phase: dict[str, float] | None = None) -> ProgressOut:
        return ProgressOut(
            fraction=rec.progress,
            sim_t=rec.sim_t,
            t_end=rec.t_end,
            steps=rec.steps,
            frames=rec.frames,
            elapsed_s=rec.elapsed_s,
            eta_s=rec.eta_s,
            hmax=rec.hmax,
            umax=rec.umax,
            runout=rec.runout,
            area=rec.area,
            vol_in_domain=rec.vol_in_domain,
            vol_out=rec.vol_out,
            released_m3=rec.released_m3,
            phase=phase,
        )

    def _summary(self, rec: JobRecord) -> SimulationSummary:
        """List entry; also for runs that another version of titan3d saved."""
        try:
            scenario = self.scenario_of(rec)
        except Unprocessable:
            scenario = None
        grid = rec.grid or {}
        return SimulationSummary(
            id=rec.id,
            name=rec.name,
            dem_id=rec.dem_id,
            status=rec.status,
            model=scenario.model if scenario else None,
            engine=scenario.numerics.engine if scenario else None,
            dx=scenario.numerics.dx if scenario else None,
            t_end=rec.t_end,
            grid_shape=(grid["ny"], grid["nx"]) if grid else None,
            progress=self._progress(rec),
            parent_job_id=rec.parent_job_id,
            external_ref=rec.external_ref,
            created_at=rec.created_at,
            started_at=rec.started_at,
            finished_at=rec.finished_at,
            error=rec.error,
            cancel_requested=rec.cancel_requested,
        )

    def record(self, job_id: str) -> JobRecord:
        """Job or :class:`NotFound`."""
        rec = self.repo.get(job_id)
        if rec is None:
            raise NotFound(f"Simulation '{job_id}' not found.")
        return rec

    # ------------------------------------------------------------ queries
    def page(
        self,
        limit: int,
        offset: int,
        statuses: list[JobStatus],
        external_ref: str | None,
    ) -> SimulationPage:
        """One page of simulations, newest first."""
        records, total = self.repo.page(limit, offset, statuses, external_ref)
        return SimulationPage(
            items=[self._summary(rec) for rec in records],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get(self, job_id: str) -> SimulationOut:
        """One simulation with progress."""
        return self.to_out(self.record(job_id))

    def frames(self, job_id: str) -> list[FrameStatsOut]:
        """Per-frame statistics recorded so far."""
        self.record(job_id)
        return [FrameStatsOut.model_validate(s) for s in self.repo.frames(job_id)]

    # ------------------------------------------------------------ commands
    @staticmethod
    def _check_material(req: ScenarioRequest, rec: DemRecord) -> None:
        """Every class of the scenario must occur in the DEM's material map."""
        if not req.material.bed_classes:
            return
        material = (rec.info or {}).get("material")
        if not material:
            raise Unprocessable(
                "The scenario has bed friction per surface class, but this DEM has no material map."
            )
        known = {int(code) for code in material["shares"]}
        missing = sorted({c.code for c in req.material.bed_classes} - known)
        if missing:
            raise Unprocessable(
                f"The material map has no class {', '.join(map(str, missing))}; it has {', '.join(map(str, sorted(known)))}."
            )

    def validate_domain(self, req: ScenarioRequest, *, preflight: bool = False) -> None:
        """Check the grid size, and DEM coverage on a coarse grid, at submit time."""
        ny, nx = req.grid_shape()
        limit = self.settings.max_cells
        if ny * nx > limit:
            raise Unprocessable(
                f"The grid has {ny * nx:,} cells; this server allows {limit:,}. "
                "Use a larger grid spacing or a smaller area."
            )
        rec = self.dems.ready(req.dem_id)
        self._check_material(req, rec)
        try:
            run_cpus(req, self.settings)
        except ValueError as exc:
            raise Unprocessable(str(exc)) from exc
        if req.numerics.engine == Engine.TITAN2D:
            problem = native_runtime_problem(self.settings, refresh=not preflight)
            if problem:
                raise Unprocessable(problem)
            mosaic = self.settings.resolve_path(rec.mosaic_path or "")
            try:
                native_request_region(mosaic, req)
                if not preflight:
                    native_dem_region(
                        mosaic,
                        build_scenario(req, mosaic, self.dems.material_path(rec)),
                    )
            except (DemError, OSError) as exc:
                raise Unprocessable(str(exc)) from exc
            return
        d = req.domain
        coarse = max(
            (d.west_km + d.east_km) * 1000 / 96, (d.south_km + d.north_km) * 1000 / 96
        )
        try:
            grid = load_domain(
                self.settings.resolve_path(rec.mosaic_path or ""),
                req.anchor,
                (d.west_km, d.east_km, d.south_km, d.north_km),
                max(coarse, req.numerics.dx),
            )
        except DemError as exc:
            raise Unprocessable(str(exc)) from exc
        sources = [("Pile", p.lon, p.lat) for p in req.piles]
        sources += [("Flux source", f.lon, f.lat) for f in req.flux_sources]
        sources += [("Point", p.lon, p.lat) for p in req.measurements.points]
        sources += [
            ("Discharge line", q.lon, q.lat)
            for p in req.measurements.planes
            for q in (p.a, p.b)
        ]
        for k, (what, lon, lat) in enumerate(sources):
            x, y = lonlat_to_xy(grid.crs or "", lon, lat)
            if not grid.contains(x, y):
                raise Unprocessable(
                    f"{what} {k + 1} at ({lon:.5f}, {lat:.5f}) lies outside the domain."
                )

    def create(
        self,
        req: ScenarioRequest,
        parent_job_id: str | None = None,
        external_ref: str | None = None,
    ) -> tuple[SimulationCreated, bool]:
        """Validate and queue a simulation; return it and whether it is new.

        A client that repeats a request with the same ``external_ref`` gets the run
        of its first request, so it can safely retry after a lost answer.
        """
        scenario = req.model_dump(mode="json")
        if rec := self._submitted(external_ref, scenario, parent_job_id):
            return self._created(rec, req), False
        self.validate_domain(req)
        rec = self.repo.create(
            uuid.uuid4().hex[:12],
            req.name,
            req.dem_id,
            scenario,
            req.t_end,
            parent_job_id,
            external_ref,
        )
        if rec is None:  # the same request arrived twice at the same moment
            rec = self._submitted(external_ref, scenario, parent_job_id)
            if rec is None:
                raise Conflict("The run with this external_ref was just deleted.")
            return self._created(rec, req), False
        self.dispatcher.wake()
        return self._created(rec, req), True

    def _submitted(
        self,
        external_ref: str | None,
        scenario: dict[str, Any],
        parent_job_id: str | None,
    ) -> JobRecord | None:
        """Run already submitted under this reference; it must be the same request."""
        rec = self.repo.by_external_ref(external_ref) if external_ref else None
        if rec and (rec.scenario, rec.parent_job_id) != (scenario, parent_job_id):
            raise Conflict(
                f"external_ref '{external_ref}' already belongs to simulation "
                f"'{rec.id}', which is a different request. Use a new external_ref."
            )
        return rec

    @staticmethod
    def _created(rec: JobRecord, req: ScenarioRequest) -> SimulationCreated:
        ny, nx = req.grid_shape()
        return SimulationCreated(
            id=rec.id,
            status=rec.status,
            estimated_cells=ny * nx,
            grid_shape=(ny, nx),
        )

    def duplicate(
        self, job_id: str, external_ref: str | None = None
    ) -> tuple[SimulationCreated, bool]:
        """Queue a new run with the same scenario; see :meth:`create`."""
        rec = self.record(job_id)
        try:
            req = ScenarioRequest.model_validate(rec.scenario)
        except ValidationError as exc:
            raise Unprocessable(
                "This version of titan3d cannot repeat this run, because its settings "
                "are no longer supported. Open them in Setup and run a new simulation."
            ) from exc
        return self.create(req, rec.id, external_ref)

    def cancel(self, job_id: str) -> SimulationOut:
        """Cancel a queued job or ask a running one to stop."""
        self.record(job_id)
        self.repo.request_cancel(job_id)
        return self.get(job_id)

    def delete(self, job_id: str) -> None:
        """Delete a job and its artifacts (stopping it first if running)."""
        rec = self.record(job_id)
        if rec.status in ("queued", "running"):
            self.repo.request_cancel(job_id)
            self.dispatcher.kill(job_id)
            self.repo.finish(job_id, "cancelled", "Deleted while running")
        self.repo.delete(job_id)
        shutil.rmtree(self.run_dir(job_id), ignore_errors=True)

    # ----------------------------------------------------------- downloads
    def result_path(self, job_id: str, max_cells: int) -> Path:
        """Viewer bundle of a completed run (built on demand per detail level)."""
        rec = self.record(job_id)
        if rec.status != "completed":
            raise Conflict(
                f"Simulation is {rec.status}; results exist only when completed."
            )
        return build_bundle(self.run_dir(job_id), max_cells)

    def frame_map(self, job_id: str, k: int, max_cells: int) -> bytes:
        """Gzipped viewer bundle with one saved state of a run in any status."""
        rec = self.record(job_id)
        stats = self.repo.frame(job_id, k)
        if stats is None:
            raise NotFound(
                f"State {k} is not saved; simulation '{job_id}' has {rec.frames} so far."
            )
        try:
            data = frame_map(
                self.run_dir(job_id), k, stats, self.scenario_of(rec).model, max_cells
            )
        except FileNotFoundError as exc:
            raise NotFound(
                "This run was stopped in an earlier version of titan3d, which kept no "
                "terrain for its maps."
            ) from exc
        return gzip.compress(json.dumps(data, separators=(",", ":")).encode(), 6)

    def artifact_path(self, job_id: str, name: str) -> tuple[Path, str]:
        """Path and media type of a downloadable artifact."""
        self.record(job_id)
        if name not in ARTIFACTS:
            raise NotFound(f"Unknown artifact '{name}'.")
        p = self.run_dir(job_id) / name
        if not p.exists():
            raise NotFound(f"'{name}' is not available for this simulation.")
        return p, ARTIFACTS[name]
