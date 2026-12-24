"""Flux (vent) sources."""

import pytest
import numpy as np

from titan3d.core.grid import Grid
from titan3d.core.params import (
    PileShape,
    FluxSource,
    PileSource,
    VentProfile,
)
from titan3d.core.sources import FluxSources, pile_state


GRID = Grid(np.zeros((80, 80)), 10.0, -395.0, -395.0)


@pytest.mark.parametrize(
    ("profile", "factor", "halfway"),
    [(VentProfile.CONSTANT, 1 / 2, 1 / 2), (VentProfile.LINEAR_DECAY, 1 / 4, 3 / 4)],
)
def test_injected_volume_matches_rate_and_duration(profile, factor, halfway) -> None:
    src = FluxSource(
        x=150.0, y=0.0, radius=60.0, influx=0.5, start=2.0, duration=6.0, profile=profile
    )
    assert src.volume == pytest.approx(np.pi * 60**2 * 0.5 * 6 * factor)
    sources = FluxSources(GRID, [src], np.dtype(float))
    expected = sources.footprint_volume()
    assert abs(expected - src.volume) / src.volume < 0.02  # discrete vs analytic
    h, hu, hv = np.zeros((3, GRID.ny, GRID.nx))
    added = [sources.apply(h, hu, hv, t, t + 1.0) for t in range(12)]
    assert added[0] == added[1] == added[8] == 0.0
    assert sum(added[:5]) == pytest.approx(expected * halfway, rel=1e-12)
    assert h.sum() * GRID.dx**2 == pytest.approx(expected, rel=1e-12)


def test_source_initial_velocity_direction() -> None:
    src = FluxSource(x=0.0, y=0.0, radius=50.0, influx=0.2, start=0.0, duration=5.0,
                     speed=10.0, direction_deg=0.0)  # due north
    h, hu, hv = np.zeros((3, GRID.ny, GRID.nx))
    FluxSources(GRID, [src], np.dtype(float)).apply(h, hu, hv, 0.0, 0.1)
    np.testing.assert_allclose(hv, 10.0 * h)
    assert h.any() and np.abs(hu).max() < 1e-12


def test_linear_decay_is_default_and_independent_of_steps() -> None:
    src = FluxSource(x=0.0, y=0.0, radius=10.0, influx=1.0, start=1.0, duration=4.0)
    assert src.profile == VentProfile.LINEAR_DECAY
    times = np.array([0.0, 0.7, 1.3, 1.9, 4.2, 9.0])
    parts = [src.emission(a, b) for a, b in zip(times[:-1], times[1:], strict=True)]
    assert sum(parts) == pytest.approx(2.0)
    assert src.emission(1.0, 1.0 + 1e-6) == pytest.approx(1e-6)  # full rate at start
    assert src.emission(5.0, 9.0) == src.emission(0.0, 1.0) == 0.0


@pytest.mark.parametrize("dx", [5.0, 10.0, 20.0, 40.0, 100.0])
@pytest.mark.parametrize("offset", [0.0, 0.31])
def test_cylinder_volume_on_coarse_grids(dx, offset) -> None:
    n = 41
    grid = Grid(np.zeros((n, n)), dx, -dx * (n // 2), -dx * (n // 2))
    pile = PileSource(
        offset * dx, -offset * dx, 30.0, 55.0, shape=PileShape.CYLINDER
    )
    h = pile_state(grid, [pile])[0]
    assert h.sum() * dx**2 == pytest.approx(pile.volume, rel=0.01)
    assert h.max() <= 30.0
    np.testing.assert_allclose(pile_state(grid, [pile, pile])[0], 2 * h)
