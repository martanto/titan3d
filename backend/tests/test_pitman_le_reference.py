"""Independent dimensional checks against pinned Titan2D v4.2.0 formulas.

The small scalar reference calculations follow the upstream nondimensional
variables in element2.C and integrators.C. They are evaluated at nonzero
velocities, nontrivial fraction and both face directions.
"""

from pathlib import Path

import numpy as np
import pytest

from titan3d.core.grid import Grid
from titan3d.core.params import (
    Backend,
    FlowModel,
    FlowParams,
    PileSource,
    EarthPressure,
    TwoPhaseParams,
)
from titan3d.core.amr_mesh import LeafMesh
from titan3d.core.scenario import Scenario, run_scenario
from titan3d.core.curvature import reference_bed_geometry
from titan3d.core.pitman_le import (
    PitmanLeSolver,
    phase_initial_state,
    reference_gradients,
)
from titan3d.core.pitman_le_numerics import (
    apply_drag,
    physical_flux,
    reference_pressure,
    upstream_face_flux,
    upstream_wave_bounds,
    upstream_terrain_source,
)


LENGTH = 4000.0
HEIGHT = (np.pi * 55**2 * 30 / 2) ** (1 / 3)
MATERIAL = TwoPhaseParams(reference_length_m=LENGTH, reference_height_m=HEIGHT)
EPSILON = HEIGHT / LENGTH
VELOCITY = np.sqrt(MATERIAL.gravity * LENGTH)


@pytest.mark.parametrize("axis", [0, 1])
def test_titan2d_dimensional_flux(axis):
    """Compare the code's equivalent phase fluxes to upstream total/solid fluxes."""
    hs, hf, vsx, vsy, vfx, vfy = 1.4, 0.6, 4.0, -2.0, 6.0, 3.0
    gravity = 8.7
    k, cross = 1.3, -0.4
    # Original array indexes 0..5: h, h*phi, hs*vsx, hs*vsy, h*vfx, h*vfy.
    h = (hs + hf) / HEIGHT
    solid = hs / HEIGHT
    v_s = np.array([vsx, vsy]) / VELOCITY
    v_f = np.array([vfx, vfy]) / VELOCITY
    qs = solid * v_s
    qf = h * v_f
    r = MATERIAL.ratio
    gz = gravity / MATERIAL.gravity
    temp = EPSILON * k * solid * gz
    temp2 = EPSILON * cross * h * solid * gz
    upstream = np.zeros(6)
    upstream[0] = qs[axis] + qf[axis] * (1 - solid / h)
    upstream[1] = qs[axis]
    upstream[2:4] = qs * v_s[axis]
    upstream[2 + axis] += 0.5 * (1 - r) * temp * h
    upstream[3 - axis] += 0.5 * (1 - r) * temp2
    upstream[4:6] = qf * v_f[axis]
    upstream[4 + axis] += 0.5 * EPSILON * h**2 * gz
    expected = np.stack((upstream[1], upstream[0] - upstream[1], *upstream[2:]))
    expected[:2] *= HEIGHT * VELOCITY
    expected[2:] *= HEIGHT * VELOCITY**2
    u = np.array([[hs, hf, hs * vsx, hs * vsy, (hs + hf) * vfx, (hs + hf) * vfy]]).T
    actual = physical_flux(
        u, np.array([k]), np.array([cross]), np.array([axis]), gravity, r, 1e-3
    )
    np.testing.assert_allclose(actual[:, 0], expected, rtol=1e-12, atol=1e-12)
    wave = np.sqrt((EPSILON * k * solid + h - solid) * gz) * VELOCITY
    low, high = upstream_wave_bounds(
        u, np.array([k]), np.array([axis]), np.array([gravity]), EPSILON, r, 1e-3
    )
    assert low[0] <= min(v_s[axis], v_f[axis]) * VELOCITY - wave + 1e-12
    assert high[0] >= max(v_s[axis], v_f[axis]) * VELOCITY + wave - 1e-12


