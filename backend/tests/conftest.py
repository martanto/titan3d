"""Shared fixtures. Test outputs are written next to the test files as ``out_*``."""

from pathlib import Path
from collections.abc import Callable
import os

import pytest


TESTS_DIR = Path(__file__).resolve().parent


MYSQL_ENABLED = os.environ.get("TITAN3D_TEST_MYSQL") == "1"
DATABASE_BACKENDS = [
    "sqlite",
    pytest.param(
        "mysql",
        marks=pytest.mark.skipif(
            not MYSQL_ENABLED, reason="Dedicated MySQL test database not configured"
        ),
    ),
]


def mysql_options() -> dict:
    """Use only the explicitly enabled, disposable test database."""
    assert MYSQL_ENABLED
    name = os.environ.get("TITAN3D_TEST_MYSQL_DATABASE", "titan3d_test")
    assert name.endswith("_test"), (
        "MySQL integration tests require a database ending in _test"
    )
    return {
        "db_connection": "mysql",
        "db_host": os.environ.get("TITAN3D_TEST_MYSQL_HOST", "127.0.0.1"),
        "db_port": int(os.environ.get("TITAN3D_TEST_MYSQL_PORT", "3307")),
        "db_database": name,
        "db_username": os.environ.get("TITAN3D_TEST_MYSQL_USERNAME", "titan3d_test"),
        "db_password": os.environ["TITAN3D_TEST_MYSQL_PASSWORD"],
    }


@pytest.fixture
def out_path() -> Callable[[str], Path]:
    """Return a factory for output paths ``tests/out_<name>`` (old file removed)."""

    def make(name: str) -> Path:
        p = TESTS_DIR / f"out_{name}"
        if p.is_file():
            p.unlink()
        return p

    return make
