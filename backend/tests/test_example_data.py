"""The Colima example: package checks, scenario file and command."""

import zipfile
from pathlib import Path

import pytest
from click.testing import CliRunner

from titan3d.cli import main
from titan3d.api.workers import example_data
from titan3d.api.schemas.scenario_yaml import load_scenario_yaml
from titan3d.api.workers.native_titan2d import file_sha256


SCENARIO = Path(__file__).parents[1] / "scripts/colima_example/colima.yaml"


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "example.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for name in (example_data.DEM, example_data.MATERIAL, example_data.SCENARIO):
            archive.writestr(name, name)
    monkeypatch.setattr(example_data, "PACKAGE_SHA256", file_sha256(path))
    return path


def test_scenario_lists_the_classes_of_the_map() -> None:
    scenario = load_scenario_yaml(SCENARIO)
    angles = {c.code: c.phi_bed_deg for c in scenario.material.bed_classes}
    assert angles == {1: 27.0, 2: 35.0, 3: 20.0}


def test_command_extracts_the_files_and_shows_how_to_run(
    tmp_path: Path, package: Path
) -> None:
    out = tmp_path / "new" / "colima"
    command = ["example", "colima", "-o", str(out), "--archive", str(package)]
    done = CliRunner().invoke(main, command)
    assert done.exit_code == 0, done.output
    assert "--material" in done.output and "made-up" in done.output
    assert (out / example_data.DEM).read_text() == example_data.DEM
    again = CliRunner().invoke(main, command)
    assert again.exit_code == 1 and "not an empty folder" in again.output


def test_wrong_package_is_rejected(tmp_path: Path, package: Path) -> None:
    package.write_bytes(b"something else")
    with pytest.raises(ValueError, match="SHA-256"):
        example_data.fetch_colima(tmp_path / "colima", package)
    assert not (tmp_path / "colima").exists()
