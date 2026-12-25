"""Cases for comparing titan3d's lahar zones with the original LaharZ 2.1.4.

Used by ``build_laharz_reference.py``, which saves the original's results, and by the
tests that read them. Rows run from north to south, as in LaharZ.
"""

import os
from typing import Any, NamedTuple
from pathlib import Path

import numpy as np
import rasterio


HERE = Path(__file__).parent
DATA = HERE / "laharz_reference"
# Results on the full DEMNAS tiles: large and not ours to share, so never committed.
LOCAL = HERE / "out_laharz_reference"
TILES = Path(os.environ.get("TITAN3D_DEMNAS_DIR", "D:/Projects/volcano-pygmt"))

COMMIT = "d98533e64f12e36d0d2c9871f371c7fb24316a58"
SOURCE_URL = (
    f"https://raw.githubusercontent.com/Keith1815/laharz/{COMMIT}/src/laharz/laharz.py"
)
SOURCE_SHA256 = "1bf2dc0a444dc389a77df73a0a3f1eadc72dbba82cbd7f158cc483861755f568"

COEFFICIENTS = {
    "lahar": (0.05, 200.0),
    "debris": (0.1, 20.0),
    "pyroclastic": (0.05, 35.0),
}
THRESHOLD = 1000  # cells; a stream has more cells than this upstream
NODATA = -9999.0

TILE_SHA256 = {
    "1607-42": "4971879d661f50e02021699429468f8265bed0189971c050b8fa4c9cbc3f5f39",
    "1607-44": "4cf73ed8094a018178041c45b40122e50b159287af3ef27ea3561bf62e6cbae2",
    "1607-53": "884dd57b0703d3e85aa6d03139f0ccf4aa477a2c68672ca5db226851f7576f33",
    "1608-12": "c9ee48b24d13fd2eac591304c8936c3924bbc5a228137d1a148aac49299a4797",
    "1608-21": "73814ace5de326a471f3f8bf1bbc656168dc36aaacbb845f385522674ef20f27",
}
# EPSG:32749, west and north edge [m], cell size [m], columns, rows
DEMNAS_GRID = ("EPSG:32749", 703905.0, 9107220.0, 15.0, 2000, 1286)

# Semeru channels below the H/L 0.3 cone: east (2), south-west, south, south-east.
SEMERU_POINTS = ((238, 1163), (286, 1167), (636, 58), (899, 424), (865, 760))

# terrain, H/L, sea level [m], flow type, volumes [m3], points: every n-th or a list
CASES: dict[str, dict[str, Any]] = {
    "colima-lahar": {"volumes": (1e3, 1e4, 1e5), "points": 4},
    "colima-debris": {"flow_type": "debris", "points": 4},
    "colima-pyroclastic": {"flow_type": "pyroclastic", "points": 4},
    # Artificial sea level, to test that flows stop there.
    "colima-sea": {"sea": 2600.0, "points": 4},
    # Artificial gap in the DEM, across several channels.
    "colima-nodata": {"terrain": "colima-nodata", "points": 4},
    "semeru-lahar": {"terrain": "semeru", "hl": 0.5, "points": 1},
}
# Cases for which LaharZ also made its own streams, by terrain.
CHAIN = {
    "colima": "colima-lahar",
    "semeru": "semeru-lahar",
    "demnas": "demnas-flanks",
}
LOCAL_CASES: dict[str, dict[str, Any]] = {
    "demnas-hl02": {"terrain": "demnas", "hl": 0.2, "volumes": (1e5,), "points": 1},
    "demnas-hl03": {"terrain": "demnas", "hl": 0.3, "volumes": (1e5,), "points": 1},
    "demnas-flanks": {
        "terrain": "demnas",
        "hl": 0.3,
        "volumes": (1e5, 1e6, 1e7),
        "points": SEMERU_POINTS,
    },
}
DEFAULTS = {
    "terrain": "colima",
    "hl": 0.6,
    "sea": 0.0,
    "flow_type": "lahar",
    "volumes": (1e3, 1e4),
}


def case(name: str) -> dict[str, Any]:
    return DEFAULTS | (CASES | LOCAL_CASES)[name]


def folder(name: str) -> Path:
    """Where a case or terrain is saved: tracked, or local for the DEMNAS tiles."""
    return LOCAL if name.startswith("demnas") else DATA


class Terrain(NamedTuple):
    dem: np.ndarray  # float64, row 0 in the north; gaps are NODATA
    filled: np.ndarray
    flow: np.ndarray  # 1 NE, 2 N, 3 NW, 4 W, 5 SW, 6 S, 7 SE, 8 E; 0 none
    streams: np.ndarray
    dx: float


def read_dem(terrain: str) -> tuple[np.ndarray, rasterio.Affine, str]:
    """The DEM of a terrain, its transform and its CRS."""
    if terrain == "demnas":
        crs, west, north, dx, nx, ny = DEMNAS_GRID
        dem = np.load(LOCAL / "demnas-dem.npy")
        assert dem.shape == (ny, nx)
        return dem, rasterio.transform.from_origin(west, north, dx, dx), crs
    path = HERE / "titan2d_reference" / f"{terrain.split('-')[0]}.tif"
    with rasterio.open(path) as src:
        dem = src.read(1).astype(np.float64)
        transform, crs = src.transform, src.crs.to_string()
    if terrain.endswith("-nodata"):
        dem[210:335, 40:60] = NODATA
    return dem, transform, crs


def load_terrain(terrain: str) -> Terrain:
    dem, transform, _ = read_dem(terrain)
    with np.load(folder(terrain) / f"{terrain}-drainage.npz") as z:
        filled = dem.copy()
        filled.ravel()[z["filled_index"]] = z["filled_height"]
        return Terrain(
            dem, filled, z["flow"], unpack(z["streams"], dem.shape), transform.a
        )


def richdem(name: str) -> tuple[np.ndarray, np.ndarray]:
    """Flow directions and streams that LaharZ made itself, with RichDEM."""
    with np.load(folder(name) / f"{name}-richdem.npz") as z:
        return z["flow"], unpack(z["streams"], z["flow"].shape)


def pack(mask: np.ndarray) -> np.ndarray:
    return np.packbits(mask.reshape(*mask.shape[:-2], -1), axis=-1)


def unpack(bits: np.ndarray, shape: tuple[int, ...]) -> np.ndarray:
    count = shape[-2] * shape[-1]
    flat = np.unpackbits(bits, axis=-1, count=count)
    return flat.reshape(*bits.shape[:-1], *shape[-2:]).astype(bool)
