"""DEM stitching and domain extraction."""

import os
from pathlib import Path
from collections.abc import Callable

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from titan3d.core.dem import (
    DemError,
    load_domain,
    utm_crs_for,
    lonlat_to_xy,
    preview_grid,
    stitch_tiles,
    inspect_tiles,
    prepare_material,
    load_reference_terrain,
)
from titan3d.core.grid import Grid
from titan3d.core.curvature import reference_bed_geometry


REPO_DEM = Path(__file__).resolve().parents[2] / "dem"
RES = 0.001  # degrees (~110 m)


def cone(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Analytic test volcano centred at (112.92, -8.11)."""
    r = np.hypot((lon - 112.92) * 110.0, (lat + 8.11) * 110.0)  # km
    return 3600.0 * np.exp(-((r / 4.0) ** 1.5)) + 200.0


def write_tile(
    path: Path,
    west: float,
    north: float,
    n: int,
    crs: str | None,
    nodata: float = np.nan,
) -> None:
    lon = west + (np.arange(n) + 0.5) * RES
    lat = north - (np.arange(n) + 0.5) * RES
    LON, LAT = np.meshgrid(lon, lat)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=n,
        width=n,
        count=1,
        dtype="float32",
        crs=crs,
        transform=from_origin(west, north, RES, RES),
        nodata=nodata,
    ) as dst:
        dst.write(cone(LON, LAT).astype(np.float32), 1)


@pytest.fixture
def tiles(out_path: Callable[[str], Path]) -> list[Path]:
    """Two side-by-side 100×100 tiles without a CRS (like DEMNAS)."""
    a, b = out_path("dem_tile_a.tif"), out_path("dem_tile_b.tif")
    write_tile(a, 112.82, -8.01, 100, None)
    write_tile(b, 112.92, -8.01, 100, None)
    return [a, b]


def test_inspect_assumes_wgs84_for_lonlat_tiles(tiles: list[Path]) -> None:
    infos = inspect_tiles(tiles)
    assert all(i.crs == "EPSG:4326" and i.crs_assumed for i in infos)


def test_inspect_rejects_projected_bounds_without_crs(out_path) -> None:
    p = out_path("dem_projected_nocrs.tif")
    with rasterio.open(
        p,
        "w",
        driver="GTiff",
        height=4,
        width=4,
        count=1,
        dtype="float32",
        transform=from_origin(700000, 9100000, 30, 30),
    ) as dst:
        dst.write(np.zeros((4, 4), np.float32), 1)
    with pytest.raises(DemError, match="CRS missing"):
        inspect_tiles([p])


def test_inspect_rejects_non_geotiff(out_path) -> None:
    p = out_path("not_a_dem.tif")
    p.write_text("hello")
    with pytest.raises(DemError, match="not a readable GeoTIFF"):
        inspect_tiles([p])


def test_stitch_two_tiles(tiles: list[Path], out_path) -> None:
    info = stitch_tiles(tiles, out_path("dem_mosaic.tif"))
    assert info.crs == "EPSG:4326"
    assert info.shape == (100, 200)
    np.testing.assert_allclose(info.bounds, (112.82, -8.11, 113.02, -8.01), atol=1e-9)
    assert info.nan_fraction == 0.0
    assert len(info.sha256) == 64
    lon, lat, z = info.summit
    assert abs(lon - 112.92) < 2 * RES and abs(lat + 8.11) < 2 * RES
    assert z > 3500
    with rasterio.open(info.path) as src:
        assert src.crs.to_string() == "EPSG:4326"


def test_stitch_converts_sentinel_nodata(out_path) -> None:
    p = out_path("dem_sentinel.tif")
    write_tile(p, 112.82, -8.01, 50, "EPSG:4326", nodata=-9999.0)
    with rasterio.open(p, "r+") as ds:
        a = ds.read(1)
        a[:5, :5] = -9999.0
        ds.write(a, 1)
    info = stitch_tiles([p], out_path("dem_sentinel_mosaic.tif"))
    assert info.nan_fraction == pytest.approx(25 / 2500)


def test_stitch_rejects_tiles_too_far_apart(monkeypatch, out_path) -> None:
    """Semeru and Colima tiles together would need a 14 TiB mosaic."""
    colima, semeru = out_path("dem_far_colima.tif"), out_path("dem_far_semeru.tif")
    with rasterio.open(
        colima,
        "w",
        driver="GTiff",
        height=20,
        width=20,
        count=1,
        dtype="float32",
        crs="EPSG:32613",
        transform=from_origin(641500, 2159000, 5, 5),
    ) as dst:
        dst.write(np.ones((1, 20, 20), np.float32))
    write_tile(semeru, 112.82, -8.01, 100, None)
    monkeypatch.setattr(
        "titan3d.core.dem.merge", lambda *a, **k: pytest.fail("merge was called")
    )
    with pytest.raises(DemError, match="too far apart"):
        stitch_tiles([colima, semeru], out_path("dem_far_mosaic.tif"))


def test_utm_zone() -> None:
    assert utm_crs_for(112.92, -8.11) == "EPSG:32749"
    assert utm_crs_for(110.44, -7.54) == "EPSG:32749"
    assert utm_crs_for(-122.0, 46.2) == "EPSG:32610"


def test_load_domain_reprojects_to_utm(tiles: list[Path], out_path) -> None:
    info = stitch_tiles(tiles, out_path("dem_mosaic_domain.tif"))
    grid = load_domain(Path(info.path), (112.92, -8.06), (5.0, 5.0, 4.0, 4.0), dx=100.0)
    assert grid.crs == "EPSG:32749"
    assert (grid.ny, grid.nx) == (80, 100)
    assert not np.isnan(grid.b).any()
    # row 0 is the south edge: elevation rises toward the summit at -8.11 (south)
    xs, ys = lonlat_to_xy("EPSG:32749", 112.92, -8.11)
    j, i = grid.index_of(xs, ys)
    assert j == 0 or grid.b[0].max() > grid.b[-1].max()
    assert grid.b.max() > 2000


def test_load_domain_outside_coverage(tiles: list[Path], out_path) -> None:
    info = stitch_tiles(tiles, out_path("dem_mosaic_outside.tif"))
    with pytest.raises(DemError, match="no elevation data"):
        load_domain(Path(info.path), (112.92, -8.06), (5.0, 5.0, 10.0, 4.0), dx=100.0)


def test_preview_grid(tiles: list[Path], out_path) -> None:
    info = stitch_tiles(tiles, out_path("dem_mosaic_preview.tif"))
    grid, valid = preview_grid(Path(info.path), max_cells=64)
    assert max(grid.ny, grid.nx) <= 64
    assert valid.mean() > 0.8


def test_native_terrain_window_preserves_original_derivatives(out_path):
    path = out_path("native_geometry.tif")
    west, north = 640000.0, 2160000.0
    rng = np.random.default_rng(150)
    native = rng.uniform(500, 900, (32, 36)).astype(np.float32)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=native.shape[0],
        width=native.shape[1],
        count=1,
        dtype="float32",
        crs="EPSG:32613",
        transform=from_origin(west, north, 20, 20),
    ) as dst:
        dst.write(native, 1)
    grid = Grid(np.zeros((25, 31)), 5, west + 222.5, north - 397.5, "EPSG:32613")
    actual = load_reference_terrain(path, grid)
    expected = reference_bed_geometry(native, west, north, 20, grid.x, grid.y)
    assert actual is not None and actual.resolution_m == 20
    np.testing.assert_array_equal(actual.gradient, expected.gradient)
    np.testing.assert_array_equal(
        actual.geometry.cos_theta, expected.geometry.cos_theta
    )
    np.testing.assert_array_equal(actual.geometry.bxx, expected.geometry.bxx)
    np.testing.assert_array_equal(actual.geometry.byy, expected.geometry.byy)


@pytest.mark.skipif(
    not os.environ.get("TITAN3D_REAL_DEM") or not REPO_DEM.exists(),
    reason="set TITAN3D_REAL_DEM=1 to stitch the real Semeru tiles (slow, ~270 MB)",
)
def test_semeru_mosaic_and_default_domain(out_path) -> None:
    info = stitch_tiles(sorted(REPO_DEM.glob("DEMNAS_*.tif")), out_path("semeru_mosaic.tif"))
    assert info.shape == (9999, 6666) or info.shape[1] > 6000
    lon, lat, z = info.summit
    assert abs(lon - 112.92) < 0.02 and abs(lat + 8.108) < 0.02 and z > 3500
    grid = load_domain(Path(info.path), (112.922, -8.108), (6.0, 16.0, 14.0, 6.0), 20.0)
    assert (grid.ny, grid.nx) == (1000, 1100)
    assert not np.isnan(grid.b).any()


# ----------------------------------------------------------- files that are refused
def write_raster(path: Path, *bands: np.ndarray, **profile) -> Path:
    """Bands of any type; 0.001° pixels from (112.82, -8.01) unless ``profile`` differs."""
    options = {
        "driver": "GTiff",
        "height": bands[0].shape[0],
        "width": bands[0].shape[1],
        "count": len(bands),
        "dtype": bands[0].dtype,
        "crs": "EPSG:4326",
        "transform": from_origin(112.82, -8.01, RES, RES),
    }
    with rasterio.open(path, "w", **options | profile) as dst:
        for k, band in enumerate(bands, 1):
            dst.write(band, k)
    return path


def flat(value: float = 500.0, n: int = 20) -> np.ndarray:
    return np.full((n, n), value, np.float32)


def test_a_vrt_cannot_read_another_file(tmp_path) -> None:
    secret = write_raster(tmp_path / "secret.tif", flat())
    upload = tmp_path / "upload.tif"
    upload.write_text(
        '<VRTDataset rasterXSize="20" rasterYSize="20"><SRS>EPSG:4326</SRS>'
        f"<GeoTransform>112.82, {RES}, 0, -8.01, 0, -{RES}</GeoTransform>"
        '<VRTRasterBand dataType="Float32" band="1"><SimpleSource>'
        f"<SourceFilename>{secret.as_posix()}</SourceFilename>"
        "<SourceBand>1</SourceBand></SimpleSource></VRTRasterBand></VRTDataset>"
    )
    with rasterio.open(upload) as src:  # GDAL alone would follow it
        assert src.read(1).max() == 500
    with pytest.raises(DemError) as caught:
        stitch_tiles([upload], tmp_path / "mosaic.tif")
    assert str(caught.value) == "upload.tif: not a readable GeoTIFF."
    dem = stitch_tiles([secret], tmp_path / "dem.tif").path
    with pytest.raises(rasterio.errors.RasterioIOError):
        prepare_material(upload, Path(dem), tmp_path / "material.tif")


@pytest.mark.parametrize(
    ("bands", "profile", "text"),
    [
        ([flat().astype("u1")] * 3, {}, "has 3 bands"),
        ([flat().astype("c8")], {}, "not a plain number"),
        ([flat()], {"transform": rasterio.Affine(RES, RES / 2, 112.82, RES / 2, -RES, -8.01)}, "rotated or flipped"),
        ([flat()], {"transform": rasterio.Affine(RES, 0, 112.82, 0, RES, -8.03)}, "rotated or flipped"),
        ([flat()], {"transform": rasterio.Affine.identity(), "crs": None}, "no map position"),
    ],
)  # fmt: skip
@pytest.mark.filterwarnings("ignore::rasterio.errors.NotGeoreferencedWarning")
def test_unusable_rasters_are_named(tmp_path, bands, profile, text) -> None:
    bad = write_raster(tmp_path / "bad.tif", *bands, **profile)
    with pytest.raises(DemError, match=f"bad.tif: .*{text}"):
        stitch_tiles([bad], tmp_path / "mosaic.tif")
    dem = stitch_tiles([write_raster(tmp_path / "ok.tif", flat())], tmp_path / "d.tif")
    with pytest.raises(DemError, match=f"material map: .*{text}"):
        prepare_material(bad, Path(dem.path), tmp_path / "material.tif")


def test_a_tile_that_was_cut_off(tmp_path) -> None:
    noise = np.random.default_rng(1).random((300, 300), np.float32)
    whole = write_raster(tmp_path / "a.tif", noise)
    whole.write_bytes(whole.read_bytes()[:200_000])
    with pytest.raises(DemError, match="not a readable|damaged or incomplete"):
        stitch_tiles([whole], tmp_path / "mosaic.tif")
    assert not (tmp_path / "mosaic.tif").exists()


# ------------------------------------------------------------------ missing data
@pytest.mark.parametrize("value", [-9999, -32767, 32767])
def test_undeclared_nodata_is_missing(tmp_path, value) -> None:
    holed = flat()
    holed[3:6, 3:6] = value
    tile = write_raster(tmp_path / "a.tif", holed)
    info = stitch_tiles([tile], tmp_path / "mosaic.tif")
    assert (info.zmin, info.summit[2]) == (500, 500)
    assert info.nan_fraction == pytest.approx(9 / 400)


def test_a_later_tile_fills_undeclared_nodata(tmp_path) -> None:
    empty = write_raster(tmp_path / "a.tif", flat(-9999))
    full = write_raster(tmp_path / "b.tif", flat(700))
    info = stitch_tiles([empty, full], tmp_path / "mosaic.tif")
    assert (info.zmin, info.nan_fraction) == (700, 0)


def test_undeclared_nodata_does_not_mix_when_reprojected(tmp_path) -> None:
    first = write_raster(tmp_path / "a.tif", flat())
    holed = flat(n=40)
    holed[10:20, 10:20] = -9999
    x, y = lonlat_to_xy("EPSG:32749", 112.85, -8.01)
    utm = {"crs": "EPSG:32749", "transform": from_origin(x, y, 110, 110)}
    second = write_raster(tmp_path / "b.tif", holed, **utm)
    info = stitch_tiles([first, second], tmp_path / "mosaic.tif")
    assert info.zmin == pytest.approx(500, abs=0.01)
    assert info.summit[2] == pytest.approx(500, abs=0.01)


# ------------------------------------------------------------- position of pixels
def test_tiles_on_one_grid_are_copied_exactly(tmp_path) -> None:
    """DEMNAS tiles: 0.27″ pixels, whose edges do not add up in floating point."""
    res, n = 0.27 / 3600, 3333
    rng = np.random.default_rng(2)
    parts, paths = [], []
    for k in range(2):
        z = rng.random((40, n), np.float32) * 100
        z[rng.random(z.shape) < 0.3] = np.nan
        place = from_origin(112.75 + k * 0.25, -8.0, 0.25 / n, res)
        parts.append(z)
        path = tmp_path / f"{k}.tif"
        paths.append(write_raster(path, z, transform=place, nodata=np.nan))
    info = stitch_tiles(paths[::-1], tmp_path / "mosaic.tif")
    with rasterio.open(info.path) as src:
        np.testing.assert_array_equal(src.read(1), np.hstack(parts))


@pytest.mark.parametrize("size", [512, 4096])
def test_parts_give_the_whole_mosaic(tmp_path, monkeypatch, size) -> None:
    """Parts that cross tiles, lie in a gap, or hold a second highest pixel."""
    monkeypatch.setattr("titan3d.core.dem.PART_PIXELS", size)
    z = np.random.default_rng(3).random((1100, 1400), np.float32) * 100
    z[:600, 700:] = np.nan  # no tile here
    z[600, 3] = z[520, 690] = z[1090, 1390] = 200.0
    tiles = [(slice(0, 600), slice(0, 700)), (slice(600, 1100), slice(0, 1400))]
    paths = [
        write_raster(
            tmp_path / f"{k}.tif",
            z[j, i],
            transform=from_origin(5e5 + 10 * i.start, 9e6 - 10 * j.start, 10, 10),
            crs="EPSG:32749",
        )
        for k, (j, i) in enumerate(tiles)
    ]
    info = stitch_tiles(paths, tmp_path / "mosaic.tif")
    with rasterio.open(info.path) as src:
        np.testing.assert_array_equal(src.read(1), z)
    x, y = lonlat_to_xy("EPSG:32749", *info.summit[:2])
    assert (x, y) == pytest.approx((5e5 + 6905, 9e6 - 5205), abs=0.01)
    assert info.zmin == np.nanmin(z) and info.summit[2] == 200.0
    assert info.nan_fraction == pytest.approx(600 * 700 / z.size)


def test_tiles_between_the_pixels_are_interpolated(tmp_path) -> None:
    slope = np.tile(np.arange(20, dtype=np.float32), (20, 1))
    place = from_origin(112.82 + 20.5 * RES, -8.01, RES, RES)
    shifted = write_raster(tmp_path / "b.tif", slope, transform=place)
    info = stitch_tiles(
        [write_raster(tmp_path / "a.tif", slope), shifted], tmp_path / "mosaic.tif"
    )
    with rasterio.open(info.path) as src:
        steps = src.read(1)[10, 25:35] % 1
    assert ((steps > 0.1) & (steps < 0.9)).all()


@pytest.mark.parametrize("max_cells", [512, 500, 64])
def test_preview_lies_where_the_dem_is(tmp_path, max_cells) -> None:
    """900 × 900 pixels of 5 m, as Colima: the rows do not fill the height exactly."""
    x, y = np.meshgrid(np.arange(900) * 5.0, np.arange(900) * 5.0)
    west, north = 645000.0, 2160000.0
    plane = (1000 + 0.3 * x + 0.5 * y).astype(np.float32)
    place = from_origin(west, north, 5, 5)
    tile = write_raster(tmp_path / "a.tif", plane, crs="EPSG:32613", transform=place)
    info = stitch_tiles([tile], tmp_path / "mosaic.tif")
    grid, valid = preview_grid(Path(info.path), max_cells)
    X, Y = np.meshgrid(grid.x, grid.y)
    expected = 1000 + 0.3 * (X - west - 2.5) + 0.5 * (north - 2.5 - Y)
    # The preview box is a little larger than the DEM: compare away from its edges
    edge = 2 * grid.dx
    inside = (X > west + edge) & (X < west + 4500 - edge)
    inside &= (Y < north - edge) & (Y > north - 4500 + edge)
    assert inside.mean() > 0.8
    assert valid[inside].all()
    np.testing.assert_allclose(grid.b[inside], expected[inside], atol=1.0)  # one row: 4.5 m
