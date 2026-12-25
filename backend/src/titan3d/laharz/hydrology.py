"""Streams from a DEM: filling, D8 flow directions, upstream cells.

LaharZ leaves this step to RichDEM (Barnes, 2016). The kernels here follow the same
published methods: priority-flood filling with small gradients (Barnes et al., 2014)
and D8 (O'Callaghan and Mark, 1984).
"""

from typing import Any, Literal, NamedTuple

import numpy as np
from numba import njit


FlowDirections = Literal["laharz", "steepest"]

# The kernels release Python's lock, so a server can answer while it calculates.

# Codes as in LaharZ: 1 NE, 2 N, 3 NW, 4 W, 5 SW, 6 S, 7 SE, 8 E; 0 has no way down.
ROW_STEP = np.array([0, -1, -1, -1, 0, 1, 1, 1, 0])
COL_STEP = np.array([0, 1, 0, -1, -1, -1, 0, 1, 1])
# RichDEM looks west first, then clockwise. The order decides between equal neighbours.
_ORDER = np.array([4, 3, 2, 1, 8, 7, 6, 5])
# A cell that waits in the heap, with its own height: looking the height up in the
# terrain takes most of the time. 32-bit numbers hold any grid that fits in memory.
_WAITING = np.dtype([("z", np.float64), ("rank", np.int32), ("cell", np.int32)])


class Drainage(NamedTuple):
    filled: np.ndarray  # terrain without pits [m], NaN in gaps
    flow: np.ndarray  # direction code of each cell
    upstream: np.ndarray  # cells that drain through each cell, itself included


@njit(cache=True, nogil=True)
def _before(z: float, rank: int, other: Any) -> bool:
    """Lower cells first; equal cells in the order they came, as in RichDEM."""
    return z < other.z or (z == other.z and rank < other.rank)


@njit(cache=True, nogil=True)
def _push(heap: np.ndarray, size: int, z: float, rank: int, cell: int) -> int:
    """Add a cell to a heap that has room for it; returns the new size."""
    k = size
    while k > 0:
        parent = (k - 1) // 2
        if not _before(z, rank, heap[parent]):
            break
        heap[k] = heap[parent]
        k = parent
    heap[k].z, heap[k].rank, heap[k].cell = z, rank, cell
    return size + 1


@njit(cache=True, nogil=True)
def _pop(heap: np.ndarray, size: int) -> int:
    """Close the gap after the top was taken; returns the new size."""
    size -= 1
    z, rank, cell = heap[size].z, heap[size].rank, heap[size].cell
    k = 0
    while True:
        child = 2 * k + 1
        if child >= size:
            break
        right = child + 1
        if right < size and _before(heap[right].z, heap[right].rank, heap[child]):
            child = right
        if not _before(heap[child].z, heap[child].rank, heap[size]):
            break
        heap[k] = heap[child]
        k = child
    heap[k].z, heap[k].rank, heap[k].cell = z, rank, cell
    return size


@njit(cache=True, nogil=True)
def _with_room(heap: np.ndarray, size: int) -> np.ndarray:
    """The heap, or a larger copy when a cell and its neighbours may not fit."""
    if size + 8 <= heap.size:
        return heap
    larger = np.empty(2 * heap.size, heap.dtype)
    larger[:size] = heap[:size]
    return larger


@njit(cache=True, nogil=True)
def _fill(dem: np.ndarray, heap: np.ndarray) -> np.ndarray:
    ny, nx = dem.shape
    filled = dem.copy()
    z = filled.ravel()
    closed = np.zeros(dem.size, np.bool_)
    pit = np.empty(dem.size, np.int32)
    size = first = last = count = 0

    # Water leaves the terrain at its border and at the edge of gaps.
    for r in range(ny):
        for c in range(nx):
            k = r * nx + c
            if np.isnan(z[k]):
                closed[k] = True
                continue
            outlet = r == 0 or c == 0 or r == ny - 1 or c == nx - 1
            if not outlet:
                for code in range(1, 9):
                    outlet |= np.isnan(dem[r + ROW_STEP[code], c + COL_STEP[code]])
            if outlet:
                closed[k] = True
                heap = _with_room(heap, size)
                size = _push(heap, size, z[k], count, k)
                count += 1

    while size > 0 or first < last:
        if first < last and not (size > 0 and heap[0].z == z[pit[first]]):
            k = int(pit[first])
            first += 1
        else:
            k = int(heap[0].cell)
            size = _pop(heap, size)
        heap = _with_room(heap, size)
        r, c = k // nx, k % nx
        above = np.nextafter(z[k], np.inf)
        for code in _ORDER:
            i, j = r + ROW_STEP[code], c + COL_STEP[code]
            if i < 0 or j < 0 or i >= ny or j >= nx:
                continue
            n = i * nx + j
            if closed[n]:
                continue
            closed[n] = True
            if z[n] <= above:
                z[n] = above
                pit[last] = n
                last += 1
            else:
                size = _push(heap, size, z[n], count, n)
                count += 1
    return filled


