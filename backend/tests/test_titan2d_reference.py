"""The Python engine against saved results of the original Titan2D 4.2.0.

The original ran once, in Docker; see ``build_titan2d_reference.py``. Here the Titan2D
method runs on the original's own mesh, where both should give nearly the same flow.
"""

import json
from typing import Any
from pathlib import Path
from dataclasses import replace

import numpy as np
import pytest
import rasterio

from titan3d.core.dem import load_surface_classes, load_reference_terrain
from titan3d.core.grid import Grid, level_count
from titan3d.core.scenario import RunResult, run_scenario
from titan3d.api.workers.runner import build_scenario
from titan3d.core.titan2d_method import Titan2DScale
from tests.titan2d_reference_cases import (
    WET,
    DATA,
    CASES,
    t_end,
    blocks,
    overlap,
    request,
    terrain,
    elevation_bands,
)
from titan3d.api.workers.native_titan2d import BINARY_SHA256, file_sha256
from titan3d.core.titan2d_method_adaptive import AdaptiveTitan2DMethodSolver


RECORDS: dict[str, Any] = json.loads(
    (DATA / "reference.json").read_text(encoding="utf-8")
)
SINGLE_PHASE = [c for c in CASES if CASES[c].get("model") != "pitman-le"]

# About twice the differences measured when the results were saved.
LIMITS = {
    "overlap of maxima": 0.99,
    "overlap at the end": 0.99,
    "depth difference": 0.022,
    "steps": 0.008,
    "volume": 0.002,
    "runout": 0.006,
    "umax": 0.0025,
}
LOOSER: dict[str, dict[str, float]] = {
    # Titan2D has an error in second order that ours does not repeat; see
    # wiki/Titan2D-Sources-Comparison.md.
    "colima-second-order": {
        "overlap of maxima": 0.95,
        "overlap at the end": 0.93,
        "depth difference": 0.11,
        "steps": 0.05,
        "runout": 0.025,
        "umax": 0.05,
    },
    # The flow has nearly stopped: 0.41 m/s, saved with two decimals.
    "semeru-pouliquen-vent": {"umax": 0.005 / 0.41},
}


# A vent with speed on dry ground: Titan2D's first time step ignores its finest cells
# and moves material several cells at once. Ours is limited to half a cell. To compare
# the rest of the calculation, these cases start with Titan2D's step; see
# wiki/Titan2D-Sources-Comparison.md.
UNLIMITED_FIRST_STEP = {"colima-elliptical-vent"}


def material_map(case: str, folder: Path) -> Path:
    out = folder / f"{case}-classes.tif"
    with rasterio.open(terrain(case)) as src:
        codes, profile = elevation_bands(src.read(1)), src.profile
    profile |= {"dtype": "uint8", "nodata": 0, "predictor": 1}
    with rasterio.open(out, "w", **profile) as dst:
        dst.write(codes, 1)
    return out