def test_titan2d_corrector_terrain_terms():
    """SI t1–t4 of upstream solid and fluid correctors, retaining scaled slope terms."""
    hs, hf, k = 1.4, 0.6, 1.3
    bgrad = np.array([[0.31], [-0.15]])
    hgrad = np.array([[0.12], [0.02]])
    shear = np.array([[-0.2], [0.3]])
    gz = 8.7 / MATERIAL.gravity
    gxy = -gz * bgrad
    solid, total = hs / HEIGHT, (hs + hf) / HEIGHT
    r = MATERIAL.ratio
    t1 = (1 - r) * (-EPSILON * k * bgrad + EPSILON * shear * bgrad[::-1]) * solid * gz
    t2 = r * solid * np.array([[gz], [1.0]]) * hgrad
    t3 = EPSILON * r * solid * gz * bgrad
    t4 = solid * gxy
    expected = (
        np.concatenate((t1 - t2 - t3 + t4, total * gxy)) * HEIGHT * MATERIAL.gravity
    )
    u = np.array([[hs, hf, 0, 0, 0, 0]]).T
    actual = upstream_terrain_source(
        u,
        np.array([k]),
        shear,
        np.array([gz * MATERIAL.gravity]),
        bgrad,
        hgrad,
        EPSILON,
        r,
        reference_gravity=MATERIAL.gravity,
    )
    np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-12)


def test_titan2d_drag_scaling():
    """Compare the initial derivative of analytic drag to calc_drag_force."""
    hs, hf, vs, vf = 1.4, 0.6, 4.0, 6.0
    u = np.array([[hs, hf, hs * vs, 0, (hs + hf) * vf, 0]]).T
    old = u.copy()
    ratio = MATERIAL.ratio
    solid, h = hs / HEIGHT, (hs + hf) / HEIGHT
    temp = solid * (1 - solid / h) ** (-2) / MATERIAL.terminal_velocity
    upstream = (1 - ratio) * temp * (vf - vs) / VELOCITY
    expected = upstream * HEIGHT * MATERIAL.gravity
    dt = 1e-6
    apply_drag(u, dt, MATERIAL, 1e-3)
    actual_s = (u[2, 0] - old[2, 0]) / dt
    actual_f = (u[4, 0] - old[4, 0]) / dt
    assert actual_s == pytest.approx(expected, rel=1e-5)
    assert actual_f == pytest.approx(-expected / ratio, rel=1e-5)


def test_reference_limited_gradient_and_boundary():
    mesh = LeafMesh(Grid(np.zeros((5, 5)), 2), np.ones((3, 3), dtype=bool))
    # Both slopes positive but unequal; gamma=1 selects the smaller slope.
    values = np.tile([0.0, 0.0001, 0.0005, 0.0013, 0.0006], (5, 1)).ravel()
    grad = reference_gradients(mesh, values[None], length_scale=2)
    assert grad[0, 0, mesh.owner[2, 2]] == pytest.approx(0.0004)
    # The positive 0.0001 slope is in the deadband, while the other is not.
    assert grad[0, 0, mesh.owner[2, 1]] == pytest.approx(0.00005)
    assert grad[0, 0, mesh.owner[2, 3]] == 0
    assert np.all(grad[:, :, mesh.owner[0]] == 0)
    assert np.all(grad[:, 1] == 0)


def test_reference_pressure_yield_and_shear_threshold():
    hs = np.array([0.3, 0.3, 0.3, 0.3, 0.00001])
    qs = np.stack((hs * np.array([0.01, 0.01, 0.01, 0.00001, 0.01]), np.zeros(5)))
    dhs = np.zeros((2, 5))
    dqs = np.zeros((2, 2, 5))
    dqs[0, 0] = hs * np.array([0.2, -0.2, 0.00001, 0.2, 0.2])
    dqs[0, 1] = hs * 0.02
    phi_i, phi_b = np.radians(37), np.radians(27)
    k, face, early = reference_pressure(hs, qs, dhs, dqs, phi_i, phi_b)
    _, _, late = reference_pressure(hs, qs, dhs, dqs, phi_i, phi_b, friction_tiny=1e-9)
    neutral = 2 / np.cos(phi_i) ** 2 - 1
    assert k[0] < neutral < k[1]
    assert k[2] == pytest.approx(neutral)
    assert k[3] == k[4] == 1
    assert early[0, 0] == 0
    assert face[0, 0] == late[0, 0] == pytest.approx(-np.sin(phi_i) * k[0])


