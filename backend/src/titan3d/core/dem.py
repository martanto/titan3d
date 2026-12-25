"""DEM handling: inspect and stitch GeoTIFF tiles, cut a computational domain.

* Tiles without a CRS are assumed to be EPSG:4326 when their bounds are valid
  longitude/latitude (DEMNAS tiles ship this way); otherwise they are rejected.
* Tiles in different CRSs are warped to the CRS of the first tile.
* Domains are reprojected to the local UTM zone of the vent (square metre cells),
  rows flipped so ``j`` increases northward.
"""

import math
import hashlib
from typing import Any
from pathlib import Path
from dataclasses import asdict, replace, dataclass
from collections.abc import Iterator, Sequence

import numpy as np
import rasterio
from rasterio import CRS
from rasterio.vrt import WarpedVRT
from rasterio.fill import fillnodata
from rasterio.warp import transform as warp_transform, transform_bounds
from rasterio.enums import Resampling
from rasterio.merge import merge
from rasterio.windows import Window, bounds as window_bounds
from rasterio.transform import from_origin

from titan3d.core.grid import Grid, level_count
from titan3d.core.params import ClassArray
from titan3d.core.curvature import ReferenceTerrain, reference_bed_geometry


ASSUMED_CRS = "EPSG:4326"
MAX_NAN_FRACTION = 0.005
"""Largest fraction of nodata cells a domain may contain before it is rejected."""
MAX_MOSAIC_PIXELS = 1_000_000_000
"""Largest mosaic that is stitched (about 4 GB as float32)."""
ELEVATION_RANGE = (-1000.0, 9000.0)
"""Values outside [m] mark missing data (-9999, -32767, 32767) that was not declared."""
ALIGNMENT_TOLERANCE = 0.01
"""Tiles whose edges are this close [pixels] to one pixel grid are copied unchanged."""

PART_PIXELS = 2048
"""Side of the parts in which tiles are joined; a whole number of 512-pixel blocks."""

MAX_CLASS = 100
"""Largest material map code; ESA WorldCover uses codes up to 100."""
TRANSFORM_TOLERANCE = 1e-3
"""Largest position error [pixels] when a material map is sampled; GDAL rejects 0."""


class DemError(ValueError):
    """Raised for unusable DEM input or domains outside DEM coverage."""


@dataclass(frozen=True)
class TileInfo:
    """Metadata of one input tile.

    Attributes:
        path: File path.
        crs: CRS authority string used for the tile.
        crs_assumed: Whether the CRS was missing and assumed to be EPSG:4326.
        bounds: ``(west, south, east, north)`` in the tile CRS.
        res: Pixel size ``(x, y)`` in CRS units.
        shape: ``(rows, cols)``.
        dtype: Band data type.
        nodata: Declared nodata value.
    """

    path: str
    crs: str
    crs_assumed: bool
    bounds: tuple[float, float, float, float]
    res: tuple[float, float]
    shape: tuple[int, int]
    dtype: str
    nodata: float | None


@dataclass(frozen=True)
class MosaicInfo:
    """Metadata of a stitched mosaic.

    Attributes:
        path: Mosaic GeoTIFF path.
        crs: CRS authority string.
        bounds: ``(west, south, east, north)`` in the mosaic CRS.
        bounds_lonlat: Bounds in EPSG:4326.
        res: Pixel size ``(x, y)`` in CRS units.
        res_m: Approximate pixel size in metres.
        shape: ``(rows, cols)``.
        nan_fraction: Fraction of nodata pixels.
        summit: ``(lon, lat, elevation)`` of the highest pixel.
        zmin: Lowest valid elevation [m].
        sha256: Hash of the mosaic file.
        tiles: Number of input tiles.
        crs_assumed: Whether any tile's CRS was assumed.
    """

    path: str
    crs: str
    bounds: tuple[float, float, float, float]
    bounds_lonlat: tuple[float, float, float, float]
    res: tuple[float, float]
    res_m: float
    shape: tuple[int, int]
    nan_fraction: float
    summit: tuple[float, float, float]
    zmin: float
    sha256: str
    tiles: int
    crs_assumed: bool

    def to_dict(self) -> dict[str, Any]:
        """Plain dict for JSON."""
        return asdict(self)


