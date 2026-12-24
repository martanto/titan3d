"""Savage–Hutter earth-pressure coefficients."""

import numpy as np


def earth_pressure_coefficients(
    phi_int_deg: float, phi_bed_deg: float
) -> tuple[float, float]:
    """Savage–Hutter active and passive coefficients.

    Args:
        phi_int_deg: Internal friction angle [deg].
        phi_bed_deg: Basal friction angle [deg].

    Returns:
        ``(k_act, k_pas)``. When ``φ_bed > φ_int`` both collapse to one value.
    """
    c2i = np.cos(np.radians(phi_int_deg)) ** 2
    c2b = np.cos(np.radians(phi_bed_deg)) ** 2
    root = np.sqrt(max(1.0 - c2i / c2b, 0.0))
    k_act = 2.0 * (1.0 - root) / c2i - 1.0
    k_pas = 2.0 * (1.0 + root) / c2i - 1.0
    return float(k_act), float(k_pas)