def test_reference_total_dry_cutoff_preserves_cell_state():
    left = np.array([[0.001, 0.002, 0.003, 0, 0.004, 0]]).T
    right = left * 0
    original = left.copy()
    k, axis, shear, g = np.ones(1), np.zeros(1, dtype=int), np.zeros(1), np.full(1, 9.8)
    args = (k, k, shear, shear, axis, g, g, EPSILON, MATERIAL.ratio, 1e-3)
    assert np.any(upstream_face_flux(left, right, *args) != 0)
    flux = upstream_face_flux(left, right, *args, total_dry=1e-4 * HEIGHT)
    np.testing.assert_array_equal(flux, 0)
    np.testing.assert_array_equal(left, original)


def test_reference_hll_defaults_to_literal_dry_neighbour_envelope():
    # Against a dry neighbour the original estimate doubles the sound
    # increment only, with phase velocities retained.
    left = np.array([[1.4, 0.6, 1.4 * 4, 0, 2 * 6, 0]]).T
    right = np.zeros_like(left)
    k, shear, axis, g = np.ones(1), np.zeros(1), np.zeros(1, dtype=int), np.full(1, 9.8)
    args = (k, k, shear, shear, axis, g, g, EPSILON, MATERIAL.ratio, 1e-3)
    sound = np.sqrt(g * (left[0] + left[1] / EPSILON))
    low, high = min(0.0, float((4 - 2 * sound)[0])), float((6 + 2 * sound)[0])
    fl = physical_flux(left, k, shear, axis, g, MATERIAL.ratio, 1e-3)
    expected = (high * fl + low * high * (right - left)) / (high - low)
    np.testing.assert_allclose(
        upstream_face_flux(left, right, *args), expected, rtol=1e-12, atol=1e-12
    )


def test_reference_pile_uses_nine_node_weights():
    grid = Grid(np.zeros((3, 3)), 2, -2, -2)
    pile = PileSource(0, 0, 3, 5, 0.7)
    h, _ = phase_initial_state(
        grid, [pile], np.dtype("float64"), reference_quadrature=True
    )
    # Weighted mean squared radius over the nine nodes of the central cell is 1 m².
    np.testing.assert_allclose(h[:, 1, 1], np.array([0.7, 0.3]) * 3 * (1 - 1 / 25))


def test_adaptive_window_has_correct_projected_origin():
    grid = Grid(np.zeros((60, 80)), 2, 644000, 2157000)
    p = FlowParams(model=FlowModel.PITMAN_LE, amr=True, two_phase=MATERIAL)
    solver = PitmanLeSolver(grid, p)
    depths = np.zeros((2, grid.ny, grid.nx))
    depths[:, 24:27, 41:44] = 1
    solver.initial_state(depths)
    assert solver.window is not None and solver.mesh is not None
    j, i = solver.window
    assert j.start != i.start
    assert solver.mesh.grid.x0 == grid.x[i.start]
    assert solver.mesh.grid.y0 == grid.y[j.start]


