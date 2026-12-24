"""Build the Colima example that the Examples page and ``titan3d example colima`` download.

Maintainer script; users never run it. From ``backend/``:

    uv run python scripts/build_colima_example.py DEM -o OUTPUT_DIR

DEM is ``colimafinemini.geotiff`` from Titan2D. The same file gives the same SHA-256.
"""

import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import numpy as np
from rasterio.io import MemoryFile

from titan3d.api.workers.example_data import DEM, PACKAGE, MATERIAL
from titan3d.api.workers.native_titan2d import file_sha256


DEM_SHA256 = "fb5086ce180ad2715c78f6b4d746c9327946cd42ec5ad8961024e6d0e54bdb11"
TEXTS = Path(__file__).parent / "colima_example"


def material_map(dem: bytes) -> bytes:
    """Elevation bands: 1 above 2900 m, 2 down to 2500 m, 3 below."""
    with MemoryFile(dem) as memory, memory.open() as src:
        z = src.read(1)
        profile = {k: src.profile[k] for k in ("width", "height", "crs", "transform")}
    codes = np.where(z > 2900, 1, np.where(z > 2500, 2, 3)).astype(np.uint8)
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff",
            count=1,
            dtype="uint8",
            nodata=0,
            compress="deflate",
            **profile,
        ) as dst:
            dst.write(codes, 1)
        return bytes(memory.getbuffer())


def main() -> None:
    """Write the package and print its SHA-256."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dem", type=Path)
    parser.add_argument("-o", "--out", type=Path, required=True)
    args = parser.parse_args()
    if file_sha256(args.dem) != DEM_SHA256:
        raise SystemExit(f"{args.dem} is not Titan2D's colimafinemini.geotiff")
    dem = args.dem.read_bytes()
    files = {DEM: dem, MATERIAL: material_map(dem)}
    for path in sorted(TEXTS.iterdir()):
        text = path.read_text(encoding="utf-8")  # LF on every platform
        files[path.name] = text.encode()
    args.out.mkdir(parents=True, exist_ok=True)
    package = args.out / PACKAGE
    with ZipFile(package, "w") as archive:
        for name, data in files.items():
            entry = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            entry.compress_type = ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, data, compresslevel=9)
    print(package, package.stat().st_size, file_sha256(package))


if __name__ == "__main__":
    main()
