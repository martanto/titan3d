"""``titan3d build``: make the PyPI package from a repository checkout.

Builds the web UI, puts it in the package, runs ``uv build`` and checks the wheel
in clean environments outside the repository. It never uploads anything.
"""

import os
import re
import time
import shutil
import socket
import tempfile
import subprocess
from pathlib import Path
from contextlib import contextmanager
from urllib.error import URLError
from urllib.request import urlopen
from collections.abc import Generator

import click

from titan3d import __version__
from titan3d.config import BUNDLE, _REPO_ROOT, _BACKEND_ROOT


FRONTEND = _REPO_ROOT / "frontend"
DIST = _BACKEND_ROOT / "dist"
LICENSES = ("third-party-licenses.md", "source-sans-3-license.txt")
START_TIMEOUT = 180.0
# The version in the install instructions. Without it uv takes the newest Python,
# for which a dependency may have no wheel yet (h5py on 3.15, December 2026).
PYTHON = "3.14"


def _clean_env(**extra: str) -> dict[str, str]:
    """Environment without this checkout's settings and virtual environment."""
    dropped = ("TITAN3D_", "APP_", "DB_", "VITE_", "VIRTUAL_ENV", "PYTHONPATH")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(dropped)}
    return env | extra


def _program(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise click.ClickException(f"`{name}` was not found. Install it first.")
    return path


def _run(*args: str | Path, cwd: Path, env: dict[str, str]) -> None:
    command = [str(a) for a in args]
    try:
        subprocess.run(command, cwd=cwd, env=env, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise click.ClickException(f"Build step failed: {exc}") from exc


def _output(*args: str | Path, cwd: Path, env: dict[str, str]) -> str:
    result = subprocess.run(
        [str(a) for a in args], cwd=cwd, env=env, capture_output=True, text=True
    )
    if result.returncode:
        raise click.ClickException(
            f"Check failed: {' '.join(map(str, args))}\n{result.stderr}"
        )
    return result.stdout


def _expect(condition: bool, message: str) -> None:
    if not condition:
        raise click.ClickException(f"Check failed: {message}")
    click.echo(f"  ok: {message}")


@contextmanager
def _bundle() -> Generator[None]:
    """Hold the UI and the .env template in the package while it is built."""
    shutil.rmtree(BUNDLE, ignore_errors=True)
    try:
        shutil.copytree(FRONTEND / "dist", BUNDLE / "web")
        shutil.copyfile(_REPO_ROOT / ".env.example", BUNDLE / "env.example")
        yield
    finally:
        shutil.rmtree(BUNDLE, ignore_errors=True)


def _get(url: str) -> str:
    with urlopen(url, timeout=10) as response:
        return response.read().decode("utf-8", errors="replace")


def _wait_until_ready(base: str, server: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline and server.poll() is None:
        try:
            _get(f"{base}/api/v1/health/ready")
            return
        except (URLError, OSError):
            time.sleep(0.5)
    raise click.ClickException("Check failed: the installed server did not start.")


def _check_app(uv: str, wheel: Path, root: Path) -> None:
    """Install with ``uv tool install`` and use the app from an empty folder."""
    env = _clean_env(UV_TOOL_DIR=str(root / "tools"), UV_TOOL_BIN_DIR=str(root / "bin"))
    work = root / "work"
    work.mkdir()
    _run(uv, "tool", "install", "--python", PYTHON, wheel, cwd=work, env=env)
    titan3d = _program(str(root / "bin" / "titan3d"))

    commands = _output(titan3d, "--help", cwd=work, env=env)
    _expect(
        re.search(r"^  build\b", commands, re.M) is None,
        "an installed copy has no `build` command",
    )
    _output(titan3d, "env", "init", cwd=work, env=env)
    _expect((work / ".env").is_file(), "`env init` writes .env in the current folder")

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen(
        [titan3d, "serve", "--port", str(port)], cwd=work, env=env
    )
    try:
        base = f"http://127.0.0.1:{port}"
        _wait_until_ready(base, server)
        page = _get(base)
        assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', page)
        kinds = {Path(a).suffix for a in assets}
        _expect({".js", ".css"} <= kinds, "the page links its script and styles")
        for asset in assets:
            # A missing file would return index.html, not an error.
            _expect(_get(base + asset) != page, f"{asset} is served")
        for name in LICENSES:
            _expect(_get(f"{base}/{name}") != page, f"{name} is served")
        _expect(
            (work / "output" / "titan3d.db").is_file(),
            "output/ is created in the current folder",
        )
    finally:
        server.terminate()
        server.wait(30)


def _check_project(uv: str, wheel: Path, root: Path) -> None:
    """Add the wheel to a new project with ``uv add``."""
    env = _clean_env()
    project = root / "project"
    _run(uv, "init", "--python", PYTHON, project, cwd=root, env=env)
    _run(uv, "add", wheel, cwd=project, env=env)
    code = "import titan3d; print(titan3d.__version__)"
    imported = _output(uv, "run", "python", "-c", code, cwd=project, env=env)
    _expect(imported.strip() == __version__, "`import titan3d` works after `uv add`")
    shown = _output(uv, "run", "titan3d", "--version", cwd=project, env=env)
    _expect(__version__ in shown, "`uv run titan3d` works after `uv add`")


def build_package() -> None:
    """Build ``backend/dist`` and check it."""
    npm, uv = _program("npm"), _program("uv")

    click.echo("Building the web UI")
    # Empty, so an address in frontend/.env does not end up in the package.
    web_env = _clean_env(VITE_API_BASE_URL="")
    _run(npm, "ci", cwd=FRONTEND, env=web_env)
    _run(npm, "run", "build", cwd=FRONTEND, env=web_env)

    click.echo("Building the package")
    shutil.rmtree(DIST, ignore_errors=True)
    with _bundle():
        # The project's uv cache is inside the build folder; leave it out of the build.
        _run(
            uv,
            "build",
            "--no-cache",
            "--out-dir",
            DIST,
            cwd=_BACKEND_ROOT,
            env=_clean_env(),
        )
    wheels = list(DIST.glob("*.whl"))
    _expect(len(wheels) == 1, "one wheel is built")

    click.echo("Checking the package")
    with tempfile.TemporaryDirectory(
        prefix="titan3d-build-", ignore_cleanup_errors=True
    ) as tmp:
        root = Path(tmp).resolve()
        _check_app(uv, wheels[0], root)
        _check_project(uv, wheels[0], root)

    click.echo(f"\ntitan3d {__version__} is ready in {DIST}. Nothing was published.")
    click.echo("Publish it from backend/ (see wiki/Releasing.md):")
    click.echo("  uv publish --publish-url https://test.pypi.org/legacy/ dist/*")
    click.echo("  uv publish dist/*")
