"""Engine selection (`run --engine`) and the Titan2D runtime installer."""

import io
import uuid
import tarfile
from types import SimpleNamespace
from pathlib import Path

import pytest
from click.testing import CliRunner

from titan3d.cli import main
from titan3d.config import Settings
from titan3d.api.workers import runner, titan2d_setup, native_titan2d
from titan3d.api.schemas.scenario import Engine
from titan3d.api.schemas.scenario_yaml import (
    override_numerics,
    load_scenario_yaml,
)
from titan3d.api.workers.native_titan2d import ROOT, BINARY, MARKER


NATIVE = Path(__file__).with_name("colima_titan2d_native.yaml")


def test_cli_choices_match_engines():
    option = next(p for p in main.commands["run"].params if p.name == "engine")
    assert list(option.type.choices) == [e.value for e in Engine]


def test_engine_switching_keeps_shared_settings():
    native = load_scenario_yaml(NATIVE, {"length_scale_m": 1234, "height_scale_m": 5})
    assert native.numerics.engine == Engine.TITAN2D
    n = override_numerics(native, {}, "titan2d-method").numerics
    assert (n.engine, n.length_scale_m, n.height_scale_m) == ("titan2d-method", 1234, 5)


def test_run_dispatches_selected_engine(out_path, monkeypatch):
    root = out_path("engine_cli") / uuid.uuid4().hex
    root.mkdir(parents=True)
    dem = root / "dem.tif"
    dem.write_bytes(b"")
    seen = []
    monkeypatch.setattr(
        runner, "execute_run", lambda req, *a, **k: seen.append(req) or {}
    )
    monkeypatch.setattr(native_titan2d, "native_runtime_problem", lambda s: None)
    args = ["run", "--dem", str(dem), "--out", str(root / "run")]
    result = CliRunner().invoke(main, [*args, "--engine", "titan2d"])
    assert result.exit_code == 0, result.output
    assert seen[0].numerics.engine == Engine.TITAN2D

    monkeypatch.setattr(native_titan2d, "native_runtime_problem", lambda s: "no docker")
    args[-1] = str(root / "blocked")
    result = CliRunner().invoke(main, [*args, "--engine", "titan2d"])
    assert result.exit_code == 1 and "Error: no docker" in result.output
    assert not (root / "blocked").exists() and len(seen) == 1

    result = CliRunner().invoke(main, [*args, "--engine", "titan2d", "--amr"])
    assert result.exit_code == 1 and "its own adaptive mesh" in result.output

    result = CliRunner().invoke(main, [*args, "--amr"])
    assert result.exit_code == 0, result.output
    assert seen[-1].numerics.amr and seen[-1].numerics.engine == Engine.TITAN2D_METHOD


def test_toolchain_defaults_to_output(out_path):
    root = out_path("engine_settings")
    settings = Settings(_env_file=None, output_dir=root, native_titan2d_toolchain=None)
    assert settings.titan2d_toolchain == root.resolve() / "titan2d-toolchain"


@pytest.fixture
def machine(out_path, monkeypatch):
    """A fake computer: Docker state, image and commands, with a small package."""
    root = out_path("titan2d_setup") / uuid.uuid4().hex
    root.mkdir(parents=True)
    package = root / "package.tar.gz"
    with tarfile.open(package, "w:gz") as tar:
        info = tarfile.TarInfo(BINARY)
        info.size = 3
        tar.addfile(info, io.BytesIO(b"bin"))
    m = SimpleNamespace(
        state="ready",
        image=None,
        commands=[],
        output=[],
        questions=[],
        answer=True,
        package=package,
        toolchain=root / "toolchain",
        os="Linux",
    )
    m.settings = Settings(
        _env_file=None, output_dir=root, native_titan2d_toolchain=m.toolchain
    )

    def run(command, action):
        m.commands.append(command)
        if command[:2] == ["docker", "pull"]:
            m.image = "sha256:test"
        elif "install" in command or command[:2] == ["sudo", "sh"]:
            m.state = "stopped"
        else:
            m.state = "ready"

    def confirm(question):
        m.questions.append(question)
        return m.answer

    def setup(archive=package, **kwargs):
        return titan2d_setup.setup_titan2d(
            m.settings, archive, confirm, m.output.append, **kwargs
        )

    m.setup = setup
    for module in (titan2d_setup, native_titan2d):
        monkeypatch.setattr(module, "docker_state", lambda: m.state)
        monkeypatch.setattr(module, "native_image_id", lambda _: m.image)
        monkeypatch.setattr(module, "docker_version", lambda: "28.0")
        monkeypatch.setattr(
            module, "PACKAGE_SHA256", native_titan2d.file_sha256(package)
        )
    monkeypatch.setattr(
        native_titan2d,
        "BINARY_SHA256",
        "51a1f05af85e342e3c849b47d387086476282d5f50dc240c19216d6edfb1eb5a",
    )
    monkeypatch.setattr(titan2d_setup, "_run", run)
    monkeypatch.setattr(titan2d_setup, "download", lambda url, to: to.write_text(""))
    monkeypatch.setattr(titan2d_setup.platform, "system", lambda: m.os)
    monkeypatch.setattr(titan2d_setup.shutil, "which", lambda name: name)
    return m