def run_on_the_original_mesh(case: str, folder: Path):
    """Return the states' statistics, the deepest and the last depths."""
    classes = "bed_classes" in CASES[case].get("material", {})
    material = material_map(case, folder) if classes else None
    scenario = build_scenario(request(case, "titan2d-method"), terrain(case), material)
    m = RECORDS[case]["mesh"]
    shape = m["ny"], m["nx"]
    grid = Grid(np.zeros(shape), m["dx"], m["x0"], m["y0"], scenario.grid.crs)
    grid.reference_terrain = load_reference_terrain(
        terrain(case), grid, level_count(*shape)
    )
    if material is not None:
        grid.surface_classes = load_surface_classes(material, grid, level_count(*shape))
    method = scenario.params.titan2d_method
    sources = [*scenario.piles, *scenario.flux_sources]
    scale = Titan2DScale.from_release(
        method.length_m, method.height_m, sum(s.volume for s in sources)
    )
    assert scale.height == pytest.approx(RECORDS[case]["original"]["height_m"])
    solver = AdaptiveTitan2DMethodSolver(
        grid,
        replace(scenario.params, amr=True),
        scale,
        scenario.flux_sources,
        scenario.piles,
    )
    if case in UNLIMITED_FIRST_STEP:
        solver.vents.dx = np.inf  # used for the first step only
    deepest = last = np.zeros((shape[0] // m["block"], shape[1] // m["block"]))
    volumes, steps, runouts, speeds = [], [], [], []
    x, y = np.meshgrid(grid.x, grid.y)
    away = np.hypot(x - sources[0].x, y - sources[0].y)
    for state in solver.run(solver.start(), t_end(case), 1.0):
        last = blocks(state.h, m["block"])
        deepest = np.maximum(deepest, last)
        wet = state.h > WET
        steps.append(state.step)
        volumes.append(state.h.sum() * grid.dx**2)
        runouts.append(away[wet].max() if wet.any() else 0.0)
        speeds.append(
            (np.hypot(state.hu, state.hv)[wet] / state.h[wet]).max()
            if wet.any()
            else 0.0
        )
    ours = {"steps": steps, "volume": volumes, "runout": runouts, "umax": speeds}
    return {k: np.array(v) for k, v in ours.items()}, deepest, last


@pytest.mark.parametrize("case", SINGLE_PHASE)
def test_same_flow_as_the_original_on_its_mesh(case, tmp_path):
    ours, deepest, last = run_on_the_original_mesh(case, tmp_path)
    original = {k: np.array(v) for k, v in RECORDS[case]["stats"].items()}
    with np.load(DATA / f"{case}.npz") as z:
        reference = {k: z[k].astype(float) for k in z.files}
    figures = {
        "overlap of maxima": overlap(deepest, reference["deepest"]),
        "overlap at the end": overlap(last, reference["last"]),
        "depth difference": float(
            np.linalg.norm(last - reference["last"]) / np.linalg.norm(reference["last"])
        ),
    } | {
        k: float(abs(ours[k][-1] / original[k][-1] - 1))
        for k in ("steps", "volume", "runout", "umax")
    }
    print(case, {k: round(v, 5) for k, v in figures.items()})
    limits = LIMITS | LOOSER.get(case, {})
    worse = {
        k: (v, limits[k])
        for k, v in figures.items()
        if (v < limits[k] if k.startswith("overlap") else v > limits[k])
    }
    assert not worse


def run_in_the_app(case: str, folder: Path) -> RunResult:
    scenario = build_scenario(request(case, "titan2d-method"), terrain(case))
    return run_scenario(scenario, folder)


@pytest.mark.parametrize("case", ["colima-cylinder", "semeru-voellmy-vent"])
def test_default_uniform_grid_is_close_to_the_original(case, tmp_path):
    """The app's default, 10 m cells: coarser than the original's, so less exact."""
    result = run_in_the_app(case, tmp_path)
    original, last = RECORDS[case]["stats"], result.stats[-1]
    figures = {
        "runout": last.runout / original["runout"][-1] - 1,
        "umax": last.umax / original["umax"][-1] - 1,
        "volume": last.vol * last.released_m3 / original["volume"][-1] - 1,
    }
    print(case, {k: round(v, 4) for k, v in figures.items()})
    assert abs(figures["runout"]) < 0.08
    assert abs(figures["umax"]) < 0.1
    assert abs(figures["volume"]) < 0.02


def test_two_phase_solver_is_close_to_the_original(tmp_path):
    """The experimental solver: loose limits, to notice when it gets worse."""
    case = "colima-two-phase"
    result = run_in_the_app(case, tmp_path)
    original, last = RECORDS[case]["stats"], result.stats[-1]
    with np.load(DATA / f"{case}.npz") as z:
        shared = overlap(result.h_max, z["deepest"])
    figures = {
        "overlap of maxima": shared,
        "runout": last.runout / original["runout"][-1] - 1,
        "umax": last.umax / original["umax"][-1] - 1,
    }
    print(case, {k: round(v, 4) for k, v in figures.items()})
    assert figures["overlap of maxima"] > 0.88
    assert abs(figures["runout"]) < 0.04
    assert abs(figures["umax"]) < 0.06


@pytest.mark.parametrize("case", CASES)
def test_reference_belongs_to_the_saved_terrain(case):
    original = RECORDS[case]["original"]
    assert file_sha256(terrain(case)) == original["dem_sha256"]
    assert original["binary_sha256"] == BINARY_SHA256
