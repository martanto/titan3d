"""Rebuild the saved results of the original LaharZ 2.1.4.

From ``backend/``:

    uv run python tests/build_laharz_reference.py             # small tracked cases
    uv run python tests/build_laharz_reference.py --demnas    # Semeru, local only
    uv run python tests/build_laharz_reference.py --chain     # LaharZ's own streams (Docker)

The original is downloaded at a fixed commit, checked, and run by
``run_original_laharz.py`` in an environment of its own. ``--demnas`` reads the tiles
from ``TITAN3D_DEMNAS_DIR``.
"""

import json
import heapq
import shutil
import hashlib
import argparse
import tempfile
import subprocess
from pathlib import Path
from urllib.request import urlopen

import numpy as np
import rasterio
from rasterio.warp import Resampling, reproject, transform as project
from rasterio.merge import merge
from laharz_reference_cases import (
    DATA,
    CASES,
    CHAIN,
    LOCAL,
    TILES,
    NODATA,
    THRESHOLD,
    SOURCE_URL,
    DEMNAS_GRID,
    LOCAL_CASES,
    TILE_SHA256,
    COEFFICIENTS,
    SOURCE_SHA256,
    case,
    pack,
    folder,
    unpack,
    read_dem,
    load_terrain,
)


RUNNER = Path(__file__).with_name("run_original_laharz.py")
MOVES = {
    1: (-1, 1),
    2: (-1, 0),
    3: (-1, -1),
    4: (0, -1),
    5: (1, -1),
    6: (1, 0),
    7: (1, 1),
    8: (0, 1),
}
IMAGE = "mambaorg/micromamba:2.3.0"


