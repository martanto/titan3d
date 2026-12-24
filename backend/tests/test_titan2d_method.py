"""Independent local oracles for the Titan2D single-phase corrector."""

import math

import numpy as np
import pytest

from titan3d.core.grid import Grid
from titan3d.core.params import Backend, FlowParams, PileSource
from titan3d.core.sources import reference_pile_state
from titan3d.core.terrain import synthetic_volcano
from titan3d.core.titan2d_method_solver import Titan2DMethodSolver
from titan3d.core.titan2d_method import (
    Titan2DScale,
    hll_flux,
    reference_dt,
    source_terms,
    physical_flux,
    gravity_components,
    limited_derivatives,
    pressure_coefficient,
)


SCALE = Titan2DScale(4000.0, (math.pi * 55**2 * 30) ** (1 / 3))
PHI_BED, PHI_INT = math.radians(27), math.radians(37)


def test_reference_scale_and_projected_gravity() -> None:
    assert SCALE.height == pytest.approx(65.81610373436007, rel=1e-11)
    assert SCALE.dry_depth == pytest.approx(0.006581610373436007, rel=1e-11)
    assert SCALE.velocity == pytest.approx(math.sqrt(9.8 * 4000), rel=1e-11)
    assert SCALE.time == pytest.approx(math.sqrt(4000 / 9.8), rel=1e-11)
    slope = np.array([[[0.3]], [[-0.7]]])
    gx, gy, gz = gravity_components(slope)
    theta = math.atan(math.hypot(0.3, -0.7))
    assert gz.item() == pytest.approx(9.8 * math.cos(theta), rel=1e-11)
    assert gx.item() == pytest.approx(-0.3 * gz.item(), rel=1e-11)
    assert gy.item() == pytest.approx(0.7 * gz.item(), rel=1e-11)
    assert math.sqrt(gx.item() ** 2 + gy.item() ** 2 + gz.item() ** 2) == pytest.approx(
        9.8
    )


@pytest.mark.parametrize("slope_deg", [0, 10, 26, 27, 28, 30, 45])
def test_moving_slab_analytic_acceleration(slope_deg: float) -> None:
    theta = math.radians(slope_deg)
    gravity = gravity_components(np.array([[[-math.tan(theta)]], [[0.0]]]))
    state = np.array([[[2.0]], [[14.0]], [[0.0]]])
    d = np.zeros((2, 3, 1, 1))
    zeros = np.zeros((2, 1, 1))
    k = pressure_coefficient(state, d, SCALE, PHI_BED, PHI_INT)
    forces = source_terms(
        state, d, gravity, zeros, zeros, k, SCALE, PHI_BED, PHI_INT, 100
    )
    want = 9.8 * (math.sin(theta) - math.cos(theta) * math.tan(PHI_BED))
    assert forces.total[0, 0, 0] / 2 == pytest.approx(want, rel=1e-11, abs=1e-11)
    assert forces.total[1, 0, 0] == 0


def test_stationary_neutral_and_yielding_pressure_states() -> None:
    state = np.array(
        [[[2.0, 2.0, 2.0, 2.0, 0.0]], [[0.0, 10.0, 10.0, 10.0, 0.0]], [[0.0] * 5]]
    )
    derivatives = np.zeros((2, 3, 1, 5))
    derivatives[0, 1, 0] = [10, 0, 10, -10, 10]
    k = pressure_coefficient(state, derivatives, SCALE, PHI_BED, PHI_INT)
    np.testing.assert_allclose(
        k[0],
        [1.0, 2.135687412852649, 0.7453599957579811, 3.526014829947317, 1.0],
        rtol=1e-11,
    )
    derivatives[0, 1, 0, 1] = 2 * 0.5e-4 / SCALE.time
    assert pressure_coefficient(state, derivatives, SCALE, PHI_BED, PHI_INT)[
        0, 1
    ] == pytest.approx(2.135687412852649)


