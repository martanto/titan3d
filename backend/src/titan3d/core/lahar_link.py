"""Deposit of a Titan3D run on the grid of a lahar.

A lahar travels further than the flow that left the deposit, so its grid is usually
larger, and it often has other cells. The rows of all arrays run from south to north.
"""

import json
from typing import Self
from pathlib import Path
from dataclasses import replace, dataclass
from collections.abc import Sequence

import numpy as np
from rasterio.warp import reproject, transform, transform_bounds
from rasterio.enums import Resampling
from rasterio.transform import from_origin

from titan3d.core.grid import Grid
from titan3d.core.lahar import Start, Release, Channels, LaharError, start_at
from titan3d.core.params import FloatArray
from titan3d.laharz.zones import SEA_TOLERANCE, fill_holes
from titan3d.laharz.hydrology import accumulate, last_exits


MOVING_SPEED = 0.1
"""Material that is faster than this [m/s] has not come to rest."""
MOVING_SHARE = 0.01
"""Share of the volume that may still move before the user gets a warning."""
MAX_VOLUME_ERROR = 0.01
"""Largest relative change of the volume when the deposit moves to another grid."""
FOOTPRINT_DEPTH = 0.1
"""The Titan3D flow covered the cells where it was deeper than this [m]."""
UNUSED_SHARE = 0.1
"""Share of the deposit that may drain to no starting point without a warning."""
FLOW_FILE = "titan3d.npz"
"""Copy of the :class:`FlowResult` in the folder of a lahar."""


@dataclass(frozen=True)
class FlowResult:
    """What a lahar needs from a Titan3D run, on the grid of that run.

    Attributes:
        deposit: Depth at the last saved state [m]; the solids only in two-phase flow.
        h_max: Largest depth during the run [m]; solids and fluid in two-phase flow.
        dx: Cell size [m].
        x0: Easting of the south-west cell centre [m].
        y0: Northing of the south-west cell centre [m].
        crs: CRS of the grid.
        time_s: Simulated time of the last saved state [s].
        moving: Share of the deposit that is faster than :data:`MOVING_SPEED`.
        solids_only: Whether ``deposit`` leaves out the fluid of a two-phase flow.
        title: Name of the run.
        dem: Name of its DEM.
    """

    deposit: FloatArray
    h_max: FloatArray
    dx: float
    x0: float
    y0: float
    crs: str
    time_s: float
    moving: float
    solids_only: bool
    title: str
    dem: str

    @property
    def volume(self) -> float:
        """Volume of the deposit [m³]."""
        return float(self.deposit.sum(dtype=np.float64)) * self.dx**2

    def save(self, path: Path) -> None:
        """Keep a copy with the lahar, which then no longer needs the Titan3D run."""
        np.savez_compressed(path, allow_pickle=False, **vars(self))

    @classmethod
    def load(cls, path: Path) -> Self:
        """Result written by :meth:`save`."""
        with np.load(path) as z:
            return cls(**{k: z[k] if z[k].ndim else z[k].item() for k in z.files})


@dataclass(frozen=True)
class LinkedDeposit:
    """Result of a Titan3D run on the grid of a lahar.

    Attributes:
        depth: Depth of the deposit [m].
        h_max: Largest depth during the run [m].
        source_volume: Volume of the deposit on the grid of the run [m³].
        resampled_volume: The same after resampling, before the grid cuts it off [m³].
        volume: Volume inside the grid of the lahar [m³].
    """

    depth: FloatArray
    h_max: FloatArray
    source_volume: float
    resampled_volume: float
    volume: float

    @property
    def outside(self) -> float:
        """Share of the deposit that lies outside the grid of the lahar."""
        return max(0.0, 1 - self.volume / self.resampled_volume)


