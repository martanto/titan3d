"""Bed geometry: slope cosine and second derivatives for the curvature term.

A particle moving with plan-view velocity ``(u, v)`` over the bed ``z = b(x, y)``
has vertical acceleration ``u² b_xx + 2 u v b_xy + v² b_yy``. Its bed-normal
component adds to gravity in the normal stress (Titan2D's centripetal term)::

    g_eff = cosθ · (g + u² b_xx + 2 u v b_xy + v² b_yy)     clamped at ≥ 0

so flow is pressed harder into concave bends and lightened over convex breaks.
"""

from dataclasses import dataclass

import numpy as np

from titan3d.core.params import FloatArray


@dataclass(frozen=True)
class BedGeometry:
    """Per-cell slope and curvature of the bed.

    Attributes:
        cos_theta: Cosine of the bed slope angle.
        bxx: ∂²b/∂x² [1/m] (zeros when curvature is disabled).
        bxy: ∂²b/∂x∂y [1/m].
        byy: ∂²b/∂y² [1/m].
        curvature: Whether the curvature term is active.
    """

    cos_theta: FloatArray
    bxx: FloatArray
    bxy: FloatArray
    byy: FloatArray
    curvature: bool


@dataclass(frozen=True)
class ReferenceTerrain:
    """Titan2D native GIS derivatives sampled at the computational centres."""

    gradient: FloatArray
    geometry: BedGeometry
    resolution_m: float
    # At the centres of cells 2, 4, 8, … times as wide, for the adaptive mesh.
    coarser: tuple["ReferenceTerrain", ...] = ()


def _horn_gradient(
    field: FloatArray, resolution: float
) -> tuple[FloatArray, FloatArray]:
    """The pinned north-to-south 3×3 GIS derivative and copied edge values."""
    bx = (
        (field[:-2, 2:] - field[:-2, :-2])
        + 2 * (field[1:-1, 2:] - field[1:-1, :-2])
        + (field[2:, 2:] - field[2:, :-2])
    ) / (8 * resolution)
    by = (
        (field[:-2, :-2] - field[2:, :-2])
        + 2 * (field[:-2, 1:-1] - field[2:, 1:-1])
        + (field[:-2, 2:] - field[2:, 2:])
    ) / (8 * resolution)
    return np.pad(bx, 1, mode="edge"), np.pad(by, 1, mode="edge")


def reference_bed_geometry(
    native: FloatArray,
    west: float,
    north: float,
    resolution: float,
    x: FloatArray,
    y: FloatArray,
) -> ReferenceTerrain:
    """Reproduce Titan2D 4.2.0 GIS slopes and diagonal curvature.

    The source DEM is an unresampled, north-up square raster in metres.
    Titan2D calculates the Horn stencils on float32 native elevations and
    interpolates their values from the north/west raster-edge origin.
    The target x/y vectors are computational cell centres, in the same CRS.
    """
    if (
        native.ndim != 2
        or min(native.shape) < 3
        or resolution <= 0
        or not np.isfinite(native).all()
    ):
        raise ValueError(
            "Reference terrain requires a finite native raster of at least 3×3 cells"
        )
    bx, by = _horn_gradient(native.astype(np.float32, copy=False), resolution)
    bxx, _ = _horn_gradient(bx, resolution)
    _, byy = _horn_gradient(by, resolution)
    ny, nx = native.shape
    xx, yy = np.meshgrid(
        np.clip((x - west) / resolution, 0, nx - 1),
        np.clip((north - y) / resolution, 0, ny - 1),
    )
    i, j = np.floor(xx).astype(int), np.floor(yy).astype(int)

    def interpolate(field, ii, jj):
        fx, fy = xx - ii, yy - jj
        return (
            field[jj, ii] * (1 - fx) * (1 - fy)
            + field[jj, ii + 1] * fx * (1 - fy)
            + field[jj + 1, ii] * (1 - fx) * fy
            + field[jj + 1, ii + 1] * fx * fy
        )

    # Native Get_slope uses the preceding row/column at the final edge.
    # The extreme raster corner is bounded to the valid array.
    slope_edge = (i >= nx - 1) | (j >= ny - 1)
    si, sj = np.clip(i, 0, nx - 2), np.clip(j, 0, ny - 2)
    ei, ej = np.clip(i - 1, 0, nx - 1), np.clip(j - 1, 0, ny - 1)
    sx, sy = (np.where(slope_edge, f[ej, ei], interpolate(f, si, sj)) for f in (bx, by))
    # Native Get_curvature moves the first/last index inward, and uses a
    # direct value on the last three rows/columns of its source raster.
    ci, cj = np.clip(i, 1, nx - 2), np.clip(j, 1, ny - 2)
    curvature_edge = (ci >= nx - 3) | (cj >= ny - 3)
    cx, cy = (
        np.where(curvature_edge, f[cj, ci], interpolate(f, ci, cj)) for f in (bxx, byy)
    )
    geom = BedGeometry(1 / np.sqrt(1 + sx**2 + sy**2), cx, np.zeros_like(cx), cy, True)
    return ReferenceTerrain(np.stack((sx, sy)), geom, resolution)


def bed_geometry(b: FloatArray, dx: float, curvature: bool = True) -> BedGeometry:
    """Compute slope cosine and (optionally) bed second derivatives.

    Args:
        b: Bed elevation ``[j, i]`` [m].
        dx: Cell size [m].
        curvature: Compute second derivatives; zeros otherwise.

    Returns:
        Bed geometry arrays in the dtype of ``b``.
    """
    by, bx = np.gradient(b, dx)
    cos_theta = (1.0 / np.sqrt(1.0 + bx**2 + by**2)).astype(b.dtype)
    if curvature:
        bxy, bxx = np.gradient(bx, dx)
        byy, _ = np.gradient(by, dx)
    else:
        bxx = bxy = byy = np.zeros_like(b)
    return BedGeometry(
        cos_theta=cos_theta,
        bxx=bxx.astype(b.dtype),
        bxy=bxy.astype(b.dtype),
        byy=byy.astype(b.dtype),
        curvature=curvature,
    )