def _looks_geographic(b: tuple[float, float, float, float]) -> bool:
    w, s, e, n = b
    return -180.0 <= w < e <= 180.0 and -90.0 <= s < n <= 90.0


def _check_raster(src: Any, name: str) -> None:
    """Reject files that are not one band of numbers on a north-up map grid."""
    if src.count != 1:
        raise DemError(f"{name}: has {src.count} bands; it must have exactly one.")
    if np.dtype(src.dtypes[0]).kind not in "iuf":
        raise DemError(f"{name}: band type {src.dtypes[0]} is not a plain number.")
    t = src.transform
    if t.is_identity:
        raise DemError(f"{name}: no map position; export it as a GeoTIFF.")
    if t.b or t.d or t.a <= 0 or t.e >= 0:
        raise DemError(f"{name}: rotated or flipped; export it with north at the top.")


def _undeclared_nodata(src: Any) -> float | None:
    """Impossible value of a file without declared nodata, for the reprojection."""
    low, high = math.inf, -math.inf
    for _, window in src.block_windows(1):
        a = src.read(1, window=window, masked=True).compressed()
        a = a[np.isfinite(a)]
        if a.size:
            low, high = min(low, float(a.min())), max(high, float(a.max()))
    if low < ELEVATION_RANGE[0]:
        return low
    return high if high > ELEVATION_RANGE[1] else None


def _copy_first_valid(
    merged: np.ndarray, new: Any, merged_mask: np.ndarray, new_mask: Any, **_: Any
) -> None:
    """merge() method "first" that also skips undeclared nodata."""
    data = np.ma.getdata(new)
    usable = (data >= ELEVATION_RANGE[0]) & (data <= ELEVATION_RANGE[1])
    np.copyto(merged, data, where=merged_mask & ~new_mask & usable, casting="unsafe")


def inspect_tiles(paths: Sequence[Path]) -> list[TileInfo]:
    """Validate tiles and resolve their CRS.

    Args:
        paths: GeoTIFF files.

    Returns:
        One :class:`TileInfo` per file.

    Raises:
        DemError: If a file is unreadable, multi-band, non-numeric, or has no CRS
            and non-geographic bounds.
    """
    if not paths:
        raise DemError("No DEM files given.")
    infos = []
    for p in paths:
        try:
            with rasterio.open(p, driver="GTiff") as src:
                _check_raster(src, Path(p).name)
                dtype = src.dtypes[0]
                sb = src.bounds
                b = (float(sb.left), float(sb.bottom), float(sb.right), float(sb.top))
                assumed = src.crs is None
                if assumed and not _looks_geographic(b):
                    raise DemError(
                        f"{Path(p).name}: CRS missing and bounds {b} are not "
                        "longitude/latitude; add a CRS to the file."
                    )
                crs = ASSUMED_CRS if assumed else src.crs.to_string()
                infos.append(
                    TileInfo(
                        path=str(p),
                        crs=crs,
                        crs_assumed=assumed,
                        bounds=b,
                        res=(float(src.res[0]), float(src.res[1])),
                        shape=(src.height, src.width),
                        dtype=dtype,
                        nodata=None if src.nodata is None else float(src.nodata),
                    )
                )
        except rasterio.errors.RasterioIOError as exc:
            raise DemError(f"{Path(p).name}: not a readable GeoTIFF.") from exc
    return infos


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _approx_res_m(crs: CRS, res: tuple[float, float], lat: float) -> float:
    if crs.is_geographic:
        return float(res[0] * 111_320.0 * math.cos(math.radians(lat)))
    return float(res[0])