def test_setup_installs_only_what_is_missing(machine):
    assert not titan2d_setup.check_titan2d(machine.settings, machine.output.append)
    assert machine.commands == [] and not machine.toolchain.exists()

    assert machine.setup() == "sha256:test"
    assert [c[:2] for c in machine.commands] == [["docker", "pull"]]
    assert machine.questions == []
    assert [p.name for p in machine.toolchain.iterdir()] == [ROOT]

    assert titan2d_setup.check_titan2d(machine.settings, machine.output.append)
    assert machine.setup(archive=None) == "sha256:test"
    assert len(machine.commands) == 1


def test_requirements_say_what_is_missing(machine):
    def states():
        rows = titan2d_setup.titan2d_requirements(machine.settings)
        assert all(bool(r.fix) == (r.ok is False) for r in rows)
        return {r.key: r.ok for r in rows}

    machine.state = "missing"
    assert states() == {
        "docker": False,
        "engine": None,
        "image": None,
        "toolchain": False,
    }
    for machine.state in ("stopped", "denied", "windows"):
        assert states() == {
            "docker": True,
            "engine": False,
            "image": None,
            "toolchain": False,
        }
    machine.state = "ready"
    assert states() == {
        "docker": True,
        "engine": True,
        "image": False,
        "toolchain": False,
    }
    machine.setup()
    assert all(states().values())
    (machine.toolchain / BINARY).write_bytes(b"damaged")
    row = titan2d_setup.titan2d_requirements(machine.settings)[-1]
    assert not row.ok and "Move that folder away" in str(row.fix)


def test_setup_rejects_bad_package_and_keeps_damaged_install(machine):
    bad = machine.package.with_name("bad.tar.gz")
    bad.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="expected SHA-256"):
        machine.setup(archive=bad)
    assert list(machine.toolchain.iterdir()) == []

    machine.setup()
    (machine.toolchain / BINARY).write_bytes(b"damaged")
    with pytest.raises(ValueError, match="move it away"):
        machine.setup()
    assert (machine.toolchain / BINARY).read_bytes() == b"damaged"
    assert (machine.toolchain / MARKER).exists()


@pytest.mark.parametrize(
    ("system", "install", "start"),
    [
        ("Linux", ["sudo", "sh"], ["sudo", "systemctl", "start", "docker"]),
        ("Darwin", ["brew", "install", "colima", "docker"], ["colima", "start"]),
    ],
)
def test_setup_installs_and_starts_docker(machine, system, install, start):
    machine.os, machine.state = system, "missing"
    assert machine.setup() == "sha256:test"
    assert machine.commands[0][: len(install)] == install
    assert machine.commands[1] == start
    assert len(machine.questions) == 2


@pytest.mark.parametrize("unattended", [False, True])
def test_setup_windows_docker_needs_a_new_terminal(machine, unattended):
    machine.os, machine.state = "Windows", "missing"
    with pytest.raises(ValueError, match="new terminal"):
        machine.setup(unattended=unattended)
    assert ("--accept-package-agreements" in machine.commands[0]) == unattended
    machine.state = "stopped"
    machine.setup()
    assert machine.commands[1] == ["docker", "desktop", "start"]


@pytest.mark.parametrize("system", ["Linux", "Darwin", "Windows"])
@pytest.mark.parametrize("state", ["missing", "stopped"])
def test_setup_declined_changes_nothing(machine, system, state):
    machine.os, machine.state, machine.answer = system, state, False
    with pytest.raises(ValueError, match="with `"):
        machine.setup()
    assert machine.commands == [] and not machine.toolchain.exists()


def test_setup_without_package_manager_shows_link(machine, monkeypatch):
    monkeypatch.setattr(titan2d_setup.shutil, "which", lambda name: None)
    machine.state = "missing"
    for machine.os in ("Linux", "Darwin", "Windows"):
        with pytest.raises(ValueError, match="https://docs.docker.com"):
            machine.setup()


def test_setup_cli_is_safe_when_not_interactive(machine, monkeypatch):
    monkeypatch.setattr("titan3d.config.get_settings", lambda: machine.settings)
    machine.state = "stopped"
    result = CliRunner().invoke(main, ["titan2d", "setup", "--check"])
    assert result.exit_code == 1 and "[--] Docker" in result.output
    args = ["titan2d", "setup", "--archive", str(machine.package)]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 1 and "Start it with" in result.output
    assert machine.commands == []
    result = CliRunner().invoke(main, [*args, "--yes"])
    assert result.exit_code == 0, result.output
    assert CliRunner().invoke(main, ["titan2d", "setup", "--check"]).exit_code == 0
