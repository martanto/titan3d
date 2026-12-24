"""Short cases whose results by the original Titan2D 4.2.0 are saved as test data."""

from typing import Any
from pathlib import Path

import numpy as np

from titan3d.api.schemas.scenario import ScenarioRequest


DATA = Path(__file__).parent / "titan2d_reference"
WET = 0.1
"""Depth [m] that counts as covered by the flow, as in the app."""

BLOCK = 2
"""Saved depths are means over blocks of this many of the original's finest cells."""

COLIMA = {"lon": -103.61857604070536, "lat": 19.511146722180904}
SEMERU = {"lon": 112.9235, "lat": -8.1100}
DOMAINS = {  # inside the terrain files; Titan2D itself uses a slightly smaller area
    "colima": {"west_km": 1.6, "east_km": 0.6, "south_km": 1.6, "north_km": 0.6},
    "semeru": {"west_km": 0.6, "east_km": 1.6, "south_km": 1.6, "north_km": 0.6},
}
CYLINDER = COLIMA | {"height": 30, "radius": 55, "shape": "cylinder"}
VENT = COLIMA | {"radius": 55, "influx": 5, "start": 2, "duration": 12}
ELLIPSE = {"radius": 90, "radius_minor": 34, "orientation_deg": 20}
COULOMB = {"phi_bed_deg": 27, "phi_int_deg": 37}
VOELLMY = {"rheology": "voellmy", "mu": 0.2, "xi": 500, "earth_pressure": "hydrostatic"}
POULIQUEN = {"rheology": "pouliquen-forterre", "earth_pressure": "hydrostatic"}
# A long L, so that friction depends clearly on depth and speed.
POULIQUEN_LONG = POULIQUEN | {
    "pouliquen_forterre": {
        "phi1_deg": 24,
        "phi2_deg": 38,
        "phi3_deg": 27,
        "beta": 0.65,
        "length_m": 0.5,
    }
}
BANDS = [{"code": c, "phi_bed_deg": a} for c, a in ((1, 27), (2, 35), (3, 20))]
PARABOLOID = SEMERU | {"height": 25, "radius": 60, "shape": "paraboloid"}

CASES: dict[str, dict[str, Any]] = {
    "colima-cylinder": {"piles": [CYLINDER]},
    "colima-pile-and-vent": {"piles": [CYLINDER], "flux_sources": [VENT]},
    "colima-moving-ellipse": {
        "piles": [CYLINDER | ELLIPSE | {"speed": 30, "direction_deg": 250}]
    },
    "colima-elliptical-vent": {
        "flux_sources": [
            VENT | ELLIPSE | {"start": 0, "speed": 20, "direction_deg": 225}
        ]
    },
    "colima-voellmy": {"piles": [CYLINDER], "material": VOELLMY},
    "colima-pouliquen": {"piles": [CYLINDER], "material": POULIQUEN_LONG},
    "colima-drag-based": {"piles": [CYLINDER], "material": {"stopping": "drag-based"}},
    "colima-material-map": {"piles": [CYLINDER], "material": {"bed_classes": BANDS}},
    "colima-second-order": {"piles": [CYLINDER], "numerics": {"order": "second"}},
    "colima-two-phase": {
        "model": "pitman-le",
        "piles": [CYLINDER | {"shape": "paraboloid", "solid_fraction": 0.7}],
    },
    "semeru-paraboloid": {
        "piles": [PARABOLOID],
        "material": {"phi_bed_deg": 20, "phi_int_deg": 30},
    },
    "semeru-voellmy-vent": {
        # Titan2D stops at once when nothing is released at 0 s.
        "flux_sources": [VENT | SEMERU | {"start": 0}],
        "material": VOELLMY,
    },
    "semeru-pouliquen-vent": {  # Titan2D's default friction values
        "piles": [PARABOLOID],
        "flux_sources": [VENT | SEMERU | {"start": 0}],
        "material": POULIQUEN,
    },
}


def t_end(case: str) -> float:
    return 8.0 if case == "colima-two-phase" else 20.0  # two-phase runs slowly


def terrain(case: str) -> Path:
    return DATA / f"{case.split('-')[0]}.tif"


def request(case: str, engine: str, dx: float = 10.0) -> ScenarioRequest:
    change = CASES[case]
    numerics = {"engine": engine, "dx": dx} | change.get("numerics", {})
    if engine == "titan2d" and "ellip" in case:
        numerics["cells_across_axis"] = 8  # keeps the mesh, and so the test, small
    material = COULOMB | change.get("material", {})
    if engine != "titan2d" and change.get("model") == "pitman-le":
        pile = change["piles"][0]  # Titan2D's own scales, as in the app's example
        height = np.cbrt(np.pi * pile["radius"] ** 2 * pile["height"] / 2)
        scales = {"reference_length_m": 4000, "reference_height_m": float(height)}
        material["two_phase"] = scales
    return ScenarioRequest.model_validate(
        {"name": case, "piles": [], "flux_sources": []}
        | change
        | {
            "domain": DOMAINS[case.split("-")[0]],
            "material": material,
            "numerics": numerics,
            "t_end": t_end(case),
            "output_every": 1.0,
        }
    )


def elevation_bands(z: np.ndarray) -> np.ndarray:
    """Made-up material map: 1 above 3600 m, 2 down to 3400 m, 3 below."""
    return np.where(z > 3600, 1, np.where(z > 3400, 2, 3)).astype(np.uint8)


def overlap(a: np.ndarray, b: np.ndarray) -> float:
    """Shared share of the areas that two depth maps cover."""
    wet = a > WET, b > WET
    return float((wet[0] & wet[1]).sum() / max(1, (wet[0] | wet[1]).sum()))


def blocks(a: np.ndarray, n: int = BLOCK) -> np.ndarray:
    ny, nx = a.shape
    return a.reshape(ny // n, n, nx // n, n).mean(axis=(1, 3))
