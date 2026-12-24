"""The package and CLI share the version declared in pyproject.toml."""

import sys
import tomllib
import subprocess
from pathlib import Path

from titan3d import __version__
from titan3d.version import package_version


def test_project_version() -> None:
    with (Path(__file__).resolve().parents[1] / "pyproject.toml").open("rb") as f:
        expected = tomllib.load(f)["project"]["version"]
    assert __version__ == package_version() == expected

    # Skip site-packages to exercise the source-only fallback.
    result = subprocess.check_output(
        [sys.executable, "-S", "-c", "import titan3d; print(titan3d.__version__)"],
        cwd=Path(__file__).resolve().parents[1] / "src",
        text=True,
    )
    assert result.strip() == expected
