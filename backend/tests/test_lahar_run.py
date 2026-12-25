"""Lahar runs from a request to the files, without any Titan3D run."""

import gzip
import json
import zlib
import base64
from types import SimpleNamespace
from pathlib import Path
from xml.etree import ElementTree

import numpy as np
import pytest
import rasterio
from rasterio.warp import transform_geom
from rasterio.features import rasterize

from titan3d.config import Settings
from titan3d.core.dem import DemError, stitch_tiles, xy_to_lonlat, native_resolution
from titan3d.core.lahar import LaharError
from titan3d.core.export import geojson_to_kml
from titan3d.db.database import Database
from titan3d.db.migration import prepare
from titan3d.laharz.zones import inundate, energy_cone, starting_points
from titan3d.core.scenario import RunCancelled
from titan3d.db.repositories import DemRepository, JobRepository
from titan3d.laharz.hydrology import streams, drainage
from titan3d.api.schemas.lahar import LaharRequest
from titan3d.api.workers.worker import worker_main
from titan3d.api.workers.lahar_runner import (
    execute_lahar,
    lahar_warnings,
    build_lahar_bundle,
)
from titan3d.api.schemas.scenario_yaml import lahar_from_yaml


COLIMA = Path(__file__).parent / "titan2d_reference" / "colima.tif"
VOLUMES = [1e3, 1e4]


def summit() -> tuple[float, float]:
    with rasterio.open(COLIMA) as src:
        band = src.read(1)
        r, c = np.unravel_index(band.argmax(), band.shape)
        return xy_to_lonlat(src.crs.to_string(), *src.xy(r, c))


LON, LAT = summit()
_CENTRE = xy_to_lonlat("EPSG:32613", 644450, 2157450)
AREA = dict.fromkeys(("west_km", "east_km", "south_km", "north_km"), 1.4) | {
    "center_lon": _CENTRE[0],
    "center_lat": _CENTRE[1],
}


def request(**changes) -> LaharRequest:
    return LaharRequest.model_validate(
        {
            "name": "Colima <test>",
            "dem_id": "d",
            "domain": AREA,
            "energy_cone": {"lon": LON, "lat": LAT, "hl": 0.6},
            "volumes_m3": VOLUMES,
        }
        | changes
    )


@pytest.fixture(scope="module")
def run() -> tuple[Path, dict]:
    folder = Path(__file__).parent / "out_lahar_run"
    folder.mkdir(exist_ok=True)
    for old in folder.iterdir():
        old.unlink()
    seen: list[float] = []
    summary = execute_lahar(
        request(),
        COLIMA,
        folder,
        dem_name="colima",
        on_progress=lambda done, elapsed, eta: seen.append(done),
    )
    assert seen == sorted(seen) and seen[0] == 0 and seen[-1] <= 1
    return folder, summary


def read(path: Path) -> tuple[np.ndarray, rasterio.Affine, str]:
    with rasterio.open(path) as src:
        return src.read(1), src.transform, src.crs.to_string()


def test_writes_every_file(run):
    folder, summary = run
    assert {p.name for p in folder.iterdir()} == {
        "grid.npz", "zones.npz", "channels.npz", "zones.tif", "zones.geojson", "zones.kml",
        "points.geojson", "proximal_zone.geojson", "streams.tif", "summary.json",
        "lahar.yaml", "bundle_640.json.gz",
    }  # fmt: skip
    assert json.loads((folder / "summary.json").read_text("utf-8")) == summary
    text = (folder / "lahar.yaml").read_text("utf-8")
    assert lahar_from_yaml(text) == request()
    assert "Slope of the cone" in text


def test_zones_are_those_of_the_laharz_package(run):
    folder, summary = run
    with np.load(folder / "grid.npz") as z:
        dem, dx = z["b"][::-1].astype(float), float(z["dx"])
    assert dx == 5 == summary["grid"]["dx"]  # the resolution of the DEM
    water = drainage(dem)
    stream = streams(water.upstream)
    apex = np.unravel_index(dem.argmax(), dem.shape)
    cone = energy_cone(water.filled, apex, dx, 0.6)
    points = [
        p for p in starting_points(water.filled, cone.edge, stream) if water.flow[p]
    ]
    assert len(points) == len(summary["points"]) > 10
    expected = np.zeros(dem.shape)
    for volume in VOLUMES[::-1]:
        for p in points:
            flow = inundate(dem, water.flow, p, volume, (0.05, 200.0), dx)
            expected[flow.mask(dem.shape)] = volume
    zones, place, crs = read(folder / "zones.tif")
    assert np.array_equal(zones, expected)
    assert np.array_equal(read(folder / "streams.tif")[0], stream)
    # Every point lies on the cell and height that the summary gives.
    for p, (r, c) in zip(summary["points"], points, strict=True):
        assert (p["x"], p["y"]) == pytest.approx(place @ (c + 0.5, r + 0.5))
        assert p["elevation_m"] == pytest.approx(dem[r, c], abs=0.06)


