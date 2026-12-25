"""Lahar endpoints: preview, submit, list, progress, cancel, duplicate, downloads."""

from typing import Any, Literal, Annotated

from fastapi import File, Form, Query, Response, APIRouter, UploadFile, status
from fastapi.responses import FileResponse, PlainTextResponse

from titan3d.api.deps import LaharsDep, ExternalRef
from titan3d.api.errors import PayloadTooLarge
from titan3d.api.config_files import read_config, yaml_download
from titan3d.api.schemas.lahar import (
    LaharOut,
    LaharPage,
    LaharCreated,
    LaharRequest,
    LaharImportOut,
    LaharPointsOut,
    LaharSectionOut,
    LaharPreviewRequest,
)
from titan3d.api.schemas.simulation import JobStatus


router = APIRouter(prefix="/lahars", tags=["lahars"])

MAX_POINT_FILE_MB = 10
MaxCells = Annotated[
    int, Query(ge=128, le=1600, description="Detail: max cells per side")
]
BUNDLE: dict[int | str, dict[str, Any]] = {200: {"content": {"application/json": {}}}}
SUBMIT_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {"description": "DEM or simulation not found"},
    409: {"description": "DEM not ready, or simulation not completed"},
    422: {"description": "Invalid"},
}
CREATE_RESPONSES = SUBMIT_RESPONSES | {
    200: {
        "model": LaharCreated,
        "description": "This `external_ref` was submitted before: the existing lahar",
    },
    409: {
        "description": "DEM not ready, simulation not completed, or `external_ref` "
        "belongs to another request"
    },
}


@router.post(
    "/preview",
    summary="Streams and starting points before a run (gzipped JSON)",
    response_class=Response,
    responses=BUNDLE
    | SUBMIT_RESPONSES
    | {503: {"description": "Another preview is still being calculated"}},
)
def preview_lahar(
    req: LaharPreviewRequest, lahars: LaharsDep, max_cells: MaxCells = 640
) -> Response:
    """Terrain, streams, proximal zone and starting points, without running a lahar.

    The first preview of an area can take up to a minute; later ones reuse its
    streams. Without an energy cone and points, it shows the streams only."""
    return Response(
        lahars.preview(req, max_cells),
        media_type="application/json",
        headers={"Content-Encoding": "gzip"},
    )


@router.post(
    "/points",
    summary="Read starting points from a file",
    responses={
        413: {"description": f"The file is larger than {MAX_POINT_FILE_MB} MB"},
        422: {"description": "The file has no usable points, or too many"},
    },
)
def read_lahar_points(
    lahars: LaharsDep,
    file: Annotated[
        UploadFile, File(description="GeoPackage, GeoJSON or CSV, at most 10 MB")
    ],
    epsg: Annotated[
        int | None,
        Form(
            ge=1,
            le=999_999,
            description="Coordinate system of a file that does not name its own",
        ),
    ] = None,
    layer: Annotated[
        str | None,
        Form(max_length=200, description="Layer of a GeoPackage with several"),
    ] = None,
) -> LaharPointsOut:
    """Names and coordinates for `points` of a lahar. The server does not keep the file.

    When the file has several point layers or unknown coordinates, `needs` names the
    parameter to add."""
    data = file.file.read(MAX_POINT_FILE_MB * 2**20 + 1)
    if len(data) > MAX_POINT_FILE_MB * 2**20:
        raise PayloadTooLarge(
            f"Files with starting points are limited to {MAX_POINT_FILE_MB} MB."
        )
    return lahars.points(data, epsg, layer)


@router.post(
    "/export",
    summary="Lahar settings as YAML",
    response_class=PlainTextResponse,
    responses={200: {"content": {"application/x-yaml": {}}}},
)
def export_lahar(req: LaharRequest, lahars: LaharsDep) -> PlainTextResponse:
    """Commented YAML for the given settings (download)."""
    return yaml_download(lahars.export_yaml(req), req.name)


@router.post("/import", summary="Validate an uploaded lahar YAML")
async def import_lahar(
    lahars: LaharsDep,
    file: Annotated[UploadFile, File(description="Lahar YAML")],
) -> LaharImportOut:
    """Parse a `lahar.yaml`; returns field-level errors instead of failing.

    The DEM and the simulation that it names may not exist on this server."""
    return lahars.import_yaml(await read_config(file))


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a lahar",
    responses=CREATE_RESPONSES,
)
def create_lahar(
    req: LaharRequest,
    lahars: LaharsDep,
    response: Response,
    external_ref: ExternalRef = None,
) -> LaharCreated:
    """Check the settings against the DEM and queue the lahar. It needs no simulation;
    with source, the deposit of one feeds it."""
    created, new = lahars.create(req, external_ref=external_ref)
    if not new:
        response.status_code = status.HTTP_200_OK
    return created


@router.get("", summary="List lahars")
def list_lahars(
    lahars: LaharsDep,
    status: Annotated[
        list[JobStatus] | None,
        Query(description="Only these states; repeat the parameter for several"),
    ] = None,
    external_ref: Annotated[
        str | None, Query(description="Only the lahar with your own ID")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=2**31)] = 0,
) -> LaharPage:
    """Most recent lahars first, one page at a time."""
    return lahars.page(limit, offset, status or [], external_ref)


