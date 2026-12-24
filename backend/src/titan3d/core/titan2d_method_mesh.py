"""Titan2D's multilevel adaptive mesh as a quadtree over the uniform grid.

Level 0 is the grid's own spacing; a cell of level ``l`` covers ``2**l`` cells per
side. Neighbours differ by at most one level. The refinement rules follow
Titan2D 4.2.0 (``hadpt.C``, ``unrefine.C`` and ``elements_properties.C``).
"""

import numpy as np
from numba import njit, prange

from titan3d.core.grid import level_count
from titan3d.core.params import FloatArray


# Pyramid entries that are not a cell's index.
SPLIT, COVERED = -1, -2
# Upstream's flags: what the next adaptation may do with a cell.
FREE, NEW_FATHER, NEW_SON, BUFFER = 1, 2, 3, 4
REGRID_EVERY = 5
BUFFER_LAYERS = 5
# Depth contours that get a refined band, in units of the dry depth.
CONTOURS = np.array([1.0, 5.0, 15.0, 40.0])
SEED_CONTOURS = np.array([1.0, 40.0])
WEST, EAST, SOUTH, NORTH = 0, 1, 2, 3


@njit(cache=True, inline="always")
def _at(cell, off, dims, lev, j, i):
    return cell[off[lev] + j * dims[lev, 1] + i]


@njit(cache=True)
def _neighbours(cell, off, dims, lev, j, i, side):
    """The one or two cells across a side; -1 beyond the grid's edge.

    With two, the first is the one upstream meets first, going anticlockwise.
    """
    j += (side == NORTH) - (side == SOUTH)
    i += (side == EAST) - (side == WEST)
    if j < 0 or i < 0 or j >= dims[lev, 0] or i >= dims[lev, 1]:
        return -1, -1
    v = _at(cell, off, dims, lev, j, i)
    while v == COVERED:
        lev, j, i = lev + 1, j // 2, i // 2
        v = _at(cell, off, dims, lev, j, i)
    if v >= 0:
        return v, v
    lev, j, i = lev - 1, 2 * j, 2 * i
    if side == WEST:
        ends = (j + 1, i + 1), (j, i + 1)
    elif side == EAST:
        ends = (j, i), (j + 1, i)
    elif side == SOUTH:
        ends = (j + 1, i), (j + 1, i + 1)
    else:
        ends = (j, i + 1), (j, i)
    found = [-1, -1]
    for n in range(2):
        jj, ii = ends[n]
        if jj < dims[lev, 0] and ii < dims[lev, 1]:
            found[n] = _at(cell, off, dims, lev, jj, ii)
    if found[0] < 0:
        found[0] = found[1]
    if found[1] < 0:
        found[1] = found[0]
    return found[0], found[1]


@njit(cache=True, parallel=True)
def _find_neighbours(n, cell, off, dims, pos, nb):
    for a in prange(n):
        for side in range(4):
            nb[a, side, 0], nb[a, side, 1] = _neighbours(
                cell, off, dims, pos[a, 0], pos[a, 1], pos[a, 2], side
            )


@njit(cache=True)
def _split(a, n, cell, off, dims, pos, flag, values, rate):
    """Replace a cell by its four children, which copy its state."""
    lev, j, i = pos[a, 0], pos[a, 1], pos[a, 2]
    cell[off[lev] + j * dims[lev, 1] + i] = SPLIT
    for c in range(4):
        b = a if c == 0 else n + c - 1
        jj, ii = 2 * j + c // 2, 2 * i + c % 2
        cell[off[lev - 1] + jj * dims[lev - 1, 1] + ii] = b
        pos[b, 0], pos[b, 1], pos[b, 2] = lev - 1, jj, ii
        flag[b] = NEW_SON
        rate[b] = 0.0
        values[:, b] = values[:, a]
    return n + 3