def _on_one_grid(datasets: Sequence[Any]) -> bool:
    """Whether the pixels of all tiles, in one CRS, lie on the grid that merge() makes."""
    xres, yres = datasets[0].res
    west = min(d.bounds.left for d in datasets)
    north = max(d.bounds.top for d in datasets)
    for d in datasets:
        b = d.bounds
        left, right = (b.left - west) / xres, (b.right - west) / xres
        top, bottom = (north - b.top) / yres, (north - b.bottom) / yres
        if (
            round(right) - round(left) != d.width
            or round(bottom) - round(top) != d.height
        ):
            return False
        if any(
            abs(v - round(v)) > ALIGNMENT_TOLERANCE for v in (left, right, top, bottom)
        ):
            return False
    return True


def _mosaic_frame(datasets: Sequence[Any]) -> tuple[int, int, Any]:
    """Rows, columns and transform of the mosaic, as merge() sets them.

    Raises:
        DemError: If the common bounding box of the tiles is too large.
    """
    xres, yres = datasets[0].res  # merge() uses the first dataset's resolution
    bounds = [d.bounds for d in datasets]
    west, north = min(b.left for b in bounds), max(b.top for b in bounds)
    cols = round((max(b.right for b in bounds) - west) / xres)
    rows = round((north - min(b.bottom for b in bounds)) / yres)
    if rows * cols > MAX_MOSAIC_PIXELS:
        raise DemError(
            f"The stitched DEM would be {cols:,} × {rows:,} pixels "
            f"({rows * cols * 4 / 1e9:,.0f} GB). The tiles are probably too far "
            "apart: upload each area as a separate DEM."
        )
    return rows, cols, from_origin(west, north, xres, yres)


def _merged_parts(
    datasets: Sequence[Any], rows: int, cols: int, transform: Any
) -> Iterator[tuple[Window, np.ndarray]]:
    """The mosaic in parts, which need less memory than the whole.

    Tiles that must be interpolated come as one part: the parts would not fit exactly.
    """
    aligned = _on_one_grid(datasets)
    size = PART_PIXELS if aligned else max(rows, cols)
    for j in range(0, rows, size):
        for i in range(0, cols, size):
            window = Window.from_slices(
                (j, min(j + size, rows)), (i, min(i + size, cols))
            )
            part, _ = merge(
                datasets,
                bounds=window_bounds(window, transform) if aligned else None,
                nodata=np.nan,
                dtype="float32",
                # Interpolating pixels that already fit would move the edge of the nodata
                resampling=Resampling.nearest if aligned else Resampling.bilinear,
                method=_copy_first_valid,
            )
            yield window, part[0]