def drainage(dem: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Filled DEM, flow directions and upstream cells, in plain Python.

    Kept separate from ``titan3d.laharz``, so that it can check it.
    """
    ny, nx = dem.shape
    gap = dem == NODATA
    filled, seen = dem.copy(), gap.copy()
    heap = []
    for r, c in np.argwhere(~gap):
        near_gap = gap[max(r - 1, 0) : r + 2, max(c - 1, 0) : c + 2].any()
        if near_gap or r in (0, ny - 1) or c in (0, nx - 1):
            seen[r, c] = True
            heap.append((filled[r, c], int(r), int(c)))
    heapq.heapify(heap)
    while heap:
        z, r, c = heapq.heappop(heap)
        for dr, dc in MOVES.values():
            i, j = r + dr, c + dc
            if 0 <= i < ny and 0 <= j < nx and not seen[i, j]:
                seen[i, j] = True
                if filled[i, j] <= z:
                    filled[i, j] = np.nextafter(z, np.inf)
                heapq.heappush(heap, (filled[i, j], i, j))

    ground = np.where(gap, np.inf, filled)
    around = np.pad(ground, 1, constant_values=np.inf)
    steepest, flow = np.zeros(dem.shape), np.zeros(dem.shape, np.uint8)
    for code, (dr, dc) in MOVES.items():
        with np.errstate(invalid="ignore"):
            slope = (
                ground - around[1 + dr : 1 + dr + ny, 1 + dc : 1 + dc + nx]
            ) / np.hypot(dr, dc)
        steeper = ~gap & (slope > steepest)
        steepest[steeper], flow[steeper] = slope[steeper], code
    flow[[0, -1], :] = 0
    flow[:, [0, -1]] = 0

    upstream = np.ones(dem.size)
    codes = flow.ravel()
    for k in np.argsort(-ground.ravel(), kind="stable"):
        if codes[k]:
            dr, dc = MOVES[int(codes[k])]
            upstream[k + dr * nx + dc] += upstream[k]
    return filled, flow, upstream.reshape(dem.shape)


def warp_tiles() -> None:
    """The five DEMNAS tiles on the grid of the Semeru cases."""
    paths = {k: TILES / f"DEMNAS_{k}_v1.0.tif" for k in TILE_SHA256}
    for key, path in paths.items():
        if hashlib.sha256(path.read_bytes()).hexdigest() != TILE_SHA256[key]:
            raise SystemExit(f"{path} is not the tile that the cases were made with")
    sources = [rasterio.open(p) for p in paths.values()]
    mosaic, transform = merge(sources, nodata=np.nan)
    for src in sources:
        src.close()
    crs, west, north, dx, nx, ny = DEMNAS_GRID
    dem = np.full((ny, nx), np.nan)
    reproject(
        mosaic[0],
        dem,
        src_transform=transform,
        src_crs="EPSG:4326",
        src_nodata=np.nan,
        dst_transform=rasterio.transform.from_origin(west, north, dx, dx),
        dst_crs=crs,
        dst_nodata=np.nan,
        resampling=Resampling.bilinear,
    )
    assert np.isfinite(dem).all()
    LOCAL.mkdir(exist_ok=True)
    np.save(LOCAL / "demnas-dem.npy", dem)


def save_drainage(terrain: str) -> None:
    dem, _, _ = read_dem(terrain)
    filled, flow, upstream = drainage(dem)
    changed = np.flatnonzero(filled != dem)
    np.savez_compressed(
        folder(terrain) / f"{terrain}-drainage.npz",
        filled_index=changed.astype(np.int32),
        filled_height=filled.ravel()[changed],
        flow=flow,
        streams=pack(upstream > THRESHOLD),
    )


def write(path: Path, values: np.ndarray, like: str, nodata: float) -> None:
    _, transform, crs = read_dem(like)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=values.shape[0],
        width=values.shape[1],
        count=1,
        dtype=values.dtype,
        nodata=nodata,
        crs=crs,
        transform=transform,
    ) as dst:
        dst.write(values, 1)


def write_job(root: Path, name: str, *, generate: bool) -> dict:
    """The input files of one case and its entry in ``jobs.json``."""
    options = case(name)
    terrain = options["terrain"]
    t = load_terrain(terrain)
    _, transform, crs = read_dem(terrain)
    out = root / name
    out.mkdir()
    # Heights as float64. LaharZ calculates in the DEM's own type, and with float32
    # its results depend on the version of NumPy.
    write(out / "dem.tif", t.dem, terrain, NODATA)
    if not generate:
        write(out / "filled.tif", t.filled, terrain, NODATA)
        write(out / "streams.tif", t.streams.astype(np.uint8), terrain, 0)
        write(out / "flow.tif", t.flow, terrain, 0)
    row, col = np.unravel_index(t.dem.argmax(), t.dem.shape)
    x, y = transform * (col + 0.5, row + 0.5)
    (lon,), (lat,) = project(crs, "EPSG:4326", [x], [y])
    c1, c2 = COEFFICIENTS[options["flow_type"]]
    return {
        "name": name,
        "generate": generate,
        # LaharZ makes the cone on the filled DEM and the flows on the unfilled one.
        "dem": "dem.tif" if generate else "filled.tif",
        "dem_unfilled": "dem.tif",
        "streams": "streams.tif",
        "flow": "flow.tif",
        "threshold": THRESHOLD,
        "apex": [lon, lat],
        "hl": options["hl"],
        "sea": options["sea"],
        "volumes": list(options["volumes"]),
        "points": options["points"],
        "c1": c1,
        "c2": c2,
    }


def run_original(names: list[str], *, chain: bool = False) -> None:
    with tempfile.TemporaryDirectory(prefix="laharz-") as tmp:
        root = Path(tmp).resolve() / "jobs"
        root.mkdir()
        with urlopen(SOURCE_URL, timeout=60) as response:
            source = response.read()
        if hashlib.sha256(source).hexdigest() != SOURCE_SHA256:
            raise SystemExit("The LaharZ source is not the expected file")
        program = Path(tmp) / "laharz.py"
        program.write_bytes(source)
        jobs = [write_job(root, n, generate=chain) for n in names]
        (root / "jobs.json").write_text(json.dumps(jobs))
        if chain:
            shutil.copy(RUNNER, tmp)
            packages = "python=3.12 richdem=2.3.0 rasterio geopandas pyproj scipy numpy"
            script = (
                f"micromamba create -y -q -n l -c conda-forge {packages} >/dev/null"
                " && micromamba run -n l python"
                " /work/run_original_laharz.py /work/laharz.py /work/jobs"
                # RichDEM draws hundreds of progress bars.
                " >/work/log.txt 2>&1 || { tail -c 3000 /work/log.txt; exit 1; }"
            )
            command = ["docker", "run", "--rm", "-v", f"{tmp}:/work", IMAGE]
            command += ["bash", "-c", script]
        else:
            command = ["uv", "run", "--script", RUNNER, program, root]
        subprocess.run([str(c) for c in command], check=True)
        for name in names:
            target = LOCAL / "chain" if chain else folder(name)
            target.mkdir(parents=True, exist_ok=True)
            with np.load(root / name / "result.npz") as z:
                result = dict(z)
            for key in ("zone", "edge", "streams"):
                if key in result:
                    result[key] = pack(result[key])
            np.savez_compressed(target / f"{name}.npz", **result)
            used, found = len(result["chosen"]), len(result["points"])
            print(f"{name}: {found} starting points, flows from {used}")


def lowest_neighbour(filled: np.ndarray) -> np.ndarray:
    """Flow directions as RichDEM's D8 gives them: to the lowest neighbour.

    Standard D8 takes the steepest slope, so it divides a diagonal drop by sqrt(2).
    """
    ny, nx = filled.shape
    around = np.pad(filled, 1, constant_values=np.inf)
    lowest, flow = filled.copy(), np.zeros(filled.shape, np.uint8)
    for code, (dr, dc) in MOVES.items():
        beside = around[1 + dr : 1 + dr + ny, 1 + dc : 1 + dc + nx]
        lower = beside < lowest
        lowest[lower], flow[lower] = beside[lower], code
    return flow


def save_richdem() -> None:
    """Keep LaharZ's own directions and streams, to test ``titan3d.laharz`` with."""
    for terrain, name in CHAIN.items():
        with np.load(LOCAL / "chain" / f"{name}.npz") as z:
            flow = z["flow"].copy()
            # On the border LaharZ writes direction 5 where RichDEM gives none.
            flow[[0, -1], :] = 0
            flow[:, [0, -1]] = 0
            np.savez_compressed(
                folder(terrain) / f"{terrain}-richdem.npz",
                flow=flow,
                streams=z["streams"],
            )


def report_chain(names: list[str]) -> None:
    """Compare LaharZ's own streams and directions with standard D8."""
    for name in names:
        t = load_terrain(case(name)["terrain"])
        with np.load(LOCAL / "chain" / f"{name}.npz") as z:
            flow, streams = z["flow"], unpack(z["streams"], t.dem.shape)
            points, zone = len(z["points"]), z["zone"]
        with np.load(folder(name) / f"{name}.npz") as z:
            our_points, same_zone = len(z["points"]), np.array_equal(z["zone"], zone)
        inner = (slice(1, -1), slice(1, -1))
        steepest = (flow == t.flow)[inner].mean()
        lowest = (flow == lowest_neighbour(t.filled))[inner].mean()
        shared = (streams & t.streams).sum() / (streams | t.streams).sum()
        print(
            f"{name}: LaharZ's directions equal the steepest slope in {steepest:.1%} of"
            f" cells and the lowest neighbour in {lowest:.1%}; streams share"
            f" {shared:.0%} of their cells; {points} starting points, not {our_points};"
            f" same cone: {same_zone}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demnas", action="store_true")
    parser.add_argument("--chain", action="store_true")
    args = parser.parse_args()
    if args.chain:
        run_original(list(CHAIN.values()), chain=True)
        save_richdem()
        report_chain(list(CHAIN.values()))
        return
    if args.demnas:
        warp_tiles()
    else:
        DATA.mkdir(exist_ok=True)
    names = list(LOCAL_CASES if args.demnas else CASES)
    for terrain in sorted({case(n)["terrain"] for n in names}):
        save_drainage(terrain)
    run_original(names)


if __name__ == "__main__":
    main()
