"""Lahar zones on Semeru as GIS files, for a volcanologist to judge.

    uv run --with matplotlib python -m tests.laharz_semeru_report
    uv run python -m tests.laharz_semeru_report --speed

Needs the local DEMNAS raster that ``build_laharz_reference.py --demnas`` makes. Writes
to ``tests/out_laharz_semeru/``, which git ignores. ``--speed`` only measures the time
and memory of large grids.
"""

import csv
import sys
import time
from typing import Any
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
import psutil
import rasterio
from rasterio.warp import transform, transform_geom
from rasterio.features import shapes

from titan3d.laharz.zones import (
    COEFFICIENTS,
    Diagonal,
    Inundation,
    inundate,
    energy_cone,
    starting_points,
)
from titan3d.laharz.hydrology import COL_STEP, ROW_STEP, streams, drainage
from tests.laharz_reference_cases import (
    NODATA,
    THRESHOLD,
    SEMERU_POINTS,
    read_dem,
)


OUT = Path(__file__).parent / "out_laharz_semeru"
APEX = (267, 533)
VOLUMES = (1e5, 1e6, 1e7)
SLOPES = (0.2, 0.3)
NAMES = ("East 1", "East 2", "South-west", "South", "South-east")
MODES: tuple[Diagonal, ...] = ("corrected", "laharz")
COLOURS = ("#7f0000", "#e34a33", "#fdbb84")  # smallest volume first
Flows = dict[tuple[str, float], Inundation]


def label(volume: float) -> str:
    return f"{volume / 1e6:g} million m³"


def kml_colour(colour: str, alpha: str) -> str:
    return alpha + colour[5:7] + colour[3:5] + colour[1:3]


def style(name: str, colour: str, width: float, fill: str = "00") -> str:
    return (
        f'<Style id="{name}"><LineStyle><color>{kml_colour(colour, "ff")}</color>'
        f"<width>{width}</width></LineStyle><PolyStyle>"
        f"<color>{kml_colour(colour, fill)}</color></PolyStyle></Style>"
    )


def ring(points: list[Any]) -> str:
    text = " ".join(f"{p[0]:.6f},{p[1]:.6f},0" for p in points)
    return f"<coordinates>{text}</coordinates>"


def polygons(mask: np.ndarray, place: rasterio.Affine, crs: str) -> str:
    """The outline of a mask as a KML geometry, following the cell edges."""
    parts = []
    for shape, _ in shapes(mask.astype(np.uint8), mask, 4, place):
        outer, *holes = transform_geom(crs, "EPSG:4326", shape)["coordinates"]
        inner = "".join(
            f"<innerBoundaryIs><LinearRing>{ring(h)}</LinearRing></innerBoundaryIs>"
            for h in holes
        )
        parts.append(
            f"<Polygon><outerBoundaryIs><LinearRing>{ring(outer)}</LinearRing>"
            f"</outerBoundaryIs>{inner}</Polygon>"
        )
    return f"<MultiGeometry>{''.join(parts)}</MultiGeometry>"


def placemark(name: str, geometry: str, style_id: str = "", text: str = "") -> str:
    link = f"<styleUrl>#{style_id}</styleUrl>" if style_id else ""
    return (
        f"<Placemark><name>{escape(name)}</name>"
        f"<description>{escape(text)}</description>{link}{geometry}</Placemark>"
    )


def write_kml(name: str, title: str, styles: str, marks: list[str]) -> None:
    (OUT / name).write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"<name>{escape(title)}</name>{styles}{''.join(marks)}</Document></kml>\n",
        encoding="utf-8",
    )


def write_tif(
    name: str, values: np.ndarray, place: rasterio.Affine, crs: str, meaning: str
) -> None:
    with rasterio.open(
        OUT / name,
        "w",
        driver="GTiff",
        height=values.shape[0],
        width=values.shape[1],
        count=1,
        dtype="uint8",
        crs=crs,
        transform=place,
        nodata=0,
        compress="deflate",
    ) as dst:
        dst.write(values.astype(np.uint8), 1)
        dst.update_tags(meaning=meaning)


