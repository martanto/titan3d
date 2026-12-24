"""What this server can run."""

from fastapi import APIRouter

from titan3d.api.deps import SystemDep
from titan3d.api.schemas.system import CapabilitiesOut


router = APIRouter(tags=["system"])


@router.get("/capabilities", summary="Available engines and CPU limit")
def capabilities(system: SystemDep) -> CapabilitiesOut:
    """Engines that can run now and the CPUs one run may use."""
    return system.capabilities()
