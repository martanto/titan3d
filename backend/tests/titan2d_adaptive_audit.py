"""Compare the Titan2D method's adaptive mesh with the original's saved mesh.

Runs a case of ``titan2d_sources_report.py`` on the original's own domain and
finest cells (Colima: 1024 x 1024 cells of 3.53 m), and compares it with the states
that the original saved. Run ``titan2d_sources_report.py`` first.

    uv run python tests/titan2d_adaptive_audit.py ../dem/colimafinemini.tif 0
"""

import argparse
from pathlib import Path
from dataclasses import replace

import numpy as np
from titan2d_sources_report import OUT, HERE, CASES, elevation_bands

from titan3d.core.dem import load_reference_terrain, load_surface_classes
from titan3d.core.grid import Grid, level_count
from titan3d.api.workers.runner import build_scenario
from titan3d.core.native_output import NativeFrame, frame_identity, completed_grids
from titan3d.core.titan2d_method import Titan2DScale
from titan3d.api.schemas.scenario_yaml import load_scenario_yaml
from titan3d.core.titan2d_method_adaptive import AdaptiveTitan2DMethodSolver


WEST, SOUTH, WIDTH, CELLS = 641941.0, 2154941.0, 3618.0, 1024


def overlap(a: np.ndarray, b: np.ndarray) -> float:
    wet = a > 0.1, b > 0.1
    return float((wet[0] & wet[1]).sum() / max(1, (wet[0] | wet[1]).sum()))


def main(dem: Path, case: int, t_end: int) -> None:
    base = load_scenario_yaml(HERE / "colima_titan2d_native.yaml")
    change = dict(CASES[list(CASES)[case]])
    data = base.model_dump()
    data["material"] |= change.pop("material", {})
    data["numerics"] |= change.pop("numerics", {})
    data["numerics"] |= {"engine": "titan2d-method", "dx": 10.0}
    request = type(base).model_validate(data | change)
    scenario = build_scenario(request, dem, elevation_bands(dem))

    dx = WIDTH / CELLS
    bed = np.zeros((CELLS, CELLS))
    grid = Grid(bed, dx, WEST + dx / 2, SOUTH + dx / 2, scenario.grid.crs)
    grid.reference_terrain = load_reference_terrain(
        dem, grid, level_count(CELLS, CELLS)
    )
    if scenario.params.bed_classes:
        grid.surface_classes = load_surface_classes(
            elevation_bands(dem), grid, level_count(CELLS, CELLS)
        )
    method = scenario.params.titan2d_method
    sources = [*scenario.piles, *scenario.flux_sources]
    scale = Titan2DScale.from_release(
        method.length_m, method.height_m, sum(s.volume for s in sources)
    )
    params = replace(scenario.params, amr=True)
    solver = AdaptiveTitan2DMethodSolver(
        grid, params, scale, scenario.flux_sources, scenario.piles
    )
    saved = OUT / "titan2d" / str(case) / "native"
    frames = {
        round(frame_identity(g)[0]): g
        for g in completed_grids(saved / "vizout_xdmf_p0000.xmf")
    }
    deepest = np.zeros((CELLS, CELLS))
    print("time | steps | cells | same cells | overlap now | overlap of maxima")
    for k, state in enumerate(solver.run(solver.start(), t_end, 1.0)):
        original = NativeFrame.read(frames[k], saved)
        depth = original.raster(grid, scale.dry_depth)[0]
        np.maximum(deepest, depth, out=deepest)
        if k not in (0, 1, 2, 5) and k % 10:
            continue
        tree = solver.tree
        lev, j, i = tree.pos[: tree.n].astype(int).T
        ours = set(zip(i << lev, j << lev, 1 << lev, strict=True))
        west, south, east, _ = original.bounds.T
        theirs = np.rint(np.stack((west - WEST, south - SOUTH, east - west)) / dx)
        same = len(ours & set(map(tuple, theirs.T.astype(int))))
        print(
            f"{k} s | {frame_identity(frames[k])[1]} / {state.step} | "
            f"{len(west)} / {tree.n} | {same} | {overlap(depth, state.h):.4f} | "
            f"{overlap(deepest, solver.h_max):.4f}",
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dem", type=Path)
    parser.add_argument("case", type=int)
    parser.add_argument("--until", type=int, default=60)
    args = parser.parse_args()
    main(args.dem, args.case, args.until)
