"""Energy cone, starting points and inundated cells, after LaharZ.

A flow of volume V fills cross-sections of its channel up to ``c1 V^(2/3)`` and stops
once it covers ``c2 V^(2/3)`` in plan. The result is an area only: LaharZ gives no
depth, speed or arrival time.
"""

from typing import Literal, NamedTuple

import numpy as np
from numba import njit

from titan3d.laharz.hydrology import COL_STEP, ROW_STEP


FlowType = Literal["lahar", "debris", "pyroclastic"]
Diagonal = Literal["corrected", "laharz"]
Stop = Literal["area", "edge", "sea"]

# c1 (cross-section) and c2 (planimetric area) of LaharZ 2.1.4
COEFFICIENTS: dict[FlowType, tuple[float, float]] = {
    "lahar": (0.05, 200.0),
    "debris": (0.1, 20.0),
    "pyroclastic": (0.05, 35.0),
}
SEA_TOLERANCE = 0.001  # m; ground this close to sea level counts as sea

_STOPS: tuple[Stop, ...] = ("area", "edge", "sea")
_AREA, _EDGE, _SEA, _LOOP = 0, 1, 2, 3

# Lines across the channel: north-south, west-east and the two diagonals, as steps in
# row and column from the back to the front.
LINES = np.array([[1, 0], [0, 1], [-1, 1], [1, 1]])
# The line that runs along the channel, by direction code modulo 4 (0 is west or east).
# LaharZ has its two diagonals swapped, so there a diagonal channel leaves out the line
# across the valley and fills the one along it.
_ALONG = {"corrected": np.array([1, 2, 0, 3]), "laharz": np.array([1, 3, 0, 2])}
# The line across the valley, by direction code modulo 4.
ACROSS = np.array([0, 3, 1, 2])
# On a diagonal step the flow also fills from the cell beside it.
_BESIDE_ROW = np.array([0, -1, 0, 0, 0, 1, 0, 0, 0])
_BESIDE_COL = np.array([0, 0, 0, -1, 0, 0, 0, 1, 0])


class EnergyCone(NamedTuple):
    zone: np.ndarray  # proximal hazard zone, holes filled
    edge: np.ndarray  # its outline, where channels leave the cone


class Section(NamedTuple):
    """How a lahar filled one line across its channel."""

    level: float  # height of the surface [m]
    area: float  # of the cross-section [m2]
    back: int  # cells filled behind the channel cell, against the step of LINES
    ahead: int  # cells filled in front of it
    cut: bool  # the terrain ended first


class Inundation(NamedTuple):
    cells: np.ndarray  # flat indices of the inundated cells, in the order they filled
    area: float  # planimetric area [m2]
    area_limit: float  # c2 V^(2/3) [m2]
    section_limit: float  # c1 V^(2/3) [m2]
    length: float  # along the channel [m]
    stop: Stop  # "area" is a complete flow; "edge" left the terrain too early
    cut_sections: int  # cross-sections that met the edge of the terrain
    steps: int  # cells of the channel that it filled from
    sections: dict[int, Section]  # by index in LINES, at the watched cell only

    @property
    def complete(self) -> bool:
        return self.stop != "edge" and self.cut_sections == 0

    def mask(self, shape: tuple[int, int]) -> np.ndarray:
        out = np.zeros(shape, bool)
        out.ravel()[self.cells] = True
        return out


@njit(cache=True, nogil=True)
def fill_holes(mask: np.ndarray) -> np.ndarray:
    """Cells that cannot reach the border through False cells, side by side."""
    ny, nx = mask.shape
    outside = np.zeros(mask.shape, np.bool_)
    stack = np.empty(mask.size, np.int32)
    size = 0
    for r in range(ny):
        for c in range(nx):
            border = r == 0 or c == 0 or r == ny - 1 or c == nx - 1
            if border and not mask[r, c]:
                outside[r, c] = True
                stack[size] = r * nx + c
                size += 1
    while size > 0:
        size -= 1
        r, c = stack[size] // nx, stack[size] % nx
        for i, j in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
            if 0 <= i < ny and 0 <= j < nx and not mask[i, j] and not outside[i, j]:
                outside[i, j] = True
                stack[size] = i * nx + j
                size += 1
    return ~outside


@njit(cache=True, nogil=True)
def _outline(raw: np.ndarray, zone: np.ndarray, gap: np.ndarray) -> np.ndarray:
    """Cone cells beside the outside, but not at the border or beside a gap."""
    ny, nx = zone.shape
    edge = np.zeros(zone.shape, np.bool_)
    for r in range(1, ny - 1):
        for c in range(1, nx - 1):
            if not raw[r, c]:
                continue
            inside = (
                zone[r - 1, c] and zone[r + 1, c] and zone[r, c - 1] and zone[r, c + 1]
            )
            edge[r, c] = not inside and not gap[r - 1 : r + 2, c - 1 : c + 2].any()
    return edge