def read_flow(run_dir: Path) -> FlowResult:
    """Read the deposit and the largest depths of a completed Titan3D run.

    Raises:
        LaharError: If the run is not complete, or its grid has no position on the map.
    """
    try:
        last = json.loads((run_dir / "stats.json").read_text(encoding="utf-8"))
        with np.load(run_dir / "maxima.npz") as z:
            h_max = z["h_max"]
        with np.load(run_dir / "frames" / f"{len(last) - 1:04d}.npz") as z:
            phases = "solid_depth" in z
            deposit = z["solid_depth" if phases else "h"]
            speed = z["solid_speed" if phases else "speed"]
        meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
        with np.load(run_dir / "grid.npz") as z:
            crs = str(z["crs"])
            dx, x0, y0 = float(z["dx"]), float(z["x0"]), float(z["y0"])
    except FileNotFoundError as exc:
        raise LaharError(
            f"The Titan3D run has no {Path(exc.filename).name}. Only a completed run "
            "can feed a lahar."
        ) from exc
    if not crs:
        raise LaharError("The grid of the Titan3D run has no coordinate system.")
    total = float(deposit.sum(dtype=np.float64))
    moving = float(deposit[speed > MOVING_SPEED].sum(dtype=np.float64))
    return FlowResult(
        deposit=deposit,
        h_max=h_max,
        dx=dx,
        x0=x0,
        y0=y0,
        crs=crs,
        time_s=float(last[-1]["t"]),
        moving=moving / total if total > 0 else 0.0,
        solids_only=phases,
        title=meta["title"],
        dem=meta["dem"],
    )


def _resample(
    values: FloatArray, flow: FlowResult, grid: Grid, method: Resampling
) -> tuple[FloatArray, float]:
    """Values on ``grid``, and their sum on its cells without the limits of the grid."""
    out = np.zeros((grid.ny, grid.nx))
    rows, cols = np.flatnonzero(values.any(1)), np.flatnonzero(values.any(0))
    if not rows.size:
        return out, 0.0
    # Dry cells around the material: GDAL would extend the outer cells instead
    margin = 2 + int(np.ceil(grid.dx / flow.dx))
    wet = values[rows[0] : rows[-1] + 1, cols[0] : cols[-1] + 1].astype(np.float64)
    wet = np.pad(wet, margin)
    west = flow.x0 + (cols[0] - margin - 0.5) * flow.dx
    north = flow.y0 + (rows[-1] + margin + 0.5) * flow.dx
    bounds = (
        west,
        north - wet.shape[0] * flow.dx,
        west + wet.shape[1] * flow.dx,
        north,
    )
    w, s, e, n = transform_bounds(flow.crs, grid.crs, *bounds)

    # Cells of the lahar grid, continued as far as the material goes
    left, bottom = grid.bounds[:2]
    i0 = int(np.floor((w - left) / grid.dx))
    i1 = int(np.ceil((e - left) / grid.dx))
    j0 = int(np.floor((s - bottom) / grid.dx))
    j1 = int(np.ceil((n - bottom) / grid.dx))
    part = np.zeros((j1 - j0, i1 - i0))
    reproject(
        wet[::-1],
        part,
        src_transform=from_origin(west, north, flow.dx, flow.dx),
        src_crs=flow.crs,
        dst_transform=from_origin(
            left + i0 * grid.dx, bottom + j1 * grid.dx, grid.dx, grid.dx
        ),
        dst_crs=grid.crs,
        resampling=method,
    )
    part = part[::-1]
    j = slice(max(j0, 0), max(min(j1, grid.ny), 0))
    i = slice(max(i0, 0), max(min(i1, grid.nx), 0))
    if j.start < j.stop and i.start < i.stop:
        out[j, i] = part[j.start - j0 : j.stop - j0, i.start - i0 : i.stop - i0]
    return out, float(part.sum())


def link_depth(flow: FlowResult, grid: Grid) -> FloatArray:
    """Largest depth of a Titan3D run on the grid of a lahar [m]; 0 where it never was.

    Unlike :func:`link_flow`, it needs no deposit in the area, and it takes the nearest
    cell: a smooth surface would make the area that the flow covered 1 to 2% larger.
    """
    return _resample(flow.h_max, flow, grid, Resampling.nearest)[0]


def share_outside(flow: FlowResult, grid: Grid) -> float:
    """Share of the area that the Titan3D flow covered outside the grid of a lahar."""
    j, i = np.nonzero(flow.h_max > FOOTPRINT_DEPTH)
    if not j.size:
        return 0.0
    x, y = flow.x0 + i * flow.dx, flow.y0 + j * flow.dx
    if flow.crs != grid.crs:
        x, y = map(np.asarray, transform(flow.crs, grid.crs, x, y))
    west, south, east, north = grid.bounds
    inside = (x >= west) & (x <= east) & (y >= south) & (y <= north)
    return 1 - float(inside.mean())


