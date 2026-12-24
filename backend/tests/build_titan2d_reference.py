"""Rebuild the saved results of the original Titan2D (needs Docker and the toolchain).

From ``backend/``, after ``uv run titan3d titan2d setup``:

    uv run python tests/build_titan2d_reference.py COLIMA_DEM SEMERU_DEM

The terrain files are cut out only when they are missing, so the DEMs can be left out
later. Finished runs in ``tests/out_titan2d_reference`` are reused.
"""

import json
import argparse
from typing import Any
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor

import numpy as np
import rasterio
from rasterio.vrt import WarpedVRT
from rasterio.enums import Resampling
from rasterio.windows import from_bounds
from titan2d_reference_cases import (
    DATA,
    BLOCK,
    CASES,
    blocks,
    request,
    terrain,
    elevation_bands,
)

from titan3d.config import get_settings
from titan3d.core.grid import Grid
from titan3d.api.workers.runner import execute_run
from titan3d.core.native_output import (
    NativeFrame,
    frame_identity,
    completed_grids,
    rasterize_cells,
)


OUT = Path(__file__).parent / "out_titan2d_reference"
CUTS = {  # CRS, west, south, east, north, pixel size [m]
    "colima": ("EPSG:32613", 643000, 2156000, 645900, 2158900, 5),
    "semeru": ("EPSG:32749", 710800, 9100900, 713900, 9104000, 10),
}


def cut_terrain(name: str, dem: Path) -> None:
    crs, west, south, east, north, res = CUTS[name]
    size = (east - west) // res
    transform = rasterio.transform.from_origin(west, north, res, res)
    with rasterio.open(dem) as src:
        if src.crs is not None and src.crs.to_string() == crs:
            z = src.read(1, window=from_bounds(west, south, east, north, src.transform))
        else:
            with WarpedVRT(
                src,
                src_crs=src.crs or "EPSG:4326",
                crs=crs,
                transform=transform,
                width=size,
                height=size,
                resampling=Resampling.bilinear,
            ) as warped:
                z = np.round(warped.read(1), 1)
    assert z.shape == (size, size) and np.isfinite(z).all() and z.min() > 0
    DATA.mkdir(exist_ok=True)
    with rasterio.open(
        DATA / f"{name}.tif",
        "w",
        driver="GTiff",
        width=size,
        height=size,
        count=1,
        dtype="float32",
        crs=crs,
        transform=transform,
        compress="deflate",
        predictor=3,
        zlevel=9,
    ) as dst:
        dst.write(z.astype(np.float32), 1)


def material_map(case: str) -> Path | None:
    if "bed_classes" not in CASES[case].get("material", {}):
        return None
    out = OUT / "bands.tif"
    with rasterio.open(terrain(case)) as src:
        codes, profile = elevation_bands(src.read(1)), src.profile
    profile = {k: profile[k] for k in ("width", "height", "crs", "transform")}
    with rasterio.open(
        out, "w", driver="GTiff", count=1, dtype="uint8", nodata=0, **profile
    ) as dst:
        dst.write(codes, 1)
    return out


def run(case: str) -> None:
    out = OUT / case
    if not (out / "meta.json").exists():
        execute_run(
            request(case, "titan2d"),
            terrain(case),
            out,
            settings=get_settings(),
            material=material_map(case),
        )


def original_mesh(bounds: np.ndarray, crs: str) -> Grid:
    """The regular grid of the original's finest cells, over its whole domain."""
    west, south = bounds[:, :2].min(axis=0)
    width, height = bounds[:, 2:].max(axis=0) - (west, south)
    dx = float((bounds[:, 2] - bounds[:, 0]).min())
    nx, ny = round(width / dx), round(height / dx)
    dx = float(width / nx)
    assert abs(height / ny / dx - 1) < 1e-6, "Titan2D's cells are not square"
    return Grid(np.zeros((ny, nx)), dx, west + dx / 2, south + dx / 2, crs)


def collect(case: str) -> dict[str, Any]:
    """Reduce one run to the original's mesh, statistics and depths."""
    out = OUT / case
    native = json.loads((out / "native-manifest.json").read_text(encoding="utf-8"))
    crs = CUTS[case.split("-")[0]][0]
    stats = json.loads((out / "stats.json").read_text(encoding="utf-8"))
    record = {
        "mesh": None,
        "original": {
            k: native[k]
            for k in (
                "version",
                "binary_sha256",
                "dem_sha256",
                "input_sha256",
                "threads",
                "height_m",
            )
        },
        "stats": {
            k: [round(s[k], 4) for s in stats]
            for k in ("steps", "hmax", "umax", "area", "runout")
        }
        | {"volume": [round(s["vol"] * s["released_m3"], 1) for s in stats]},
    }
    if native["model"] == "pitman-le":  # its mesh files are deleted after the run
        with np.load(out / "maxima.npz") as z:
            np.savez_compressed(DATA / f"{case}.npz", deepest=np.round(z["h_max"], 3))
        return record
    grids = completed_grids(out / "native" / "vizout_xdmf_p0000.xmf")
    wanted = set(record["stats"]["steps"])
    mesh, deepest, last = None, np.zeros(1), np.zeros(1)
    for element in grids:
        if frame_identity(element)[1] not in wanted:
            continue
        frame = NativeFrame.read(element, out / "native")
        mesh = mesh or original_mesh(frame.bounds, crs)
        last = blocks(rasterize_cells(frame.bounds, frame.depth, mesh))
        deepest = np.maximum(deepest, last)
    assert mesh is not None
    ny, nx = mesh.b.shape
    record["mesh"] = {k: getattr(mesh, k) for k in ("dx", "x0", "y0")} | {
        "ny": ny,
        "nx": nx,
        "block": BLOCK,
    }
    np.savez_compressed(
        DATA / f"{case}.npz",
        deepest=np.round(deepest, 3).astype(np.float32),
        last=np.round(last, 3).astype(np.float32),
    )
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dems", type=Path, nargs="*", metavar="COLIMA_DEM SEMERU_DEM")
    args = parser.parse_args()
    for name, dem in zip(CUTS, args.dems, strict=False):
        if not (DATA / f"{name}.tif").exists():
            cut_terrain(name, dem)
    OUT.mkdir(exist_ok=True)
    with ProcessPoolExecutor(3) as pool:
        jobs = {case: pool.submit(run, case) for case in CASES}
        for case, job in jobs.items():
            job.result()
            print("finished", case, flush=True)
    with ThreadPoolExecutor(4) as threads:
        records = dict(zip(CASES, threads.map(collect, CASES), strict=True))
    (DATA / "reference.json").write_text(
        json.dumps(records, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