def test_limited_conserved_derivative_not_velocity_difference() -> None:
    state = np.zeros((3, 5, 5))
    state[0] = np.arange(1.0, 6.0)[None, :]
    state[1] = state[0] ** 2
    d = limited_derivatives(state, 2.0)
    # Upstream minmod on q, followed by quotient rule, gives (5/2 - 3/2)/3.
    assert d[0, 0, 2, 2] == pytest.approx(0.5)
    assert d[0, 1, 2, 2] == pytest.approx(2.5)
    assert d[1, 1, 2, 2] == 0
    assert np.all(d[:, :, 0, :] == 0)


@pytest.mark.parametrize("axis", [0, 1])
def test_dimensional_pressure_flux_matches_nondimensional_reference(axis: int) -> None:
    h, u, v, k, gz = 3.7, 12.0, -4.0, 2.1, 8.3
    H, L, V = SCALE.height, SCALE.length, SCALE.velocity
    h_star, u_star, v_star = h / H, u / V, v / V
    k_star, g_star = k * H / L, gz / 9.8
    un_star = (u_star, v_star)[axis]
    expected = np.array(
        [
            h_star * un_star * H * V,
            h_star * u_star * un_star * H * V**2,
            h_star * v_star * un_star * H * V**2,
        ]
    )
    expected[axis + 1] += 0.5 * k_star * g_star * h_star**2 * H * V**2
    state = np.array([[[h]], [[h * u]], [[h * v]]])
    flux, sound, normal_velocity = physical_flux(
        state, np.array([[k]]), np.array([[gz]]), axis, SCALE.dry_depth
    )
    np.testing.assert_allclose(flux[:, 0, 0], expected, rtol=1e-11)
    assert sound.item() == pytest.approx(
        math.sqrt(k_star * g_star * h_star) * V, rel=1e-11
    )
    assert normal_velocity.item() == pytest.approx((u, v)[axis])


def test_internal_and_directional_curvature_forces_against_upstream_units() -> None:
    H, L, V = SCALE.height, SCALE.length, SCALE.velocity
    h, u, v, k = 3.7, 12.0, -4.0, 2.1
    gz, gx, gy = 8.3, 1.8, -1.2
    state = np.array([[[h]], [[h * u]], [[h * v]]])
    d = np.array([[[[0.06]], [[0.4]], [[-0.5]]], [[[0.03]], [[0.7]], [[0.2]]]])
    gravity = np.array([[[gx]], [[gy]], [[gz]]])
    gravity_d = np.array([[[0.03]], [[-0.013]]])
    curvature = np.array([[[-0.01]], [[0.04]]])
    f = source_terms(
        state,
        d,
        gravity,
        gravity_d,
        curvature,
        np.array([[k]]),
        SCALE,
        PHI_BED,
        PHI_INT,
        100,
    )
    # Independent literal nondimensional source evaluation.
    hs, us, vs = h / H, u / V, v / V
    qx, qy = hs * us, hs * vs
    ds = d[:, :, 0, 0] * np.array([L / H, L / (H * V), L / (H * V)])
    gs, dgs = gz / 9.8, gravity_d[:, 0, 0] * L / 9.8
    ks = k * H / L
    unit = np.array([us, vs]) / math.hypot(us, vs)
    bed = (
        np.array(
            [
                max(gs * hs + us * qx * curvature[0, 0, 0] * L, 0),
                max(gs * hs + vs * qy * curvature[1, 0, 0] * L, 0),
            ]
        )
        * unit
        * math.tan(PHI_BED)
        * H
        * 9.8
    )
    shear = (
        np.array(
            [
                math.copysign(1, (ds[1, 1] - us * ds[1, 0]) / hs)
                * hs
                * ks
                * (gs * ds[1, 0] + dgs[1] * hs),
                math.copysign(1, (ds[0, 2] - vs * ds[0, 0]) / hs)
                * hs
                * ks
                * (gs * ds[0, 0] + dgs[0] * hs),
            ]
        )
        * math.sin(PHI_INT)
        * H
        * 9.8
    )
    np.testing.assert_allclose(
        (f.basal + f.curvature)[:, 0, 0], bed, rtol=1e-11, atol=1e-11
    )
    np.testing.assert_allclose(f.shear[:, 0, 0], shear, rtol=1e-11, atol=1e-11)
    np.testing.assert_allclose(f.gravity[:, 0, 0], [h * gx, h * gy], rtol=1e-11)


