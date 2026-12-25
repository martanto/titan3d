"""Starting points from a GeoPackage, GeoJSON or CSV file.

The files come from users and are untrusted. A GeoPackage is an SQLite database: it is
read from memory, never written, with its views and triggers left alone and a limit on
the work that a query may do.
"""

import re
import csv
import json
import math
import struct
import sqlite3
from typing import Any
from dataclasses import field, dataclass
from collections.abc import Iterable, Iterator

from rasterio import CRS
from rasterio.warp import transform
from rasterio.errors import CRSError, RasterioError


MAX_POINTS = 50
"""Largest number of the user's own starting points."""
MAX_NAME = 60
"""Longest name of a point; a longer one is shortened."""
LONLAT = CRS.from_epsg(4326)
NAME_FIELDS = ("name", "nama", "label", "title", "point", "id")
LON_FIELDS = ("longitude", "lon", "long", "lng", "bujur")
LAT_FIELDS = ("latitude", "lat", "lintang")
X_FIELDS = ("x", "easting", "east", "x_m", "utm_x", "xcoord")
Y_FIELDS = ("y", "northing", "north", "y_m", "utm_y", "ycoord")
SQL_STEPS = 50_000_000
"""Work that the queries of one GeoPackage may do, in steps of SQLite."""

Place = tuple[float, float]


class PointFileError(ValueError):
    """Raised with a message for the user when a file gives no usable points."""


class NeedsCrs(PointFileError):
    """The coordinates are not longitude and latitude, and the file does not name them."""


@dataclass(frozen=True)
class PointFile:
    """Points of a file.

    Attributes:
        points: ``(name, longitude, latitude)``; names are unique.
        layer: The layer that was read, in a GeoPackage.
        layers: Its point layers and their number of features. With more than one and
            none chosen, ``points`` is empty.
        skipped: Features without a point, such as lines.
    """

    points: list[tuple[str, float, float]] = field(default_factory=list)
    layer: str | None = None
    layers: list[tuple[str, int]] = field(default_factory=list)
    skipped: int = 0


@dataclass
class _Found:
    """Coordinates as they are in the file; only the first ``MAX_POINTS`` are kept."""

    places: list[tuple[str | None, Place]] = field(default_factory=list)
    count: int = 0
    skipped: int = 0

    def add(self, name: Any, places: list[Place]) -> None:
        if not places:
            self.skipped += 1
        text = "" if name is None else " ".join(str(name).split())
        for k, place in enumerate(places, 1):
            self.count += 1
            if len(self.places) < MAX_POINTS:
                part = f"{text} {k}" if text and len(places) > 1 else text
                self.places.append((part or None, place))


def read_points(
    data: bytes, epsg: int | None = None, layer: str | None = None
) -> PointFile:
    """Read the points of a file; its content, not its name, decides the format.

    ``epsg`` is the coordinate system of a file that does not name its own.

    Raises:
        NeedsCrs: If ``epsg`` is missing.
        PointFileError: If the file cannot be read, or has no or too many points.
    """
    given = None if epsg is None else _from_epsg(epsg)
    if data.startswith(b"SQLite format 3\0"):
        return _read_geopackage(data, given, layer)
    if data[:4] in (b"PK\3\4", b"\0\0\x27\x0a"):
        raise PointFileError(
            "This is not a GeoPackage, GeoJSON or CSV file. Export a shapefile or "
            "spreadsheet to one of these first."
        )
    text = _decode(data)
    if text.lstrip().startswith(("{", "[")):
        found, crs = _read_geojson(text)
    else:
        found, crs = _read_csv(text)
    return PointFile(_finish(found, crs or given), skipped=found.skipped)


# ------------------------------------------------------------------ results
def _finish(found: _Found, crs: CRS | None) -> list[tuple[str, float, float]]:
    """Named points in longitude and latitude."""
    if not found.count:
        raise PointFileError(
            "The file has no points."
            if not found.skipped
            else f"The file has no points; its {found.skipped:,} features are something else."
        )
    if found.count > MAX_POINTS:
        raise PointFileError(
            f"The file has {found.count:,} points; a lahar takes at most {MAX_POINTS}. "
            "Keep only the points you need."
        )
    names = _unique([name for name, _ in found.places])
    places = _to_lonlat([place for _, place in found.places], crs, names)
    return [(name, *place) for name, place in zip(names, places, strict=True)]


