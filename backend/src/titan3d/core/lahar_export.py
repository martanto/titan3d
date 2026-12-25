"""Lahar zones as GeoJSON, KML and the bundle that the browser shows."""

from typing import Any
from collections.abc import Sequence
from xml.sax.saxutils import escape

import numpy as np

from titan3d.core.grid import Grid
from titan3d.core.lahar import Cone, Flow, Start
from titan3d.core.export import (
    _pack,
    kml_ring,
    kml_polygon,
    reduce_block,
    display_stride,
    terrain_preview,
)
from titan3d.core.lahar_chance import LEVELS, ChanceMaps, whole_percent


AREA_ONLY = (
    "Area that each volume covers, after LaharZ. It has no depth, speed or arrival "
    "time, and it is not an official hazard map."
)
CHANCE_NOTE = (
    "Chance that a lahar covers the place if one of this volume starts at the point; "
    "with several points, the largest chance of any one. It covers the scatter of the "
    "two LaharZ equations only, not the volume, the terrain or how likely a lahar is, "
    "and assumes that cross-section and covered area scatter independently. It is not "
    "an official hazard map."
)
COLOURS = ("#26003d", "#520b73", "#7d1f9c", "#a63dbb", "#ca64cf", "#e592e3")
"""Zone colours, smallest volume first: ``--zone-1`` to ``--zone-6`` of the web app."""


def volume_label(volume: float) -> str:
    if volume >= 1e6:
        return f"{volume / 1e6:g} million m³"
    return f"{volume:,g} m³"


def size_label(size: float, from_deposit: bool) -> str:
    """Name of the lahars of one colour: a volume, or a share of the deposit."""
    return f"{100 * size:g}% of the deposit" if from_deposit else volume_label(size)


def _lonlat(grid: Grid, cells: Sequence[tuple[int, int]]) -> list[tuple[float, float]]:
    from rasterio.warp import transform

    if not cells:
        return []
    xs = [grid.x0 + i * grid.dx for _, i in cells]
    ys = [grid.y0 + j * grid.dx for j, _ in cells]
    lon, lat = transform(grid.crs, "EPSG:4326", xs, ys)
    return [(round(a, 7), round(b, 7)) for a, b in zip(lon, lat, strict=True)]


def _outline(grid: Grid, cells: np.ndarray) -> dict[str, Any]:
    """MultiPolygon in EPSG:4326 along the edges of ``cells`` (flat grid indices)."""
    from rasterio.warp import transform_geom
    from rasterio.features import shapes
    from rasterio.transform import from_origin

    # Work in a box around the cells: a grid can hold millions, a zone a few thousand.
    j, i = np.divmod(cells, grid.nx)
    top, left = int(j.max()), int(i.min())
    mask = np.zeros((top - int(j.min()) + 1, int(i.max()) - left + 1), np.uint8)
    mask[top - j, i - left] = 1
    place = from_origin(
        grid.x0 + (left - 0.5) * grid.dx,
        grid.y0 + (top + 0.5) * grid.dx,
        grid.dx,
        grid.dx,
    )
    parts = [shape["coordinates"] for shape, _ in shapes(mask, mask == 1, 4, place)]
    geometry = {"type": "MultiPolygon", "coordinates": parts}
    return transform_geom(grid.crs, "EPSG:4326", geometry, precision=7)


def flow_properties(flow: Flow) -> dict[str, Any]:
    """The numbers of one flow, as in the exports and the results table."""
    zone, fraction = flow.zone, flow.release.fraction
    return {
        "point": flow.start.name,
        **({} if fraction is None else {"fraction": fraction}),
        "volume_m3": flow.volume if fraction is None else round(flow.volume, 1),
        "area_km2": round(zone.area / 1e6, 4),
        "area_limit_km2": round(zone.area_limit / 1e6, 4),
        "section_limit_m2": round(zone.section_limit, 1),
        "length_km": round(zone.length / 1e3, 3),
        "stop": zone.stop,
        "cut_sections": zone.cut_sections,
        "complete": zone.complete,
    }


