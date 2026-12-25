"""Cross-sections of the valley at a place on a lahar's channel.

LaharZ fills three lines at every cell of the channel. A finished run keeps the channel
of every starting point, so the same kernel can follow it again and report how far each
volume filled one cell's lines: the plot and the zones cannot disagree.
"""

from typing import Any, NamedTuple
from pathlib import Path
from collections.abc import Sequence

import numpy as np

from titan3d.core.grid import Grid
from titan3d.core.lahar import Flow, Channels, LaharError
from titan3d.laharz.zones import LINES, ACROSS, Section, Diagonal, follow, inundate


CHANNEL_FILE = "channels.npz"
LINE_NAMES = (
    "north-south",
    "west-east",
    "southwest-northeast",
    "northwest-southeast",
)
"""The lines of :data:`LINES`, each from its left to its right end in the plot."""
SECTION_NOTE = (
    "The level is the one that LaharZ uses to find the width of the zone. It is not a "
    "forecast of the flow depth."
)
NO_CHANNELS = (
    "This lahar was calculated before titan3d kept the channels. Run it again to see "
    "its cross-sections."
)
MARGIN_M = 100.0
"""Ground shown beside the filled part of a line, at most [m]."""
WALL = 1.5
"""A line ends where the ground is this many times the level's height above the level,
so that a high valley wall does not flatten the rest of the plot."""


class Channel(NamedTuple):
    """Way of the lahars from one starting point, as far as the longest of them went."""

    cells: np.ndarray  # flat grid indices
    codes: np.ndarray  # direction of the water at each of them

    def distance(self, dx: float) -> np.ndarray:
        """Distance of each cell along the channel from the starting point [m]."""
        steps = np.where(self.codes % 2 == 1, 2**0.5, 1.0) * dx
        return np.concatenate([[0.0], np.cumsum(steps[:-1])])


def save_channels(
    run_dir: Path, grid: Grid, channels: Channels, flows: Sequence[Flow]
) -> None:
    """Keep what :func:`cross_section` needs: the channels and the exact volumes."""
    longest: dict[str, Flow] = {}
    for f in flows:
        if (
            f.start.name not in longest
            or f.zone.steps > longest[f.start.name].zone.steps
        ):
            longest[f.start.name] = f
    names = list(longest)
    ways = []
    for f in longest.values():
        j, i = f.start.cell
        way = follow(channels.drainage.flow, (grid.ny - 1 - j, i), f.zone.steps)
        ways.append(way)
    way = np.concatenate(ways)
    row, col = np.divmod(way, grid.nx)
    np.savez_compressed(
        run_dir / CHANNEL_FILE,
        allow_pickle=False,
        cells=((grid.ny - 1 - row) * grid.nx + col).astype(np.int32),
        codes=channels.drainage.flow[row, col],
        ends=np.cumsum([w.size for w in ways]),
        way=np.array([names.index(f.start.name) for f in flows]),
        volumes=np.array([f.volume for f in flows]),
    )


class Channelled(NamedTuple):
    """What :func:`save_channels` kept; ``way`` and ``volumes`` have a value per flow."""

    channels: list[Channel]
    way: np.ndarray  # index in channels
    volumes: np.ndarray  # [m3]


def load_channels(run_dir: Path) -> Channelled:
    """Channels of a finished run.

    Raises:
        LaharError: If an earlier version, which did not keep them, wrote the run.
    """
    path = run_dir / CHANNEL_FILE
    if not path.exists():
        raise LaharError(NO_CHANNELS)
    with np.load(path) as z:
        cuts = z["ends"][:-1]
        parts = zip(np.split(z["cells"], cuts), np.split(z["codes"], cuts), strict=True)
        return Channelled([Channel(*p) for p in parts], z["way"], z["volumes"])


def nearest_place(
    grid: Grid, channels: Sequence[Channel], x: float, y: float
) -> tuple[int, int]:
    """Channel and position on it that lie closest to a place.

    Where channels have joined, it is the one whose starting point is nearest upstream:
    more of its lahars come this far.
    """
    best = (np.inf, np.inf, 0, 0)
    for k, channel in enumerate(channels):
        row, col = np.divmod(channel.cells, grid.nx)
        away = np.hypot(grid.x[col] - x, grid.y[row] - y)
        at = int(away.argmin())
        along = float(channel.distance(grid.dx)[at])
        best = min(best, (float(away[at]), along, k, at))
    return best[2], best[3]


def _window(grid: Grid, cells: np.ndarray) -> tuple[slice, slice]:
    """Rows and columns of ``cells`` with a margin that no lahar on them can see past."""
    row, col = np.divmod(cells, grid.nx)
    return (
        slice(max(int(row.min()) - 2, 0), min(int(row.max()) + 3, grid.ny)),
        slice(max(int(col.min()) - 2, 0), min(int(col.max()) + 3, grid.nx)),
    )