def _unique(names: list[str | None]) -> list[str]:
    """Give every point its own name of at most ``MAX_NAME`` characters."""
    given = {name[:MAX_NAME].strip() for name in names if name}
    used: set[str] = set()
    out = []
    for k, name in enumerate(names, 1):
        base = name[:MAX_NAME].strip() if name else f"Point {k}"
        new, n = base, 2
        # an unnamed or repeated point never takes the name of another one
        while new in used or (new in given and (not name or new != base)):
            end = f" {n}"
            new, n = base[: MAX_NAME - len(end)].rstrip() + end, n + 1
        used.add(new)
        out.append(new)
    return out


def _to_lonlat(places: list[Place], crs: CRS | None, names: list[str]) -> list[Place]:
    if crs is None:
        if not all(abs(x) <= 180 and abs(y) <= 90 for x, y in places):
            raise NeedsCrs(
                "The coordinates are not longitude and latitude, and the file does not "
                "name their coordinate system. Give its EPSG code, for example 32749 "
                "for UTM zone 49S."
            )
        crs = LONLAT
    if crs != LONLAT:
        try:
            xs, ys = transform(crs, LONLAT, *zip(*places, strict=True))
        except Exception as exc:  # the errors of GDAL have no public class
            raise PointFileError(
                f"The coordinates lie outside the coordinate system {_label(crs)}."
            ) from exc
        places = list(zip(xs, ys, strict=True))
    for name, (lon, lat) in zip(names, places, strict=True):
        if not (abs(lon) <= 180 and abs(lat) <= 90):  # also catches inf and nan
            raise PointFileError(
                f"The coordinates of '{name}' lie outside the coordinate system "
                f"{_label(crs)}."
            )
    return [(round(lon, 7), round(lat, 7)) for lon, lat in places]


def _label(crs: CRS) -> str:
    code = crs.to_epsg()
    return f"EPSG:{code}" if code else "of the file"


def _from_epsg(code: int) -> CRS:
    try:
        return _horizontal(CRS.from_epsg(code), f"EPSG:{code}")
    except (CRSError, RasterioError) as exc:
        raise PointFileError(f"EPSG:{code} is not a known coordinate system.") from exc


def _horizontal(crs: CRS, name: str) -> CRS:
    if not (crs.is_geographic or crs.is_projected):
        raise PointFileError(f"{name} is not a coordinate system for a map.")
    return crs


def _name(values: dict[str, Any]) -> Any:
    """The value of the best name field that has one."""
    lower = {str(k).strip().lower(): v for k, v in values.items()}
    return next((lower[f] for f in NAME_FIELDS if lower.get(f) not in (None, "")), None)


# --------------------------------------------------------------------- text
def _decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        encodings = ["utf-16"]
    else:
        encodings = ["utf-8-sig", "cp1252"]  # Excel writes CSV files in cp1252
    for encoding in encodings:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\0" not in text:
            return text
    raise PointFileError("This is not a GeoPackage, GeoJSON or CSV file.")


def _place(x: Any, y: Any) -> Place | None:
    """Two finite numbers, else None."""
    if isinstance(x, bool) or isinstance(y, bool):
        return None
    try:
        place = float(x), float(y)
    except (TypeError, ValueError, OverflowError):
        return None
    return place if all(map(math.isfinite, place)) else None


def _read_geojson(text: str) -> tuple[_Found, CRS | None]:
    try:
        root = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise PointFileError(f"The file is not valid GeoJSON: {exc}") from exc
    if not isinstance(root, dict) or "type" not in root:
        raise PointFileError("The file is JSON, but not GeoJSON.")
    if root["type"] == "FeatureCollection":
        features = root.get("features")
        if not isinstance(features, list):
            raise PointFileError("The GeoJSON file has no list of features.")
    else:
        features = [root]
    found = _Found()
    for k, feature in enumerate(features, 1):
        if not isinstance(feature, dict):
            raise PointFileError(f"Feature {k} of the GeoJSON file is damaged.")
        whole = feature.get("type") == "Feature"
        properties = feature.get("properties") if whole else None
        name = _name(properties) if isinstance(properties, dict) else None
        geometry = feature.get("geometry") if whole else feature
        found.add(name, list(_geojson_places(geometry, k)))
    return found, _geojson_crs(root.get("crs"))


def _geojson_places(geometry: Any, k: int) -> Iterator[Place]:
    if not isinstance(geometry, dict):
        return
    stack = [geometry]
    while stack:
        g = stack.pop()
        if not isinstance(g, dict):
            continue
        if g.get("type") == "GeometryCollection":
            parts = g.get("geometries")
            stack.extend(reversed(parts) if isinstance(parts, list) else ())
            continue
        if g.get("type") not in ("Point", "MultiPoint"):
            continue
        at = g.get("coordinates")
        for c in [at] if g["type"] == "Point" else at if isinstance(at, list) else [0]:
            if c == []:  # an empty point
                continue
            place = _place(c[0], c[1]) if isinstance(c, list) and len(c) > 1 else None
            if place is None:
                raise PointFileError(f"Feature {k} has a point without two numbers.")
            yield place