def start_properties(grid: Grid, starts: Sequence[Start]) -> list[dict[str, Any]]:
    """The numbers of the starting points."""
    places = _lonlat(grid, [s.cell for s in starts])
    return [
        {
            "name": s.name,
            "lon": lon,
            "lat": lat,
            "x": grid.x0 + s.cell[1] * grid.dx,
            "y": grid.y0 + s.cell[0] * grid.dx,
            "elevation_m": round(s.elevation, 1),
            "upstream_km2": round(s.upstream_km2, 4),
            "on_stream": s.on_stream,
            "moved_m": round(s.moved_m, 1),
            **({} if s.deposit_m3 is None else {"deposit_m3": round(s.deposit_m3, 1)}),
        }
        for s, (lon, lat) in zip(starts, places, strict=True)
    ]


def _collection(name: str, features: list[dict[str, Any]], **properties: Any) -> dict:
    return {
        "type": "FeatureCollection",
        "name": name,
        "properties": properties,
        "features": features,
    }


def zones_geojson(grid: Grid, flows: Sequence[Flow], title: str) -> dict[str, Any]:
    """One feature per flow; the largest first, so that small ones lie on top."""
    features = [
        {
            "type": "Feature",
            "properties": flow_properties(f),
            "geometry": _outline(grid, f.zone.cells),
        }
        for f in sorted(flows, key=lambda f: -f.size)
    ]
    return _collection("lahar_zones", features, title=title, note=AREA_ONLY)


def chance_geojson(
    grid: Grid, maps: ChanceMaps, from_deposit: bool, title: str
) -> dict[str, Any]:
    """Outline of each chance in ``LEVELS`` per size, the widest first.

    A chance that no cell reaches has no feature.
    """
    key = "fraction" if from_deposit else "volume_m3"
    features = []
    for size in reversed(maps.counts):
        for level in LEVELS:
            cells = np.flatnonzero(maps.reached(size, level))
            if not cells.size:
                continue
            area = round(cells.size * grid.dx**2 / 1e6, 4)
            properties = {key: size, "chance_percent": level, "area_km2": area}
            features.append(
                {
                    "type": "Feature",
                    "properties": properties,
                    "geometry": _outline(grid, cells),
                }
            )
    return _collection(
        "lahar_chance", features, title=title, samples=maps.samples, note=CHANCE_NOTE
    )


