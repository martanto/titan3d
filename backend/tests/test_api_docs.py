"""``wiki/API-Reference.md`` must describe the API as it is."""

import re
import json
from pathlib import Path

import pytest

from titan3d.api.schemas.lahar import LaharRequest
from titan3d.api.schemas.scenario import ScenarioRequest


ROOT = Path(__file__).parents[2]
TEXT = (ROOT / "wiki" / "API-Reference.md").read_text(encoding="utf-8")
SPEC = json.loads((ROOT / "backend" / "openapi.json").read_text(encoding="utf-8"))
SCHEMAS = SPEC["components"]["schemas"]

TABLES = {
    "Scenario": "ScenarioRequest",
    "piles": "PileIn",
    "flux_sources": "FluxSourceIn",
    "domain": "DomainIn",
    "material": "MaterialIn",
    "material.bed_classes": "BedClassIn",
    "material.pouliquen_forterre": "PouliquenForterreIn",
    "material.two_phase": "TwoPhaseIn",
    "measurements": "MeasurementsIn",
    "measurements.planes": "PlaneIn",
    "measurements.points": "PointIn",
    "numerics": "NumericsIn",
    "DEM object": "DemOut",
    "DEM info": "MosaicInfoOut",
    "Simulation object": "SimulationOut",
    "Lahar": "LaharRequest",
    "energy_cone": "EnergyConeIn",
    "source": "DepositIn",
    "uncertainty": "UncertaintyIn",
    "Lahar object": "LaharOut",
    "progress": "ProgressOut",
    "grid": "GridOut",
}


def anchor(heading: str) -> str:
    """GitHub's link target for a heading."""
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


def rows(heading: str) -> dict[str, list[str]]:
    """Table rows of a section by field name."""
    section = TEXT.split(f"\n### {heading}\n", 1)[1]
    section = re.split(r"\n#{2,3} ", section, maxsplit=1)[0]
    table = re.search(r"^\| Field .*?(?=\n\n|\Z)", section, re.S | re.M)
    assert table, f"no field table under {heading}"
    cells = [
        [c.strip() for c in line.strip("|").split(" | ")]
        for line in table[0].splitlines()[2:]
    ]
    return {c[0].strip("` "): c for c in cells}


def test_every_endpoint_is_in_the_contents_and_has_a_section() -> None:
    listed = set(re.findall(r"^\| `([A-Z]+)` \| `(/[^`]*)` \|", TEXT, re.M))
    detailed = set(re.findall(r"^```http\n([A-Z]+) /api/v1(\S+)\n```", TEXT, re.M))
    actual = {
        (method.upper(), path.removeprefix("/api/v1"))
        for path, methods in SPEC["paths"].items()
        for method in methods
    }
    assert listed == actual
    assert detailed == actual


@pytest.mark.parametrize(("heading", "schema"), TABLES.items())
def test_field_tables_match_the_schema(heading: str, schema: str) -> None:
    documented = rows(heading)
    properties = SCHEMAS[schema]["properties"]
    assert list(documented) == list(properties)
    if "| Default |" not in TEXT.split(f"\n### {heading}\n", 1)[1].split("|---", 1)[0]:
        return
    for name, prop in properties.items():
        default = documented[name][2]
        if name in SCHEMAS[schema].get("required", []):
            assert default == "**required**", name
        elif "default" in prop:
            assert json.loads(default.strip("`")) == prop["default"], name


def test_request_examples_are_valid() -> None:
    blocks = [json.loads(b) for b in re.findall(r"```json\n(.*?)\n```", TEXT, re.S)]
    examples = [b for b in blocks if isinstance(b, dict) and "domain" in b]
    lahars = [b for b in examples if "volumes_m3" in b or "source" in b]
    scenarios = [b for b in examples if b not in lahars]
    assert len(scenarios) == 6  # the default, the main example and four more
    for example in scenarios:
        ScenarioRequest.model_validate(example)
    assert len(lahars) == 2  # an energy cone and a deposit
    for example in lahars:
        LaharRequest.model_validate(example)


@pytest.mark.parametrize(
    "path",
    [
        *sorted((ROOT / "wiki").glob("*.md")),
        *sorted((ROOT / "docs").glob("*.md")),
        ROOT / "README.md",
    ],
    ids=lambda p: p.name,
)
def test_links_into_the_reference_exist(path: Path) -> None:
    prose = re.sub(r"```.*?```", "", TEXT, flags=re.S)
    targets = {anchor(h) for h in re.findall(r"^#+ (.+)$", prose, re.M)}
    text = path.read_text(encoding="utf-8")
    links = re.findall(r"API-Reference\.md#([\w-]+)", text)
    if path.name == "API-Reference.md":
        links += re.findall(r"\]\(#([\w-]+)\)", text)
    assert set(links) <= targets