def cross_section(
    grid: Grid,
    channel: Channel,
    at: int,
    volumes: Sequence[float],
    covered: np.ndarray,
    coefficients: tuple[float, float],
    *,
    sea: float = 0.0,
    diagonal: Diagonal = "corrected",
    level_step: float = 1.0,
) -> list[dict[str, Any]]:
    """The lines that LaharZ fills at cell ``at`` of a channel, and how far.

    The line across the valley comes first; with ``laharz`` diagonals it is missing where
    the channel runs diagonally. ``covered`` holds the cells of all these
    lahars: following them again needs only the terrain around those.

    Each line has the ground from its left to its right end and one entry of ``levels``
    per volume. Its ``status`` is ``filled``, ``edge`` (the terrain ended first), ``area``
    (the lahar had covered all its area here) or ``before`` (it ended upstream).
    """
    rows, cols = _window(grid, np.concatenate([covered, channel.cells]))
    dem = np.ascontiguousarray(grid.b[rows, cols][::-1], np.float64)
    ny, nx = dem.shape
    row, col = np.divmod(channel.cells, grid.nx)
    row, col = ny - 1 - (row - rows.start), col - cols.start
    flow = np.zeros(dem.shape, np.uint8)
    flow[row, col] = channel.codes
    scratch = np.zeros(dem.shape, bool)
    fills = []
    for volume in volumes:
        zone = inundate(
            dem,
            flow,
            (int(row[0]), int(col[0])),
            volume,
            coefficients,
            grid.dx,
            sea=sea,
            diagonal=diagonal,
            level_step=level_step,
            scratch=scratch,
            watch=at,
        )
        fills.append((zone.section_limit, zone.sections))

    code = int(channel.codes[at]) % 4
    across = int(ACROSS[code])
    j0, i0 = divmod(int(channel.cells[at]), grid.nx)
    out = []
    for line in sorted(range(4), key=lambda n: n != across):
        sections = [(limit, s.get(line)) for limit, s in fills]
        if all(s is None for _, s in sections):
            continue  # it runs along the channel
        down, right = int(LINES[line][0]), int(LINES[line][1])
        spacing = grid.dx * (2**0.5 if down and right else 1.0)
        filled = [s for _, s in sections if s is not None]
        n = _shown(grid, (j0, i0), (down, right), filled, spacing)
        j, i = j0 - n * down, i0 + n * right  # rows of the grid run to the north
        ground = grid.b[j, i]
        out.append(
            {
                "name": LINE_NAMES[line],
                "across": line == across,
                "spacing_m": round(spacing, 3),
                "ends": [[float(grid.x[i[k]]), float(grid.y[j[k]])] for k in (0, -1)],
                "distance_m": np.round(n * spacing, 2).tolist(),
                "elevation_m": [
                    None if np.isnan(z) else round(float(z), 2) for z in ground
                ],
                "levels": [_level(s, limit, spacing) for limit, s in sections],
            }
        )
    return out


def _shown(
    grid: Grid,
    cell: tuple[int, int],
    step: tuple[int, int],
    filled: Sequence[Section],
    spacing: float,
) -> np.ndarray:
    """Positions on a line, counted from the channel, that are worth showing."""
    (j0, i0), (down, right) = cell, step
    top = max(s.level for s in filled)
    wall = top + WALL * (top - float(grid.b[j0, i0]))
    ends = []
    for sign, reach in (
        (-1, max(s.back for s in filled)),
        (1, max(s.ahead for s in filled)),
    ):
        end = 0
        for n in range(1, reach + 2 + int(np.ceil(MARGIN_M / spacing))):
            j, i = j0 - sign * n * down, i0 + sign * n * right
            if not (0 <= j < grid.ny and 0 <= i < grid.nx):
                break
            end = n
            if n > reach + 1 and grid.b[j, i] > wall:
                break
        ends.append(sign * end)
    return np.arange(ends[0], ends[1] + 1)


def _level(section: Any, limit: float, spacing: float) -> dict[str, Any]:
    if section is None:
        return {
            "status": "before",
            "level_m": None,
            "from_m": None,
            "to_m": None,
            "width_m": None,
            "area_m2": None,
            "limit_m2": round(limit, 1),
        }
    if section.cut:
        status = "edge"
    else:
        status = "filled" if section.area > limit else "area"
    return {
        "status": status,
        "level_m": round(section.level, 2),
        "from_m": round(-(section.back + 0.5) * spacing, 2),
        "to_m": round((section.ahead + 0.5) * spacing, 2),
        "width_m": round((section.back + section.ahead + 1) * spacing, 2),
        "area_m2": round(section.area, 1),
        "limit_m2": round(limit, 1),
    }
