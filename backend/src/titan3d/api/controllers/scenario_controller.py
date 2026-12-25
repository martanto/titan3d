"""Scenario helpers: defaults, estimates, YAML import/export."""

from pydantic import ValidationError

from titan3d.api.schemas.scenario import ScenarioRequest
from titan3d.api.schemas.simulation import ImportErrorItem, ScenarioImportOut
from titan3d.api.schemas.scenario_yaml import scenario_to_yaml, scenario_from_yaml


def import_errors(exc: ValueError) -> list[ImportErrorItem]:
    """What is wrong with an imported configuration, field by field."""
    if not isinstance(exc, ValidationError):
        return [ImportErrorItem(loc="(file)", msg=str(exc))]
    return [
        ImportErrorItem(
            loc=".".join(str(p) for p in e["loc"]) or "(root)", msg=e["msg"]
        )
        for e in exc.errors()
    ]


class ScenarioController:
    """Business logic for scenario endpoints."""

    def default(self) -> ScenarioRequest:
        """The default Semeru scenario."""
        return ScenarioRequest()

    def export_yaml(self, req: ScenarioRequest) -> str:
        """Commented YAML for a scenario."""
        return scenario_to_yaml(req)

    def import_yaml(self, text: str) -> ScenarioImportOut:
        """Parse YAML, returning field-level errors instead of raising."""
        try:
            return ScenarioImportOut(ok=True, scenario=scenario_from_yaml(text))
        except ValueError as exc:
            return ScenarioImportOut(ok=False, errors=import_errors(exc))
