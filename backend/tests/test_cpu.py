"""CPU limit of a run: range, defaults and what the engines receive."""

import os
import uuid
from types import SimpleNamespace

import numba
import numpy as np
import pytest
import rasterio
from click.testing import CliRunner

from titan3d.cli import main
from titan3d.core import cpu
from tests.test_dem import write_tile
from titan3d.config import Settings
from titan3d.api.errors import Unprocessable
from titan3d.api.workers import runner, native_titan2d
from titan3d.api.schemas.scenario import ScenarioRequest
from titan3d.api.controllers.simulation_controller import SimulationController


@pytest.fixture
def twenty(monkeypatch):
    monkeypatch.setattr(cpu, "cpu_total", lambda: 20)


def request(n_jobs=None, engine="titan2d-method", **kw) -> ScenarioRequest:
    return ScenarioRequest.model_validate(
        {
            "piles": [{"lon": 112.92, "lat": -8.07, "height": 30, "radius": 400}],
            "domain": dict.fromkeys(("west_km", "east_km", "south_km", "north_km"), 2),
            "numerics": {"dx": 50, "engine": engine, "n_jobs": n_jobs},
            "t_end": 6,
            "output_every": 3,
        }
        | kw
    )


@pytest.mark.parametrize("total,limit", [(1, 1), (2, 1), (3, 1), (4, 2), (20, 18)])
def test_two_cpus_stay_free(monkeypatch, total, limit):
    monkeypatch.setattr(cpu, "cpu_total", lambda: total)
    assert cpu.cpu_limit() == limit
    assert cpu.resolve_jobs(None) == limit == cpu.resolve_jobs(limit)
    with pytest.raises(ValueError, match=f"this computer, which has {total} CPUs"):
        cpu.resolve_jobs(limit + 1)


def test_total_matches_this_process():
    assert 1 <= cpu.cpu_total() <= (os.cpu_count() or 1)


@pytest.mark.parametrize("value", [0, -1, 1.5])
def test_schema_rejects_impossible_numbers(value):
    with pytest.raises(ValueError):
        request(value)


def test_original_engine_keeps_its_setting(twenty):
    settings = Settings(_env_file=None, native_titan2d_threads=4)
    assert runner.run_cpus(request(engine="titan2d"), settings) == 4
    assert runner.run_cpus(request(6, engine="titan2d"), settings) == 6
    assert runner.run_cpus(request(), settings) == 18
    many = Settings(_env_file=None, native_titan2d_threads=64)
    assert runner.run_cpus(request(engine="titan2d"), many) == 18


def test_controller_rejects_too_many(twenty):
    fake = SimpleNamespace(
        dems=SimpleNamespace(ready=lambda _: None),
        settings=Settings(_env_file=None),
        _check_material=lambda *_: None,
    )
    with pytest.raises(Unprocessable) as error:
        SimulationController.validate_domain(fake, request(19))
    assert error.value.detail.startswith("n_jobs must be from 1 to 18")


def test_native_command_gets_the_number(out_path, monkeypatch):
    root = out_path("cpu_native") / uuid.uuid4().hex
    root.mkdir(parents=True)
    dem = root / "dem.tif"
    write_tile(dem, 112.82, -8.01, 100, "EPSG:4326")
    monkeypatch.setattr(native_titan2d, "verify_native_installation", lambda *_: "id")
    monkeypatch.setattr(native_titan2d, "native_dem_region", lambda *_: (0, 1, 0, 1))
    monkeypatch.setattr(native_titan2d, "native_input", lambda *_: "")
    scenario = SimpleNamespace(
        params=SimpleNamespace(bed_classes=(), model=SimpleNamespace(value="x")),
        native_titan2d=SimpleNamespace(
            length_m=1, height_m=1, cells_across_axis=16, order="first"
        ),
        piles=[SimpleNamespace(volume=1)],
        flux_sources=[],
        native_region=None,
        grid=SimpleNamespace(bounds=(0, 1, 0, 1), dx=5),
    )
    command, manifest = native_titan2d.prepare_native(
        scenario, dem, root, Settings(_env_file=None), 6
    )
    assert command[command.index("-nt") + 1] == "6" and manifest["threads"] == 6


def test_threads_reach_the_solver_and_keep_the_result(out_path, monkeypatch):
    root = out_path("cpu_run") / uuid.uuid4().hex
    root.mkdir(parents=True)
    dem = root / "dem.tif"
    write_tile(dem, 112.87, -8.02, 1000, "EPSG:4326")
    monkeypatch.setattr(
        cpu, "cpu_total", lambda: numba.config.NUMBA_NUM_THREADS + cpu.RESERVED_CPUS
    )
    seen, real = [], runner.run_scenario

    def spy(*args):
        seen.append(numba.get_num_threads())
        return real(*args)

    monkeypatch.setattr(runner, "run_scenario", spy)
    before = numba.get_num_threads()
    counts = [1, min(2, before)]
    depths, provs = [], []
    for n in counts:
        runner.execute_run(
            request(n),
            dem,
            root / f"run{n}",
            on_started=lambda prov, _: provs.append(prov),
        )
        assert provs[-1]["n_jobs"] == n
        with rasterio.open(root / f"run{n}" / "max_depth.tif") as raster:
            depths.append(raster.read(1))
    assert seen == counts and numba.get_num_threads() == before
    np.testing.assert_allclose(depths[0], depths[1], atol=1e-9)


def test_threads_are_restored_after_an_error():
    before = numba.get_num_threads()
    with pytest.raises(RuntimeError), cpu.limit_threads(1):
        assert numba.get_num_threads() == 1
        raise RuntimeError
    assert numba.get_num_threads() == before


def test_cli_option(out_path, twenty, monkeypatch):
    root = out_path("cpu_cli") / uuid.uuid4().hex
    root.mkdir(parents=True)
    dem = root / "dem.tif"
    dem.write_bytes(b"")
    seen = []
    monkeypatch.setattr(
        runner, "execute_run", lambda req, *a, **k: seen.append(req) or {}
    )

    def run(*extra):
        args = ["run", "--dem", str(dem), "--out", str(root / "run"), *extra]
        return CliRunner().invoke(main, args)

    for bad, message in ("19", "must be from 1 to 18"), ("0", "not in the range"):
        result = run("--n-jobs", bad)
        assert result.exit_code != 0 and message in result.output
        assert not (root / "run").exists()

    config = root / "scenario.yaml"
    config.write_text("numerics: {n_jobs: 3}", encoding="utf-8")
    for extra in [], ["--config", str(config)], ["--config", str(config), "--n-jobs=5"]:
        assert run(*extra).exit_code == 0
    assert [r.numerics.n_jobs for r in seen] == [None, 3, 5]
