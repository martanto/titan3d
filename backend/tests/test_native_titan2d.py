"""Native engine configuration, conservative import and worker lifecycle tests."""

import sys
import json
import uuid
import shutil
from pathlib import Path
from dataclasses import replace

import h5py
import numpy as np
import pytest
import rasterio
from pydantic import ValidationError

from titan3d.core.grid import Grid
from titan3d.core.params import (
    FlowParams,
    FluxSource,
    NativeTitan2DParams,
    PileShape,
    PileSource,
    VentProfile,
)
from titan3d.core.scenario import Scenario, RunCancelled, run_scenario
from titan3d.core.native_output import (
    NativeFrame,
    completed_grids,
    frame_identity,
    rasterize_cells,
)
from titan3d.api.schemas.scenario import ScenarioRequest
from titan3d.api.schemas.scenario_yaml import scenario_from_yaml, scenario_to_yaml
from titan3d.api.workers.native_titan2d import (
    native_input,
    run_native,
    native_dem_region,
    native_request_region,
    verify_native_installation,
    MARKER,
    PACKAGE_SHA256,
    BINARY,
    BINARY_SHA256,
)
from titan3d.api.workers.runner import build_scenario
from titan3d.core.dem import DemError, xy_to_lonlat


def scenario() -> Scenario:
    return Scenario(
        Grid(np.zeros((2, 4)), 1, 0.5, 0.5),
        FlowParams(phi_bed_deg=27, phi_int_deg=37),
        [PileSource(1, 1, 2, 0.5, shape=PileShape.CYLINDER)],
        t_end=1,
        output_every=1,
        native_titan2d=NativeTitan2DParams(),
    )


def write_state(case: Path, step: int, t: float) -> str:
    name = f"vizout/xdmf_p0000_i{step:08d}.h5"
    (case / "vizout").mkdir(exist_ok=True)
    with h5py.File(case / name, "w") as f:
        f["Mesh/Points"] = [
            [0.0, 0.0, 0.0],
            [2.0, 0.0, 0.0],
            [2.0, 2.0, 0.0],
            [0.0, 2.0, 0.0],
            [4.0, 0.0, 0.0],
            [4.0, 2.0, 0.0],
        ]
        f["Mesh/Connections"] = [[0, 1, 2, 3], [1, 4, 5, 2]]
        f["Properties/PILE_HEIGHT"] = [[2.0], [1.0]]
        f["Properties/XMOMENTUM"] = [[6.0], [2.0]]
        f["Properties/YMOMENTUM"] = [[0.0], [0.0]]
    return f'''<Grid Name="terrain"><Time Value="{t}" />
<Topology><DataItem>{name}:/Mesh/Connections</DataItem></Topology>
<Geometry><DataItem>{name}:/Mesh/Points</DataItem></Geometry>
<Attribute Name="Pile Height"><DataItem>{name}:/Properties/PILE_HEIGHT</DataItem></Attribute>
<Attribute Name="X_Momentum"><DataItem>{name}:/Properties/XMOMENTUM</DataItem></Attribute>
<Attribute Name="Y_Momentum"><DataItem>{name}:/Properties/YMOMENTUM</DataItem></Attribute></Grid>'''


def test_native_schema_roundtrip_and_default():
    req = scenario_from_yaml(
        (Path(__file__).parent / "colima_titan2d_native.yaml").read_text(
            encoding="utf-8"
        )
    )
    assert req.numerics.engine == "titan2d"
    assert req.numerics.cells_across_axis == 16
    assert req.numerics.dx == 5
    assert scenario_from_yaml(scenario_to_yaml(req)) == req
    for conflict in (
        {"amr": True},
        {"precision": "float32"},
        {"cfl": 0.2},
    ):
        data = req.model_dump()
        data["numerics"].update(conflict)
        with pytest.raises(ValidationError):
            ScenarioRequest.model_validate(data)


