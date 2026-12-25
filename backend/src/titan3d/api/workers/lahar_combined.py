"""Files of the map that combines a lahar with a Titan3D run.

They stay in ``combined/<simulation id>`` of the lahar's folder until the caches are
cleared; the next request then makes them again.
"""

import json
import shutil
from typing import Any
from pathlib import Path
from collections.abc import Callable

import numpy as np

from titan3d.core.export import write_geotiff, write_json_gz
from titan3d.core.lahar_link import FOOTPRINT_DEPTH, FlowResult
from titan3d.api.workers.runner import load_grid
from titan3d.core.lahar_combined import (
    TWO_METHODS,
    combine,
    class_areas,
    combined_kml,
    areas_by_size,
    combined_bundle,
    combined_geojson,
    combined_warnings,
)


COMBINED_DIR = "combined"
COMBINED_FILES = {
    "combined.tif": "image/tiff",
    "combined.geojson": "application/geo+json",
    "combined.kml": "application/vnd.google-earth.kml+xml",
    "combined.json": "application/json",
}
"""Media type of each file."""


def _write(folder: Path, run_dir: Path, simulation_id: str, flow: FlowResult) -> None:
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    source = summary.get("source")
    grid = load_grid(run_dir)
    with np.load(run_dir / "zones.npz") as z:
        cells = np.split(z["cells"], z["ends"][:-1])
    key = "fraction" if source else "volume_m3"
    sizes = [f[key] for f in summary["flows"]]
    both = combine(flow, grid, cells, sizes)
    lahars = len(sizes)
    meta: dict[str, Any] = {
        "lahar": {"id": run_dir.name, "title": summary["title"], "dem": summary["dem"]},
        "simulation": {
            "id": simulation_id,
            "title": flow.title,
            "dem": flow.dem,
            "time_s": flow.time_s,
        },
        "feeds_lahar": bool(source) and source["simulation_id"] == simulation_id,
        "threshold_m": FOOTPRINT_DEPTH,
        "areas": class_areas(both.classes, grid.dx),
        "areas_by_size": areas_by_size(both, grid.dx, cells, sizes, key),
        "warnings": combined_warnings(both, lahars - summary["complete"], lahars),
        "note": TWO_METHODS,
    }
    if source:
        zone, scale = "Smallest share of the deposit that covers the cell [%]", 100
    else:
        zone, scale = "Smallest volume that covers the cell [m3]", 1
    bands = {
        "Class: 1 flow only, 2 lahar only, 3 both": both.classes,
        "Largest depth of the Titan3D flow [m]": both.depth,
        zone: both.size * scale,
    }
    tags = {"lahar": summary["title"], "simulation": flow.title, "note": TWO_METHODS}
    write_geotiff(folder / "combined.tif", bands, grid, nodata=0, tags=tags)
    zones = combined_geojson(grid, both.classes, meta)
    for name, data in (("combined.geojson", zones), ("combined.json", meta)):
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        (folder / name).write_text(text, encoding="utf-8")
    (folder / "combined.kml").write_text(combined_kml(zones), encoding="utf-8")


def build_combined(
    run_dir: Path, simulation_id: str, read: Callable[[], FlowResult]
) -> Path:
    """Folder with the files of :data:`COMBINED_FILES`, made if one is missing.

    Args:
        run_dir: Folder of a completed lahar.
        simulation_id: Titan3D run to combine it with.
        read: Reads the result of that run; called only when the files are missing.

    Raises:
        LaharError: If the run has no usable result, or it did not reach the lahar's area.
    """
    out = run_dir / COMBINED_DIR / simulation_id
    if all((out / name).exists() for name in COMBINED_FILES):
        return out
    flow = read()
    tmp = out.with_name(f"{simulation_id}.tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        _write(tmp, run_dir, simulation_id, flow)
        shutil.rmtree(out, ignore_errors=True)
        tmp.replace(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def build_combined_bundle(folder: Path, max_cells: int) -> Path:
    """Data for the browser from a folder of :func:`build_combined`."""
    import rasterio

    out = folder / f"bundle_{max_cells}.json.gz"
    if out.exists():
        return out
    meta = json.loads((folder / "combined.json").read_text(encoding="utf-8"))
    with rasterio.open(folder / "combined.tif") as src:
        classes, depth = src.read(1)[::-1], src.read(2)[::-1]
    tmp = out.with_suffix(".tmp")
    write_json_gz(tmp, combined_bundle(depth, classes, meta, max_cells))
    tmp.replace(out)
    return out
