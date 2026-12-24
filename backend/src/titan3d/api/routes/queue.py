"""Simulation queue status."""

from fastapi import APIRouter

from titan3d.api.deps import SystemDep
from titan3d.api.schemas.system import QueueOut


router = APIRouter(tags=["queue"])


@router.get(
    "/queue",
    summary="Current job queue and worker capacity",
    responses={503: {"description": "Queue unavailable"}},
)
def queue_status(system: SystemDep) -> QueueOut:
    """Return current aggregate counts without individual simulation details."""
    return system.queue_status()