def test_native_vents_and_voellmy():
    vent = {"influx": 2, "start": 0, "duration": 4, "speed": 5, "direction_deg": 90}
    data = {
        "piles": [],
        "flux_sources": [vent],
        "material": {"rheology": "voellmy", "earth_pressure": "hydrostatic"},
        "numerics": {"engine": "titan2d"},
    }
    assert ScenarioRequest.model_validate(data).flux_sources[0].profile == "linear-decay"
    for change, match in (
        ({"flux_sources": [vent | {"profile": "constant"}]}, "linear-decay"),
        ({"material": {"rheology": "voellmy"}}, "hydrostatic"),
        ({"material": {"earth_pressure": "hydrostatic"}}, "Savage–Hutter"),
    ):
        with pytest.raises(ValidationError, match=match):
            ScenarioRequest.model_validate(data | change)

    s = replace(
        scenario(),
        piles=[],
        flux_sources=[
            FluxSource(1, 1, 0.5, 2, start=3, duration=4, speed=5, direction_deg=90)
        ],
        params=FlowParams(
            rheology="voellmy", mu=0.2, xi=500, earth_pressure="hydrostatic"
        ),
    )
    script = native_input(s, None)
    assert "addPile" not in script
    assert 'setMatModel(model="Voellmy-Salm", mu=0.2, xi=500)' in script
    assert "influx=2, start_time=3, end_time=7" in script
    assert "Vmagnitude=5, Vdirection=0.0)" in script  # east in both conventions
    with pytest.raises(ValueError, match="linearly decaying"):
        replace(
            s, flux_sources=[replace(s.flux_sources[0], profile=VentProfile.CONSTANT)]
        )


def test_native_script_and_python_dispatch_guard(out_path):
    s = scenario()
    script = native_input(s, None)
    assert (
        'sim.setNumProp(AMR=True, number_of_cells_across_axis=16, order="First")'
        in script
    )
    assert 'pile_type="Cylinder"' in script
    assert "region_limits" not in script
    assert "region_limits=(0, 0, 4, 2)" in native_input(s, (0, 0, 4, 2))
    with pytest.raises(ValueError, match="native engine worker"):
        run_scenario(s, out_path("native_dispatch_guard"))


def test_native_conservative_import_and_output_schedule(out_path):
    root = out_path("native_import") / uuid.uuid4().hex
    root.mkdir(parents=True)
    case = root / "native"
    case.mkdir()
    # Only complete Grid elements are parsed, even before the XDMF collection closes.
    xmf = case / "vizout_xdmf_p0000.xmf"
    xmf.write_text(
        '<Xdmf><Domain><Grid GridType="Collection">'
        + write_state(case, 0, 0)
        + write_state(case, 1, 0.25)
        + write_state(case, 2, 1),
        encoding="utf-8",
    )
    grids = completed_grids(xmf)
    assert [frame_identity(g) for g in grids] == [(0.0, 0), (0.25, 1), (1.0, 2)]
    frame = NativeFrame.read(grids[0], case)
    s = scenario()
    h, hu, hv, speed = frame.raster(s.grid, 0.001)
    np.testing.assert_array_equal(h, [[2, 2, 1, 1], [2, 2, 1, 1]])
    assert frame.volume == h.sum() == 12
    assert hu.sum() == 32
    assert hv.sum() == 0
    np.testing.assert_array_equal(speed, [[3, 3, 2, 2], [3, 3, 2, 2]])
    assert frame.stats(0, 0, s.reference_point, 12, 0.001).vol_out is None
    # The runner receives a process independent of the test fixture's native data.
    # A fresh output directory for converted frames is required.
    output = root / "runner"
    output.mkdir()
    shutil.copytree(case, output / "native")
    reports = []
    result = run_native(
        s,
        output,
        [sys.executable, "-c", "pass"],
        {"dry_depth_m": 0.001},
        reports.append,
    )
    assert result.backend == "titan2d-native"
    assert [st.steps for st in result.stats] == [0, 2]
    assert result.stats[-1].vol == 1
    assert result.stats[-1].vol_out is None
    assert result.native_titan2d["saved_frames"] == 2
    assert [p.frames for p in reports] == [1, 2]
    np.testing.assert_array_equal(result.h_max, h)
    assert (
        json.loads((output / "native-manifest.json").read_text())[
            "native_initial_volume_m3"
        ]
        == 12
    )


def test_native_cancellation_terminates_process(out_path, monkeypatch):
    root = out_path("native_cancel")
    root = root / uuid.uuid4().hex
    root.mkdir(parents=True)
    (root / "native").mkdir()
    checks = iter([False, True])
    cleaned = []
    monkeypatch.setattr(
        "titan3d.api.workers.native_titan2d.cleanup_native_container", cleaned.append
    )
    with pytest.raises(RunCancelled):
        run_native(
            scenario(),
            root,
            [sys.executable, "-c", "import time; time.sleep(30)"],
            {"dry_depth_m": 0.001},
            should_cancel=lambda: next(checks, True),
        )
    assert cleaned == [root, root]


