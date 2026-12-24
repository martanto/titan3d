"""Isolate the pinned native GIS slope/curvature operator in a Colima pilot.

This benchmark-only variant uses the original 20 m terrain derivatives
interpolated to the uniform solver centres. The production solver and
existing benchmark checkpoints retain their own numerical revision.
"""

import json
import hashlib
import argparse
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pitman_le_colima as benchmark
from pitman_le_interface_audit import native_dem_geometry

from titan3d.core.curvature import BedGeometry
from titan3d.core.pitman_le import PitmanLeSolver


def native_fields(grid, geometry):
    west, north, dx, fields = geometry
    x, y = np.meshgrid((grid.x - west) / dx, (north - grid.y) / dx)
    i, j = np.floor(x).astype(int), np.floor(y).astype(int)
    ny, nx = fields[0].shape

    def interpolate(f, ii, jj):
        fx, fy = x - ii, y - jj
        return (
            f[jj, ii] * (1 - fx) * (1 - fy)
            + f[jj, ii + 1] * fx * (1 - fy)
            + f[jj + 1, ii] * (1 - fx) * fy
            + f[jj + 1, ii + 1] * fx * fy
        )

    # Get_slope samples the preceding row/column at the final raster edge.
    # Clamp the extreme corner to a valid index for the full-domain raster.
    slope_edge = (i >= nx - 1) | (j >= ny - 1)
    si, sj = np.clip(i, 0, nx - 2), np.clip(j, 0, ny - 2)
    ei, ej = np.clip(i - 1, 0, nx - 1), np.clip(j - 1, 0, ny - 1)
    slopes = tuple(
        np.where(slope_edge, f[ej, ei], interpolate(f, si, sj)) for f in fields[1:3]
    )
    # Get_curvature shifts the first/last index inward, then uses a direct
    # stencil value on the last three rows/columns and interpolation elsewhere.
    ci, cj = np.clip(i, 1, nx - 2), np.clip(j, 1, ny - 2)
    curvature_edge = (ci >= nx - 3) | (cj >= ny - 3)
    curvature = tuple(
        np.where(curvature_edge, f[cj, ci], interpolate(f, ci, cj)) for f in fields[3:]
    )
    return (*slopes, *curvature)


def run(output: Path, duration: int, dx: float, radius: float | None, resume: bool):
    geometry = native_dem_geometry()
    core_digest = benchmark.numerics_digest()
    # A variant must never accept a checkpoint of the normal geometry run.
    digest = hashlib.sha256(core_digest.encode())
    digest.update(Path(__file__).read_bytes())
    digest.update(Path(__file__).with_name("pitman_le_interface_audit.py").read_bytes())
    revision = digest.hexdigest()

    class NativeGeometrySolver(PitmanLeSolver):
        def __init__(self, grid, params):
            super().__init__(grid, params)
            bx, by, bxx, byy = native_fields(grid, geometry)
            self.bed_gradient = np.stack((bx, by))
            self.geom = BedGeometry(
                1 / np.sqrt(1 + bx**2 + by**2), bxx, np.zeros_like(bxx), byy, True
            )

    try:
        with (
            patch.object(benchmark, "PitmanLeSolver", NativeGeometrySolver),
            patch.object(benchmark, "numerics_digest", lambda: revision),
        ):
            benchmark.run(dx, duration, False, output, radius, resume, True)
    finally:
        manifest = output / "manifest.json"
        if (
            manifest.exists()
            and json.loads(manifest.read_text()).get("numerics_digest") == revision
        ):
            path = output / "geometry-variant.json"
            path.write_text(
                json.dumps(
                    {
                        "geometry": "native 20 m Horn slopes and diagonal curvature, bilinear edge-origin sampling",
                        "numerics_digest": revision,
                        "baseline_numerics_digest": core_digest,
                    },
                    indent=2,
                )
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--duration", type=int, default=15)
    p.add_argument("--dx", type=float, default=10)
    p.add_argument("--window-radius", type=float, default=1500)
    p.add_argument(
        "--full-domain", action="store_true", help="Use the full comparison DEM"
    )
    p.add_argument("--resume", action="store_true")
    a = p.parse_args()
    run(
        a.output, a.duration, a.dx, None if a.full_domain else a.window_radius, a.resume
    )
