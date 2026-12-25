"""Lahar zones on a computational grid: channels, starting points and flows.

Connects :mod:`titan3d.laharz`, whose row 0 lies in the north, to :class:`Grid`, whose
row 0 lies in the south. Everything that this module returns uses the rows of the grid.
"""

from dataclasses import dataclass
from collections.abc import Callable, Sequence

import numpy as np

from titan3d.core.dem import DemError
from titan3d.core.grid import Grid
from titan3d.laharz.zones import (
    SEA_TOLERANCE,
    Diagonal,
    Inundation,
    inundate,
    energy_cone,
    highest_point,
    starting_points,
)
from titan3d.core.scenario import RunCancelled
from titan3d.laharz.hydrology import (
    Drainage,
    FlowDirections,
    streams,
    drainage,
    nearest_stream,
)


MAX_STARTS = 500
"""Largest number of starting points of one run."""


class LaharError(ValueError):
    """Raised when the settings give no usable lahar."""


@dataclass(frozen=True)
class Channels:
    """Where the water of a terrain goes. Rows run from north to south, as in laharz."""

    dem: np.ndarray
    drainage: Drainage
    stream: np.ndarray


@dataclass(frozen=True)
class Start:
    """A starting point.

    Attributes:
        name: Name on the map and in the exports.
        cell: Row and column in the grid.
        elevation: Height of the terrain [m].
        upstream_km2: Area that drains through the point.
        on_stream: Whether the point lies on a stream.
        moved_m: Distance from the place that the user gave [m].
    """

    name: str
    cell: tuple[int, int]
    elevation: float
    upstream_km2: float
    on_stream: bool
    moved_m: float = 0.0


@dataclass(frozen=True)
class Cone:
    """Energy cone: its proximal hazard zone, apex and starting points."""

    zone: np.ndarray
    apex: tuple[int, int]
    starts: list[Start]

    @property
    def cut_off(self) -> bool:
        """Whether the zone meets the edge of the grid."""
        z = self.zone
        return bool(z[0].any() or z[-1].any() or z[:, 0].any() or z[:, -1].any())


@dataclass(frozen=True)
class Flow:
    """One volume released from one starting point; its cells are grid indices."""

    start: Start
    volume: float
    zone: Inundation


def find_channels(
    grid: Grid, threshold: int = 1000, method: FlowDirections = "laharz"
) -> Channels:
    """Fill the terrain and find its streams."""
    dem = np.ascontiguousarray(grid.b[::-1], np.float64)
    water = drainage(dem, method)
    return Channels(dem, water, streams(water.upstream, threshold))


def _start(
    grid: Grid,
    channels: Channels,
    name: str,
    row: int,
    col: int,
    moved_m: float = 0.0,
) -> Start:
    return Start(
        name=name,
        cell=(grid.ny - 1 - row, col),
        elevation=float(channels.dem[row, col]),
        upstream_km2=float(channels.drainage.upstream[row, col]) * grid.dx**2 / 1e6,
        on_stream=bool(channels.stream[row, col]),
        moved_m=moved_m,
    )


def cone_starts(
    grid: Grid,
    channels: Channels,
    apex: tuple[float, float],
    *,
    search_radius: float = 0.0,
    extra_height: float = 0.0,
    hl: float = 0.2,
    sea: float = 0.0,
) -> Cone:
    """Energy cone from ``apex`` ``(x, y)`` and the points where streams leave it.

    The points are numbered from north to south.
    """
    j, i = grid.index_of(*apex)
    row, col = highest_point(
        channels.dem, grid.ny - 1 - j, i, int(search_radius / grid.dx)
    )
    filled = channels.drainage.filled
    cone = energy_cone(filled, (row, col), grid.dx, hl, extra_height)
    cells = [
        cell
        for cell in starting_points(filled, cone.edge, channels.stream, sea)
        if channels.drainage.flow[cell] and channels.dem[cell] > sea + SEA_TOLERANCE
    ]
    return Cone(
        cone.zone[::-1],
        (grid.ny - 1 - row, col),
        [_start(grid, channels, str(k), *cell) for k, cell in enumerate(cells, 1)],
    )


def place_start(
    grid: Grid,
    channels: Channels,
    name: str,
    point: tuple[float, float],
    *,
    snap_distance: float = 0.0,
    sea: float = 0.0,
) -> Start:
    """Starting point at ``(x, y)``, moved to the nearest stream if one is close enough.

    Raises:
        DemError: If a flow cannot start there.
    """
    j, i = grid.index_of(*point)
    row, col = grid.ny - 1 - j, i
    near = nearest_stream(channels.stream, row, col, snap_distance / grid.dx)
    r, c = near or (row, col)
    if channels.dem[r, c] <= sea + SEA_TOLERANCE:
        raise DemError(f"Starting point {name!r} lies in the sea.")
    if not channels.drainage.flow[r, c]:
        raise DemError(f"Starting point {name!r} lies on the edge of the area.")
    moved = float(np.hypot(r - row, c - col)) * grid.dx
    return _start(grid, channels, name, r, c, moved)


def starts_problem(starts: Sequence[Start]) -> str | None:
    """Why lahars cannot run from these points, and what to change."""
    if not starts:
        return (
            "No stream leaves the energy cone inside this area. Use a larger area, "
            "a steeper cone (higher H/L) or a lower stream threshold, or set the "
            "starting points yourself."
        )
    if len(starts) > MAX_STARTS:
        return (
            f"{len(starts)} streams leave the energy cone; the limit is {MAX_STARTS}. "
            "Use a higher stream threshold, or set the starting points yourself."
        )
    return None


def run_flows(
    grid: Grid,
    channels: Channels,
    starts: Sequence[Start],
    volumes: Sequence[float],
    coefficients: tuple[float, float],
    *,
    sea: float = 0.0,
    diagonal: Diagonal = "corrected",
    level_step: float = 1.0,
    on_flow: Callable[[int, int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> list[Flow]:
    """Inundation zone of every volume from every starting point.

    ``on_flow`` receives the numbers of finished and of all flows.

    Raises:
        LaharError: Without starting points, or with more than :data:`MAX_STARTS`.
        RunCancelled: When ``should_cancel`` says so.
    """
    if problem := starts_problem(starts):
        raise LaharError(problem)
    ny, nx = grid.ny, grid.nx
    scratch = np.zeros((ny, nx), bool)
    flows: list[Flow] = []
    for start in starts:
        for volume in volumes:
            if should_cancel is not None and should_cancel():
                raise RunCancelled("cancelled")
            zone = inundate(
                channels.dem,
                channels.drainage.flow,
                (ny - 1 - start.cell[0], start.cell[1]),
                volume,
                coefficients,
                grid.dx,
                sea=sea,
                diagonal=diagonal,
                level_step=level_step,
                scratch=scratch,
            )
            row, col = np.divmod(zone.cells, nx)
            cells = ((ny - 1 - row) * nx + col).astype(np.int32)
            flows.append(Flow(start, volume, zone._replace(cells=cells)))
            if on_flow is not None:
                on_flow(len(flows), len(starts) * len(volumes))
    return flows


def smallest_volume(
    flows: Sequence[Flow], volumes: Sequence[float], shape: tuple[int, int]
) -> np.ndarray:
    """Smallest volume [m³] that covers each cell; 0 where none does."""
    out = np.zeros(shape)
    for volume in sorted(volumes, reverse=True):
        for flow in flows:
            if flow.volume == volume:
                out.ravel()[flow.zone.cells] = volume
    return out