def test_shear_deadband_and_dry_gate() -> None:
    state = np.array([[[2.0, SCALE.dry_depth / 2]], [[10.0, 1.0]], [[0.0, 2.0]]])
    d = np.zeros((2, 3, 1, 2))
    d[1, 0] = 0.001
    d[1, 1] = 5 * 0.001 + 2 * 0.05 / SCALE.time
    gravity = np.array([[[0.0, 0.0]], [[0.0, 0.0]], [[9.8, 9.8]]])
    zeros = np.zeros((2, 1, 2))
    k = np.ones((1, 2))
    early = source_terms(
        state, d, gravity, zeros, zeros, k, SCALE, PHI_BED, PHI_INT, 49
    )
    late = source_terms(state, d, gravity, zeros, zeros, k, SCALE, PHI_BED, PHI_INT, 50)
    assert early.shear[0, 0, 0] == 0
    assert late.shear[0, 0, 0] == pytest.approx(2 * math.sin(PHI_INT) * 9.8 * 0.001)
    assert np.all(late.total[:, 0, 1] == 0)


def test_directional_contact_and_swapped_axes() -> None:
    # u=4 and curvature=-1/m removes x contact; v=3 retains y contact.
    state = np.array([[[2.0]], [[8.0]], [[6.0]]])
    d = np.array([[[[0.2]], [[0.0]], [[0.8]]], [[[0.3]], [[1.5]], [[0.0]]]])
    gravity = np.array([[[0.4]], [[-0.6]], [[8.0]]])
    gd = np.array([[[0.01]], [[-0.02]]])
    curvature = np.array([[[-1.0]], [[0.1]]])
    k = np.array([[1.4]])
    f = source_terms(state, d, gravity, gd, curvature, k, SCALE, PHI_BED, PHI_INT, 100)
    assert f.basal[0, 0, 0] == f.curvature[0, 0, 0] == 0
    assert (f.basal + f.curvature)[1, 0, 0] == pytest.approx(
        2 * (3 / 5) * math.tan(PHI_BED) * (8 + 9 * 0.1), rel=1e-11
    )
    rotated = source_terms(
        state[[0, 2, 1]],
        d[::-1, [0, 2, 1]],
        gravity[[1, 0, 2]],
        gd[::-1],
        curvature[::-1],
        k,
        SCALE,
        PHI_BED,
        PHI_INT,
        100,
    )
    for term in ("gravity", "basal", "curvature", "shear"):
        np.testing.assert_allclose(
            getattr(rotated, term), getattr(f, term)[::-1], atol=1e-11
        )
    zero_angle = source_terms(state, d, gravity, gd, curvature, k, SCALE, 0, 0, 100)
    assert not np.any(zero_angle.shear)
    assert not np.any(zero_angle.basal)
    assert not np.any(zero_angle.curvature)


def test_hll_wet_dry_both_directions() -> None:
    h, gz = 4.0, 9.8
    c = math.sqrt(gz * h)
    wet = np.array([[[h]], [[0.0]], [[0.0]]])
    dry = np.zeros_like(wet)
    k, gravity = np.ones((1, 1)), np.full((1, 1), gz)
    f = hll_flux(wet, dry, k, k, gravity, gravity, 0, SCALE.dry_depth)
    # Native HLL wave speeds are -2c and +2c, with pressure only on the wet side.
    np.testing.assert_allclose(f[:, 0, 0], [c * h, 0.25 * gz * h * h, 0.0], rtol=1e-11)
    reflected = hll_flux(dry, wet, k, k, gravity, gravity, 0, SCALE.dry_depth)
    np.testing.assert_allclose(
        reflected[:, 0, 0], [-c * h, 0.25 * gz * h * h, 0.0], rtol=1e-11
    )
    np.testing.assert_array_equal(
        hll_flux(dry, dry, k, k, gravity, gravity, 0, SCALE.dry_depth), 0
    )


