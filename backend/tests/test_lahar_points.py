"""Starting points from files that users upload; none of them can be trusted."""

import json
import struct
import sqlite3
from typing import Any

import pytest

from titan3d.core.lahar_points import (
    MAX_POINTS,
    NeedsCrs,
    PointFile,
    PointFileError,
    read_points,
)


UTM = (713_000.0, 9_102_000.0)
"""Near the summit of Semeru, in EPSG:32749."""
LONLAT = (112.934, -8.119)


def wkb(x: float, y: float, order: str = "<", code: int = 1, more: tuple = ()) -> bytes:
    return struct.pack(f"{order}BI{2 + len(more)}d", order == "<", code, x, y, *more)


def geom(body: bytes, envelope: int = 0) -> bytes:
    size = (0, 32, 48, 48, 64)[envelope]
    return b"GP\0" + bytes([1 | envelope << 1]) + bytes(4) + bytes(size) + body


def package(
    layers: dict[str, tuple[str, int, list[tuple[Any, bytes | None]]]],
    extra: str = "",
) -> bytes:
    """A GeoPackage with ``{layer: (geometry type, srs, [(name, geometry)])}``."""
    db = sqlite3.connect(":memory:")
    db.executescript("""
        CREATE TABLE gpkg_spatial_ref_sys (srs_name, srs_id INTEGER PRIMARY KEY,
            organization, organization_coordsys_id INTEGER, definition, description);
        CREATE TABLE gpkg_geometry_columns (table_name, column_name,
            geometry_type_name, srs_id INTEGER, z, m);
        INSERT INTO gpkg_spatial_ref_sys VALUES
            ('undefined', -1, 'NONE', -1, 'undefined', ''),
            ('WGS 84', 4326, 'EPSG', 4326, '', ''),
            ('UTM 49S', 32749, 'EPSG', 32749, '', '');
    """)
    for table, (kind, srs, rows) in layers.items():
        name = table.replace('"', '""')
        db.execute(f'CREATE TABLE "{name}" (fid INTEGER PRIMARY KEY, geom, Name TEXT)')
        db.execute(
            "INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', ?, ?, 0, 0)",
            (table, kind, srs),
        )
        db.executemany(f'INSERT INTO "{name}" (Name, geom) VALUES (?, ?)', rows)
    db.executescript(extra)
    db.commit()
    data = db.serialize()
    db.close()
    return data


def near(file: PointFile, *names: str) -> None:
    """The points have these names and lie at ``LONLAT``."""
    assert [p[0] for p in file.points] == list(names)
    for _, lon, lat in file.points:
        assert (lon, lat) == pytest.approx(LONLAT, abs=2e-3)


# --------------------------------------------------------------- GeoPackage
def test_geopackage_with_every_kind_of_point() -> None:
    multi = struct.pack("<BII", 1, 4, 2) + wkb(*UTM) + wkb(*UTM, order=">")
    rows = [
        ("Kobokan", geom(wkb(*UTM))),
        ("With height", geom(wkb(*UTM, code=1001, more=(3000.0,)), envelope=1)),
        ("Height and measure", geom(wkb(*UTM, code=3001, more=(1.0, 2.0)), envelope=4)),
        ("Two", geom(multi)),
        ("Empty", geom(wkb(float("nan"), float("nan")))),
        ("None", None),
        ("Line", geom(struct.pack("<BII4d", 1, 2, 2, 0, 0, 1, 1))),
        (None, geom(wkb(*UTM))),
    ]
    file = read_points(package({"starts": ("GEOMETRY", 32749, rows)}))
    near(file, "Kobokan", "With height", "Height and measure", "Two 1", "Two 2", "Point 6")  # fmt: skip
    assert (file.layer, file.layers, file.skipped) == ("starts", [("starts", 8)], 3)


def test_geopackage_layers_and_coordinate_system() -> None:
    one = [("A", geom(wkb(*UTM)))]
    data = package({
        "a \"quoted\" one": ("POINT", 32749, one),
        "undefined": ("MULTIPOINT", -1, one),
        "roads": ("LINESTRING", 32749, one),
    })  # fmt: skip
    choice = read_points(data)
    assert choice.points == []
    assert choice.layers == [('a "quoted" one', 1), ("undefined", 1)]
    near(read_points(data, layer='a "quoted" one'), "A")
    near(read_points(data, layer="undefined", epsg=32749), "A")
    # the file's own coordinate system comes first
    near(read_points(data, layer='a "quoted" one', epsg=32750), "A")
    with pytest.raises(NeedsCrs, match="EPSG"):
        read_points(data, layer="undefined")
    for name in ("roads", "gpkg_spatial_ref_sys", 'x"; DROP TABLE roads'):
        with pytest.raises(PointFileError, match="no point layer"):
            read_points(data, layer=name)