@njit(cache=True, nogil=True)
def _fill_section(
    dem: np.ndarray,
    row: int,
    col: int,
    line: int,
    width: float,
    section_limit: float,
    area_limit: float,
    cell_area: float,
    sea: float,
    step: float,
    wet: np.ndarray,
    cells: np.ndarray,
    count: int,
    area: float,
) -> tuple[int, float, float, float, int, int, bool]:
    """Raise the level in one line until its cross-section is full.

    Returns the new ``count`` and ``area``, then the level, the cross-section, the cells
    filled to the front and to the back, and whether the terrain ended first.
    """
    ny, nx = dem.shape
    level = dem[row, col] + step
    span, section = width, width * step
    ahead, back = 0, 0  # cells filled to either side
    outside = False
    while section <= section_limit and area <= area_limit:
        blocked = True
        for side in range(2):
            if section > section_limit:
                break
            n = -(back + 1) if side else ahead + 1
            i, j = row + n * LINES[line, 0], col + n * LINES[line, 1]
            if not (0 <= i < ny and 0 <= j < nx) or np.isnan(dem[i, j]):
                outside = True
            elif sea < dem[i, j] < level:
                back += side
                ahead += 1 - side
                span += width
                section += width * (level - dem[i, j])
                if not wet[i, j]:
                    wet[i, j] = True
                    cells[count] = i * nx + j
                    count += 1
                    area += cell_area
                blocked = False
        if outside:
            break
        if blocked and section <= section_limit:
            level += step
            section += span * step
    return count, area, level, section, ahead, back, outside