def reaches(stream: np.ndarray, flow: np.ndarray) -> list[list[tuple[int, int]]]:
    """Stream cells as lines, split where streams meet."""
    ny, nx = stream.shape

    def below(r: int, c: int) -> tuple[int, int] | None:
        code = flow[r, c]
        i, j = r + int(ROW_STEP[code]), c + int(COL_STEP[code])
        inside = code and 0 <= i < ny and 0 <= j < nx and stream[i, j]
        return (i, j) if inside else None

    cells = [(int(r), int(c)) for r, c in np.argwhere(stream)]
    feeders = np.zeros(stream.shape, int)
    for cell in cells:
        if (n := below(*cell)) is not None:
            feeders[n] += 1
    lines = []
    for cell in cells:
        if feeders[cell] == 1:
            continue
        line = [cell]
        while (n := below(*line[-1])) is not None:
            line.append(n)
            if feeders[n] > 1:
                break
        if len(line) > 1:
            lines.append(line)
    return lines


def row_of(
    mode: str, name: str, volume: float, f: Inundation, other: Inundation
) -> dict[str, Any]:
    shared = np.intersect1d(f.cells, other.cells).size
    return {
        "diagonal": mode,
        "point": name,
        "volume_m3": int(volume),
        "area_km2": round(f.area / 1e6, 3),
        "area_limit_km2": round(f.area_limit / 1e6, 3),
        "section_limit_m2": round(f.section_limit, 1),
        "length_km": round(f.length / 1e3, 2),
        "stop": f.stop,
        "cut_sections": f.cut_sections,
        "complete": f.complete,
        "shared_with_other_mode_pct": round(
            100 * shared / (f.cells.size + other.cells.size - shared), 1
        ),
    }


def draw(
    dem: np.ndarray,
    stream: np.ndarray,
    edges: dict[float, np.ndarray],
    nested: dict[str, np.ndarray],
    dx: float,
) -> None:
    """An overview of both modes, for a quick look without a GIS."""
    try:
        import matplotlib
    except ImportError:
        print("Without matplotlib: no overview picture")
        return
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.colors import LightSource, ListedColormap
    from matplotlib.patches import Patch

    ny, nx = dem.shape
    extent = (0, nx * dx / 1e3, 0, ny * dx / 1e3)
    shade = LightSource(315, 45).hillshade(np.nan_to_num(dem), dx=dx, dy=dx)
    fig, axes = plt.subplots(2, 1, figsize=(13, 17.5), layout="constrained")
    for ax, mode in zip(axes, MODES, strict=True):
        ax.imshow(shade, cmap="gray", extent=extent, vmin=-0.4, vmax=1.2)
        ax.imshow(
            np.ma.masked_equal(stream.astype(int), 0),
            cmap=ListedColormap(["#4a90c2"]),
            extent=extent,
            interpolation="nearest",
        )
        ax.imshow(
            np.ma.masked_equal(nested[mode], 0),
            cmap=ListedColormap(COLOURS),
            vmin=0.5,
            vmax=3.5,
            extent=extent,
            interpolation="nearest",
        )
        x = (np.arange(nx) + 0.5) * dx / 1e3
        y = (ny - np.arange(ny) - 0.5) * dx / 1e3
        for hl, dash in zip(SLOPES, ("--", "-"), strict=True):
            ax.contour(
                x, y, edges[hl], [0.5], colors="k", linewidths=0.9, linestyles=dash
            )
        for name, (r, c) in zip(NAMES, SEMERU_POINTS, strict=True):
            ax.plot(x[c], y[r], "o", mfc="w", mec="k", ms=6)
            ax.annotate(
                name,
                (x[c], y[r]),
                xytext=(6, 6),
                textcoords="offset points",
                fontsize=10,
                bbox={"fc": "w", "ec": "none", "alpha": 0.75, "pad": 1},
            )
        ax.plot(x[APEX[1]], y[APEX[0]], "k^", ms=8)
        ax.set(title=f"diagonal: {mode}", xlabel="km", ylabel="km")
    handles = [
        Patch(color=c, label=label(v)) for c, v in zip(COLOURS, VOLUMES, strict=True)
    ]
    axes[0].legend(handles=handles, title="Smallest volume that covers a cell")
    fig.suptitle(
        "Semeru lahar zones (area only). Energy cone: H/L 0.3 solid, 0.2 dashed"
    )
    fig.savefig(OUT / "overview.png", dpi=110)