def test_vector_files_match_the_raster(run):
    folder, summary = run
    zones, place, crs = read(folder / "zones.tif")
    fc = json.loads((folder / "zones.geojson").read_text("utf-8"))
    assert len(fc["features"]) == len(summary["flows"])
    burned = np.zeros(zones.shape)
    for f in fc["features"]:  # largest volume first
        shape = transform_geom("EPSG:4326", crs, f["geometry"])
        mask = rasterize([shape], zones.shape, transform=place).astype(bool)
        assert mask.sum() * 25 / 1e6 == pytest.approx(
            f["properties"]["area_km2"], abs=1e-4
        )
        burned[mask] = f["properties"]["volume_m3"]
    assert np.array_equal(burned, zones)
    for v, row in zip(VOLUMES, summary["volumes"], strict=True):
        assert row["volume_m3"] == v
    assert summary["volumes"][0]["area_km2"] == pytest.approx(
        (zones == VOLUMES[0]).sum() * 25 / 1e6, abs=1e-4
    )
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    kml = ElementTree.parse(folder / "zones.kml").getroot()
    assert kml.findtext("k:Document/k:name", namespaces=ns) == "Colima <test>"
    count = len(kml.findall(".//k:Placemark", ns))
    assert count == len(summary["flows"]) + len(summary["points"]) + 1


def test_bundle_holds_every_flow_on_the_display_grid(run):
    folder, summary = run
    path = build_lahar_bundle(folder, 140)
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
    finally:
        path.unlink()

    def unpack(text: str, dtype: str) -> np.ndarray:
        return np.frombuffer(zlib.decompress(base64.b64decode(text)), dtype)

    meta = data["meta"]
    assert (meta["nx"], meta["stride"], meta["dx"]) == (140, 4, 20)
    zones = read(folder / "zones.tif")[0][::-1]  # south first, as the bundle
    shown = np.zeros(meta["nx"] * meta["ny"], bool)
    assert len(data["flows"]) == len(meta["flows"])
    for text in data["flows"]:
        shown[unpack(text, "<u4")] = True
    blocks = (zones > 0).reshape(140, 4, 140, 4).any(axis=(1, 3))
    assert np.array_equal(shown.reshape(140, 140), blocks)
    assert (
        unpack(data["streams"], "u1").size
        == unpack(data["proximal"], "u1").size
        == 140**2
    )


def test_warning_below_the_volumes_of_the_lahar_coefficients():
    def texts(plan=None, **changes) -> list[str]:
        plan = plan or SimpleNamespace(starts=[], cone=None, releases=[])
        found = lahar_warnings(request(**changes), SimpleNamespace(dx=5.0), plan, [])
        return [w for w in found if w.startswith("Smaller than")]

    (text,) = texts(volumes_m3=[1e4, 99_999, 1e5])
    assert text.startswith("Smaller than 100,000 m³: 10,000 m³, 99,999 m³. ")
    assert not texts(volumes_m3=[1e5, 1e6])
    assert not texts(volumes_m3=[1e4], flow_type="debris")
    # Volumes from a deposit differ from point to point: count them
    releases = [SimpleNamespace(volume=v) for v in (2e4, 5e4, 2e5)]
    plan = SimpleNamespace(
        starts=[], cone=None, releases=releases, flow=None, linked=None
    )
    source = {"source": {"simulation_id": "s"}, "energy_cone": None, "volumes_m3": []}
    (text,) = texts(plan, **source)
    assert "2 of 3 lahars" in text


def test_warnings(run, out_path):
    text = " ".join(run[1]["warnings"])
    assert "are cut off" in text and "fill fewer than 3 cells of 5 m" in text
    # A cone so wide that the edge of this small DEM cuts it off
    folder = out_path("lahar_other")
    summary = execute_lahar(
        request(
            points=[{"name": "A", "lon": LON + 0.004, "lat": LAT}], snap_distance_m=0
        ),
        COLIMA,
        folder,
    )
    assert [p["name"] for p in summary["points"]] == ["A"]
    assert "No stream at: A" in " ".join(summary["warnings"])
    assert len(summary["flows"]) == 2