def test_split_friction_and_drag_have_upstream_initial_derivative():
    # Identical pre-source states on a curved bed. The stable split source
    # update must converge to the native explicit derivative as dt shrinks.
    x, y = np.meshgrid(np.arange(5) * 2.0, np.arange(5) * 2.0)
    grid = Grid(0.04 * x**2 - 0.03 * y**2 + 0.1 * x, 2)
    p = FlowParams(model=FlowModel.PITMAN_LE, two_phase=MATERIAL, phi_bed_deg=27)
    solver = PitmanLeSolver(grid, p)
    mesh = LeafMesh(grid, np.ones((3, 3), dtype=bool))
    win = (slice(0, 5), slice(0, 5))
    old = np.broadcast_to(
        np.array([1.4, 0.6, 1.4 * 4, 1.4 * (-2), 2 * 6, 2 * 3])[:, None], (6, mesh.n)
    ).copy()
    vs, vf = old[2:4] / old[0], old[4:6] / (old[0] + old[1])
    cos = mesh.restrict(solver.geom.cos_theta)
    curvature = np.stack(
        (mesh.restrict(solver.geom.bxx), mesh.restrict(solver.geom.byy))
    )
    ratio = MATERIAL.ratio
    friction = (
        -(1 - ratio)
        * old[0]
        * vs
        / np.hypot(*vs)
        * np.tan(np.radians(27))
        * (MATERIAL.gravity * cos + vs**2 * curvature)
    )
    drag = (
        (1 - ratio)
        * old[0]
        * (vf - vs)
        * MATERIAL.gravity
        / (MATERIAL.drag_velocity * (old[1] / (old[0] + old[1])) ** 2)
    )
    expected = np.vstack((friction + drag, -drag / ratio))
    errors = []
    for dt in (1e-3, 1e-4, 1e-5):
        result = old.copy()
        solver._friction(mesh, result, win, dt)
        np.testing.assert_array_equal(result[:2], old[:2])
        errors.append(
            np.linalg.norm((result[2:] - old[2:]) / dt - expected)
            / np.linalg.norm(expected)
        )
    assert errors[0] > errors[1] > errors[2]
    assert errors[2] < 1e-4