def _geojson_crs(crs: Any) -> CRS | None:
    """The coordinate system that files from before RFC 7946 can name."""
    if crs is None:
        return None
    properties = crs.get("properties") if isinstance(crs, dict) else None
    name = str(properties.get("name", "")) if isinstance(properties, dict) else ""
    if name.upper().endswith("CRS84"):
        return LONLAT
    code = re.fullmatch(r"(?:urn:ogc:def:crs:)?EPSG:(?:[\d.]*:)?(\d{4,6})", name, re.I)
    if code is None:
        raise PointFileError(
            "The GeoJSON file names a coordinate system that Titan3D cannot read. "
            "Export it in WGS 84 (EPSG:4326)."
        )
    return _from_epsg(int(code[1]))


def _read_csv(text: str) -> tuple[_Found, CRS | None]:
    lines = text.splitlines()
    if lines and re.fullmatch(r"\s*sep=.\s*", lines[0], re.I):  # written by Excel
        lines = lines[1:]
    head = next((line for line in lines if line.strip()), "")
    delimiter = max(";\t,", key=head.count)
    rows = csv.reader(lines, delimiter=delimiter)
    found = _Found()
    header: list[str] | None = None
    crs = None
    x = y = 0
    try:
        for row in rows:
            cells = [c.strip() for c in row]
            if not any(cells):
                continue
            if header is None:
                header = [c.lower() for c in cells]
                x, y, crs = _csv_columns(header)
                continue
            pair = [cells[i] if i < len(cells) else "" for i in (x, y)]
            if delimiter != ",":  # decimal commas
                pair = [p.replace(",", ".") for p in pair]
            place = _place(*pair)
            if place is None:
                raise PointFileError(
                    f"Line {rows.line_num} has no number under '{header[x]}' or "
                    f"'{header[y]}'."
                )
            if crs is not None and not (abs(place[0]) <= 180 and abs(place[1]) <= 90):
                raise PointFileError(
                    f"Line {rows.line_num} is not a longitude and latitude in degrees. "
                    "For other coordinates, name the columns x and y."
                )
            found.add(_name(dict(zip(header, cells, strict=False))), [place])
    except csv.Error as exc:
        raise PointFileError(f"The CSV file is damaged: {exc}") from exc
    return found, crs


def _csv_columns(header: list[str]) -> tuple[int, int, CRS | None]:
    for xs, ys, crs in (
        (LON_FIELDS, LAT_FIELDS, LONLAT),
        (X_FIELDS, Y_FIELDS, None),
    ):
        x = next((header.index(f) for f in xs if f in header), None)
        y = next((header.index(f) for f in ys if f in header), None)
        if x is not None and y is not None:
            return x, y, crs
    raise PointFileError(
        "The first line of a CSV file must name the columns: longitude and latitude, "
        "or x and y with an EPSG code."
    )


# --------------------------------------------------------------- GeoPackage
def _read_geopackage(data: bytes, given: CRS | None, layer: str | None) -> PointFile:
    if data[18:20] == b"\2\2":
        # A database in memory cannot have the separate log that QGIS turns on
        data = data[:18] + b"\1\1" + data[20:]
    db = sqlite3.connect(":memory:")
    try:
        db.deserialize(data)
        _restrict(db, len(data))
        return _read_layers(db, given, layer)
    except (sqlite3.Error, UnicodeDecodeError, OverflowError) as exc:
        raise PointFileError(
            f"The GeoPackage is damaged or too complex to read: {exc}."
        ) from exc
    finally:
        db.close()