@pytest.mark.parametrize("direction", [-1, 1])
def test_hll_supersonic_and_equal_state(direction: int) -> None:
    h, u, gz = 1.0, 20.0 * direction, 9.8
    left = np.array([[[h]], [[h * u]], [[h * 2]]])
    right = left * 2
    k, gravity = np.ones((1, 1)), np.full((1, 1), gz)
    chosen = left if direction > 0 else right
    expected, _, _ = physical_flux(chosen, k, gravity, 0, SCALE.dry_depth)
    np.testing.assert_allclose(
        hll_flux(left, right, k, k, gravity, gravity, 0, SCALE.dry_depth),
        expected,
        rtol=1e-11,
    )
    np.testing.assert_allclose(
        hll_flux(left, left, k, k, gravity, gravity, 0, SCALE.dry_depth),
        physical_flux(left, k, gravity, 0, SCALE.dry_depth)[0],
        rtol=1e-11,
    )


def test_reference_dt_native_constraints() -> None:
    state = np.array([[[2.0, 3.0, 0.0]], [[14.0, -6.0, 0.0]], [[5.0, 18.0, 0.0]]])
    k, gz = np.array([[1.2, 2.0, 1.0]]), np.array([[8.0, 9.0, 9.8]])
    max_eigen = max(7 + math.sqrt(1.2 * 8 * 2), 6 + math.sqrt(2 * 9 * 3))
    assert reference_dt(state, k, gz, 5.0, SCALE) == pytest.approx(
        min(0.25 * 5 / max_eigen, 0.45 * math.sqrt(3 / 9.8))
    )
    assert reference_dt(state, k, gz, 500.0, SCALE) == pytest.approx(
        0.45 * math.sqrt(3 / 9.8)
    )


def test_reference_explicit_source_interior_slab() -> None:
    dx = 5.0
    bed = -np.arange(15) * dx * math.tan(math.radians(30))
    grid = Grid(np.tile(bed, (15, 1)), dx)
    params = FlowParams(phi_bed_deg=27, phi_int_deg=37, backend=Backend.NUMPY)
    solver = Titan2DMethodSolver(grid, params, SCALE)
    s = solver.initial_state(np.full(grid.b.shape, 2.0))
    s.hu.fill(14.0)
    dt = 0.01
    v0 = solver.volume(s.h)
    solver.step(s, dt)
    expected = 14 + dt * 2 * 9.8 * (
        math.sin(math.pi / 6) - math.cos(math.pi / 6) * math.tan(PHI_BED)
    )
    assert s.hu[7, 7] == pytest.approx(expected, rel=1e-11)
    assert s.h[7, 7] == pytest.approx(2.0, abs=1e-11)
    assert s.hv[7, 7] == pytest.approx(0.0, abs=1e-11)
    assert (solver.volume(s.h) + s.vol_out) / v0 == pytest.approx(1.0, abs=1e-10)


def test_reference_flat_stationary_interior() -> None:
    grid = Grid(np.zeros((15, 15)), 5.0)
    solver = Titan2DMethodSolver(grid, FlowParams(backend=Backend.NUMPY), SCALE)
    s = solver.initial_state(np.ones(grid.b.shape))
    solver.step(s, 0.01)
    np.testing.assert_allclose(s.h[2:-2, 2:-2], 1.0, atol=1e-11)
    np.testing.assert_allclose(s.hu[2:-2, 2:-2], 0, atol=1e-11)
    np.testing.assert_allclose(s.hv[2:-2, 2:-2], 0, atol=1e-11)