@router.get("/{job_id}", summary="Lahar status and progress")
def get_lahar(job_id: str, lahars: LaharsDep) -> LaharOut:
    """Status, live progress, settings, provenance and available artifacts."""
    return lahars.get(job_id)


@router.post("/{job_id}/cancel", summary="Cancel a lahar")
def cancel_lahar(job_id: str, lahars: LaharsDep) -> LaharOut:
    """Cancel a queued lahar, or ask a running one to stop after its current step."""
    return lahars.cancel(job_id)


@router.post(
    "/{job_id}/duplicate",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run the same lahar again",
    responses=CREATE_RESPONSES,
)
def duplicate_lahar(
    job_id: str,
    lahars: LaharsDep,
    response: Response,
    external_ref: ExternalRef = None,
) -> LaharCreated:
    """Queue a new lahar with identical settings."""
    created, new = lahars.duplicate(job_id, external_ref)
    if not new:
        response.status_code = status.HTTP_200_OK
    return created


@router.delete(
    "/{job_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a lahar"
)
def delete_lahar(job_id: str, lahars: LaharsDep) -> Response:
    """Delete a lahar and its artifacts (stops it if running)."""
    lahars.delete(job_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{job_id}/result",
    summary="Viewer bundle (gzipped JSON)",
    response_class=FileResponse,
    responses=BUNDLE,
)
def get_lahar_result(
    job_id: str, lahars: LaharsDep, max_cells: MaxCells = 640
) -> FileResponse:
    """Terrain and the zone of every lahar (full resolution is in the GeoTIFFs)."""
    return FileResponse(
        lahars.result_path(job_id, max_cells),
        media_type="application/json",
        headers={"Content-Encoding": "gzip"},
    )


@router.get(
    "/{job_id}/section",
    summary="Cross-section of the valley",
    responses={
        404: {"description": "Lahar not found"},
        409: {"description": "Not completed, or calculated before version 1.3.0"},
        422: {"description": "No such starting point, or not one place"},
    },
)
def get_lahar_section(
    job_id: str,
    lahars: LaharsDep,
    point: Annotated[
        str | None,
        Query(description="Starting point; with lon and lat, by default any"),
    ] = None,
    lon: Annotated[
        float | None,
        Query(ge=-180, le=180, description="The nearest channel cell is used"),
    ] = None,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    distance_km: Annotated[
        float | None,
        Query(ge=0, description="Along the channel from point, instead of a place"),
    ] = None,
) -> LaharSectionOut:
    """Ground and level of every volume on the lines that LaharZ fills at one place.

    The level only sets the width of the zone: it is not a forecast of the depth."""
    return lahars.section(job_id, point, (lon, lat), distance_km)


LaharArtifact = Literal[
    "zones.tif",
    "zones.geojson",
    "zones.kml",
    "points.geojson",
    "proximal_zone.geojson",
    "streams.tif",
    "probability.tif",
    "probability.geojson",
    "summary.json",
    "lahar.yaml",
    "run.log",
]


@router.get(
    "/{job_id}/files/{name}",
    summary="Download an artifact",
    response_class=FileResponse,
)
def get_lahar_artifact(
    job_id: str, name: LaharArtifact, lahars: LaharsDep
) -> FileResponse:
    """Zones, starting points, energy cone, streams, settings, summary or log.

    The probability files exist only for a lahar with uncertainty."""
    path, media = lahars.artifact_path(job_id, name)
    return FileResponse(path, media_type=media, filename=f"{job_id}_{name}")


COMBINED_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {"description": "Lahar or simulation not found"},
    409: {"description": "Lahar or simulation not completed"},
    422: {"description": "The flow did not reach the area of the lahar"},
}


@router.get(
    "/{job_id}/combined/{simulation_id}",
    summary="Lahar and simulation on one map (gzipped JSON)",
    response_class=FileResponse,
    responses=BUNDLE | COMBINED_RESPONSES,
)
def get_combined(
    job_id: str, simulation_id: str, lahars: LaharsDep, max_cells: MaxCells = 640
) -> FileResponse:
    """Largest depth of a simulation on the grid of a lahar, and the areas that only
    the flow, only the lahar and both cover. The first request takes the longest."""
    return FileResponse(
        lahars.combined_path(job_id, simulation_id, max_cells),
        media_type="application/json",
        headers={"Content-Encoding": "gzip"},
    )


CombinedFile = Literal[
    "combined.tif", "combined.geojson", "combined.kml", "combined.json"
]


@router.get(
    "/{job_id}/combined/{simulation_id}/files/{name}",
    summary="Download the map of a lahar and a simulation",
    response_class=FileResponse,
    responses=COMBINED_RESPONSES,
)
def get_combined_file(
    job_id: str, simulation_id: str, name: CombinedFile, lahars: LaharsDep
) -> FileResponse:
    """The combined map for GIS and Google Earth, or its areas."""
    path, media = lahars.combined_file(job_id, simulation_id, name)
    return FileResponse(
        path, media_type=media, filename=f"{job_id}_{simulation_id}_{name}"
    )