def stitch_tiles(paths: Sequence[Path], out_path: Path) -> MosaicInfo:
    """Merge tiles into one float32 GeoTIFF with NaN nodata.

    Args:
        paths: Input GeoTIFF tiles.
        out_path: Output mosaic path (deflate-compressed, tiled).

    Returns:
        Mosaic metadata, including the highest point and a file hash.

    Raises:
        DemError: If a tile is invalid, or the mosaic would exceed
            :data:`MAX_MOSAIC_PIXELS`.
    """
    infos = inspect_tiles(paths)
    target = CRS.from_string(infos[0].crs)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    srcs = [rasterio.open(i.path, driver="GTiff") for i in infos]
    datasets: list[Any] = []
    try:
        for info, src in zip(infos, srcs, strict=True):
            if CRS.from_string(info.crs) == target:
                datasets.append(src)  # same CRS (or both assumed): merge directly
                continue
            datasets.append(
                WarpedVRT(
                    src,
                    src_crs=CRS.from_string(info.crs),
                    crs=target,
                    resampling=Resampling.bilinear,
                    src_nodata=(
                        _undeclared_nodata(src) if info.nodata is None else info.nodata
                    ),
                    nodata=np.nan,
                    dtype="float32",
                )
            )
        rows, cols, transform = _mosaic_frame(datasets)
        valid, zmin, top, summit = 0, math.inf, -math.inf, (0, 0)
        with rasterio.open(
            out_path,
            "w",
            driver="GTiff",
            height=rows,
            width=cols,
            count=1,
            dtype="float32",
            crs=target,
            transform=transform,
            nodata=np.nan,
            compress="deflate",
            predictor=3,
            tiled=True,
            blockxsize=512,
            blockysize=512,
            BIGTIFF="IF_SAFER",
            NUM_THREADS="ALL_CPUS",
        ) as dst:
            for window, part in _merged_parts(datasets, rows, cols, transform):
                dst.write(part, 1, window=window)
                if np.isnan(part).all():
                    continue
                valid += int(np.count_nonzero(~np.isnan(part)))
                zmin = min(zmin, float(np.nanmin(part)))
                r, c = divmod(int(np.nanargmax(part)), part.shape[1])
                z, at = float(part[r, c]), (r + window.row_off, c + window.col_off)
                # Of equally high pixels, take the first from the north-west
                if z > top or (z == top and at < summit):
                    top, summit = z, at
    except rasterio.errors.RasterioIOError as exc:
        out_path.unlink(missing_ok=True)  # it holds the parts before the damaged one
        raise DemError("A tile is damaged or incomplete; export it again.") from exc
    finally:
        for d in datasets:
            if isinstance(d, WarpedVRT):
                d.close()
        for s in srcs:
            s.close()

    if not valid:
        raise DemError("The stitched DEM contains no valid elevations.")
    sx, sy = rasterio.transform.xy(transform, *summit)
    bounds = rasterio.transform.array_bounds(rows, cols, transform)
    w, s, e, n = bounds[0], bounds[1], bounds[2], bounds[3]
    bounds_ll = transform_bounds(target, ASSUMED_CRS, w, s, e, n)
    lon, lat = warp_transform(target, ASSUMED_CRS, [sx], [sy])
    res = (abs(transform.a), abs(transform.e))
    return MosaicInfo(
        path=str(out_path),
        crs=target.to_string(),
        bounds=(w, s, e, n),
        bounds_lonlat=(
            float(bounds_ll[0]),
            float(bounds_ll[1]),
            float(bounds_ll[2]),
            float(bounds_ll[3]),
        ),
        res=res,
        res_m=_approx_res_m(target, res, (bounds_ll[1] + bounds_ll[3]) / 2),
        shape=(rows, cols),
        nan_fraction=1.0 - valid / (rows * cols),
        summit=(float(lon[0]), float(lat[0]), top),
        zmin=zmin,
        sha256=_sha256(out_path),
        tiles=len(infos),
        crs_assumed=any(i.crs_assumed for i in infos),
    )


