# /// script
# requires-python = "==3.12.*"
# dependencies = [
#     "geopandas==1.2.1",
#     "numpy==2.5.5",
#     "pyproj==3.8.0",
#     "rasterio==1.5.2",
#     "scipy==1.18.1",
#     "shapely==2.2.0",
# ]
# ///
"""Run the calculation of the original LaharZ 2.1.4 without its window.

Started by ``build_laharz_reference.py`` in a throwaway environment, never by titan3d:

    uv run --script run_original_laharz.py LAHARZ_PY JOB_FOLDER

LaharZ opens its window when it is imported and keeps the calculation inside the
window's methods. This takes ``create_ips``, ``gen_lahars`` and the file helpers out of
its source, unchanged, and calls them with the values that the window would hold.
The job folder must have no dot in its path: LaharZ cuts file names at the first dot.
"""

import ast
import csv
import sys
import json
import datetime
from types import SimpleNamespace
from pathlib import Path

import numpy as np


HELPERS = {
    "LoadFile",
    "SaveFile",
    "rc2ll",
    "rcdist",
    "ll2rc",
    "load_sys_parms",
    "edge",
}
CALCULATION = {"create_ips", "gen_lahars"}


def original_functions(source: str) -> dict:
    """The original's functions, in a namespace without its window."""
    import os
    import pickle

    import pyproj
    import rasterio
    import geopandas
    from scipy.ndimage import binary_erosion, binary_fill_holes
    from shapely.geometry import Point
    from rasterio.rio.helpers import resolve_inout

    def log_msg(msg: str, errmsg: bool = False, **_: object) -> None:
        if errmsg:
            print("LaharZ:", msg)

    space = {
        "os": os,
        "sys": sys,
        "csv": csv,
        "pickle": pickle,
        "datetime": datetime,
        "np": np,
        "rio": rasterio,
        "gpd": geopandas,
        "pj": pyproj,
        "shPoint": Point,
        "resolve_inout": resolve_inout,
        "binary_erosion": binary_erosion,
        "binary_fill_holes": binary_fill_holes,
        "log_msg": log_msg,
    }
    try:
        import richdem

        space["rd"] = richdem
    except ImportError:
        pass  # needed only when LaharZ makes its own streams

    tree = ast.parse(source)
    found = [n for n in tree.body if getattr(n, "name", None) in HELPERS]
    found += [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name in CALCULATION
    ]
    assert {n.name for n in found} == HELPERS | CALCULATION
    assert len(found) == len(HELPERS | CALCULATION)
    exec(compile(ast.Module(found, []), "laharz.py", "exec"), space)
    return space


def read(path: Path) -> np.ndarray:
    import rasterio

    with rasterio.open(path) as src:
        return src.read(1)


def run_cone(space: dict, job: dict, folder: Path) -> dict[str, np.ndarray]:
    """Energy cone and starting points of one case."""
    space["sys_parms"]["wipcsv"][0] = "points.csv"
    space["sys_parms"]["ecfilled_fn"][0] = "zone.tif"
    space["self"] = SimpleNamespace(
        pwdir=job["name"],
        pdem_fn=job["dem"],
        pfill_DEM=True,
        pfile_choice="Gen" if job["generate"] else "Own",
        pthal_fn=job["streams"],
        pstream_threshold=job["threshold"],
        pflow_fn=job["flow"],
        papex_choice="LatLon",
        tk_papex=SimpleNamespace(get=lambda: ",".join(map(str, job["apex"]))),
        psearch_fn="",
        psearch_option="",
        pincremental_height=0.0,
        phlratio=job["hl"],
        psea_level=job["sea"],
        pplot_mesh=False,
        pec_graphics_fn="",
        pmesh_extent="1",
        pinitpoints_fn="points.gpkg",
        pecline_fn="edge.tif",
        pprox_haz_zn_fn="",
    )
    if space["create_ips"](job["apex"]):
        raise SystemExit(f"{job['name']}: LaharZ found no starting points")
    with open(folder / "points.csv", newline="") as f:
        rows = list(csv.reader(f))[2:]  # header, apex
    out = {
        "zone": read(folder / "zone.tif") > 0,
        "edge": read(folder / "edge.tif") > 0,
        "points": np.array([[int(r[4]), int(r[5])] for r in rows], np.int32),
    }
    if job["generate"]:
        out["streams"] = read(folder / job["streams"]) > 0
        out["flow"] = read(folder / job["flow"]).astype(np.uint8)
    return out


def run_flows(
    space: dict, job: dict, folder: Path, points: np.ndarray
) -> dict[str, np.ndarray]:
    """Inundated cells of every point (first axis) and volume (second axis)."""
    with open(folder / "chosen.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Label", "Longitude", "Latitude", "Number", "Row", "Column"])
        writer.writerows([f"P{i}", 0, 0, i, *p] for i, p in enumerate(points.tolist()))
    space["sys_parms"]["ripcsv"][0] = "chosen.csv"
    space["sys_parms"]["userowcol"][0] = True
    space["self"] = SimpleNamespace(
        pwdir=job["name"],
        pdem_fn=job["dem_unfilled"],
        pthal_fn=job["streams"],
        pflow_fn=job["flow"],
        pinitpoints_fn="points.gpkg",
        pvolume=",".join(map(str, job["volumes"])),
        pvolume_value=job["volumes"],
        pscenario="Custom",
        pc1_value=str(job["c1"]),
        pc2_value=str(job["c2"]),
        psea_level=job["sea"],
        plahar_dir="flows",
        pflow_vector_fn="",
    )
    if space["gen_lahars"]():
        raise SystemExit(f"{job['name']}: LaharZ stopped with an error")
    masks = []
    for i in range(len(points)):
        names = [
            f"P{i}-V{v:.2e}".replace("+", "").replace(".", "-") for v in job["volumes"]
        ]
        masks.append([read(folder / "flows" / f"{n}.tif") > 0 for n in names])
    return {"chosen": points, "flows": np.array(masks)}


def main() -> None:
    source, root = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    if "." in str(root):
        raise SystemExit("The job folder must have no dot in its path")
    import os

    os.chdir(root)
    space = original_functions(source.read_text(encoding="utf-8"))
    space["sys_parms"] = space["load_sys_parms"]()
    for job in json.loads(Path("jobs.json").read_text()):
        folder = root / job["name"]
        out = run_cone(space, job, folder)
        chosen = job["points"]
        points = (
            out["points"][::chosen]
            if isinstance(chosen, int)
            else np.array(chosen, np.int32)
        )
        out |= run_flows(space, job, folder, points)
        out["flows"] = np.packbits(
            out["flows"].reshape(*out["flows"].shape[:2], -1), axis=-1
        )
        np.savez_compressed(folder / "result.npz", **out)


if __name__ == "__main__":
    main()