def test_geopackage_that_was_open_in_qgis() -> None:
    data = package({"p": ("POINT", 4326, [("A", geom(wkb(*LONLAT)))])})
    near(read_points(data[:18] + b"\2\2" + data[20:]), "A")


def test_views_triggers_and_endless_queries_do_not_run() -> None:
    one = {"p": ("POINT", 4326, [("A", geom(wkb(*LONLAT)))])}
    endless = (
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) "
        "SELECT i AS fid, NULL AS geom, i AS Name FROM n"
    )
    extra = f"""
        CREATE VIEW v AS {endless};
        INSERT INTO gpkg_geometry_columns VALUES ('v', 'geom', 'POINT', 4326, 0, 0);
        CREATE VIRTUAL TABLE t USING fts5(geom);
        INSERT INTO gpkg_geometry_columns VALUES ('t', 'geom', 'POINT', 4326, 0, 0);
        CREATE TRIGGER g AFTER INSERT ON p BEGIN DELETE FROM p; END;
    """
    file = read_points(package(one, extra))
    near(file, "A")
    assert file.layers == [("p", 1)]
    # a view in the place of a table that every GeoPackage has
    swapped = f"""
        ALTER TABLE gpkg_geometry_columns RENAME TO old;
        CREATE VIEW gpkg_geometry_columns AS {endless};
    """
    with pytest.raises(PointFileError, match="not a GeoPackage"):
        read_points(package(one, swapped))
    # a computed column that the file fills with a function
    computed = """
        CREATE TABLE c (fid INTEGER PRIMARY KEY, geom AS (zeroblob(900000000)));
        INSERT INTO c (fid) VALUES (1);
        UPDATE gpkg_geometry_columns SET table_name = 'c';
    """
    with pytest.raises(PointFileError):
        read_points(package(one, computed))


def test_damaged_geopackages() -> None:
    good = package({"p": ("POINT", 4326, [("A", geom(wkb(*LONLAT)))])})
    for cut in (16, 100, 4096, len(good) - 4096):
        with pytest.raises(PointFileError):
            read_points(good[:cut])
    collection = struct.pack("<BII", 1, 7, 4_000_000_000) + wkb(*LONLAT)
    mixed = struct.pack("<BII", 1, 7, 2) + struct.pack("<BII", 1, 2, 0) + wkb(*LONLAT)
    for blob in (b"GP", b"XX" + bytes(30), geom(b"\1\1\0\0\0"), geom(b""), b"GP\0\x0f" + bytes(80), geom(collection), geom(mixed)):  # fmt: skip
        with pytest.raises(PointFileError):
            read_points(package({"p": ("POINT", 4326, [("A", blob)])}))


# ------------------------------------------------------------------ GeoJSON
def feature(geometry: Any, **properties: Any) -> dict[str, Any]:
    return {"type": "Feature", "properties": properties, "geometry": geometry}


def test_geojson() -> None:
    point = {"type": "Point", "coordinates": [*LONLAT, 3000]}
    features = [
        feature(point, NAMA="Kobokan"),
        feature({"type": "MultiPoint", "coordinates": [LONLAT, LONLAT]}, name="Two"),
        feature({"type": "GeometryCollection", "geometries": [point]}, name=7),
        feature({"type": "LineString", "coordinates": [LONLAT, LONLAT]}, name="Line"),
        feature(None),
        feature(point, name=""),
    ]
    data = {"type": "FeatureCollection", "features": features}
    file = read_points(json.dumps(data).encode())
    near(file, "Kobokan", "Two 1", "Two 2", "7", "Point 5")
    assert file.skipped == 2 and file.layers == []
    near(read_points(json.dumps(point).encode()), "Point 1")


def test_geojson_in_another_coordinate_system() -> None:
    data: dict[str, Any] = feature({"type": "Point", "coordinates": UTM}, name="A")
    with pytest.raises(NeedsCrs):
        read_points(json.dumps(data).encode())
    near(read_points(json.dumps(data).encode(), epsg=32749), "A")
    for name in ("urn:ogc:def:crs:EPSG::32749", "EPSG:32749"):
        data["crs"] = {"type": "name", "properties": {"name": name}}
        near(read_points(json.dumps(data).encode()), "A")
    data["crs"]["properties"]["name"] = "local"
    with pytest.raises(PointFileError, match="cannot read"):
        read_points(json.dumps(data).encode())


