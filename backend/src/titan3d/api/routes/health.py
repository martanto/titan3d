"""Health check."""

from typing import Literal

from fastapi import Response, APIRouter
from pydantic import BaseModel

from titan3d.api import API_VERSION
from titan3d.version import git_commit, package_version
from titan3d.api.deps import SystemDep, SettingsDep


router = APIRouter(tags=["health"])


class HealthOut(BaseModel):
    """Service status."""

    status: str
    api_version: str
    version: str
    commit: str
    max_concurrent_runs: int


@router.get("/health", summary="Service health and version")
def health(settings: SettingsDep) -> HealthOut:
    """Return service status and version."""
    return HealthOut(
        status="ok",
        api_version=API_VERSION,
        version=package_version(),
        commit=git_commit(),
        max_concurrent_runs=settings.max_concurrent_runs,
    )


class ReadinessOut(BaseModel):
    status: Literal["ready", "not_ready"]
    api_version: str


@router.get(
    "/health/ready",
    summary="Service readiness",
    responses={
        503: {
            "model": ReadinessOut,
            "description": "Dispatcher or database unavailable",
        }
    },
)
async def readiness(system: SystemDep, response: Response) -> ReadinessOut:
    """Use the latest dispatcher poll as a cheap database and scheduling probe."""
    ready = system.dispatcher.ready
    if not ready:
        response.status_code = 503
    return ReadinessOut(
        status="ready" if ready else "not_ready", api_version=API_VERSION
    )
