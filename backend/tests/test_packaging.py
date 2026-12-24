"""Paths of an installed copy, and the ``titan3d build`` command."""

import os
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from titan3d import config, version, packaging
from titan3d.cli import main
from titan3d.config import Settings


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Behave like a wheel install, started in an empty folder."""
    for name in ("TITAN3D_HOME", "TITAN3D_OUTPUT_DIR", "TITAN3D_DATA_DIR"):
        # setenv first: also undoes a value that `--home` sets during the test
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    monkeypatch.setattr(config, "IS_CHECKOUT", False)
    monkeypatch.setattr(config, "BUNDLE", tmp_path / "bundle")
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    return work


def test_installed_defaults(installed: Path) -> None:
    settings = Settings()
    assert settings.output_dir == installed / "output"
    assert settings.frontend_dist == config.BUNDLE / "web"
    assert settings.legacy_data_root is None


def test_home_folder(
    installed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / ".env").write_text("TITAN3D_PORT=8123\n", encoding="utf-8")
    (installed / ".env").write_text("TITAN3D_PORT=9999\n", encoding="utf-8")
    assert Settings().port == 9999

    monkeypatch.setenv("TITAN3D_HOME", str(home))
    settings = Settings()
    assert settings.port == 8123
    assert settings.output_dir == home / "output"

    monkeypatch.setenv("TITAN3D_OUTPUT_DIR", str(tmp_path / "elsewhere"))
    assert Settings().output_dir == tmp_path / "elsewhere"


def test_home_replaces_the_repository_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TITAN3D_OUTPUT_DIR", raising=False)
    monkeypatch.delenv("TITAN3D_DATA_DIR", raising=False)
    monkeypatch.setenv("TITAN3D_HOME", str(tmp_path))
    assert Settings().output_dir == tmp_path / "output"


def test_home_option_and_bundled_template(installed: Path) -> None:
    config.BUNDLE.mkdir()
    (config.BUNDLE / "env.example").write_text("APP_ENV=local\n", encoding="utf-8")

    assert CliRunner().invoke(main, ["env", "init"]).exit_code == 0
    assert (installed / ".env").is_file()

    # A relative, missing folder is made absolute and created.
    result = CliRunner().invoke(main, ["--home", "study", "env", "init"])
    assert result.exit_code == 0, result.output
    assert (installed / "study" / ".env").is_file()
    assert os.environ["TITAN3D_HOME"] == str(installed / "study")


def test_installed_copy_reports_no_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TITAN3D_GIT_COMMIT", raising=False)
    monkeypatch.setattr(version, "IS_CHECKOUT", False)
    version.git_commit.cache_clear()
    try:
        assert version.git_commit() == "unknown"
    finally:
        version.git_commit.cache_clear()


def test_failed_build_leaves_no_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    (root / "frontend" / "dist").mkdir(parents=True)
    (root / "frontend" / "dist" / "index.html").write_text("UI")
    (root / ".env.example").write_text("APP_ENV=local\n")
    bundle = root / "_bundle"
    monkeypatch.setattr(packaging, "_REPO_ROOT", root)
    monkeypatch.setattr(packaging, "FRONTEND", root / "frontend")
    monkeypatch.setattr(packaging, "DIST", root / "dist")
    monkeypatch.setattr(packaging, "BUNDLE", bundle)
    monkeypatch.setattr(packaging, "_program", lambda name: name)
    seen = []

    def run(*args, cwd, env) -> None:
        if args[:2] == ("uv", "build"):
            assert "--no-cache" in args
            seen.append((bundle / "web" / "index.html").is_file())
            seen.append((bundle / "env.example").is_file())
            raise click.ClickException("no")

    monkeypatch.setattr(packaging, "_run", run)
    result = CliRunner().invoke(main, ["build"])
    assert result.exit_code == 1
    assert seen == [True, True]
    assert not bundle.exists()