@pytest.mark.parametrize("adaptive", [False, True])
def test_compiled_reference_gradients_exact(adaptive):
    rng = np.random.default_rng(42)
    grid = Grid(np.zeros((13, 17)), 5)
    shape = ((grid.ny + 1) // 2, (grid.nx + 1) // 2)
    refined = rng.random(shape) > 0.5 if adaptive else np.ones(shape, dtype=bool)
    mesh = LeafMesh(grid, refined)
    fields = rng.normal(size=(4, mesh.n)) * 0.001
    np.testing.assert_array_equal(
        reference_gradients(mesh, fields, LENGTH, compiled=True),
        reference_gradients(mesh, fields, LENGTH),
    )


def test_compiled_reference_wave_and_flux_exact():
    rng = np.random.default_rng(43)
    n = 1000
    left, right = rng.uniform(0, 2, (6, n)), rng.uniform(0, 2, (6, n))
    left[2:] *= rng.normal(size=(4, n))
    right[2:] *= rng.normal(size=(4, n))
    left[:, ::7], right[:, ::9] = 0, 0
    left[0, ::11], right[0, ::13] = 0, 1e-5
    left[:2, ::19] *= 1e-4
    right[:2, ::17] *= 1e-4
    kl, kr = rng.uniform(0.5, 4, n), rng.uniform(0.5, 4, n)
    shear_l, shear_r = rng.uniform(-0.5, 0.5, n), rng.uniform(-0.5, 0.5, n)
    gl, gr = rng.uniform(2, 9.8, n), rng.uniform(2, 9.8, n)
    axis = rng.integers(0, 2, n)
    args = (
        left,
        right,
        kl,
        kr,
        shear_l,
        shear_r,
        axis,
        gl,
        gr,
        EPSILON,
        MATERIAL.ratio,
        0.001,
    )
    for guarded in (False, True):
        np.testing.assert_array_equal(
            upstream_face_flux(
                *args, total_dry=HEIGHT * 1e-4, guarded=guarded, compiled=True
            ),
            upstream_face_flux(*args, total_dry=HEIGHT * 1e-4, guarded=guarded),
        )
    args = (left, kl, axis, gl, EPSILON, MATERIAL.ratio, 0.001)
    np.testing.assert_array_equal(
        upstream_wave_bounds(*args, compiled=True), upstream_wave_bounds(*args)
    )


@pytest.mark.parametrize("adaptive", [False, True])
@pytest.mark.parametrize("face_cfl", [False, True])
def test_compiled_reference_complete_steps_exact(adaptive, face_cfl):
    x, y = np.meshgrid(np.arange(21) * 5.0, np.arange(19) * 5.0)
    grid = Grid(0.1 * x + 0.15 * y + 0.0003 * (x**2 - y**2), 5)
    p = FlowParams(
        model=FlowModel.PITMAN_LE,
        two_phase=MATERIAL,
        backend=Backend.NUMBA,
        amr=adaptive,
    )
    solvers = [
        PitmanLeSolver(
            grid, p, reference_acceleration=enabled, reference_face_cfl=face_cfl
        )
        for enabled in (False, True)
    ]
    piles = [PileSource(50, 45, 2, 13, 0.7), PileSource(25, 25, 0.001, 8, 0.6)]
    depths, _ = phase_initial_state(
        grid, piles, p.precision.dtype, reference_quadrature=True
    )
    states = [solver.initial_state(depths) for solver in solvers]
    for _ in range(60):
        dt, other = [
            solver.max_dt(state) for solver, state in zip(solvers, states, strict=True)
        ]
        assert dt == other
        for solver, state in zip(solvers, states, strict=True):
            solver.step(state, dt)
        np.testing.assert_array_equal(states[0].u, states[1].u)
    np.testing.assert_array_equal(states[0].out, states[1].out)
    np.testing.assert_array_equal(solvers[0].mass_error, solvers[1].mass_error)
    assert solvers[0].nonhyperbolic_steps == solvers[1].nonhyperbolic_steps
    for name in solvers[0].phase_max:
        np.testing.assert_array_equal(
            solvers[0].phase_max[name], solvers[1].phase_max[name]
        )


def test_reference_source_gate_and_cfl_ignore_subcutoff_state():
    # Convex bed, dormant thin material with large momentum. Its face states
    # are zero and the native corrector applies no basal or drag source.
    x, y = np.meshgrid(np.arange(7) * 5.0, np.arange(7) * 5.0)
    grid = Grid(-0.02 * (x**2 + y**2), 5)
    p = FlowParams(model=FlowModel.PITMAN_LE, two_phase=MATERIAL, backend=Backend.NUMBA)
    solver = PitmanLeSolver(grid, p, reference_normal_floor=False)
    depths = np.zeros((2, 7, 7))
    depths[:, 3, 3] = np.array([0.7, 0.3]) * solver.reference_dry * 0.99
    velocities = np.full((4, 7, 7), 300.0)
    state = solver.initial_state(depths, velocities)
    original = state.u.copy()
    assert np.isinf(solver.max_dt(state))
    solver.step(state, 0.1)
    np.testing.assert_array_equal(state.u, original)
    assert solver.mass_error.max() == 0


def test_reference_source_gate_uses_negligible_solid_depth():
    grid = Grid(np.zeros((5, 5)), 5)
    p = FlowParams(model=FlowModel.PITMAN_LE, two_phase=MATERIAL)
    solver = PitmanLeSolver(grid, p)
    mesh = LeafMesh(grid, np.ones((3, 3), dtype=bool))
    u = np.zeros((6, mesh.n))
    u[0] = solver.reference_dry * 0.5
    u[1] = 1.0
    u[2] = u[0] * 4.0
    u[4] = (u[0] + u[1]) * 6.0
    original = u.copy()
    solver._friction(mesh, u, (slice(0, 5), slice(0, 5)), 0.01)
    np.testing.assert_array_equal(u, original)


def test_reference_solver_uses_attached_native_geometry():
    grid = Grid(np.zeros((7, 9)), 5, 40, 40)
    x, y = np.meshgrid(np.arange(12) * 20.0, 220 - np.arange(12) * 20.0)
    grid.reference_terrain = reference_bed_geometry(
        0.2 * x + 0.1 * y, 0, 220, 20, grid.x, grid.y
    )
    p = FlowParams(model=FlowModel.PITMAN_LE, two_phase=MATERIAL)
    solver = PitmanLeSolver(grid, p)
    np.testing.assert_array_equal(solver.bed_gradient, grid.reference_terrain.gradient)
    np.testing.assert_array_equal(
        solver.geom.cos_theta, grid.reference_terrain.geometry.cos_theta
    )


def test_reference_face_timestep_dry_neighbor_and_native_cap():
    grid = Grid(np.zeros((7, 7)), 10)
    p = FlowParams(
        model=FlowModel.PITMAN_LE,
        two_phase=MATERIAL,
        earth_pressure=EarthPressure.HYDROSTATIC,
    )
    solver = PitmanLeSolver(grid, p, reference_face_cfl=True)
    depths = np.zeros((2, 7, 7))
    depths[:, 3, 3] = [1.4, 0.6]
    velocity = np.broadcast_to(
        np.array([4.0, -2.0, 6.0, 3.0])[:, None, None], (4, 7, 7)
    )
    s = solver.initial_state(depths, velocity)
    h = 2.0
    normal = MATERIAL.gravity
    c = np.sqrt(normal * (1.4 + 0.6 / EPSILON))
    u = s.u[:, 3, 3, None]
    denom = 0.0
    for axis, vs, vf in ((0, 4.0, 6.0), (1, -2.0, 3.0)):
        low, high = upstream_wave_bounds(
            u,
            np.ones(1),
            np.array([axis]),
            np.array([normal]),
            EPSILON,
            MATERIAL.ratio,
            p.h_dry,
        )
        lo = min(float(low[0]), min(vs, vf) - 2 * c)
        hi = max(float(high[0]), max(vs, vf) + 2 * c)
        denom += max(abs(lo), abs(hi))
    cap = min(
        0.25 * grid.dx / max(abs(v + c) for v in (4.0, -2.0, 6.0, 3.0)),
        0.45 * np.sqrt(h / 9.8),
    )
    assert solver.max_dt(s) == pytest.approx(
        min(p.cfl * grid.dx / denom, cap), rel=1e-14
    )


@pytest.mark.parametrize("adaptive", [False, True])
def test_reference_scenario_matches_colima_profile(adaptive):
    """The application selects the same reference operators as the benchmark."""
    y, x = np.mgrid[:17, :21]
    grid = Grid(-0.05 * x**2 + 0.1 * y, 5)
    p = FlowParams(
        model=FlowModel.PITMAN_LE,
        two_phase=MATERIAL,
        backend=Backend.NUMPY,
        amr=adaptive,
    )
    piles = [PileSource(50, 40, 2, 13, 0.7)]
    reference = PitmanLeSolver(
        grid, p, reference_normal_floor=False, reference_face_cfl=True
    )
    state = reference.initial_state(
        *phase_initial_state(grid, piles, p.precision.dtype, reference_quadrature=True)
    )
    expected = list(reference.run(state, 1.0, 0.5))
    output = Path(__file__).parent / "out_pitman_le" / f"scenario-profile-{adaptive}"
    result = run_scenario(Scenario(grid, p, piles, t_end=1.0, output_every=0.5), output)

    assert [item.steps for item in result.stats] == [frame.step for frame in expected]
    for index, frame in enumerate(expected):
        with np.load(result.frames_dir / f"{index:04d}.npz") as saved:
            for name, values in frame.fields(p.h_dry).items():
                np.testing.assert_array_equal(saved[name], values.astype(np.float32))
    np.testing.assert_array_equal(result.phase_mass_error, reference.mass_error)
    np.testing.assert_array_equal(result.h_max, reference.h_max)
    for name, field in reference.phase_max.items():
        np.testing.assert_array_equal(result.phase_max[name], field)


def test_compiled_reference_pressure_terrain_and_characteristics_exact():
    """Exercise serial and parallel paths across wet, dry and near-limit states."""
    import numba

    from titan3d.core.pitman_le_numerics import hyperbolic

    rng = np.random.default_rng(18840)
    n = 40000
    depth = 10 ** rng.uniform(-10, 2, (2, n))
    depth[:, ::17] = 0
    depth[0, 1::17] = 1e-4
    solid_velocity = rng.normal(0, 50, (2, n))
    fluid_velocity = solid_velocity + rng.normal(0, 10, (2, n))
    state = np.vstack(
        (depth, solid_velocity * depth[0], fluid_velocity * depth.sum(axis=0))
    )
    dhs, dqs = rng.normal(size=(2, n)), rng.normal(size=(2, 2, n))
    phi_int, phi_bed = np.radians(37), np.radians(27)
    normal = rng.uniform(0.01, 9.8, n)
    direction = rng.integers(0, 2, n)
    bed, total_gradient = rng.normal(size=(2, n)), rng.normal(size=(2, n))
    previous_threads = numba.get_num_threads()
    try:
        for threads in sorted({1, min(4, previous_threads)}):
            numba.set_num_threads(threads)
            pressure_args = (depth[0], state[2:4], dhs, dqs, phi_int, phi_bed)
            for hydrostatic in (False, True):
                for friction_tiny in (0.1, 1e-9):
                    expected = reference_pressure(
                        *pressure_args,
                        hydrostatic=hydrostatic,
                        friction_tiny=friction_tiny,
                    )
                    actual = reference_pressure(
                        *pressure_args,
                        hydrostatic=hydrostatic,
                        friction_tiny=friction_tiny,
                        compiled=True,
                    )
                    for actual_field, expected_field in zip(
                        actual, expected, strict=True
                    ):
                        np.testing.assert_array_equal(actual_field, expected_field)
            k, shear, _ = reference_pressure(*pressure_args)
            terrain_args = (
                state,
                k,
                shear,
                normal,
                bed,
                total_gradient,
                EPSILON,
                MATERIAL.ratio,
            )
            np.testing.assert_array_equal(
                upstream_terrain_source(
                    *terrain_args, reference_gravity=9.8, compiled=True
                ),
                upstream_terrain_source(*terrain_args, reference_gravity=9.8),
            )
            wave_args = (state, k, direction, normal, MATERIAL.ratio, 1e-8)
            np.testing.assert_array_equal(
                hyperbolic(*wave_args, compiled=True), hyperbolic(*wave_args)
            )
    finally:
        numba.set_num_threads(previous_threads)


@pytest.mark.parametrize("observer_only", [False, True])
def test_sparse_reference_run_preserves_state_and_diagnostics(observer_only):
    """Cover isolated dormant material, moving tiles and an ordinary mutable callback."""
    grid = Grid(np.zeros((81, 129)), 5)
    params = FlowParams(
        model=FlowModel.PITMAN_LE,
        two_phase=MATERIAL,
        backend=Backend.NUMBA,
    )
    solvers = [
        PitmanLeSolver(grid, params, reference_face_cfl=True, reference_sparse=sparse)
        for sparse in (False, True)
    ]
    depths = np.zeros((2, grid.ny, grid.nx))
    depths[:, 5:12, 5:12] = np.array([0.7, 0.3])[:, None, None]
    depths[:, 40, 110] = [0.002, 0.002]
    velocities = np.zeros((4, grid.ny, grid.nx))
    velocities[0, 5:12, 5:12] = 1.0
    states = [solver.initial_state(depths, velocities) for solver in solvers]
    traces = []
    for solver, state in zip(solvers, states, strict=True):
        records = []

        def observe(current, records=records):
            if not observer_only:
                current.u[2, 40, 110] += 1e-5
            records.append((current.t, current.u.copy()))

        list(
            solver.run(
                state,
                0.6,
                0.2,
                on_step=observe,
                cache_reference_diagnostics=observer_only,
            )
        )
        traces.append(records)
    assert len(traces[0]) == len(traces[1])
    for (t0, u0), (t1, u1) in zip(*traces, strict=True):
        assert t0 == t1
        np.testing.assert_array_equal(u0, u1)
    a, b = solvers
    np.testing.assert_array_equal(a.mass_error, b.mass_error)
    np.testing.assert_array_equal(a.h_max, b.h_max)
    np.testing.assert_array_equal(a.u_max, b.u_max)
    assert a.nonhyperbolic_steps == b.nonhyperbolic_steps
    assert a.nonhyperbolic_max_cells == b.nonhyperbolic_max_cells
    assert a.nonhyperbolic_max_depth == b.nonhyperbolic_max_depth
    for name in a.phase_max:
        np.testing.assert_array_equal(a.phase_max[name], b.phase_max[name])
