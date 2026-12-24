"""Bed-curvature term."""

import numpy as np

from titan3d.core.terrain import inclined_plane
from titan3d.core.curvature import bed_geometry, reference_bed_geometry


def test_plane_has_zero_curvature() -> None:
    grid = inclined_plane(n=32, dx=10.0, slope_deg=25.0)
    geom = bed_geometry(grid.b, grid.dx, curvature=True)
    for k in (geom.bxx, geom.bxy, geom.byy):
        assert np.abs(k).max() < 1e-12
    np.testing.assert_allclose(geom.cos_theta, np.cos(np.radians(25.0)), rtol=1e-12)


def test_channel_curves_only_across_its_axis() -> None:
    radius, dx, n = 2000.0, 5.0, 81
    x = (np.arange(n) - n // 2) * dx
    X, _ = np.meshgrid(x, x)
    b = radius - np.sqrt(radius**2 - X**2)  # concave-up channel, axis along y
    geom = bed_geometry(b, dx, curvature=True)
    c = n // 2
    assert abs(geom.bxx[c, c] - 1.0 / radius) < 1e-6
    assert abs(geom.byy[c, c]) < 1e-12 and abs(geom.bxy[c, c]) < 1e-12
    assert not bed_geometry(b, dx, curvature=False).bxx.any()


def test_native_horn_quadratic_at_fractional_coordinates() -> None:
    resolution = 20.0
    x = np.arange(12) * resolution
    y = 220 - np.arange(12) * resolution
    xx, yy = np.meshgrid(x, y)
    native = 0.125 * xx + 0.25 * yy + 0.001 * xx**2 - 0.002 * yy**2
    target_x = np.array([53.0, 76.0, 109.0])
    target_y = np.array([61.0, 89.0, 123.0])
    terrain = reference_bed_geometry(native, 0, 220, resolution, target_x, target_y)
    tx, ty = np.meshgrid(target_x, target_y)
    np.testing.assert_allclose(terrain.gradient[0], 0.125 + 0.002 * tx, atol=2e-6)
    np.testing.assert_allclose(terrain.gradient[1], 0.25 - 0.004 * ty, atol=2e-6)
    np.testing.assert_allclose(terrain.geometry.bxx, 0.002, atol=1e-8)
    np.testing.assert_allclose(terrain.geometry.byy, -0.004, atol=1e-8)
    assert terrain.resolution_m == 20
