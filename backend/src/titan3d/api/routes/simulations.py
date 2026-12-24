"""Simulation endpoints: submit, list, progress, cancel, duplicate, downloads."""

from typing import Any, Literal, Annotated

from fastapi import Path as PathParam, Query, Response, APIRouter, status
from fastapi.responses import FileResponse

from titan3d.api.deps import SimulationsDep
from titan3d.api.schemas.scenario import ScenarioRequest
from titan3d.api.schemas.simulation import (
    JobStatus,
    FrameStatsOut,
    SimulationOut,
    SimulationPage,
    SimulationCreated,
)


router = APIRouter(prefix="/simulations", tags=["simulations"])


ExternalRef = Annotated[
    str | None,
    Query(
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._-]+$",
        description="Your own ID for this run, accepted once. Sending the same request "
        "with the same ID again returns the existing run, so retries are safe",
    ),
]
SUBMIT_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "model": SimulationCreated,
        "description": "This `external_ref` was submitted before: the existing run",
    },
    409: {"description": "DEM not ready, or `external_ref` belongs to another request"},
    422: {"description": "Invalid"},
}


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a simulation",
    responses=SUBMIT_RESPONSES,
)
def create_simulation(
    req: ScenarioRequest,
    sims: SimulationsDep,
    response: Response,
    external_ref: ExternalRef = None,
) -> SimulationCreated:
    """Validate the scenario against the DEM and queue it."""
    created, new = sims.create(req, external_ref=external_ref)
    if not new:
        response.status_code = status.HTTP_200_OK
    return created


@router.get("", summary="List simulations")
def list_simulations(
    sims: SimulationsDep,
    status: Annotated[
        list[JobStatus] | None,
        Query(description="Only these states; repeat the parameter for several"),
    ] = None,
    external_ref: Annotated[
        str | None, Query(description="Only the simulation with your own ID")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=2**31)] = 0,
) -> SimulationPage:
    """Most recent simulations first, one page at a time."""
    return sims.page(limit, offset, status or [], external_ref)


@router.get("/{job_id}", summary="Simulation status and progress")
def get_simulation(job_id: str, sims: SimulationsDep) -> SimulationOut:
    """Status, live progress, provenance and available artifacts."""
    return sims.get(job_id)


@router.get("/{job_id}/frames", summary="Per-frame statistics so far")
def get_frames(job_id: str, sims: SimulationsDep) -> list[FrameStatsOut]:
    """Frame statistics recorded so far (for live sparklines)."""
    return sims.frames(job_id)


@router.post("/{job_id}/cancel", summary="Cancel a simulation")
def cancel_simulation(job_id: str, sims: SimulationsDep) -> SimulationOut:
    """Cancel a queued job, or ask a running one to stop (within about a second)."""
    return sims.cancel(job_id)


@router.post(
    "/{job_id}/duplicate",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run the same scenario again",
    responses=SUBMIT_RESPONSES,
)
def duplicate_simulation(
    job_id: str,
    sims: SimulationsDep,
    response: Response,
    external_ref: ExternalRef = None,
) -> SimulationCreated:
    """Queue a new simulation with an identical scenario."""
    created, new = sims.duplicate(job_id, external_ref)
    if not new:
        response.status_code = status.HTTP_200_OK
    return created


@router.delete(
    "/{job_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a simulation"
)
def delete_simulation(job_id: str, sims: SimulationsDep) -> Response:
    """Delete a simulation and its artifacts (stops it if running)."""
    sims.delete(job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{job_id}/result",
    summary="Viewer bundle (gzipped JSON)",
    response_class=FileResponse,
    responses={200: {"content": {"application/json": {}}}},
)
def get_result(
    job_id: str,
    sims: SimulationsDep,
    max_cells: Annotated[
        int, Query(ge=128, le=1600, description="Viewer detail: max cells per side")
    ] = 640,
) -> FileResponse:
    """Quantised frames for 3D playback (full-resolution data is in the GeoTIFFs)."""
    path = sims.result_path(job_id, max_cells)
    return FileResponse(
        path, media_type="application/json", headers={"Content-Encoding": "gzip"}
    )


@router.get(
    "/{job_id}/frames/{k}/map",
    summary="Map of one saved state (gzipped JSON)",
    response_class=Response,
    responses={200: {"content": {"application/json": {}}}},
)
def get_frame_map(
    job_id: str,
    k: Annotated[int, PathParam(ge=0, le=10**6, description="Saved state, from 0")],
    sims: SimulationsDep,
    max_cells: Annotated[
        int, Query(ge=128, le=1600, description="Detail: max cells per side")
    ] = 640,
) -> Response:
    """One state in the format of ``/result``, also while the run is going or after it
    stopped early. Its colour scales (`hmax`, `vmax`) hold for this state only."""
    return Response(
        sims.frame_map(job_id, k, max_cells),
        media_type="application/json",
        headers={
            "Content-Encoding": "gzip",
            "Cache-Control": "private, max-age=86400",
        },
    )


Artifact = Literal[
    "max_depth.tif",
    "max_speed.tif",
    "max_solid_depth.tif",
    "max_fluid_depth.tif",
    "max_solid_speed.tif",
    "max_fluid_speed.tif",
    "final_solid_fraction.tif",
    "measurements.csv",
    "inundation.geojson",
    "inundation.kml",
    "scenario.yaml",
    "summary.json",
    "run.log",
    "native.log",
    "native-input.py",
    "native-manifest.json",
]


@router.get(
    "/{job_id}/files/{name}",
    summary="Download an artifact",
    response_class=FileResponse,
)
def get_artifact(job_id: str, name: Artifact, sims: SimulationsDep) -> FileResponse:
    """GeoTIFF maxima, inundation outline, scenario YAML, summary or log."""
    path, media = sims.artifact_path(job_id, name)
    return FileResponse(path, media_type=media, filename=f"{job_id}_{name}")