def utm_crs_for(lon: float, lat: float) -> str:
    """EPSG code of the UTM zone containing a point (e.g. ``EPSG:32749``)."""
    zone = int((lon + 180.0) // 6.0) % 60 + 1
    return f"EPSG:{(32700 if lat < 0 else 32600) + zone}"


def lonlat_to_xy(crs: str, lon: float, lat: float) -> tuple[float, float]:
    """Project a longitude/latitude to ``crs``."""
    xs, ys = warp_transform(ASSUMED_CRS, crs, [lon], [lat])
    return float(xs[0]), float(ys[0])


def xy_to_lonlat(crs: str, x: float, y: float) -> tuple[float, float]:
    """Unproject a point in ``crs`` to longitude/latitude."""
    lons, lats = warp_transform(crs, ASSUMED_CRS, [x], [y])
    return float(lons[0]), float(lats[0])


def _mosaic_crs(src: rasterio.DatasetReader) -> CRS:
    return src.crs if src.crs is not None else CRS.from_string(ASSUMED_CRS)


def native_resolution(mosaic: Path) -> float:
    """Pixel size of a DEM in metres, rounded to centimetres."""
    with rasterio.open(mosaic) as src:
        crs = _mosaic_crs(src)
        _, south, _, north = transform_bounds(crs, ASSUMED_CRS, *src.bounds)
        res = (float(src.res[0]), float(src.res[1]))
    return round(_approx_res_m(crs, res, (south + north) / 2), 2)


def _warp(
    mosaic: Path, dst_crs: str, west: float, north: float, dx: float, nx: int, ny: int
) -> np.ndarray:
    with rasterio.open(mosaic) as src:
        with WarpedVRT(
            src,
            src_crs=_mosaic_crs(src),
            crs=dst_crs,
            transform=from_origin(west, north, dx, dx),
            width=nx,
            height=ny,
            resampling=Resampling.bilinear,
            src_nodata=np.nan if src.nodata is None else src.nodata,
            nodata=np.nan,
            dtype="float32",
        ) as vrt:
            return vrt.read(1)


def _reference_geometry_from_raster(
    src, grid: Grid, levels: int
) -> ReferenceTerrain | None:
    """Read native pixels covering the domain and its derivative stencil halo."""
    transform = src.transform
    resolution = float(transform.a)
    if (
        resolution <= 0
        or transform.e >= 0
        or transform.b != 0
        or transform.d != 0
        or not np.isclose(resolution, -transform.e, rtol=1e-9)
        or min(src.width, src.height) < 3
    ):
        return None
    west, south, east, north = grid.bounds
    # Two derivative stencils and bilinear interpolation require a halo.
    i0 = max(0, math.floor((west - transform.c) / resolution) - 4)
    i1 = min(src.width, math.ceil((east - transform.c) / resolution) + 4)
    j0 = max(0, math.floor((transform.f - north) / resolution) - 4)
    j1 = min(src.height, math.ceil((transform.f - south) / resolution) + 4)
    if min(i1 - i0, j1 - j0) < 3:
        return None
    window = Window.from_slices((j0, j1), (i0, i1))
    native = src.read(1, window=window, masked=True).astype(np.float32).filled(np.nan)
    valid = np.isfinite(native)
    if not valid.any():
        return None
    if not valid.all():
        native = fillnodata(native, mask=valid.astype(np.uint8), max_search_distance=50)
        native = np.where(
            np.isfinite(native), native, np.min(native[np.isfinite(native)])
        )
    origin = src.window_transform(window)

    def at_level(lev: int) -> ReferenceTerrain:
        size = 2**lev
        # Cells that cross the grid's edge are never used; keep their count.
        x, y = (
            start + (np.arange(-(-count // size)) * size + (size - 1) / 2) * grid.dx
            for start, count in ((grid.x0, grid.nx), (grid.y0, grid.ny))
        )
        return reference_bed_geometry(native, origin.c, origin.f, resolution, x, y)

    return replace(
        at_level(0), coarser=tuple(at_level(lev) for lev in range(1, levels + 1))
    )


def load_reference_terrain(
    mosaic: Path, grid: Grid, levels: int = 0
) -> ReferenceTerrain | None:
    """Sample original native-resolution projected GIS slopes and curvature.

    The official projected square Colima raster is used directly. Other
    source CRSs are projected once at their native resolution before the
    derivative stencil, independently of the computational mesh spacing.
    ``levels`` adds the centres of cells 2, 4, … ``2**levels`` times as wide.
    """
    if grid.crs is None:
        return None
    with rasterio.open(mosaic) as src:
        if _mosaic_crs(src) == CRS.from_string(grid.crs):
            terrain = _reference_geometry_from_raster(src, grid, levels)
            if terrain is not None:
                return terrain
        with WarpedVRT(
            src,
            src_crs=_mosaic_crs(src),
            crs=grid.crs,
            resampling=Resampling.bilinear,
            src_nodata=np.nan if src.nodata is None else src.nodata,
            nodata=np.nan,
            dtype="float32",
        ) as projected:
            return _reference_geometry_from_raster(projected, grid, levels)


def load_domain(
    mosaic: Path,
    center_lonlat: tuple[float, float],
    extents_km: tuple[float, float, float, float],
    dx: float,
    max_nan_fraction: float = MAX_NAN_FRACTION,
    *,
    reference_terrain: bool = False,
    adaptive: bool = False,
) -> Grid:
    """Cut and reproject a computational domain from a mosaic.

    Args:
        mosaic: Stitched DEM.
        center_lonlat: Domain anchor (usually the vent) ``(lon, lat)``.
        extents_km: Distances from the anchor ``(west, east, south, north)`` [km].
        dx: Cell size [m].
        max_nan_fraction: Reject domains with more nodata than this.
        reference_terrain: Prepare the native GIS geometry for the reference-scale model.
        adaptive: Prepare that geometry for the adaptive mesh's larger cells too.

    Returns:
        A north-up :class:`Grid` in the local UTM zone.

    Raises:
        DemError: If the domain leaves the DEM coverage.
    """
    if dx <= 0:
        raise DemError("Cell size must be positive.")
    lon, lat = center_lonlat
    crs = utm_crs_for(lon, lat)
    xc, yc = lonlat_to_xy(crs, lon, lat)
    w_km, e_km, s_km, n_km = extents_km
    nx = max(int(round((w_km + e_km) * 1000.0 / dx)), 8)
    ny = max(int(round((s_km + n_km) * 1000.0 / dx)), 8)
    west = round((xc - w_km * 1000.0) / dx) * dx
    south = round((yc - s_km * 1000.0) / dx) * dx
    north = south + ny * dx
    arr = _warp(mosaic, crs, west, north, dx, nx, ny)
    nan = np.isnan(arr)
    frac = float(nan.mean())
    if frac > max_nan_fraction:
        rows, cols = np.nonzero(nan)
        where = []
        if cols.min() < nx * 0.1:
            where.append("west")
        if cols.max() > nx * 0.9:
            where.append("east")
        if rows.min() < ny * 0.1:
            where.append("north")
        if rows.max() > ny * 0.9:
            where.append("south")
        side = ", ".join(where) or "interior"
        raise DemError(
            f"{frac:.1%} of the domain has no elevation data ({side} side). "
            "Shrink the extents or use a DEM that covers the area."
        )
    if frac > 0:
        arr = fillnodata(arr, mask=(~nan).astype(np.uint8), max_search_distance=50)
        arr = np.where(np.isnan(arr), np.nanmin(arr), arr)
    grid = Grid(
        b=np.ascontiguousarray(arr[::-1].astype(np.float64)),
        dx=float(dx),
        x0=west + dx / 2,
        y0=south + dx / 2,
        crs=crs,
    )
    if reference_terrain:
        levels = level_count(grid.ny, grid.nx) if adaptive else 0
        grid.reference_terrain = load_reference_terrain(mosaic, grid, levels)
    return grid


@dataclass(frozen=True)
class MaterialInfo:
    """Material map of a DEM.

    Attributes:
        shares: Fraction of the DEM's valid pixels with each code that occurs.
        unclassified: Fraction of them without a class.
        sha256: Hash of the prepared raster.
    """

    shares: dict[int, float]
    unclassified: float
    sha256: str


def prepare_material(raster: Path, mosaic: Path, out_path: Path) -> MaterialInfo:
    """Put an uploaded material map on the pixels of its DEM.

    Every pixel takes the code of the source pixel that contains its centre, so no
    new codes appear. Pixels without data become 0, "no class".

    Raises:
        DemError: If the raster is not one band of whole numbers from 0 to
            ``MAX_CLASS``, has no usable CRS, or does not overlap the DEM.
    """
    counts = np.zeros(MAX_CLASS + 1, dtype=np.int64)
    with rasterio.open(raster, driver="GTiff") as src, rasterio.open(mosaic) as dem:
        _check_raster(src, "The material map")
        b = src.bounds
        if src.crs is None and not _looks_geographic(
            (b.left, b.bottom, b.right, b.top)
        ):
            raise DemError("The material map has no CRS; add one to the file.")
        nodata = 0 if src.nodata is None else src.nodata
        profile = {
            "driver": "GTiff",
            "height": dem.height,
            "width": dem.width,
            "count": 1,
            "dtype": "uint8",
            "crs": _mosaic_crs(dem),
            "transform": dem.transform,
            "nodata": 0,
            "compress": "deflate",
            "tiled": True,
            "blockxsize": 512,
            "blockysize": 512,
            "BIGTIFF": "IF_SAFER",
        }
        with (
            WarpedVRT(
                src,
                src_crs=_mosaic_crs(src),
                crs=_mosaic_crs(dem),
                transform=dem.transform,
                width=dem.width,
                height=dem.height,
                resampling=Resampling.nearest,
                src_nodata=nodata,
                nodata=nodata,
                tolerance=TRANSFORM_TOLERANCE,
            ) as vrt,
            rasterio.open(out_path, "w", **profile) as dst,
        ):
            for _, window in dst.block_windows(1):
                codes = vrt.read(1, window=window)
                missing = codes == nodata
                if np.issubdtype(codes.dtype, np.floating):
                    missing |= np.isnan(codes)
                codes = np.where(missing, 0, codes)
                if (
                    np.any(codes < 0)
                    or np.any(codes > MAX_CLASS)
                    or np.any(codes != np.floor(codes))
                ):
                    raise DemError(
                        f"Material map codes must be whole numbers from 1 to {MAX_CLASS}; use 0 or no-data where there is no class."
                    )
                codes = codes.astype(np.uint8)
                dst.write(codes, 1, window=window)
                bed = dem.read(1, window=window, masked=True)
                valid = ~np.ma.getmaskarray(bed) & np.isfinite(bed.data)
                counts += np.bincount(codes[valid], minlength=counts.size)
    if not counts[1:].any():
        raise DemError("The material map has no classes inside the DEM.")
    shares = counts / counts.sum()
    return MaterialInfo(
        shares={int(c): float(shares[c]) for c in np.flatnonzero(counts) if c},
        unclassified=float(shares[0]),
        sha256=_sha256(out_path),
    )


def load_surface_classes(
    material: Path, grid: Grid, levels: int = 0
) -> tuple[ClassArray, ...]:
    """Codes at the grid's cell centres, as Titan2D samples its material map.

    ``levels`` adds the centres of cells 2, 4, … ``2**levels`` times as wide.
    """
    out = []
    west, _, _, north = grid.bounds
    with rasterio.open(material) as src:
        for lev in range(levels + 1):
            size = 2**lev
            ny, nx = -(-grid.ny // size), -(-grid.nx // size)
            dx = grid.dx * size
            south = north - grid.ny * grid.dx
            with WarpedVRT(
                src,
                src_crs=_mosaic_crs(src),
                crs=grid.crs,
                transform=from_origin(west, south + ny * dx, dx, dx),
                width=nx,
                height=ny,
                resampling=Resampling.nearest,
                src_nodata=0,
                nodata=0,
                tolerance=TRANSFORM_TOLERANCE,
            ) as vrt:
                out.append(np.ascontiguousarray(vrt.read(1)[::-1]))
    return tuple(out)


def preview_grid(mosaic: Path, max_cells: int = 512) -> tuple[Grid, np.ndarray]:
    """Whole-mosaic grid in the UTM zone of its centre, for terrain previews.

    Returns:
        ``(grid, valid)`` where ``valid`` marks cells with data (row order as grid).
    """
    with rasterio.open(mosaic) as src:
        bll = transform_bounds(_mosaic_crs(src), ASSUMED_CRS, *src.bounds)
    lon, lat = (bll[0] + bll[2]) / 2, (bll[1] + bll[3]) / 2
    crs = utm_crs_for(lon, lat)
    w, s, e, n = transform_bounds(ASSUMED_CRS, crs, *bll)
    dx = max(e - w, n - s) / max_cells
    nx, ny = max(int((e - w) / dx), 2), max(int((n - s) / dx), 2)
    arr = _warp(mosaic, crs, w, n, dx, nx, ny)[::-1]
    valid = ~np.isnan(arr)
    return Grid(
        b=arr.astype(np.float64),
        dx=dx,
        x0=w + dx / 2,
        y0=n - (ny - 0.5) * dx,  # rows count from the northern edge
        crs=crs,
    ), valid