@njit(cache=True, nogil=True)
def _inundate(
    dem: np.ndarray,
    flow: np.ndarray,
    row: int,
    col: int,
    section_limit: float,
    area_limit: float,
    dx: float,
    sea: float,
    step: float,
    along: np.ndarray,
    diagonal_width: float,
    wet: np.ndarray,
    cells: np.ndarray,
    watch: int,
    seen: np.ndarray,
) -> tuple[int, float, float, int, int, int]:
    """Fill ``cells``; ``wet`` must be all False and is left so.

    ``seen`` gets the sections of cell number ``watch`` of the channel, a row per line.
    """
    ny, nx = dem.shape
    cell_area = dx * dx
    count, area, length, cut, steps = 0, 0.0, 0.0, 0, 0
    r, c = row, col
    while True:
        if r < 0 or c < 0 or r >= ny or c >= nx or np.isnan(dem[r, c]):
            stop = _EDGE
            break
        if area > area_limit:
            stop = _AREA
            break
        if dem[r, c] <= sea:
            stop = _SEA
            break
        code = flow[r, c]
        if code == 0:
            stop = _EDGE
            break
        steps += 1
        if steps > dem.size:
            stop = _LOOP
            break

        for beside in range(1 + code % 2):
            pr = r + beside * _BESIDE_ROW[code]
            pc = c + beside * _BESIDE_COL[code]
            if beside and not (
                0 <= pr < ny and 0 <= pc < nx and dem[pr, pc] > sea
            ):  # false for a gap (NaN)
                continue
            if not wet[pr, pc]:
                wet[pr, pc] = True
                cells[count] = pr * nx + pc
                count += 1
                area += cell_area
            for line in range(4):
                if line == along[code % 4]:
                    continue
                count, area, level, section, ahead, back, outside = _fill_section(
                    dem,
                    pr,
                    pc,
                    line,
                    dx if line < 2 else diagonal_width,
                    section_limit,
                    area_limit,
                    cell_area,
                    sea,
                    step,
                    wet,
                    cells,
                    count,
                    area,
                )
                cut += outside
                if steps - 1 == watch and not beside:
                    seen[line, 0], seen[line, 1], seen[line, 2] = 1, level, section
                    seen[line, 3], seen[line, 4], seen[line, 5] = back, ahead, outside
        r += ROW_STEP[code]
        c += COL_STEP[code]
        length += dx * (np.sqrt(2.0) if code % 2 == 1 else 1.0)
    for k in range(count):
        wet[cells[k] // nx, cells[k] % nx] = False
    return count, area, length, stop, cut, steps


@njit(cache=True, nogil=True)
def _follow(flow: np.ndarray, row: int, col: int, out: np.ndarray) -> None:
    for k in range(out.size):
        out[k] = row * flow.shape[1] + col
        code = flow[row, col]
        row += ROW_STEP[code]
        col += COL_STEP[code]


def follow(flow: np.ndarray, start: tuple[int, int], steps: int) -> np.ndarray:
    """Flat indices of the first ``steps`` cells of a channel, as ``inundate`` counts."""
    out = np.empty(steps, np.int32)
    _follow(flow, *start, out)
    return out


def highest_point(
    dem: np.ndarray, row: int, col: int, max_cells: int
) -> tuple[int, int]:
    """The highest cell in a square around a point, as LaharZ finds the apex."""
    top, left = max(row - max_cells, 0), max(col - max_cells, 0)
    box = dem[top : row + max_cells + 1, left : col + max_cells + 1]
    if box.size == 0 or np.isnan(box).all():
        raise ValueError("No terrain around this point")
    r, c = np.unravel_index(np.nanargmax(box), box.shape)
    return int(r) + top, int(c) + left


def energy_cone(
    terrain: np.ndarray,
    apex: tuple[int, int],
    dx: float,
    hl: float = 0.2,
    extra_height: float = 0.0,
) -> EnergyCone:
    """Ground below a cone that falls from above the apex with slope H/L.

    LaharZ uses the filled terrain here when it makes the streams itself.
    """
    ny, nx = terrain.shape
    height = terrain[apex] + extra_height
    if np.isnan(height):
        raise ValueError("The apex is in a gap of the terrain")
    y = ((np.arange(ny) - apex[0]) * dx) ** 2
    x = ((np.arange(nx) - apex[1]) * dx) ** 2
    with np.errstate(divide="ignore", invalid="ignore"):
        raw = (height - terrain) / (y[:, None] + x) ** 0.5 > hl  # False in gaps
    raw[apex] = True
    zone = fill_holes(raw)
    return EnergyCone(zone, _outline(raw, zone, np.isnan(terrain)))


def starting_points(
    terrain: np.ndarray, edge: np.ndarray, stream: np.ndarray, sea: float = 0.0
) -> list[tuple[int, int]]:
    """Cells where streams cross the edge of the energy cone, from north to south."""
    ny, nx = terrain.shape
    alone = stream & ~edge  # stream cells off the edge, and the reverse
    bare = edge & ~stream
    points: dict[tuple[int, int], None] = {}  # LaharZ can list a point twice
    for r, c in np.argwhere(edge):
        if not terrain[r, c] > sea + SEA_TOLERANCE:
            continue
        if stream[r, c]:
            points[int(r), int(c)] = None
        elif c + 1 < nx:
            # Two diagonal lines can cross between cells, without sharing one.
            for i, point in ((r + 1, (r + 1, c)), (r - 1, (r, c + 1))):
                if 0 <= i < ny and alone[i, c] and alone[r, c + 1] and bare[i, c + 1]:
                    points[int(point[0]), int(point[1])] = None
                    break
    return list(points)


def inundate(
    dem: np.ndarray,
    flow: np.ndarray,
    start: tuple[int, int],
    volume: float,
    coefficients: tuple[float, float],
    dx: float,
    *,
    sea: float = 0.0,
    diagonal: Diagonal = "corrected",
    level_step: float = 1.0,
    scratch: np.ndarray | None = None,
    watch: int = -1,
) -> Inundation:
    """Cells that a flow of ``volume`` [m3] from ``start`` covers.

    ``dem`` is the unfilled terrain and ``flow`` the directions of the filled one.
    ``diagonal`` sets the cross-sections of diagonal channels: ``corrected`` puts them
    across the valley and counts diagonal cells as sqrt(2) wide; ``laharz`` marks the
    same cells as LaharZ 2.1.4, which does neither. ``scratch``, a boolean array of
    zeros, saves memory when many flows run on one terrain. ``watch`` is the number of
    a cell along the channel, from 0, whose ``sections`` the result will have.
    """
    if diagonal not in _ALONG:
        raise ValueError(f"Unknown diagonal cross-sections: {diagonal}")
    if not (volume > 0 and level_step > 0 and dx > 0 and min(coefficients) > 0):
        raise ValueError("Volume, coefficients, level step and cell size must be > 0")
    if dem.shape != flow.shape:
        raise ValueError("The terrain and the flow directions differ in shape")
    if not (0 <= start[0] < dem.shape[0] and 0 <= start[1] < dem.shape[1]):
        raise ValueError("The starting point is outside the terrain")
    section_limit = coefficients[0] * volume ** (2 / 3)
    area_limit = coefficients[1] * volume ** (2 / 3)
    if scratch is None:
        scratch = np.zeros(dem.shape, bool)
    # The area is checked before each step, so a few cells can come on top.
    cells = np.empty(min(dem.size, int(area_limit / dx**2) + 16), np.int32)
    seen = np.zeros((4, 6))
    count, area, length, stop, cut, steps = _inundate(
        np.ascontiguousarray(dem, np.float64),
        np.ascontiguousarray(flow, np.uint8),
        *start,
        section_limit,
        area_limit,
        float(dx),
        sea + SEA_TOLERANCE,
        float(level_step),
        _ALONG[diagonal],
        dx * 2**0.5 if diagonal == "corrected" else float(dx),
        scratch,
        cells,
        watch,
        seen,
    )
    if stop == _LOOP:
        raise ValueError("The flow directions run in a circle")
    return Inundation(
        cells[:count].copy(),
        area,
        area_limit,
        section_limit,
        length,
        _STOPS[stop],
        cut,
        steps,
        {
            line: Section(float(level), float(section), int(back), int(ahead), cut > 0)
            for line, (used, level, section, back, ahead, cut) in enumerate(seen)
            if used
        },
    )
