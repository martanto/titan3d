"""YAML import/export of :class:`ScenarioRequest` and :class:`LaharRequest`.

The file carries a ``schema_version`` and a commented header listing every field
with its unit, so a downloaded config is self-describing and can be edited by
hand, loaded back into the UI, or run with ``titan3d run --config``.
"""

from enum import Enum
from typing import Any
from pathlib import Path

import yaml
from pydantic import BaseModel

from titan3d.config import COMMAND
from titan3d.version import package_version
from titan3d.api.schemas.lahar import LaharRequest
from titan3d.api.schemas.scenario import ScenarioRequest


_LISTS = {"piles", "flux_sources", "planes", "points"}


def _field_docs(model: type[BaseModel], prefix: str = "") -> list[str]:
    lines = []
    for name, f in model.model_fields.items():
        ann = f.annotation
        # The model of a list, or of an optional section
        parts = getattr(ann, "__args__", (ann,))
        sub = parts[0] if name in _LISTS or type(None) in parts else ann
        if isinstance(sub, type) and issubclass(sub, BaseModel):
            label = f"{prefix}{name}[]" if name in _LISTS else f"{prefix}{name}"
            lines.append(f"#   {label}:")
            lines.extend(_field_docs(sub, prefix + "  "))
            continue
        desc = f.description or ""
        choices = ""
        if isinstance(ann, type) and issubclass(ann, Enum):
            choices = " (" + " | ".join(str(m.value) for m in ann) + ")"
        lines.append(f"#   {prefix}{name}: {desc}{choices}".rstrip())
    return lines


def _to_yaml(req: BaseModel, title: str, usage: list[str]) -> str:
    header = [
        f"# titan3d {title} configuration",
        f"# written by titan3d {package_version()}",
        "#",
        *usage,
        "#",
        "# Fields:",
        *_field_docs(type(req)),
        "",
    ]
    data: dict[str, Any] = req.model_dump(mode="json")
    body = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=88)
    return "\n".join(header) + body


def _mapping(text: str, what: str) -> dict[str, Any]:
    try:
        data = yaml.safe_load(text)
    except (yaml.YAMLError, RecursionError) as exc:
        raise ValueError(f"not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"the YAML document must be a mapping of {what} fields")
    return data


def scenario_to_yaml(req: ScenarioRequest) -> str:
    """Serialise a scenario to commented YAML."""
    usage = [
        "# Load it in the web app (Setup → Load config) or run it headless:",
        f"#   {COMMAND} run --config this-file.yaml",
    ]
    return _to_yaml(req, "scenario", usage)


def scenario_from_yaml(text: str) -> ScenarioRequest:
    """Parse and validate YAML text.

    Raises:
        ValueError: If the text is not a YAML mapping.
        pydantic.ValidationError: If fields are invalid.
    """
    return ScenarioRequest.model_validate(_mapping(text, "scenario"))


def lahar_to_yaml(req: LaharRequest) -> str:
    """Serialise the settings of a lahar to commented YAML."""
    usage = [
        "# Settings of lahar zones, after LaharZ: area only, no depth or speed.",
        "# Load it in the web app (Lahar → Load) or run it headless:",
        f"#   {COMMAND} lahar run --config this-file.yaml --dem PATH",
    ]
    if req.source is not None:
        usage[-1] += " --flow RUN_FOLDER"
    return _to_yaml(req, "lahar", usage)


def lahar_from_yaml(text: str) -> LaharRequest:
    """Parse and validate YAML text; raises as :func:`scenario_from_yaml` does."""
    data = _mapping(text, "lahar")
    if "piles" in data or "numerics" in data:
        raise ValueError(
            "this is a scenario of a Titan3D simulation, not the settings of a lahar"
        )
    return LaharRequest.model_validate(data)


def override_numerics(
    req: ScenarioRequest, overrides: dict[str, Any], engine: str | None = None
) -> ScenarioRequest:
    """Apply ``numerics`` overrides and optionally select the solver engine."""
    data = req.model_dump(mode="json")
    data["numerics"] |= overrides
    if engine is not None:
        data["numerics"]["engine"] = engine
    return ScenarioRequest.model_validate(data)


def load_scenario_yaml(
    path: Path, overrides: dict[str, Any] | None = None, engine: str | None = None
) -> ScenarioRequest:
    """Read a YAML file, apply ``numerics`` overrides (dx, backend, precision)."""
    req = scenario_from_yaml(path.read_text(encoding="utf-8"))
    if overrides or engine:
        req = override_numerics(req, overrides or {}, engine)
    return req