def test_reference_radial_release_and_mass_budget() -> None:
    grid = Grid(np.zeros((61, 61)), 2.0, -60, -60)
    h = np.maximum(1 - (grid.x[None, :] ** 2 + grid.y[:, None] ** 2) / 100, 0)
    solver = Titan2DMethodSolver(
        grid,
        FlowParams(phi_bed_deg=20, phi_int_deg=30, backend=Backend.NUMPY),
        Titan2DScale(100, 5),
    )
    s = solver.initial_state(h)
    initial_volume = solver.volume(s.h)
    for frame in solver.run(s, 2.0, 0.5):
        assert (
            np.isfinite(frame.h).all()
            and np.isfinite(frame.hu).all()
            and np.isfinite(frame.hv).all()
        )
        assert frame.h.min() >= 0
        assert (
            solver.volume(frame.h) + frame.vol_out
        ) / initial_volume == pytest.approx(1.0, abs=1e-8)
        np.testing.assert_allclose(frame.h, frame.h[::-1, :], atol=1e-10, rtol=0)
        np.testing.assert_allclose(frame.h, frame.h[:, ::-1], atol=1e-10, rtol=0)


@pytest.mark.parametrize("backend", list(Backend))
def test_volcano_run_accounts_for_outflow(backend: Backend) -> None:
    grid = synthetic_volcano(n=80, dx=60.0, base_r=1500.0)
    pile = PileSource(0.0, -100.0, 60.0, 300.0)
    params = FlowParams(phi_bed_deg=14.0, backend=backend)
    solver = Titan2DMethodSolver(
        grid, params, Titan2DScale.from_release(4000, None, pile.volume)
    )
    h, *momentum = reference_pile_state(grid, [pile])
    *_, last = solver.run(solver.initial_state(h, np.stack(momentum)), 120.0, 30.0)
    initial = solver.volume(h)
    assert last.vol_out > 0.01 * initial, "test should exercise outflow"
    assert solver.volume(last.h) + last.vol_out == pytest.approx(initial, rel=1e-9)


def test_reference_numba_operator_and_step_parity() -> None:
    from dataclasses import replace

    rng = np.random.default_rng(123)
    x = np.linspace(-10, 10, 13)
    y = np.linspace(-15, 15, 15)
    bed = 0.1 * x[None, :] + 0.02 * y[:, None] ** 2 + 0.003 * x[None, :] * y[:, None]
    grid = Grid(bed, 2.0)
    p = FlowParams(phi_bed_deg=27, phi_int_deg=37, backend=Backend.NUMPY)
    numpy_solver = Titan2DMethodSolver(grid, p, SCALE)
    numba_solver = Titan2DMethodSolver(
        grid, replace(p, backend=Backend.NUMBA), SCALE
    )
    h = rng.uniform(0.0, 2.0, grid.b.shape)
    h[h < 0.3] = 0
    a = numpy_solver.initial_state(h)
    a.hu[:] = h * rng.uniform(-8, 8, h.shape)
    a.hv[:] = h * rng.uniform(-8, 8, h.shape)
    a.step = 51
    b = numba_solver.initial_state(h)
    b.hu[:] = a.hu
    b.hv[:] = a.hv
    b.step = a.step
    aa, bb = numpy_solver.operators(a), numba_solver.operators(b)
    assert aa is not None and bb is not None
    assert aa.dt == pytest.approx(bb.dt, rel=1e-10, abs=1e-10)
    np.testing.assert_allclose(aa.transport, bb.transport, rtol=1e-10, atol=1e-10)
    np.testing.assert_allclose(aa.k, bb.k, rtol=1e-10, atol=1e-10)
    for term in ("gravity", "basal", "curvature", "shear"):
        np.testing.assert_allclose(
            getattr(aa.forces, term), getattr(bb.forces, term), rtol=1e-10, atol=1e-10
        )
    numpy_solver.step(a, aa.dt)
    numba_solver.step(b, bb.dt)
    for u, v in ((a.h, b.h), (a.hu, b.hu), (a.hv, b.hv)):
        np.testing.assert_allclose(u, v, rtol=1e-10, atol=1e-10)
    assert a.vol_out == pytest.approx(b.vol_out, rel=1e-10, abs=1e-10)


