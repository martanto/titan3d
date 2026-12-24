"""``titan3d env init`` creates .env without losing settings."""

from pathlib import Path

import pytest
from click.testing import CliRunner

from titan3d import config
from titan3d.cli import main


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Temporary project root holding only a template."""
    monkeypatch.delenv("TITAN3D_HOME", raising=False)
    monkeypatch.setattr(config, "_REPO_ROOT", tmp_path)
    (tmp_path / ".env.example").write_text("APP_ENV=local\n", encoding="utf-8")
    return tmp_path


def test_creates_env_from_template(root: Path) -> None:
    result = CliRunner().invoke(main, ["env", "init"])
    assert result.exit_code == 0, result.output
    assert (root / ".env").read_bytes() == (root / ".env.example").read_bytes()


def test_existing_env_needs_force(root: Path) -> None:
    target = root / ".env"
    target.write_text("DB_PASSWORD=keep\n", encoding="utf-8")

    result = CliRunner().invoke(main, ["env", "init"])
    assert result.exit_code == 1
    assert "--force" in result.output
    assert target.read_text(encoding="utf-8") == "DB_PASSWORD=keep\n"

    result = CliRunner().invoke(main, ["env", "init", "--force"])
    assert result.exit_code == 0, result.output
    assert target.read_bytes() == (root / ".env.example").read_bytes()


def test_missing_template(root: Path) -> None:
    (root / ".env.example").unlink()
    result = CliRunner().invoke(main, ["env", "init"])
    assert result.exit_code == 1
    assert "Template not found" in result.output
    assert not (root / ".env").exists()
