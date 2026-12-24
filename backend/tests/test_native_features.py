"""Two-phase flow and Pouliquen–Forterre friction in the original Titan2D."""

import sys
import shutil
from pathlib import Path
from dataclasses import replace

import h5py
import numpy as np
import pytest
from pydantic import ValidationError

from titan3d.core.grid import Grid
from titan3d.core.params import (
    FlowModel,
    FlowParams,
    PileSource,
    NativeTitan2DParams,
    PouliquenForterreParams,
)
from titan3d.core.scenario import Scenario
from titan3d.core.measurements import Measurements, DischargePlane, MeasuringPoint
from titan3d.api.schemas.scenario import ScenarioRequest
from titan3d.api.schemas.scenario_yaml import scenario_to_yaml, scenario_from_yaml
from titan3d.api.workers.native_titan2d import (
    run_native,
    native_input,
    _exit_message,
    _snapshot_finished,
)
from titan3d.api.controllers.simulation_controller import estimate

from .test_native_titan2d import write_state


FRICTION = {"rheology": "pouliquen-forterre", "earth_pressure": "hydrostatic"}
PLANE = {"name": "Bridge", "a": {"lon": 112.92, "lat": -8.12}}
PLANE |= {"b": {"lon": 112.93, "lat": -8.12}}
POINT = {"name": "Station", "lon": 112.92, "lat": -8.12}


def two_phase(**changes) -> dict:
    return {
        "model": "pitman-le",
        "piles": [{"solid_fraction": 0.7}],
        "numerics": {"engine": "titan2d", "dx": 5},
    } | changes


def check(data: dict) -> ScenarioRequest:
    return ScenarioRequest.model_validate(data)


def test_two_phase_rules():
    req = check(two_phase())
    assert scenario_from_yaml(scenario_to_yaml(req)) == req
    released = estimate(req).phase_released_m3
    assert released is not None
    assert released["solid"] == pytest.approx(0.7 * req.released_volume_m3())
    moving = {"solid_fraction": 0.7, "speed": 5}
    for change, match in (
        ({"flux_sources": [{"solid_fraction": 0.7}]}, "no vents"),
        ({"piles": [{"solid_fraction": f} for f in (0.5, 0.7)]}, "same fraction"),
        ({"piles": [moving]}, "wrong speed"),
        ({"piles": [{}]}, "solid volume fraction"),
        ({"material": {"two_phase": {"rho_s": 2500}}}, "fixes densities"),
        ({"material": {"earth_pressure": "hydrostatic"}}, "Savage–Hutter"),
        ({"material": {"curvature": False}}, "curvature"),
        ({"numerics": {"engine": "titan2d", "cfl": 0.2}}, "cfl"),
        ({"measurements": {"points": [POINT]}}, "single-phase"),
    ):
        with pytest.raises(ValidationError, match=match):
            check(two_phase(**change))
    # The Python two-phase solver keeps its own limits.
    with pytest.raises(ValidationError, match="at least 10 m"):
        check(two_phase(numerics={"dx": 5}))


def test_pouliquen_and_measurement_rules():
    engine = {"engine": "titan2d"}
    data = {"material": FRICTION, "numerics": engine}
    data["measurements"] = {"planes": [PLANE], "points": [POINT]}
    req = check(data)
    text = scenario_to_yaml(req)
    assert scenario_from_yaml(text) == req and "planes[]" in text
    angles = {"pouliquen_forterre": {"phi1_deg": 40, "phi3_deg": 35}}
    once = {"pouliquen_forterre": {"depth_gradient": "corrected"}}
    for change, match in (
        ({"material": FRICTION | {"stopping": "static-friction"}}, "own stopping"),
        ({"numerics": engine | {"order": "second"}}, "set order to first"),
        ({"material": FRICTION | angles}, "phi3_deg"),
        ({"material": FRICTION | once}, "depth_gradient"),
        ({"material": {"rheology": "pouliquen-forterre"}}, "hydrostatic"),
        ({"measurements": {"points": [POINT, POINT]}}, "own name"),
        ({"measurements": {"planes": [PLANE | {"b": PLANE["a"]}]}}, "must differ"),
    ):
        with pytest.raises(ValidationError, match=match):
            check(data | change)
    # Neither the friction law nor measurements need a particular engine.
    assert check(data | {"numerics": {}}).numerics.engine == "titan2d-method"
    assert check({"measurements": {"points": [POINT]}}).measurements.points
    assert check({"material": FRICTION | once})


def scenario(model=FlowModel.PITMAN_LE, **changes) -> Scenario:
    return Scenario(
        Grid(np.zeros((2, 4)), 1, 0.5, 0.5),
        FlowParams(phi_bed_deg=27, phi_int_deg=37, model=model),
        [PileSource(1, 1, 2, 0.5, solid_fraction=0.7)],
        t_end=1,
        output_every=1,
        native_titan2d=NativeTitan2DParams(),
        **changes,
    )


def test_native_input_for_both_models():
    script = native_input(scenario(), None)
    compile(script, "input.py", "exec")
    assert (
        'model="TwoPhases-Pitman-Le", int_frict=37, bed_frict=27)' in script
        and "vol_fract=0.7)" in script
        and "setRestartOutput(enabled=True, dtime=1," in script
    )
    friction = FlowParams(
        rheology="pouliquen-forterre",
        earth_pressure="hydrostatic",
        pouliquen=PouliquenForterreParams(phi1_deg=30.0),
    )
    single = replace(scenario(), params=friction)
    script = native_input(single, None)
    assert 'model="Pouliquen-Forterre", phi1=30.0, phi2=42.0, phi3=33.9' in script
    assert "vol_fract" not in script and "enabled=False" in script
    for piles in (
        [PileSource(1, 1, 2, 0.5)],
        [PileSource(1, 1, 2, 0.5, solid_fraction=f) for f in (0.5, 0.7)],
        [PileSource(1, 1, 2, 0.5, solid_fraction=0.7, speed=3)],
    ):
        with pytest.raises(ValueError):
            replace(scenario(), piles=piles)