def test_native_clipping_detects_volume_loss():
    grid = Grid(np.zeros((1, 1)), 1, 0.5, 0.5)
    bounds = np.array([[0.0, 0.0, 2.0, 1.0]])
    h = np.array([1.0])
    np.testing.assert_array_equal(rasterize_cells(bounds, h, grid), [[1.0]])
    frame = NativeFrame(bounds, np.array([2.0]), h, h, h)
    with pytest.raises(ValueError, match="lost volume"):
        frame.raster(grid, 0.001)


def test_native_region_independent_of_export_spacing(out_path):
    dem = out_path("native_terrain.tif")
    crs = "EPSG:32613"
    with rasterio.open(
        dem,
        "w",
        driver="GTiff",
        width=80,
        height=80,
        count=1,
        crs=crs,
        dtype="float32",
        transform=rasterio.transform.from_origin(644000, 2159000, 10, 10),
    ) as src:
        src.write(np.full((80, 80), 2500, dtype=np.float32), 1)
    lon, lat = xy_to_lonlat(crs, 644403, 2158603)
    req = ScenarioRequest.model_validate(
        {
            "piles": [
                {"lon": lon, "lat": lat, "radius": 20, "height": 3, "shape": "cylinder"}
            ],
            "domain": {
                "west_km": 0.2,
                "east_km": 0.2,
                "south_km": 0.2,
                "north_km": 0.2,
            },
            "numerics": {"dx": 5, "engine": "titan2d"},
        }
    )
    first = build_scenario(req, dem)
    req.numerics.dx = 10
    second = build_scenario(req, dem)
    assert first.grid.bounds != second.grid.bounds
    assert native_dem_region(dem, first) == native_dem_region(dem, second)
    assert native_request_region(dem, req) == native_dem_region(dem, second)
    assert native_input(first, native_dem_region(dem, first)) == native_input(
        second, native_dem_region(dem, second)
    )
    vent = ScenarioRequest.model_validate(
        req.model_dump()
        | {"piles": [], "flux_sources": [{"lon": lon, "lat": lat, "radius": 190}]}
    )
    with pytest.raises(DemError, match="interior mesh"):
        native_request_region(dem, vent)
    req.piles[0].radius = 190
    with pytest.raises(DemError, match="interior mesh"):
        native_request_region(dem, req)
    req.domain.west_km = 1
    with pytest.raises(DemError, match="fully inside"):
        native_request_region(dem, req)


def test_native_runtime_readiness(out_path, monkeypatch):
    import subprocess

    from titan3d.api.workers import native_titan2d as worker

    root = out_path("runtime_readiness") / uuid.uuid4().hex
    (root / BINARY).parent.mkdir(parents=True)
    (root / BINARY).write_bytes(b"binary")

    def rejects(match):
        with pytest.raises(ValueError, match=match):
            verify_native_installation(root, "test-image")

    rejects("not installed")
    (root / MARKER).write_text(PACKAGE_SHA256)
    rejects("not installed")  # the binary hash is still wrong
    monkeypatch.setattr(worker, "file_sha256", lambda path: BINARY_SHA256)

    monkeypatch.setattr(worker.shutil, "which", lambda _: None)
    rejects("Docker is not installed")
    monkeypatch.setattr(worker.shutil, "which", lambda _: "docker")

    replies = {}

    def run(command, **kwargs):
        return subprocess.CompletedProcess(command, *replies[command[1]])

    monkeypatch.setattr(worker.subprocess, "run", run)
    replies["info"] = (1, "", "cannot connect")
    rejects("not running")
    replies["info"] = (1, "", "Got permission denied while trying to connect")
    rejects("docker group|usermod")
    replies["info"] = (0, "windows", "")
    rejects("Windows container mode")
    replies["info"] = (0, "linux\n", "")
    replies["image"] = (1, "", "no such image")
    rejects("image test-image is not available")
    replies["image"] = (0, "sha256:test\n", "")
    assert verify_native_installation(root, "test-image") == "sha256:test"


def test_native_failed_process_and_incomplete_output(out_path):
    for code, error in (("raise SystemExit(2)", RuntimeError), ("pass", ValueError)):
        root = out_path("native_failure") / uuid.uuid4().hex
        (root / "native").mkdir(parents=True)
        with pytest.raises(error):
            run_native(
                scenario(), root, [sys.executable, "-c", code], {"dry_depth_m": 0.001}
            )