def points_geojson(points: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Starting points from :func:`start_properties`."""
    features = [
        {
            "type": "Feature",
            "properties": {k: v for k, v in p.items() if k not in ("lon", "lat")},
            "geometry": {"type": "Point", "coordinates": [p["lon"], p["lat"]]},
        }
        for p in points
    ]
    return _collection("starting_points", features)


def cone_properties(grid: Grid, cone: Cone, hl: float) -> dict[str, Any]:
    """The numbers of an energy cone."""
    lon, lat = _lonlat(grid, [cone.apex])[0]
    return {
        "hl": hl,
        "area_km2": round(float(cone.zone.sum()) * grid.dx**2 / 1e6, 4),
        "apex_lon": lon,
        "apex_lat": lat,
    }


def proximal_geojson(grid: Grid, cone: Cone, hl: float) -> dict[str, Any]:
    """The proximal hazard zone inside the energy cone."""
    feature = {
        "type": "Feature",
        "properties": cone_properties(grid, cone, hl),
        "geometry": _outline(grid, np.flatnonzero(cone.zone)),
    }
    return _collection("proximal_zone", [feature])


def _style(name: str, colour: str, width: float, alpha: str) -> str:
    bgr = colour[5:7] + colour[3:5] + colour[1:3]
    return (
        f'<Style id="{name}"><LineStyle><color>ff{bgr}</color><width>{width}</width>'
        f"</LineStyle><PolyStyle><color>{alpha}{bgr}</color></PolyStyle></Style>"
    )


def _placemark(name: str, text: str, style: str, geometry: str) -> str:
    link = f"<styleUrl>#{style}</styleUrl>" if style else ""
    return (
        f"<Placemark><name>{escape(name)}</name><description>{escape(text)}"
        f"</description>{link}{geometry}</Placemark>"
    )


def _multi(geometry: dict[str, Any]) -> str:
    parts = "".join(kml_polygon(rings) for rings in geometry["coordinates"])
    return f"<MultiGeometry>{parts}</MultiGeometry>"


def lahar_kml(
    title: str,
    zones: dict[str, Any],
    points: dict[str, Any],
    proximal: dict[str, Any] | None,
) -> str:
    """Zones in one folder per size, with the starting points and the energy cone."""
    from_deposit = any("fraction" in f["properties"] for f in zones["features"])
    key = "fraction" if from_deposit else "volume_m3"
    sizes = sorted({f["properties"][key] for f in zones["features"]})
    picks = np.linspace(0, len(COLOURS) - 1, len(sizes)).round().astype(int)
    styles = [_style("cone", "#222222", 2, "22")]
    folders = []
    if proximal is not None:
        feature = proximal["features"][0]
        p = feature["properties"]
        text = f"{p['area_km2']:.2f} km²"
        name = f"Energy cone, H/L {p['hl']:g}"
        folders.append(_placemark(name, text, "cone", _multi(feature["geometry"])))
    for k in reversed(range(len(sizes))):
        styles.append(_style(f"v{k + 1}", COLOURS[picks[k]], 1, "99"))
        marks, label = [], size_label(sizes[k], from_deposit)
        for feature in zones["features"]:
            p = feature["properties"]
            if p[key] != sizes[k]:
                continue
            end = "" if p["complete"] else "; cut off by the edge of the terrain"
            text = f"{p['area_km2']:.2f} km², {p['length_km']:.1f} km long{end}"
            if from_deposit:
                text = f"{p['volume_m3']:,.0f} m³, {text}"
            name = f"{p['point']}, {label}"
            marks.append(
                _placemark(name, text, f"v{k + 1}", _multi(feature["geometry"]))
            )
        folders.append(f"<Folder><name>{label}</name>{''.join(marks)}</Folder>")
    marks = []
    for feature in points["features"]:
        p = feature["properties"]
        text = f"{p['elevation_m']:.0f} m, {p['upstream_km2']:.2f} km² upstream"
        at = kml_ring([feature["geometry"]["coordinates"]])
        geometry = f"<Point><coordinates>{at}</coordinates></Point>"
        marks.append(_placemark(p["name"], text, "", geometry))
    folders.append(f"<Folder><name>Starting points</name>{''.join(marks)}</Folder>")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"<name>{escape(title)}</name><description>{escape(AREA_ONLY)}</description>"
        f"{''.join(styles)}{''.join(folders)}</Document></kml>\n"
    )


def lahar_bundle(
    grid: Grid,
    cells: Sequence[np.ndarray],
    stream: np.ndarray,
    proximal: np.ndarray | None,
    meta: dict[str, Any],
    max_cells: int = 640,
    chance: tuple[Sequence[np.ndarray], int] | None = None,
) -> dict[str, Any]:
    """Terrain, streams, proximal zone and the cells of every flow for the browser.

    ``flows`` holds one uint32 list per flow, in the order of ``meta["flows"]``, with
    the flat indices of its display cells. A display cell counts when any part of it
    is covered. Rows run from south to north.

    ``chance`` gives the counts per size and the number of samples. The bundle then has
    one grid per size, in the order of ``meta["volumes"]``, with the largest chance in
    each display cell in whole percent, rounded down.
    """
    s = display_stride(grid.ny, grid.nx, max_cells)
    out = terrain_preview(grid, meta, max_cells)
    nx = out["meta"]["nx"]
    out["meta"]["stride"] = s

    def reduced(flat: np.ndarray) -> str:
        j, i = np.divmod(flat, grid.nx)
        return _pack(np.unique(j // s * nx + i // s).astype("<u4"))

    def mask(a: np.ndarray) -> str:
        return _pack(reduce_block(a, s, "max").astype(np.uint8))

    out["flows"] = [reduced(c) for c in cells]
    out["streams"] = mask(stream)
    out["proximal"] = None if proximal is None else mask(proximal)
    if chance is None:
        out["chance"] = None
    else:
        counts, samples = chance
        out["chance"] = [
            _pack(whole_percent(reduce_block(c, s, "max"), samples)) for c in counts
        ]
    return out
