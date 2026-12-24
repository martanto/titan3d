"""Compare the Titan2D method with the original Titan2D for piles, vents and Voellmy.

From ``backend/`` (needs ``titan3d titan2d setup`` and the Colima DEM):

    uv run python tests/titan2d_sources_report.py ../dem/colimafinemini.tif

Each case runs for 60 s with every engine; finished runs are reused. Results are
reported, not judged: the meshes differ, so exact agreement is not expected.
"""

import sys
import json
import argparse
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import rasterio

from titan3d.config import get_settings
from titan3d.api.schemas.scenario_yaml import override_numerics, load_scenario_yaml


HERE = Path(__file__).parent
OUT = HERE / "out_titan2d_sources" / "report"
VENT = {
    "lon": -103.61857604070536,
    "lat": 19.511146722180904,
    "radius": 55,
    "influx": 5,
    "start": 5,
    "duration": 15,
}
VOELLMY = {"rheology": "voellmy", "mu": 0.2, "xi": 500, "earth_pressure": "hydrostatic"}
ELLIPSE = {"radius": 90, "radius_minor": 34, "orientation_deg": 20}
RUNS = {  # name: engine, grid spacing [m]
    "titan2d": ("titan2d", 10.0),
    "method-10m": ("titan2d-method", 10.0),
    "method-5m": ("titan2d-method", 5.0),
    "adaptive-10m": ("titan2d-method", 10.0),
    "adaptive-5m": ("titan2d-method", 5.0),
}
CASES = {
    "Cylinder, Coulomb": {},
    "Cylinder and vent, Coulomb": {"flux_sources": [VENT]},
    "Vent only, 20 m/s to the south-west": {
        "piles": [],
        "flux_sources": [VENT | {"start": 0, "speed": 20, "direction_deg": 225}],
    },
    "Cylinder, Voellmy": {"material": VOELLMY},
    "Elliptical pile, 30 m/s across the slope": {
        "piles": [
            {k: VENT[k] for k in ("lon", "lat")}
            | {"height": 30, "shape": "cylinder", "speed": 30, "direction_deg": 315}
            | ELLIPSE
        ]
    },
    "Elliptical vent": {"piles": [], "flux_sources": [VENT | {"start": 0} | ELLIPSE]},
    "Cylinder, Coulomb, drag-based stopping": {"material": {"stopping": "drag-based"}},
    "Cylinder, Coulomb, second order": {"numerics": {"order": "second"}},
    "Cylinder and vent, Coulomb, second order": {
        "flux_sources": [VENT],
        "numerics": {"order": "second"},
    },
    "Vent only, 20 m/s to the south-west, second order": {
        "piles": [],
        "flux_sources": [VENT | {"start": 0, "speed": 20, "direction_deg": 225}],
        "numerics": {"order": "second"},
    },
    "Cylinder, Coulomb, material map with three elevation bands": {
        "material": {
            "bed_classes": [
                {"code": code, "phi_bed_deg": angle}
                for code, angle in ((1, 27), (2, 35), (3, 20))
            ]
        }
    },
}


def elevation_bands(dem: Path) -> Path:
    """Material map of the report: 1 above 2900 m, 2 to 2500 m, 3 below."""
    out = OUT / "bands.tif"
    if not out.exists():
        OUT.mkdir(parents=True, exist_ok=True)
        with rasterio.open(dem) as src:
            z, profile = src.read(1), src.profile
        codes = np.where(z > 2900, 1, np.where(z > 2500, 2, 3)).astype(np.uint8)
        profile = {k: profile[k] for k in ("width", "height", "crs", "transform")}
        with rasterio.open(
            out, "w", driver="GTiff", count=1, dtype="uint8", nodata=0, **profile
        ) as dst:
            dst.write(codes, 1)
    return out


def run(case: str, name: str, dem: Path) -> Path:
    """Run one case with one engine and return its output directory."""
    from titan3d.api.workers.runner import execute_run

    engine, dx = RUNS[name]
    out = OUT / name / str(list(CASES).index(case))
    if (out / "meta.json").exists():
        return out
    base = load_scenario_yaml(HERE / "colima_titan2d_native.yaml")
    data = base.model_dump() | {"t_end": 60.0, "output_every": 1.0}
    change = dict(CASES[case])
    data["material"] |= change.pop("material", {})
    data["numerics"] |= change.pop("numerics", {}) | {"dx": dx, "engine": engine}
    data["numerics"]["amr"] = name.startswith("adaptive")
    request = type(base).model_validate(data | change)
    execute_run(
        override_numerics(request, {}, engine),
        dem,
        out,
        settings=get_settings(),
        material=elevation_bands(dem),
    )
    return out


def summarise(out: Path, dx: float) -> tuple[dict, np.ndarray]:
    """Comparable quantities of one run and its footprint on the 10 m raster."""
    stats = json.loads((out / "stats.json").read_text(encoding="utf-8"))
    with np.load(out / "maxima.npz") as data:
        depth = data["h_max"]
    n = round(10.0 / dx)
    coarse = depth.reshape(depth.shape[0] // n, n, -1, n).mean(axis=(1, 3))
    row = {
        "volume_m3": stats[-1]["vol"] * stats[-1]["released_m3"],
        "runout_m": max(s["runout"] for s in stats),
        "umax_m_s": max(s["umax"] for s in stats),
        "area_km2": float((depth > 0.1).sum()) * dx**2 / 1e6,
    }
    return row, coarse > 0.1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dem", type=Path)
    args = parser.parse_args()
    elevation_bands(args.dem.resolve())
    with ProcessPoolExecutor(4) as pool:
        jobs = {
            (c, r): pool.submit(run, c, r, args.dem.resolve())
            for r in RUNS
            for c in CASES
        }
        done = {}
        for (case, name), job in jobs.items():
            try:
                done[case, name] = summarise(job.result(), RUNS[name][1])
            except Exception as error:  # the original can stop on its own assertions
                print(f"{case}, {name}: {error}", file=sys.stderr)
    rows = []
    print(
        "| Case | Run | Volume at 60 s [m³] | Runout [m] | Peak speed [m/s] | Area [km²] | Footprint overlap |"
    )
    print("|---|---|---|---|---|---|---|")
    for (case, name), (v, footprint) in sorted(
        done.items(), key=lambda item: list(CASES).index(item[0][0])
    ):
        overlap = float("nan")
        if (case, "titan2d") in done:
            original = done[case, "titan2d"][1]
            overlap = float((footprint & original).sum() / (footprint | original).sum())
        rows.append({"case": case, "run": name, **v, "footprint_overlap": overlap})
        print(
            f"| {case} | {name} | {v['volume_m3']:,.0f} | {v['runout_m']:.0f} | "
            f"{v['umax_m_s']:.1f} | {v['area_km2']:.3f} | {overlap:.2f} |"
        )
    (OUT / "report.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