def link_flow(flow: FlowResult, grid: Grid) -> LinkedDeposit:
    """Put the result of a Titan3D run on the grid of a lahar.

    Raises:
        LaharError: If the run left no deposit on this grid, or resampling would change
            its volume by more than :data:`MAX_VOLUME_ERROR`.
    """
    if flow.volume <= 0:
        raise LaharError("The Titan3D run left no deposit inside its own area.")
    # Bilinear gives a smooth surface in smaller cells, but it can miss part of a deposit
    # of a few cells. The average keeps all material, in steps as wide as the old cells.
    method = Resampling.average if grid.dx > flow.dx else Resampling.bilinear
    depth, total = _resample(flow.deposit, flow, grid, method)
    if abs(total * grid.dx**2 / flow.volume - 1) > MAX_VOLUME_ERROR:
        method = Resampling.average
        depth, total = _resample(flow.deposit, flow, grid, method)
    h_max, _ = _resample(flow.h_max, flow, grid, method)
    linked = LinkedDeposit(
        depth=depth,
        h_max=h_max,
        source_volume=flow.volume,
        resampled_volume=total * grid.dx**2,
        volume=float(depth.sum()) * grid.dx**2,
    )
    error = abs(linked.resampled_volume / linked.source_volume - 1)
    if error > MAX_VOLUME_ERROR:
        raise LaharError(
            f"The deposit changes its volume by {error:.1%} on cells of {grid.dx:g} m; "
            f"the limit is {MAX_VOLUME_ERROR:.0%}. Use a cell size closer to that of "
            f"the Titan3D run, {flow.dx:g} m."
        )
    if linked.volume <= 0:
        raise LaharError(
            "The deposit of the Titan3D run lies outside the area of the lahar."
        )
    return linked


def raise_terrain(grid: Grid, linked: LinkedDeposit) -> Grid:
    """The terrain with the deposit on it, in the 32 bits of the DEM."""
    raised = (grid.b + linked.depth).astype(np.float32).astype(np.float64)
    return replace(grid, b=raised)


def deposit_starts(
    grid: Grid,
    channels: Channels,
    linked: LinkedDeposit,
    *,
    min_deposit: float = 0.0,
    sea: float = 0.0,
) -> list[Start]:
    """Points where streams leave the Titan3D flow for the last time.

    Each point has the deposit that drains through it. A stream that meets the flow
    again further down counts there only, so no deposit counts twice. Points with less
    than ``min_deposit`` [m³] are left out; the others are numbered from north to south.
    """
    flow = channels.drainage.flow
    footprint = fill_holes(np.ascontiguousarray(linked.h_max[::-1] > FOOTPRINT_DEPTH))
    upstream = accumulate(flow, linked.depth[::-1]) * grid.dx**2
    exits = last_exits(flow, channels.stream, footprint)
    exits &= (upstream > 0) & (upstream >= min_deposit)
    exits &= channels.dem > sea + SEA_TOLERANCE
    return [
        start_at(grid, channels, str(k), r, c, deposit_m3=float(upstream[r, c]))
        for k, (r, c) in enumerate(np.argwhere(exits).tolist(), 1)
    ]


def deposit_releases(
    starts: Sequence[Start],
    fractions: Sequence[float],
    bulking: float,
    min_volume: float,
) -> list[Release]:
    """Lahars that take each fraction of the deposit along; the smallest are left out."""
    return [
        Release(start, volume, fraction)
        for start in starts
        for fraction in fractions
        if (volume := (start.deposit_m3 or 0.0) * fraction * bulking) > 0
        and volume >= min_volume * (1 - 1e-9)
    ]


def link_warnings(
    flow: FlowResult, linked: LinkedDeposit, starts: Sequence[Start] | None = None
) -> list[str]:
    """What a reader must know before using the deposit, and the points if there are any."""
    out = []
    if flow.moving > MOVING_SHARE:
        out.append(
            f"The Titan3D flow had not stopped: at {flow.time_s:g} s, "
            f"{flow.moving:.0%} of its volume was faster than {MOVING_SPEED:g} m/s. "
            "Its last state is not yet a deposit. Use a run with a longer simulated "
            "time, or with a stopping rule."
        )
    if linked.outside > MAX_VOLUME_ERROR:
        out.append(
            f"{linked.outside:.0%} of the deposit lies outside the area of the lahar "
            "and does not count. Use a larger area."
        )
    used = sum(s.deposit_m3 or 0.0 for s in starts or [])
    if starts and (unused := 1 - used / linked.volume) > UNUSED_SHARE:
        out.append(
            f"{unused:.0%} of the deposit drains to no starting point: it lies on slopes "
            "or small streams that join a larger one further down, or it leaves the area."
        )
    return out
