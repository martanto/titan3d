"""Scatter of the LaharZ equations against the numbers of Griswold and Iverson (2008)."""

import numpy as np
import pytest

from titan3d.laharz.zones import COEFFICIENTS
from titan3d.laharz.uncertainty import (
    SCATTER,
    student_quantiles,
    coefficient_factors,
)


def test_factors_of_error_of_the_report() -> None:
    """Page 18: 2.2 and 1.9 for lahars, 2.7 and 2.1 for debris flows."""
    lahar, debris = ([r.factor for r in SCATTER[k]] for k in ("lahar", "debris"))
    assert lahar == pytest.approx([2.2, 1.9], abs=0.05)
    assert debris == pytest.approx([2.7, 2.1], abs=0.1)


def test_prediction_interval_of_the_report() -> None:
    """A debris flow of 100,000 m³ covers 6,000 to 300,000 m² in 99% of cases, and
    10,000 to 200,000 m² in 95%."""
    area = COEFFICIENTS["debris"][1] * 1e5 ** (2 / 3)
    low, high = area * 10 ** SCATTER["debris"][1].quantiles(np.array([0.005, 0.995]))
    assert (round(low, -3), round(high, -5)) == (6_000, 300_000)
    low, high = area * 10 ** SCATTER["debris"][1].quantiles(np.array([0.025, 0.975]))
    assert (round(low, -4), round(high, -5)) == (10_000, 200_000)


def test_student_quantiles() -> None:
    """Values of printed tables."""
    for freedom, expected in ((10, 2.228), (17, 2.110), (26, 2.056), (49, 2.010)):
        t = student_quantiles(np.array([0.025, 0.5, 0.975]), freedom)
        np.testing.assert_allclose(t, [-expected, 0, expected], atol=1e-3)


def test_samples_cover_both_scatters_and_repeat() -> None:
    out = coefficient_factors(200, "lahar")
    np.testing.assert_array_equal(out, coefficient_factors(200, "lahar"))
    logs = np.log10(out)
    np.testing.assert_allclose(np.median(logs, axis=0), 0, atol=0.01)
    assert abs(np.corrcoef(logs.T)[0, 1]) < 0.2
    for k in range(2):
        inside = np.abs(logs[:, k]) < SCATTER["lahar"][k].sigma
        assert inside.mean() == pytest.approx(0.66, abs=0.03)


def test_own_factors_of_error() -> None:
    logs = np.log10(coefficient_factors(400, factors=(2.0, 1.0)))
    assert logs[:, 0].std() == pytest.approx(np.log10(2), rel=0.02)
    assert (logs[:, 1] == 0).all()
    with pytest.raises(ValueError, match="at least 1"):
        coefficient_factors(50, factors=(0.5, 2.0))
    with pytest.raises(ValueError, match="pyroclastic"):
        coefficient_factors(50, "pyroclastic")