@njit(cache=True, nogil=True)
def _directions(filled: np.ndarray, steepest: bool) -> np.ndarray:
    ny, nx = filled.shape
    flow = np.zeros(filled.shape, np.uint8)
    for r in range(1, ny - 1):
        for c in range(1, nx - 1):
            here = filled[r, c]
            best = 0.0
            for code in _ORDER:
                drop = here - filled[r + ROW_STEP[code], c + COL_STEP[code]]
                if steepest and code % 2 == 1:
                    drop /= np.sqrt(2.0)
                if drop > best:  # never true beside or in a gap (NaN)
                    best = drop
                    flow[r, c] = code
    return flow


@njit(cache=True, nogil=True)
def _accumulate(flow: np.ndarray, weights: np.ndarray) -> np.ndarray:
    ny, nx = flow.shape
    codes = flow.ravel()
    step = ROW_STEP * nx + COL_STEP
    total = weights.copy().ravel()
    waiting = np.zeros(flow.size, np.uint8)  # neighbours that still have to arrive
    for k in range(flow.size):
        if codes[k]:
            waiting[k + step[codes[k]]] += 1
    for start in range(flow.size):
        k = start
        # Follow the water down until a cell that waits for another neighbour.
        while waiting[k] == 0:
            waiting[k] = 255  # done
            if codes[k] == 0:
                break
            below = k + step[codes[k]]
            total[below] += total[k]
            waiting[below] -= 1
            k = below
    return total.reshape(ny, nx)


@njit(cache=True, nogil=True)
def last_exits(flow: np.ndarray, stream: np.ndarray, inside: np.ndarray) -> np.ndarray:
    """Stream cells of ``inside`` below which the water never meets it again.

    The catchments of these cells do not overlap.
    """
    codes, within = flow.ravel(), inside.ravel()
    step = ROW_STEP * flow.shape[1] + COL_STEP
    out = np.zeros(flow.shape, np.bool_)
    for r in range(flow.shape[0]):
        for c in range(flow.shape[1]):
            k = r * flow.shape[1] + c
            if not (within[k] and stream[r, c]) or codes[k] == 0:
                continue
            k += step[codes[k]]
            while not within[k] and codes[k]:
                k += step[codes[k]]
            out[r, c] = not within[k]
    return out


def fill(dem: np.ndarray) -> np.ndarray:
    """Raise pits until every cell drains, with the smallest possible gradient."""
    # The heap grows when it must: on Semeru it holds at most 0.3% of the cells.
    return _fill(np.ascontiguousarray(dem, np.float64), np.empty(4096, _WAITING))


def flow_directions(
    filled: np.ndarray, method: FlowDirections = "laharz"
) -> np.ndarray:
    """D8 direction code of each cell of a filled terrain.

    ``laharz`` drains to the lowest neighbour, as RichDEM does for LaharZ; ``steepest``
    to the steepest slope, for which a diagonal neighbour is sqrt(2) further away.
    Border cells have no direction.
    """
    if method not in ("laharz", "steepest"):
        raise ValueError(f"Unknown flow direction method: {method}")
    return _directions(np.ascontiguousarray(filled, np.float64), method == "steepest")


def accumulate(flow: np.ndarray, weights: np.ndarray | None = None) -> np.ndarray:
    """Sum of the weights (cells, by default) upstream of each cell, itself included."""
    if weights is None:
        weights = np.ones(flow.shape)
    elif weights.shape != flow.shape:
        raise ValueError("The weights and the flow directions differ in shape")
    return _accumulate(
        np.ascontiguousarray(flow, np.uint8), np.ascontiguousarray(weights, np.float64)
    )


def drainage(dem: np.ndarray, method: FlowDirections = "laharz") -> Drainage:
    """Fill a DEM and find where its water goes."""
    filled = fill(dem)
    flow = flow_directions(filled, method)
    upstream = accumulate(flow)
    upstream[np.isnan(filled)] = 0.0
    return Drainage(filled, flow, upstream)


def streams(upstream: np.ndarray, threshold: float = 1000.0) -> np.ndarray:
    """Stream cells: those with more than ``threshold`` cells upstream."""
    return upstream > threshold


def nearest_stream(
    stream: np.ndarray, row: int, col: int, max_cells: float
) -> tuple[int, int] | None:
    """The stream cell nearest to a point, or None beyond ``max_cells``."""
    reach = int(max_cells)
    top, left = max(row - reach, 0), max(col - reach, 0)
    rows, cols = np.nonzero(stream[top : row + reach + 1, left : col + reach + 1])
    if rows.size == 0:
        return None
    distance = np.hypot(rows + top - row, cols + left - col)
    k = int(distance.argmin())
    if distance[k] > max_cells:
        return None
    return int(rows[k]) + top, int(cols[k]) + left
