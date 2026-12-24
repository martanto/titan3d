"""One-level leaf mesh used by two-phase flow: ownership, faces and transfers."""

import numpy as np
import pytest

from titan3d.core.grid import Grid
from titan3d.core.params import FlowParams
from titan3d.core.amr_mesh import LeafMesh, waterfill


def grid(n=32):
    return Grid(np.zeros((n, n)), 1, x0=0.5, y0=0.5, crs="EPSG:32613")


def mixed(g):
    mask = np.zeros(((g.ny + 1) // 2, (g.nx + 1) // 2), dtype=bool)
    mask[:, mask.shape[1] // 2 :] = True
    return mask


def test_waterfill_wet_dry_and_momentum_transfer():
    beds = np.array([[0, 1, 3, 8], [2, 2, 2, 2], [0, 1, 2, 3]], dtype=float)
    depths = np.array([0.1, 0, 10])
    split = waterfill(depths, beds)
    np.testing.assert_allclose(split.mean(axis=1), depths, atol=1e-14)
    assert (split >= 0).all()
    np.testing.assert_allclose(split[0], [0.4, 0, 0, 0], atol=1e-14)
    np.testing.assert_allclose(split[2] + beds[2], 11.5)
    g = grid()
    g.b[:] = np.arange(g.nx)[None, :] * 0.1
    m = LeafMesh(g, mixed(g))
    h = np.full(m.n, 2.0)
    rasters = m.raster(h, 3 * h, -2 * h)
    for field, expected in zip(rasters, (h, 3 * h, -2 * h), strict=True):
        np.testing.assert_allclose(m.restrict(field), expected, atol=1e-14)
        assert np.sum(field) * g.dx**2 == pytest.approx(
            np.sum(expected * m.area), rel=1e-14
        )


@pytest.mark.parametrize("n", [31, 32])
def test_leaf_ownership_and_split_face_lengths(n):
    g = grid(n)
    m = LeafMesh(g, mixed(g))
    assert m.area.sum() == g.nx * g.ny * g.dx**2
    for axis in (0, 1):
        select = m.axis == axis
        lengths = np.bincount(
            m.left[select],
            weights=m.length[select] * m.left_real[select],
            minlength=m.n,
        )
        np.testing.assert_allclose(lengths, m.width)
    assert np.any(m.width[m.left] != m.width[m.right])


@pytest.mark.parametrize(
    "field,value",
    [
        ("amr_gradient", 0),
        ("amr_gradient", float("nan")),
        ("amr_buffer", 0),
        ("amr_regrid_every", 0),
        ("amr_coarsen_delay", 0),
    ],
)
def test_invalid_amr_controls_are_rejected(field, value):
    with pytest.raises(ValueError):
        FlowParams(**{field: value})