def test_reference_ritter_dam_break_resolution_convergence() -> None:
    """Flat frictionless dam break, three spacings and an independent exact solution."""
    t_end = 0.7
    errors = []
    for dx in (0.5, 0.25, 0.125):
        n = int(20 / dx)
        grid = Grid(np.zeros((n, n)), dx, -10 + dx / 2, -10 + dx / 2)
        solver = Titan2DMethodSolver(
            grid,
            FlowParams(phi_bed_deg=0, phi_int_deg=0, backend=Backend.NUMPY),
            Titan2DScale(20, 1),
        )
        h0 = np.broadcast_to((grid.x < 0).astype(float), grid.b.shape)
        s = solver.initial_state(h0)
        initial = solver.volume(s.h)
        for frame in solver.run(s, t_end, t_end):
            assert frame.h.min() >= 0
            assert (solver.volume(frame.h) + frame.vol_out) / initial == pytest.approx(
                1, abs=1e-8
            )
        c = math.sqrt(9.8)
        xi = grid.x / t_end
        exact = np.where(
            xi < -c, 1, np.where(xi < 2 * c, ((2 * c - xi) / (3 * c)) ** 2, 0)
        )
        mask = abs(grid.x) < 6
        error = float(np.mean(np.abs(s.h[n // 2, mask] - exact[mask])))
        errors.append(error)
    assert errors[0] > errors[1] > errors[2]
    print("Ritter mean absolute depth errors [m]", errors)


@pytest.mark.parametrize("branching", [False, True])
def test_reference_wet_dry_channel_and_symmetric_branches(branching: bool) -> None:
    """The mirrored terrain and release imply equal branch volumes and zero lateral centroid."""
    dx = 2.0
    x = np.arange(0.0, 142.0, dx)[None, :]
    y = np.arange(-50.0, 52.0, dx)[:, None]
    if branching:
        branch = 17.0 * np.clip((x - 30.0) / 40.0, 0.0, 1.0)
        bed = -0.42 * x + 0.000012 * (y**2 - branch**2) ** 2
    else:
        bed = -0.42 * x + 0.008 * y**2
    grid = Grid(bed, dx, 0.0, -50.0)
    solver = Titan2DMethodSolver(
        grid,
        FlowParams(phi_bed_deg=10, phi_int_deg=25, backend=Backend.NUMPY),
        Titan2DScale(140, 4),
    )
    h = 3.0 * np.maximum(1 - ((x - 20) ** 2 + y**2) / 100, 0)
    state = solver.initial_state(h)
    initial = solver.volume(state.h)

    def check_step(frame):
        assert frame.h.min() >= 0.0
        assert all(np.isfinite(a).all() for a in (frame.h, frame.hu, frame.hv))
        assert (solver.volume(frame.h) + frame.vol_out) / initial == pytest.approx(
            1.0, abs=1e-8
        )

    for frame in solver.run(state, 8.0, 1.0, check_step):
        np.testing.assert_allclose(frame.h, frame.h[::-1, :], atol=1e-10, rtol=0)
        np.testing.assert_allclose(frame.hu, frame.hu[::-1, :], atol=1e-10, rtol=0)
        np.testing.assert_allclose(frame.hv, -frame.hv[::-1, :], atol=1e-10, rtol=0)

    # Resolve forward wetting beyond the starting footprint, retaining dry cells.
    assert np.any(state.h[:, grid.x > 40] > 0.1)
    assert np.any(state.h == 0)
    assert float(np.sum(state.h * y) / np.sum(state.h)) == pytest.approx(0, abs=1e-10)
    if branching:
        downstream = grid.x > 60
        north = solver.volume(state.h[grid.y > 0][:, downstream])
        south = solver.volume(state.h[grid.y < 0][:, downstream])
        assert north > 0.0 and south > 0.0
        assert north == pytest.approx(south, abs=1e-8)
