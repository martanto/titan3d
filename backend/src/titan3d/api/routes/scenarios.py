"""Scenario endpoints: defaults, cost estimate, YAML export/import."""

from typing import Annotated

from fastapi import File, APIRouter, UploadFile
from fastapi.responses import PlainTextResponse

from titan3d.api.deps import ScenariosDep, SimulationsDep
from titan3d.api.config_files import read_config, yaml_download
from titan3d.api.schemas.scenario import RESOLUTION_PRESETS, ScenarioRequest
from titan3d.api.schemas.simulation import ScenarioEstimate, ScenarioImportOut
from titan3d.api.controllers.simulation_controller import estimate


router = APIRouter(prefix="/scenarios", tags=["scenarios"])


@router.get("/default", summary="Default scenario (Semeru summit collapse)")
def default_scenario(scenarios: ScenariosDep) -> ScenarioRequest:
    """A ready-to-run scenario with sensible defaults."""
    return scenarios.default()


@router.get("/presets", summary="Grid-spacing presets [m]")
def resolution_presets() -> dict[str, float]:
    """Quick / standard / fine grid spacing."""
    return RESOLUTION_PRESETS


@router.post("/estimate", summary="Estimate grid size, memory and runtime")
def estimate_scenario(
    req: ScenarioRequest, sims: SimulationsDep, preflight: bool = False
) -> ScenarioEstimate:
    """Rough cost of a scenario before submitting it."""
    if preflight:
        sims.validate_domain(req, preflight=True)
    return estimate(req)


@router.post(
    "/export",
    summary="Scenario as YAML",
    response_class=PlainTextResponse,
    responses={200: {"content": {"application/x-yaml": {}}}},
)
def export_scenario(req: ScenarioRequest, scenarios: ScenariosDep) -> PlainTextResponse:
    """Commented YAML for the given scenario (download)."""
    return yaml_download(scenarios.export_yaml(req), req.name)


@router.post("/import", summary="Validate an uploaded YAML config")
async def import_scenario(
    scenarios: ScenariosDep,
    file: Annotated[UploadFile, File(description="Scenario YAML")],
) -> ScenarioImportOut:
    """Parse a YAML config; returns field-level errors instead of failing."""
    return scenarios.import_yaml(await read_config(file))