@pytest.mark.parametrize(
    "text",
    [
        "{", "[1]", "{}", "[" * 200_000,
        '{"type": "FeatureCollection", "features": 3}',
        '{"type": "FeatureCollection", "features": [3]}',
        '{"type": "Point", "coordinates": ["a", 1]}',
        '{"type": "Point", "coordinates": [true, 1]}',
        '{"type": "Point", "coordinates": [NaN, 1]}',
        '{"type": "Point", "coordinates": null}',
        '{"type": "MultiPoint", "coordinates": 3}',
        '{"type": "Polygon", "coordinates": []}',
        '{"type": "FeatureCollection", "features": []}',
    ],
    ids=str.__len__,
)  # fmt: skip
def test_damaged_geojson(text: str) -> None:
    with pytest.raises(PointFileError):
        read_points(text.encode())


# ---------------------------------------------------------------------- CSV
@pytest.mark.parametrize(
    "text",
    [
        "name,longitude,latitude\nA,112.934,-8.119\n",
        "Nama;Bujur;Lintang\r\nA;112,934;-8,119\r\n;;\r\n",
        "sep=;\nLat;Lon;Label\n-8.119;112.934;A\n",
        "lon\tlat\tname\n112.934\t-8.119\tA\n",
        '\nX,Y,name\n112.934,-8.119,"A"\n',
    ],
)
def test_csv(text: str) -> None:
    for encoding in ("utf-8", "utf-8-sig", "utf-16"):
        near(read_points(text.encode(encoding)), "A")


def test_csv_in_another_coordinate_system() -> None:
    data = f"id,easting,northing\nA,{UTM[0]},{UTM[1]}".encode()
    near(read_points(data, epsg=32749), "A")
    with pytest.raises(NeedsCrs):
        read_points(data)
    # columns named in degrees are in degrees, whatever the code says
    near(read_points(b"lon,lat\n112.934,-8.119", epsg=32749), "Point 1")
    with pytest.raises(PointFileError, match="Line 2 .* name the columns x and y"):
        read_points(f"lon,lat\n{UTM[0]},{UTM[1]}".encode(), epsg=32749)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "no points"),
        (b"a,b\n1,2", "columns"),
        (b"lon,lat\n", "no points"),
        (b"lon,lat\n1,2\n3,", "Line 3"),
        (b"lon,lat\n1,2\nnan,2", "Line 3"),
        (b"lon,lat\n1", "Line 2"),
        (b'lon,lat\n"' + b"1" * 200_000, "damaged"),
        (b"PK\3\4" + bytes(50), "shapefile"),
        (bytes(50), "not a GeoPackage"),
    ],
    ids=lambda v: v if isinstance(v, str) else len(v),
)
def test_damaged_csv(data: bytes, message: str) -> None:
    with pytest.raises(PointFileError, match=message):
        read_points(data)


# ------------------------------------------------------------------ results
def csv_of(names: list[str]) -> bytes:
    return "\n".join(["lon,lat,name", *(f"112.9,-8.1,{n}" for n in names)]).encode()


def test_too_many_points_are_refused_with_their_number() -> None:
    assert len(read_points(csv_of(["p"] * MAX_POINTS)).points) == MAX_POINTS
    with pytest.raises(PointFileError, match="51 points.*at most 50"):
        read_points(csv_of(["p"] * 51))


def test_every_point_gets_its_own_name() -> None:
    long = "x" * 70
    names = ["A", "A", "", "Point 3", "A 2", long, long]
    got = [p[0] for p in read_points(csv_of(names)).points]
    assert got == ["A", "A 3", "Point 3 2", "Point 3", "A 2", "x" * 60, "x" * 58 + " 2"]


def test_unknown_or_unsuitable_epsg_codes() -> None:
    data = f"x,y\n{UTM[0]},{UTM[1]}".encode()
    for code in (1, 5773, 4978):  # unknown, a height, and an earth-centred system
        with pytest.raises(PointFileError, match=f"EPSG:{code}"):
            read_points(data, epsg=code)
    with pytest.raises(PointFileError, match="outside the coordinate system"):
        read_points(b"x,y\n1e30,1e30", epsg=32749)