@njit(cache=True)
def _refine(n, marked, cell, off, dims, pos, nb, flag, values, rate):
    """Split marked cells together with the coarser neighbours that this requires.

    As upstream, a cell stays whole when such a neighbour is itself a new child or
    in the buffer.
    """
    chosen = np.zeros(n, dtype=np.bool_)
    for m in range(n):
        if not marked[m] or pos[m, 0] == 0:
            continue
        group = [m]
        allowed = True
        k = 0
        while k < len(group) and allowed:
            a = group[k]
            for side in range(4):
                b = nb[a, side, 0]
                if b < 0 or pos[b, 0] <= pos[a, 0] or b in group:
                    continue
                if flag[b] >= NEW_SON:
                    allowed = False
                    break
                group.append(b)
            k += 1
        if allowed:
            for a in group:
                chosen[a] = True
    for m in range(len(chosen)):
        if chosen[m]:
            n = _split(m, n, cell, off, dims, pos, flag, values, rate)
    return n


@njit(cache=True)
def _coarsen(n, base, cell, off, dims, pos, nb, flag, values, rate):
    """Merge every four free siblings without finer neighbours into their mean."""
    parents = []
    for a in range(n):
        lev, j, i = pos[a, 0], pos[a, 1], pos[a, 2]
        if flag[a] != FREE or j % 2 or i % 2 or lev + 1 >= len(dims):
            continue
        siblings = [a, -1, -1, -1]
        ok = True
        for c in range(4):
            jj, ii = j + c // 2, i + c % 2
            if jj >= dims[lev, 0] or ii >= dims[lev, 1]:
                ok = False
                break
            b = _at(cell, off, dims, lev, jj, ii)
            if b < 0 or flag[b] != FREE:
                ok = False
                break
            for side in range(4):
                for t in range(2):
                    if nb[b, side, t] < 0:
                        # Upstream keeps cells on the grid's edge small.
                        ok = ok and lev <= base
                    elif pos[nb[b, side, t], 0] < lev:
                        ok = False
            siblings[c] = b
        if ok:
            parents.append((siblings[0], siblings[1], siblings[2], siblings[3]))
    dead = np.zeros(n, dtype=np.bool_)
    for group in parents:
        a = group[0]
        lev, j, i = pos[a, 0], pos[a, 1], pos[a, 2]
        for q in range(values.shape[0]):
            total = 0.0
            for b in group:
                total += values[q, b]
            values[q, a] = 0.25 * total
        for c in range(4):
            cell[off[lev] + (j + c // 2) * dims[lev, 1] + i + c % 2] = COVERED
            dead[group[c]] = c > 0
        cell[off[lev + 1] + (j // 2) * dims[lev + 1, 1] + i // 2] = a
        pos[a, 0], pos[a, 1], pos[a, 2] = lev + 1, j // 2, i // 2
        flag[a] = NEW_FATHER
        rate[a] = 0.0
    kept = 0
    for a in range(n):
        if dead[a]:
            continue
        if kept != a:
            pos[kept] = pos[a]
            flag[kept] = flag[a]
            rate[kept] = rate[a]
            values[:, kept] = values[:, a]
            cell[off[pos[a, 0]] + pos[a, 1] * dims[pos[a, 0], 1] + pos[a, 2]] = kept
        kept += 1
    return kept


@njit(cache=True, parallel=True)
def _boundary(n, nb, h, rate, contours, out):
    """Cells on a depth contour or on the edge of an active vent."""
    for a in prange(n):
        on = False
        for side in range(4):
            for t in range(2):
                b = nb[a, side, t]
                if b < 0:
                    continue
                on |= (rate[a] > 0) != (rate[b] > 0)
                for c in contours:
                    on |= (h[a] >= c) != (h[b] >= c)
        out[a] = on


@njit(cache=True, parallel=True)
def _first_layer(n, nb, h, rate, contours, out):
    """Cells beside the edge of the area that is deep enough or has a vent."""
    for a in prange(n):
        on = False
        for side in range(4):
            for t in range(2):
                b = nb[a, side, t]
                if b < 0:
                    continue
                for c in contours:
                    on |= (h[a] >= c or rate[a] > 0) != (h[b] >= c or rate[b] > 0)
        out[a] = on


@njit(cache=True, parallel=True)
def _next_layer(n, nb, h, rate, flag, out):
    """Cells beside the buffer that are no deeper than their buffer neighbour."""
    for a in prange(n):
        on = False
        if flag[a] != BUFFER and rate[a] == 0:
            for side in range(4):
                for t in range(2):
                    b = nb[a, side, t]
                    if b >= 0 and flag[b] == BUFFER and h[a] <= h[b]:
                        on = True
        out[a] = on


@njit(cache=True, parallel=True)
def _paint(n, pos, values, raster):
    """Copy cell values to the finest grid."""
    ny, nx = raster.shape[1:]
    for a in prange(n):
        size = 1 << pos[a, 0]
        j, i = pos[a, 1] * size, pos[a, 2] * size
        for q in range(raster.shape[0]):
            v = values[q, a]
            for jj in range(j, min(j + size, ny)):
                for ii in range(i, min(i + size, nx)):
                    raster[q, jj, ii] = v


@njit(cache=True, parallel=True)
def _paint_maxima(n, pos, values, raster):
    """Raise the finest grid's maxima to those of the wet cells."""
    for a in prange(n):
        if values[0, a] <= 0:
            continue
        size = 1 << pos[a, 0]
        j, i = pos[a, 1] * size, pos[a, 2] * size
        for q in range(raster.shape[0]):
            v = values[q, a]
            for jj in range(j, j + size):
                for ii in range(i, i + size):
                    if v > raster[q, jj, ii]:
                        raster[q, jj, ii] = v


class Quadtree:
    """Cells, their neighbours and Titan2D's rules for splitting and merging them.

    ``values[:, :n]`` holds quantities that children copy and parents average;
    row 0 must be the depth. ``rate`` is the depth that vents add per second.
    """

    def __init__(self, ny: int, nx: int, fields: int):
        self.levels = level_count(ny, nx)
        self.dims = np.array(
            [(-(-ny // 2**lev), -(-nx // 2**lev)) for lev in range(self.levels + 1)],
            dtype=np.int64,
        )
        sizes = self.dims.prod(axis=1)
        self.off = np.concatenate(([0], np.cumsum(sizes)[:-1]))
        capacity = ny * nx  # never exceeded: every cell covers a finest cell
        self.pos = np.empty((capacity, 3), dtype=np.int32)
        self.nb = np.empty((capacity, 4, 2), dtype=np.int32)
        self.flag = np.empty(capacity, dtype=np.int8)
        self.values = np.empty((fields, capacity))
        self.rate = np.zeros(capacity)
        # Upstream starts three levels below its coarsest one. Blocks that cross
        # the grid's edge are never cells, so smaller cells fill an uneven edge.
        self.base = base = max(0, self.levels - 3)
        self.cell = np.full(int(sizes.sum()), COVERED, dtype=np.int32)
        n = 0
        for lev in range(self.levels, -1, -1):
            rows, cols = (
                np.arange(d) for d in (int(self.dims[lev, 0]), int(self.dims[lev, 1]))
            )
            fits = ((rows + 1) * 2**lev <= ny)[:, None] & ((cols + 1) * 2**lev <= nx)
            free = np.ones_like(fits)
            view = self.level_view(lev)
            if lev < self.levels:
                parent = self.level_view(lev + 1)
                free = (parent == SPLIT)[rows[:, None] // 2, cols // 2]
            leaf = free & fits & (lev <= base)
            count = int(leaf.sum())
            view[free & ~leaf] = SPLIT
            view[leaf] = np.arange(n, n + count)
            jj, ii = np.nonzero(leaf)
            self.pos[n : n + count] = np.column_stack((np.full(count, lev), jj, ii))
            n += count
        self.n = n
        self.flag[:n] = FREE
        self.values[:, :n] = 0
        self.connect()
        self._grade()

    def level_view(self, lev: int) -> np.ndarray:
        """One level of the pyramid: a cell's index, ``SPLIT`` or ``COVERED``."""
        ny, nx = self.dims[lev]
        return self.cell[self.off[lev] : self.off[lev] + ny * nx].reshape(ny, nx)

    def _grade(self) -> None:
        """Split cells beside much smaller ones, which an uneven edge can cause."""
        while True:
            finest = np.full(self.n, self.levels)
            for lev in range(self.levels):
                for axis in (0, 1):
                    fine = self.level_view(lev) >= 0
                    for step in (1, -1):
                        beside = np.zeros_like(fine)
                        if axis:
                            if step > 0:
                                beside[:, 1:] = fine[:, :-1]
                            else:
                                beside[:, :-1] = fine[:, 1:]
                        elif step > 0:
                            beside[1:] = fine[:-1]
                        else:
                            beside[:-1] = fine[1:]
                        jj, ii = np.nonzero(beside)
                        for up in range(lev + 2, self.levels + 1):
                            owner = self.level_view(up)[
                                jj >> (up - lev), ii >> (up - lev)
                            ]
                            owner = owner[owner >= 0]
                            finest[owner] = np.minimum(finest[owner], lev)
            marked = self.pos[: self.n, 0] > finest + 1
            if not marked.any():
                break
            self.refine(marked)
        self.flag[: self.n] = FREE

    def connect(self) -> None:
        """Find each cell's neighbours after a change of the mesh."""
        _find_neighbours(self.n, self.cell, self.off, self.dims, self.pos, self.nb)

    def refine(self, marked: np.ndarray) -> None:
        """Split the marked cells that are not yet the finest."""
        n = _refine(
            self.n,
            marked,
            self.cell,
            self.off,
            self.dims,
            self.pos,
            self.nb,
            self.flag,
            self.values,
            self.rate,
        )
        if n != self.n:
            self.n = n
            self.connect()

    def _refinable(self, mask: np.ndarray) -> np.ndarray:
        return mask & (self.flag[: self.n] < NEW_SON) & (self.pos[: self.n, 0] > 0)

    def _mask(self, kernel, *args) -> np.ndarray:
        out = np.empty(self.n, dtype=np.bool_)
        kernel(self.n, self.nb, self.values[0], self.rate, *args, out)
        return out

    def _release_flags(self) -> None:
        flag = self.flag[: self.n]
        flag[flag >= NEW_SON] = FREE

    def _buffer(self, dry: float, layers: int) -> None:
        """Surround the flow and the vents with refined cells that may not merge."""
        self.refine(self._refinable(self._mask(_first_layer, CONTOURS * dry)))
        self.flag[: self.n][self._mask(_first_layer, CONTOURS * dry)] = BUFFER
        for _ in range(layers - 1):
            self.refine(self._refinable(self._mask(_next_layer, self.flag)))
            self.flag[: self.n][self._mask(_next_layer, self.flag)] = BUFFER

    def adapt(self, error: FloatArray, dry: float, before_merge) -> None:
        """Upstream's regular adaptation: refine, add the buffer, then merge.

        ``before_merge`` is called on the refined mesh, before cells are merged.
        """
        n = self.n
        h, flag = self.values[0, :n], self.flag[:n]
        wet = h > dry
        weight = wet + 0.1 * (~wet & (flag == BUFFER))
        total = float(weight.sum())
        target = float((weight * error).sum()) / total if total > 0 else 1.0
        self._release_flags()
        marked = (error > target) | self._mask(_boundary, CONTOURS * dry)
        self.refine(self._refinable(marked))
        self._buffer(dry, BUFFER_LAYERS)
        flag = self.flag[: self.n]
        flag[flag == NEW_FATHER] = FREE
        before_merge()
        self.n = _coarsen(
            self.n,
            self.base,
            self.cell,
            self.off,
            self.dims,
            self.pos,
            self.nb,
            self.flag,
            self.values,
            self.rate,
        )
        self.connect()

    def seed(self, centres, dry: float, layers: int, resample) -> None:
        """Refine around sources before they release material.

        ``resample`` sets the depth and the vents' rates on the current cells.
        """
        for x, y in centres:
            # In units of the finest cell, from the grid's south-west corner.
            while True:
                self._release_flags()
                size = 2.0 ** self.pos[: self.n, 0]
                south, west = self.pos[: self.n, 1] * size, self.pos[: self.n, 2] * size
                inside = (
                    (west <= x)
                    & (x <= west + size)
                    & (south <= y)
                    & (y <= south + size)
                )
                if not (inside & (size > 1)).any():
                    break
                self.refine(inside)
        while True:
            self._release_flags()
            resample()
            edge = self._mask(_boundary, SEED_CONTOURS * dry)
            before = self.n
            self.refine(self._refinable(edge))
            if self.n == before:
                break
        self._buffer(dry, layers)
        resample()

    def raster(self, values: FloatArray, shape: tuple[int, int]) -> FloatArray:
        """Cell values on the finest grid."""
        out = np.empty((len(values), *shape))
        _paint(self.n, self.pos, values, out)
        return out

    def raise_maxima(self, values: FloatArray, raster: FloatArray) -> None:
        """Update maxima on the finest grid in place."""
        _paint_maxima(self.n, self.pos, values, raster)