def write_snapshot(path: Path) -> None:
    """Two wet cells of 2 m and a refined parent, in Titan2D's scaled units."""
    path.parent.mkdir(exist_ok=True)
    length, height, gravity = 10.0, 2.0, 10.0
    speed = np.sqrt(length * gravity)
    with h5py.File(path, "w") as f:
        scale = f.create_group("Scale")
        for name, v in (("length", length), ("height", height), ("gravity", gravity)):
            scale.attrs[name] = [v]
        cells = f.create_group("ElemTable")
        momentum = height * speed
        for name, values in {
            "adapted_": [1, 1, 1],
            "refined_": [0, 0, 1],
            "coord_X": [0.1, 0.3, 0.2],
            "coord_Y": [0.1, 0.1, 0.1],
            "dx_X": [0.2, 0.2, 0.4],
            "dx_Y": [0.2, 0.2, 0.4],
            "state_vars_h": [1.0, 0.5, 9.0],
            "state_vars_h_liq": [0.7, 0.35, 9.0],
            "state_vars_hVx_sol": [1.4 * 3 / momentum, 0, 9],
            "state_vars_hVy_sol": [0, 0, 9],
            "state_vars_hVx_liq": [2.0 * 4 / momentum, 0, 9],
            "state_vars_hVy_liq": [0, 0, 9],
        }.items():
            cells[name] = values


def run(folder: Path, s: Scenario):
    program = [sys.executable, "-c", "pass"]
    (folder / "native").mkdir(exist_ok=True)
    return run_native(s, folder, program, {"dry_depth_m": 1e-3})


def test_two_phase_import(out_path):
    folder = out_path("native-two-phase")
    case = folder / "native"
    shutil.rmtree(folder, ignore_errors=True)
    case.mkdir(parents=True)
    states = [write_state(case, step, t) for step, t in ((0, 0.0), (7, 1.0))]
    (case / "vizout_xdmf_p0000.xmf").write_text("\n".join(states), encoding="utf-8")
    for step in (0, 3, 7, 9):
        write_snapshot(case / "restart" / f"snapshot_p0000_i{step:08d}.h5")
    (case / "vizout" / "xdmf_p0000_i00000007.h5").write_bytes(b"mesh")
    # A run that stops early keeps Titan2D's files.
    with pytest.raises(ValueError, match="completed only 2 of 3"):
        run(folder, replace(scenario(), t_end=2.0))
    assert (case / "vizout" / "xdmf_p0000_i00000007.h5").exists()
    shutil.rmtree(folder / "frames")
    for step in (0, 7):
        write_snapshot(case / "restart" / f"snapshot_p0000_i{step:08d}.h5")
    result = run(folder, scenario())
    assert not (case / "vizout").exists() and (folder / "native.log").exists()
    assert result.native_titan2d["mesh_files_deleted"]
    last = result.stats[-1]
    assert last.released_m3 == pytest.approx(12) and last.vol == pytest.approx(1)
    assert last.phase is not None
    assert last.phase["solid_volume_m3"] == pytest.approx(8.4)
    assert last.phase["fluid_mass_kg"] == pytest.approx(3.6 * 1200)
    assert last.phase["solid_speed_max"] == pytest.approx(3)
    assert last.phase["fluid_speed_max"] == pytest.approx(4)
    # Mixture speed is weighted by the volume of each phase.
    assert last.umax == pytest.approx(0.7 * 3 + 0.3 * 4)
    assert set(result.phase_max) == {
        f"{p}_{q}" for p in ("solid", "fluid") for q in ("depth", "speed")
    }
    with np.load(result.frames_dir / "0001.npz") as z:
        assert z["solid_fraction"] == pytest.approx(0.7)
        assert z["h"].sum() == pytest.approx(12)
    # Imported restart files are deleted; later ones are not touched.
    left = [p.name for p in (case / "restart").iterdir()]
    assert left == ["snapshot_p0000_i00000009.h5"]


def test_native_measurements(out_path):
    folder = out_path("native-measurements")
    case = folder / "native"
    shutil.rmtree(folder, ignore_errors=True)
    case.mkdir(parents=True)
    states = [write_state(case, step, t) for step, t in ((0, 0.0), (7, 1.0))]
    (case / "vizout_xdmf_p0000.xmf").write_text("\n".join(states), encoding="utf-8")
    setup = Measurements(
        (DischargePlane("x=1", 1, 0, 1, 2),), (MeasuringPoint("right", 3, 1),)
    )
    result = run(folder, scenario(FlowModel.SINGLE_PHASE, measurements=setup))
    assert (case / "vizout").exists()  # only two-phase runs delete it
    assert result.measurements is not None
    # Momentum 6 m²/s across 2 m of line, eastwards.
    assert result.measurements["planes"][0]["volume_m3"] == pytest.approx([0, 12])
    assert result.measurements["points"][0]["max_speed_m_s"] == pytest.approx(2)


def test_crash_message():
    assert "try the same run again" in _exit_message(139)
    assert "code 3" in _exit_message(3)


def test_restart_file_is_read_only_after_a_later_one(out_path) -> None:
    folder = out_path("snapshot_order")
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    (folder / "snapshot_p0000_i00000000.h5").touch()
    assert not _snapshot_finished(folder, 0)
    (folder / "snapshot_p0000_i00000009.h5").touch()
    assert _snapshot_finished(folder, 0)
    assert not _snapshot_finished(folder, 9)