def test_points_need_no_cone_and_move_to_a_stream(run, out_path):
    near = run[1]["points"][3]
    folder = out_path("lahar_points")
    point = {"name": "East", "lon": near["lon"] + 1e-4, "lat": near["lat"]}
    summary = execute_lahar(request(energy_cone=None, points=[point]), COLIMA, folder)
    (start,) = summary["points"]
    assert start["on_stream"] and 0 <= start["moved_m"] <= 100
    assert summary["energy_cone"] is None
    assert not (folder / "proximal_zone.geojson").exists()


@pytest.mark.parametrize(
    ("changes", "error", "text"),
    [
        ({"stream_threshold": 9_000_000}, LaharError, "No stream leaves"),
        ({"stream_threshold": 1}, LaharError, "the limit is 500"),
        ({"points": [{"name": "Far", "lon": LON + 1, "lat": LAT}]}, DemError, "outside"),
        (
            {"points": [{"name": "Wet", "lon": LON, "lat": LAT}], "sea_level_m": 9000},
            DemError,
            "'Wet' lies in the sea",
        ),
    ],
)  # fmt: skip
def test_unusable_settings_say_what_to_change(changes, error, text, out_path):
    with pytest.raises(error, match=text):
        execute_lahar(request(**changes), COLIMA, out_path("lahar_other"))


def test_cancel(out_path):
    asked = iter([False, False, False, True])
    with pytest.raises(RunCancelled):
        execute_lahar(
            request(), COLIMA, out_path("lahar_other"),
            should_cancel=lambda: next(asked, True),
        )  # fmt: skip


def test_native_resolution(out_path):
    assert native_resolution(COLIMA) == 5
    with rasterio.open(COLIMA) as src:
        band = src.read(1)
    path = out_path("lahar_degrees.tif")
    step = 0.27 / 3600  # DEMNAS
    with rasterio.open(
        path, "w", driver="GTiff", height=580, width=580, count=1, dtype="float32",
        transform=rasterio.transform.from_origin(112.9, -8.0, step, step),
    ) as dst:  # fmt: skip
        dst.write(band.astype("float32"), 1)
    assert native_resolution(path) == pytest.approx(8.26, abs=0.02)


def test_worker_runs_a_lahar_and_records_a_failure(out_path):
    settings = Settings(_env_file=None, output_dir=out_path("lahar_worker"))
    settings.ensure_dirs()
    db = Database(settings)
    prepare(db, settings)
    dems, jobs = DemRepository(db), JobRepository(db)
    try:
        for old in ("good", "bad", "stopped"):
            jobs.delete(old)
        dems.delete("d")
        info = stitch_tiles([COLIMA], settings.dems_dir / "d" / "mosaic.tif")
        dems.create("d", "Colima", "upload", ["colima.tif"])
        dems.set_ready("d", info.path, info.to_dict())
        for job, changes in (
            ("good", {}),
            ("bad", {"stream_threshold": 9_000_000}),
            ("stopped", {}),
        ):
            req = request(**changes).model_dump(mode="json")
            jobs.create(job, job, "d", req, 1.0, kind="lahar")
            assert jobs.claim(job, pid=0)
        worker_main("good", settings)
        done = jobs.get("good")
        assert done is not None and done.error is None
        assert (done.status, done.sim_t, done.frames) == ("completed", 1.0, 0)
        assert done.grid["dx"] == 5
        assert done.provenance["dem_sha256"] == info.sha256
        folder = settings.runs_dir / "good"
        assert (folder / "zones.kml").exists() and (folder / "run.log").exists()
        with pytest.raises(SystemExit):
            worker_main("bad", settings)
        failed = jobs.get("bad")
        assert failed.status == "failed" and "No stream leaves" in failed.error
        jobs.request_cancel("stopped")
        worker_main("stopped", settings)
        assert jobs.get("stopped").status == "cancelled"
    finally:
        db.dispose()


def test_inundation_kml_is_unchanged():
    square = [[0, 0], [1, 0], [1, 1], [0, 0]]
    fc = {
        "features": [{"geometry": {"coordinates": [square, square]}}],
        "properties": {"threshold_m": 0.1},
    }
    text = geojson_to_kml(fc, "a")
    ring = " ".join(f"{x:.7f},{y:.7f},0" for x, y in square)
    line = f"<LinearRing><coordinates>{ring}</coordinates></LinearRing>"
    assert (
        "<Placemark><name>area 1</name><styleUrl>#inund</styleUrl><Polygon>"
        f"<outerBoundaryIs>{line}</outerBoundaryIs><innerBoundaryIs>{line}"
        "</innerBoundaryIs></Polygon></Placemark></Document></kml>\n"
    ) in text
