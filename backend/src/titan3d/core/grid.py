"""Regular computational grid (cell centres) with optional georeferencing."""

import math
from dataclasses import dataclass

import numpy as np

from titan3d.core.params import ClassArray, FloatArray
from titan3d.core.curvature import ReferenceTerrain


@dataclass
class Grid:
    """Bed elevation on a uniform square grid.

    Row ``j`` increases northward. ``x0, y0`` are the coordinates of the centre
    of cell ``[0, 0]`` (the south-west cell).

    Attributes:
        b: Bed elevation [m], shape ``(ny, nx)``.
        dx: Cell size [m].
        x0: Easting of the south-west cell centre [m].
        y0: Northing of the south-west cell centre [m].
        crs: CRS as an authority string (e.g. ``"EPSG:32749"``), or ``None``.
        reference_terrain: Optional native GIS derivatives for the reference-scale profile.
        surface_classes: Material map codes at the cell centres (0: no class), then
            at those of cells 2, 4, … times as wide if the adaptive mesh needs them.
    """

    b: FloatArray
    dx: float
    x0: float = 0.0
    y0: float = 0.0
    crs: str | None = None
    reference_terrain: ReferenceTerrain | None = None
    surface_classes: tuple[ClassArray, ...] = ()

    @property
    def ny(self) -> int:
        """Number of rows."""
        return int(self.b.shape[0])

    @property
    def nx(self) -> int:
        """Number of columns."""
        return int(self.b.shape[1])

    @property
    def x(self) -> FloatArray:
        """Cell-centre eastings [m]."""
        return self.x0 + np.arange(self.nx, dtype=np.float64) * self.dx

    @property
    def y(self) -> FloatArray:
        """Cell-centre northings [m]."""
        return self.y0 + np.arange(self.ny, dtype=np.float64) * self.dx

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        """Outer cell-edge bounds ``(west, south, east, north)`` [m]."""
        h = self.dx / 2
        return (
            self.x0 - h,
            self.y0 - h,
            self.x0 + (self.nx - 1) * self.dx + h,
            self.y0 + (self.ny - 1) * self.dx + h,
        )

    def cell_bounds(self) -> FloatArray:
        """Edges ``(west, south, east, north)`` of every cell in row order [m]."""
        x, y = np.meshgrid(self.x, self.y)
        west, south = x.ravel() - self.dx / 2, y.ravel() - self.dx / 2
        return np.column_stack((west, south, west + self.dx, south + self.dx))

    def index_of(self, x: float, y: float) -> tuple[int, int]:
        """Nearest cell ``(j, i)`` to a point, clipped to the grid."""
        i = int(np.clip(round((x - self.x0) / self.dx), 0, self.nx - 1))
        j = int(np.clip(round((y - self.y0) / self.dx), 0, self.ny - 1))
        return j, i

    def contains(self, x: float, y: float) -> bool:
        """Whether a point lies inside the grid bounds."""
        w, s, e, n = self.bounds
        return w <= x <= e and s <= y <= n


def level_count(ny: int, nx: int) -> int:
    """Levels above the finest that leave at least two cells across the grid."""
    return max(0, int(math.log2(max(1, min(ny, nx) // 2))))
