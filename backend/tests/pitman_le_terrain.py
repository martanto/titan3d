"""Convert the pinned upstream colimacoarse GRASS float raster to GeoTIFF.

Titan2D v4.2.0's GisBinFile::readCompressdRow reads the legacy XDR float
format with a row-offset table and a ZLIB flag. This converter is deliberately
limited to that documented format and verifies the null bitmap and dimensions.
"""

import zlib
import argparse
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin


def convert_colima(mapset: Path, output: Path) -> None:
    header = dict(
        line.split(":", 1)
        for line in (mapset / "cellhd/colima").read_text().splitlines()
    )
    header = {k.strip(): v.strip() for k, v in header.items()}
    rows, cols = int(header["rows"]), int(header["cols"])
    if int(header["compressed"]) != 2:
        raise ValueError("Expected the upstream ZLIB-compressed GRASS float format")
    fmt = (mapset / "cell_misc/colima/f_format").read_text()
    if "type: float" not in fmt or "byte_order: xdr" not in fmt:
        raise ValueError("Expected XDR float elevations")
    data = (mapset / "fcell/colima").read_bytes()
    width = data[0]
    if width not in (4, 8):
        raise ValueError("Invalid GRASS row offset width")
    offsets = [
        int.from_bytes(data[1 + i * width : 1 + (i + 1) * width], "big")
        for i in range(rows + 1)
    ]
    if offsets[0] != 1 + (rows + 1) * width or offsets[-1] != len(data):
        raise ValueError("Unexpected GRASS row table bounds")
    result = np.empty((rows, cols), dtype=np.float32)
    for i in range(rows):
        start, stop = offsets[i : i + 2]
        if not start < stop:
            raise ValueError(f"Invalid row {i} offset")
        row = data[start:stop]
        if row[0] == 49:
            values = zlib.decompress(row[1:])
        elif row[0] == 48:
            values = row[1:]
        else:
            raise ValueError(f"Unknown row {i} compression flag")
        if len(values) != cols * 4:
            raise ValueError(f"Invalid decoded row {i} size")
        result[i] = np.frombuffer(values, dtype=">f4")
    null = np.frombuffer(
        (mapset / "cell_misc/colima/null").read_bytes(), dtype=np.uint8
    )
    bitmap = np.unpackbits(null.reshape(rows, (cols + 7) // 8), axis=1)[
        :, :cols
    ].astype(bool)
    result[bitmap] = np.nan
    output.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        output,
        "w",
        driver="GTiff",
        width=cols,
        height=rows,
        count=1,
        dtype="float32",
        crs="EPSG:32613",
        transform=from_origin(
            float(header["west"]),
            float(header["north"]),
            float(header["e-w resol"]),
            float(header["n-s resol"]),
        ),
        nodata=np.nan,
        compress="deflate",
    ) as dst:
        dst.write(result, 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mapset", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    convert_colima(args.mapset, args.output)
