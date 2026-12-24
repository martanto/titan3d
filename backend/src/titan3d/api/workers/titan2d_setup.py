"""Check and install what the original Titan2D engine needs: Docker, image, toolchain."""

import time
import shutil
import tarfile
import platform
import tempfile
import subprocess
import urllib.request
from pathlib import Path
from dataclasses import dataclass
from collections.abc import Callable

from titan3d.config import COMMAND, IS_CHECKOUT, Settings
from titan3d.api.workers.native_titan2d import (
    ROOT,
    MARKER,
    PLATFORM,
    PACKAGE_URL,
    PACKAGE_SHA256,
    DOCKER_PROBLEMS,
    file_sha256,
    docker_state,
    docker_version,
    native_image_id,
    toolchain_ready,
    verify_native_installation,
)


Report = Callable[[str], None]
Confirm = Callable[[str], bool]
DOCKER_DOCS = "https://docs.docker.com/get-started/get-docker/"
DOCKER_SCRIPT_URL = "https://get.docker.com"
START_TIMEOUT_S = 180


SETUP_HINT = f"Run `{COMMAND} titan2d setup`" + (
    " in `backend/`" if IS_CHECKOUT else ""
)


@dataclass(frozen=True)
class Requirement:
    """Something the original engine needs, and what to do when it is not there."""

    key: str
    name: str
    ok: bool | None
    """``None`` when it cannot be checked, because Docker does not answer."""

    detail: str
    fix: str | None = None


def titan2d_requirements(settings: Settings) -> list[Requirement]:
    """Check everything the original engine needs, without changing anything."""
    state = docker_state()
    installed, ready = state != "missing", state == "ready"
    if not installed:
        engine = Requirement(
            "engine", "Docker engine", None, "Not checked: Docker does not answer"
        )
    elif ready:
        version = docker_version()
        detail = f"Running, version {version}" if version else "Running"
        engine = Requirement("engine", "Docker engine", True, detail)
    else:
        problem, fix = DOCKER_PROBLEMS[state].split("; ", 1)
        engine = Requirement(
            "engine", "Docker engine", False, problem, fix[0].upper() + fix[1:]
        )

    image = settings.native_titan2d_image
    if not ready:
        runtime = Requirement(
            "image", "Runtime image", None, "Not checked: Docker does not answer"
        )
    elif native_image_id(image):
        runtime = Requirement("image", "Runtime image", True, "Ubuntu 18.04, available")
    else:
        runtime = Requirement(
            "image", "Runtime image", False, "Not downloaded", SETUP_HINT
        )

    toolchain = settings.titan2d_toolchain
    if toolchain_ready(toolchain):
        tools = Requirement(
            "toolchain", "Titan2D 4.2.0 toolchain", True, str(toolchain)
        )
    elif (toolchain / ROOT).exists():
        tools = Requirement(
            "toolchain",
            "Titan2D 4.2.0 toolchain",
            False,
            f"{toolchain / ROOT} is incomplete or from another version",
            f"Move that folder away. {SETUP_HINT}",
        )
    else:
        tools = Requirement(
            "toolchain",
            "Titan2D 4.2.0 toolchain",
            False,
            f"Not installed in {toolchain}",
            SETUP_HINT,
        )
    return [
        Requirement(
            "docker",
            "Docker",
            installed,
            "Installed" if installed else "Not installed",
            None if installed else SETUP_HINT,
        ),
        engine,
        runtime,
        tools,
    ]


def check_titan2d(settings: Settings, report: Report) -> bool:
    """Report the state of each requirement without changing anything."""
    rows = titan2d_requirements(settings)
    for row in rows:
        report(f"[{'ok' if row.ok else '--'}] {row.name}: {row.detail}")
    return all(row.ok for row in rows)


def setup_titan2d(
    settings: Settings,
    archive: Path | None,
    confirm: Confirm,
    report: Report,
    *,
    unattended: bool = False,
) -> str:
    """Install whatever is missing and return the verified runtime image ID.

    Docker is only installed or started after ``confirm`` agrees. A damaged
    toolchain is reported, never deleted.

    Raises:
        ValueError: If a step is declined, fails or needs the user to act first.
    """
    toolchain, image = settings.titan2d_toolchain, settings.native_titan2d_image
    if not check_titan2d(settings, report):
        if not toolchain_ready(toolchain) and (toolchain / ROOT).exists():
            raise ValueError(
                f"{toolchain / ROOT} is incomplete or from another version; move it away and run setup again"
            )
        _ensure_docker(confirm, report, unattended)
        if native_image_id(image) is None:
            report("Downloading the runtime image ...")
            _run(
                ["docker", "pull", "--platform", PLATFORM, image], "download the image"
            )
        if not toolchain_ready(toolchain):
            _install_toolchain(toolchain, archive, report)
    return verify_native_installation(toolchain, image)