def _restrict(db: sqlite3.Connection, size: int) -> None:
    """Allow nothing but reading, and stop a query that never ends."""
    db.execute("PRAGMA trusted_schema = OFF")
    db.execute("PRAGMA query_only = ON")
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, max(size, 1_000_000))
    allowed = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,  # count(); others can only come from the file
    }

    def authorize(action: int, _a: Any, name: Any, _db: Any, inside: Any) -> int:
        ok = action in allowed and inside is None
        if action == sqlite3.SQLITE_FUNCTION:
            ok = ok and name == "count"
        return sqlite3.SQLITE_OK if ok else sqlite3.SQLITE_DENY

    db.set_authorizer(authorize)
    steps = iter(range(SQL_STEPS // 10_000))
    db.set_progress_handler(lambda: next(steps, None) is None, 10_000)


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _read_layers(
    db: sqlite3.Connection, given: CRS | None, wanted: str | None
) -> PointFile:
    # Real tables only: a view or virtual table could run anything
    tables = {
        name.lower()
        for name, sql in db.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table'"
        )
        if not re.match(r"\s*CREATE\s+VIRTUAL", str(sql), re.I)
    }
    if not {"gpkg_geometry_columns", "gpkg_spatial_ref_sys"} <= tables:
        raise PointFileError("This database is not a GeoPackage with a map layer.")
    layers = {
        str(table): (str(column), srs)
        for table, column, kind, srs in db.execute(
            "SELECT table_name, column_name, geometry_type_name, srs_id "
            "FROM gpkg_geometry_columns ORDER BY table_name"
        )
        if str(table).lower() in tables
        and str(kind).upper()
        in ("POINT", "MULTIPOINT", "GEOMETRY", "GEOMETRYCOLLECTION")
    }
    if not layers:
        raise PointFileError("The GeoPackage has no point layer.")
    counts = [
        (name, db.execute(f"SELECT count(*) FROM {_quote(name)}").fetchone()[0])
        for name in layers
    ]
    if wanted is None and len(layers) > 1:
        return PointFile(layers=counts)
    layer = wanted if wanted is not None else next(iter(layers))
    if layer not in layers:
        raise PointFileError(f"The GeoPackage has no point layer '{layer}'.")
    column, srs = layers[layer]
    rows = db.execute(f"SELECT * FROM {_quote(layer)}")
    names = [d[0] for d in rows.description]
    at = next((k for k, n in enumerate(names) if n.lower() == column.lower()), None)
    if at is None:
        raise PointFileError(f"The layer '{layer}' has no geometry.")
    found = _Found()
    for row in rows:
        attributes = {
            n: v for k, (n, v) in enumerate(zip(names, row, strict=True)) if k != at
        }
        found.add(_name(attributes), _gpkg_places(row[at]))
    crs = _gpkg_crs(db, srs) or given
    return PointFile(_finish(found, crs), layer, counts, found.skipped)


def _gpkg_crs(db: sqlite3.Connection, srs: Any) -> CRS | None:
    """Coordinate system of a layer, or None when the file leaves it undefined."""
    if srs in (0, -1):
        return None
    row = db.execute(
        "SELECT organization, organization_coordsys_id, definition "
        "FROM gpkg_spatial_ref_sys WHERE srs_id = ?",
        (srs,),
    ).fetchone()
    if row is None:
        return None
    if str(row[0]).upper() == "EPSG" and isinstance(row[1], int):
        return _from_epsg(row[1])
    try:
        return _horizontal(CRS.from_wkt(str(row[2])), "The one of this layer")
    except (CRSError, RasterioError) as exc:
        raise PointFileError(
            "The layer has a coordinate system that Titan3D cannot read. Export it in "
            "WGS 84 (EPSG:4326)."
        ) from exc


def _gpkg_places(blob: Any) -> list[Place]:
    """Points of a geometry; none if it is empty or something else."""
    if blob is None:
        return []
    if not isinstance(blob, bytes) or blob[:2] != b"GP" or len(blob) < 8:
        raise PointFileError("The GeoPackage has a damaged geometry.")
    envelope = (blob[3] >> 1) & 7
    if envelope > 4:
        raise PointFileError("The GeoPackage has a damaged geometry.")
    try:
        return list(_wkb_places(blob, 8 + (0, 32, 48, 48, 64)[envelope]))
    except (struct.error, IndexError) as exc:
        raise PointFileError("The GeoPackage has a damaged geometry.") from exc


def _wkb_places(blob: bytes, at: int) -> Iterable[Place]:
    """Points of one geometry in well-known binary, also inside collections."""
    left, whole = 1, True
    while left:
        left -= 1
        order = "<" if blob[at] else ">"
        (code,) = struct.unpack_from(f"{order}I", blob, at + 1)
        at += 5
        kind, dimensions = code % 1000, code // 1000
        if dimensions > 3:
            raise IndexError("unknown dimensions")
        if kind == 1:
            size = 2 + (0, 1, 1, 2)[dimensions]
            x, y, *_ = struct.unpack_from(f"{order}{size}d", blob, at)
            at += 8 * size
            if math.isfinite(x) and math.isfinite(y):  # NaN: an empty point
                yield x, y
        elif kind in (4, 7):
            (parts,) = struct.unpack_from(f"{order}I", blob, at)
            at += 4
            left += parts
            whole = False
        elif whole:
            return
        else:
            raise PointFileError(
                "The GeoPackage has a feature that mixes points with lines or areas."
            )
