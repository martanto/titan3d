"""Small numerical helpers shared by the solvers."""

import numpy as np

from titan3d.core.params import FloatArray


def minmod(a: FloatArray, b: FloatArray) -> FloatArray:
    """Minmod slope limiter."""
    return np.where(a * b > 0.0, np.sign(a) * np.minimum(np.abs(a), np.abs(b)), 0.0)


def velocity(h: FloatArray, q: FloatArray, h_dry: float) -> FloatArray:
    """Velocity ``q / h``, zero where ``h <= h_dry``."""
    return np.where(h > h_dry, q / np.maximum(h, h_dry), 0.0)