def _run(command: list[str], action: str) -> None:
    """Run a command in the user's terminal, so its prompts and progress are visible."""
    try:
        code = subprocess.run(command).returncode
    except OSError as exc:
        raise ValueError(f"Could not {action}: {exc}") from exc
    if code != 0:
        raise ValueError(
            f"Could not {action}: `{' '.join(command)}` exited with {code}"
        )


def _ensure_docker(confirm: Confirm, report: Report, unattended: bool) -> None:
    state = docker_state()
    if state == "missing":
        _install_docker(confirm, report, unattended)
        state = docker_state()
    if state == "stopped":
        _start_docker(confirm, report)
        state = docker_state()
    if state != "ready":
        raise ValueError(DOCKER_PROBLEMS[state])


def _install_docker(confirm: Confirm, report: Report, unattended: bool) -> None:
    system = platform.system()
    if system == "Windows" and shutil.which("winget"):
        command = ["winget", "install", "-e", "--id", "Docker.DockerDesktop"]
        if unattended:
            command += ["--accept-source-agreements", "--accept-package-agreements"]
    elif system == "Darwin" and shutil.which("brew"):
        command = ["brew", "install", "colima", "docker"]
    elif system == "Linux" and shutil.which("sudo"):
        command = ["sudo", "sh", "get-docker.sh"]
        report(f"Docker's install script: {DOCKER_SCRIPT_URL}")
    else:
        raise ValueError(f"Install Docker first: {DOCKER_DOCS}")

    shown = " ".join(command)
    if not confirm(f"Docker is not installed. Install it with `{shown}`?"):
        raise ValueError(
            f"Docker is required. Install it with `{shown}` or see {DOCKER_DOCS}"
        )
    if system == "Linux":
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "get-docker.sh"
            download(DOCKER_SCRIPT_URL, script)
            _run(["sudo", "sh", str(script)], "install Docker")
    else:
        _run(command, "install Docker")
    if system == "Windows":
        # The current process cannot see the new PATH, and WSL may need a restart.
        raise ValueError(
            "Docker Desktop is installed. Restart Windows if asked, open Docker Desktop "
            "once, then run `titan3d titan2d setup` again in a new terminal"
        )


def _start_docker(confirm: Confirm, report: Report) -> None:
    system = platform.system()
    if system == "Linux":
        command = ["sudo", "systemctl", "start", "docker"]
    elif system == "Darwin" and shutil.which("colima"):
        command = ["colima", "start"]
    else:
        command = ["docker", "desktop", "start"]
    shown = " ".join(command)
    if not confirm(f"Docker is not running. Start it with `{shown}`?"):
        raise ValueError(f"Docker must be running. Start it with `{shown}`")
    _run(command, "start Docker")
    report("Waiting for Docker ...")
    deadline = time.monotonic() + START_TIMEOUT_S
    while docker_state() == "stopped" and time.monotonic() < deadline:
        time.sleep(2)


def download(url: str, target: Path) -> None:
    """Save the file at ``url`` as ``target``."""
    try:
        with (
            urllib.request.urlopen(url, timeout=60) as response,
            target.open("wb") as out,
        ):
            shutil.copyfileobj(response, out, 1 << 20)
    except OSError as exc:
        raise ValueError(f"Could not download {url}: {exc}") from exc


def _install_toolchain(toolchain: Path, archive: Path | None, report: Report) -> None:
    """Verify and extract the package, then move it into place in one step."""
    toolchain.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".partial-", dir=toolchain) as folder:
        work = Path(folder)
        package = archive or work / "package.tar.gz"
        if archive is None:
            report("Downloading Titan2D 4.2.0 (51 MB) ...")
            download(PACKAGE_URL, package)
        if file_sha256(package) != PACKAGE_SHA256:
            raise ValueError(
                f"{archive or PACKAGE_URL} does not match the expected SHA-256"
            )
        report("Extracting Titan2D ...")
        try:
            with tarfile.open(package) as tar:
                tar.extractall(work, filter="data")
            (work / MARKER).write_text(PACKAGE_SHA256, encoding="utf-8")
            (work / ROOT).rename(toolchain / ROOT)
        except (OSError, tarfile.TarError) as exc:
            raise ValueError(f"Could not install Titan2D: {exc}") from exc
