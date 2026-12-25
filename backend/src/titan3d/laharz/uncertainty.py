"""Scatter of the two LaharZ equations, for the chance that a lahar covers a place.

Observed flows of one volume differ in cross-section and in covered area. Griswold and
Iverson (2008) report how much, for the equations ``c1 V^(2/3)`` and ``c2 V^(2/3)`` that
LaharZ uses. The scatter says nothing about the volume, the terrain or how likely a
lahar is.
"""

from math import sqrt
from typing import NamedTuple
from statistics import NormalDist

import numpy as np

from titan3d.laharz.zones import FlowType


class Regression(NamedTuple):
    """Fit of one equation with the slope 2/3, in logarithms of base 10."""

    events: int
    squares: float  # residual sum of squares

    @property
    def sigma(self) -> float:
        """Standard error of the model; one coefficient was fitted."""
        return sqrt(self.squares / (self.events - 1))

    @property
    def factor(self) -> float:
        """Factor of error of the area."""
        return 10**self.sigma

    def quantiles(self, chance: np.ndarray) -> np.ndarray:
        """Logarithm of a new flow's area over the area of the equation."""
        # The fitted coefficient is uncertain too, hence 1 / events
        spread = self.sigma * sqrt(1 + 1 / self.events)
        return spread * student_quantiles(chance, self.events - 1)


# Cross-section and covered area, from tables 1, 2 and 9 of Griswold and Iverson (2008).
# The source of the pyroclastic coefficients gives no such numbers.
SCATTER: dict[FlowType, tuple[Regression, Regression]] = {
    "lahar": (Regression(18, 2.008), Regression(27, 2.064)),
    "debris": (Regression(50, 9.557), Regression(44, 4.505)),
}


def student_quantiles(chance: np.ndarray, freedom: int) -> np.ndarray:
    """Quantiles of Student's t for at least 10 degrees of freedom."""
    if freedom < 10:
        raise ValueError("Too few degrees of freedom")
    t = np.linspace(-40.0, 40.0, 80_001)
    density = (1 + t**2 / freedom) ** (-(freedom + 1) / 2)
    below = np.cumsum(density) - density / 2
    return np.interp(chance, below / density.sum(), t)


def coefficient_factors(
    samples: int,
    flow_type: FlowType | None = None,
    factors: tuple[float, float] | None = None,
    seed: int = 1,
) -> np.ndarray:
    """What to multiply c1 and c2 by, one row per sample.

    Each column covers its distribution evenly. The two are independent: in the 24
    debris flows of Griswold and Iverson (2008) that have both areas, they do not rise
    together. The same arguments always give the same samples.

    Args:
        samples: Number of rows.
        flow_type: Flow with a published scatter.
        factors: Factors of error of c1 and c2 instead, for one standard deviation.
        seed: Start of the random order.
    """
    if factors is None and flow_type not in SCATTER:
        raise ValueError(f"No published scatter for flow type {flow_type}")
    if factors is not None and min(factors) < 1:
        raise ValueError("A factor of error is at least 1")
    order = np.random.default_rng(seed)
    out = np.empty((samples, 2))
    for k in range(2):
        chance = (order.permutation(samples) + 0.5) / samples
        if factors is not None:
            normal = np.array([NormalDist().inv_cdf(p) for p in chance])
            out[:, k] = np.log10(factors[k]) * normal
        else:
            assert flow_type is not None
            out[:, k] = SCATTER[flow_type][k].quantiles(chance)
    return 10**out