def report() -> None:
    dem, place, crs = read_dem("demnas")
    dem = np.where(dem == NODATA, np.nan, dem)
    dx = place.a
    OUT.mkdir(exist_ok=True)

    def lonlat(cells: list[tuple[int, int]]) -> list[tuple[float, float]]:
        xy = [place * (c + 0.5, r + 0.5) for r, c in cells]
        lon, lat = transform(crs, "EPSG:4326", *zip(*xy, strict=True))
        return list(zip(lon, lat, strict=True))

    filled, flow, upstream = drainage(dem)
    stream = streams(upstream, THRESHOLD)
    write_tif("streams.tif", stream, place, crs, "1 = stream")
    write_kml(
        "streams.kml",
        "Semeru streams",
        style("s", "#4a90c2", 1.5),
        [
            placemark(f"{k}", f"<LineString>{ring(lonlat(line))}</LineString>", "s")
            for k, line in enumerate(reaches(stream, flow), 1)
        ],
    )

    zones = {}
    for hl in SLOPES:
        cone = energy_cone(filled, APEX, dx, hl)
        zones[hl] = cone.zone
        tag = f"hl{hl:g}".replace(".", "")
        points = starting_points(filled, cone.edge, stream)
        print(
            f"H/L {hl}: {cone.zone.sum() * dx**2 / 1e6:.1f} km², {len(points)} points"
        )
        write_tif(f"proximal-{tag}.tif", cone.zone, place, crs, f"1 = H/L {hl} cone")
        write_kml(
            f"proximal-{tag}.kml",
            f"Semeru energy cone, H/L {hl}",
            style("z", "#222222", 2, "22"),
            [placemark(f"H/L {hl}", polygons(cone.zone, place, crs), "z")],
        )
        marks = [
            placemark(
                f"{k}",
                f"<Point>{ring([at])}</Point>",
                text=f"{dem[p]:.0f} m, {upstream[p] * dx**2 / 1e6:.2f} km² upstream",
            )
            for k, (p, at) in enumerate(zip(points, lonlat(points), strict=True), 1)
        ]
        write_kml(f"points-{tag}.kml", f"Starting points, H/L {hl}", "", marks)
        with rasterio.open(OUT / f"proximal-{tag}.tif") as src:
            assert src.shape == dem.shape
        mask = np.zeros(dem.shape, bool)
        mask[tuple(np.transpose(points))] = True
        write_tif(f"points-{tag}.tif", mask, place, crs, "1 = starting point")

    results: dict[Diagonal, Flows] = {
        mode: {
            (name, v): inundate(
                dem, flow, p, v, COEFFICIENTS["lahar"], dx, diagonal=mode
            )
            for name, p in zip(NAMES, SEMERU_POINTS, strict=True)
            for v in VOLUMES
        }
        for mode in MODES
    }
    rows, nested = [], {}
    for mode, other in zip(MODES, MODES[::-1], strict=True):
        flows = results[mode]
        band = np.zeros(dem.shape, np.uint8)
        marks = []
        for k in (3, 2, 1):  # largest first, so that smaller zones lie on top
            volume = VOLUMES[k - 1]
            parts = []
            for name in NAMES:
                f = flows[name, volume]
                band.ravel()[f.cells] = k
                parts.append(
                    placemark(
                        f"{name}, {label(volume)}",
                        polygons(f.mask(dem.shape), place, crs),
                        f"v{k}",
                        f"{f.area / 1e6:.2f} km², {f.length / 1e3:.1f} km, "
                        + ("complete" if f.complete else "cut off by the DEM edge"),
                    )
                )
            marks.append(
                f"<Folder><name>{label(volume)}</name>{''.join(parts)}</Folder>"
            )
        nested[mode] = band
        write_tif(
            f"zones-{mode}.tif",
            band,
            place,
            crs,
            "Smallest volume that covers a cell: "
            + ", ".join(f"{k} = {label(v)}" for k, v in enumerate(VOLUMES, 1)),
        )
        write_kml(
            f"zones-{mode}.kml",
            f"Semeru lahar zones, diagonal {mode}",
            "".join(style(f"v{k}", c, 1, "99") for k, c in enumerate(COLOURS, 1)),
            marks,
        )
        rows += [row_of(mode, *key, f, results[other][key]) for key, f in flows.items()]
    with open(OUT / "flows.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for r in rows:
        print(*r.values(), sep=" | ")
    draw(dem, stream, zones, nested, dx)


def speed() -> None:
    """Time and peak memory for the raster repeated at finer cells."""
    base, place, _ = read_dem("demnas")
    base = np.where(base == NODATA, np.nan, base)
    process = psutil.Process()
    warm = base[:300, :300]
    filled, flow, upstream = drainage(warm)
    energy_cone(filled, (150, 150), 15.0)
    starting_points(filled, warm > 0, upstream > 1000)
    inundate(warm, flow, (150, 150), 1e4, COEFFICIENTS["lahar"], 15.0)
    for cells in (2.5e6, 5e6, 10e6, 25e6):
        zoom = (cells / base.size) ** 0.5
        r = np.minimum((np.arange(int(base.shape[0] * zoom)) / zoom), base.shape[0] - 1)
        c = np.minimum((np.arange(int(base.shape[1] * zoom)) / zoom), base.shape[1] - 1)
        i, j = r.astype(int), c.astype(int)
        k, m = (
            np.minimum(i + 1, base.shape[0] - 1),
            np.minimum(j + 1, base.shape[1] - 1),
        )
        u, v = (r - i)[:, None], c - j
        dem = (base[i][:, j] * (1 - v) + base[i][:, m] * v) * (1 - u) + (
            base[k][:, j] * (1 - v) + base[k][:, m] * v
        ) * u
        dx = place.a / zoom
        before = process.memory_info().rss
        times = [time.perf_counter()]
        filled, flow, upstream = drainage(dem)
        times.append(time.perf_counter())
        stream = streams(upstream, THRESHOLD * zoom**2)
        apex = (int(APEX[0] * zoom), int(APEX[1] * zoom))
        cone = energy_cone(filled, apex, dx, 0.3)
        points = starting_points(filled, cone.edge, stream)
        times.append(time.perf_counter())
        scratch = np.zeros(dem.shape, bool)
        for p in points:
            for volume in VOLUMES:
                inundate(
                    dem, flow, p, volume, COEFFICIENTS["lahar"], dx, scratch=scratch
                )
        times.append(time.perf_counter())
        # Peak working set since the start; the sizes grow, so the last one sets it.
        info = process.memory_info()
        peak = getattr(info, "peak_wset", info.rss)
        hydrology, cone_s, flows_s = np.diff(times)
        print(
            f"{dem.size / 1e6:.1f} M cells, {dx:.1f} m: hydrology {hydrology:.1f} s, "
            f"cone and points {cone_s:.1f} s, {3 * len(points)} flows {flows_s:.1f} s; "
            f"peak {peak / 1e9:.2f} GB, {(peak - before) / 1e9:.2f} GB above the DEM"
        )
        del dem, filled, flow, upstream, stream, cone, scratch


if __name__ == "__main__":
    speed() if "--speed" in sys.argv else report()
