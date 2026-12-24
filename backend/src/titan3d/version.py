"""Package version and source revision, recorded in run provenance."""

import os
import subprocess
from pathlib import Path
from functools import lru_cache

from . import __version__
from .config import IS_CHECKOUT


def package_version() -> str:
    """Return the same package version used by the CLI."""
    return __version__


@lru_cache
def git_commit() -> str:
    """Return the short git commit of the source tree.

    ``TITAN3D_GIT_COMMIT`` overrides the lookup (used in Docker images, which
    have no ``.git`` directory). An installed package has no commit; asking git
    would report the repository it happens to be installed in.
    """
    env = os.environ.get("TITAN3D_GIT_COMMIT")
    if env:
        return env
    if not IS_CHECKOUT:
        return "unknown"
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"
