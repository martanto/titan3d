"""Second order for every friction law: predictor, face slopes, schema."""

import math
from copy import deepcopy
from dataclasses import replace

import numpy as np
import pytest
from pydantic import ValidationError

from titan3d.core.grid import Grid
from titan3d.core.params import (
    Order,
    Backend,
    Rheology,
    FlowParams,
    FluxSource,
    PileSource,
    StoppingRule,
    DepthGradient,
    EarthPressure,
    Titan2DMethodParams,
    PouliquenForterreParams,
)
from titan3d.core.sources import reference_pile_state
from titan3d.core.scenario import Scenario, NativeTitan2DParams
from titan3d.core.titan2d_method import Titan2DScale, half_step, face_transport
from titan3d.api.schemas.scenario import ScenarioRequest
from titan3d.api.workers.native_titan2d import native_input
from titan3d.core.titan2d_method_solver import Titan2DMethodSolver
from titan3d.core.titan2d_method_adaptive import AdaptiveTitan2DMethodSolver


SCALE = Titan2DScale(100, 5)
ANGLES = PouliquenForterreParams(15, 30, 18, 0.65, 0.5)
HYDROSTATIC = {"earth_pressure": EarthPressure.HYDROSTATIC}
VOELLMY = {"rheology": Rheology.VOELLMY, "mu": 0.15, "xi": 300.0, **HYDROSTATIC}
POULIQUEN = {
    "rheology": Rheology.POULIQUEN_FORTERRE,
    "pouliquen": ANGLES,
    **HYDROSTATIC,
}
CORRECTED = POULIQUEN | {
    "pouliquen": replace(ANGLES, depth_gradient=DepthGradient.CORRECTED)
}
LAWS = {
    "coulomb": {},
    "voellmy": VOELLMY,
    "pouliquen": POULIQUEN,
    "corrected": CORRECTED,
}
every_law = pytest.mark.parametrize("law", LAWS.values(), ids=LAWS)
other_laws = pytest.mark.parametrize("law", [VOELLMY, CORRECTED], ids=["v", "pf"])


def grid_of(dx: float, slope: float = 0.5, half: float = 40.0) -> Grid:
    axis = np.arange(-half, half + dx / 2, dx)
    x, y = np.meshgrid(axis, axis)
    return Grid(-slope * x + 0.05 * y, dx, -half, -half)


def solver_of(order, grid, backend=Backend.NUMBA, sources=(), **params):
    p = FlowParams(
        phi_bed_deg=20,
        phi_int_deg=30,
        backend=backend,
        titan2d_method=Titan2DMethodParams(100, 5, order),
    )
    return Titan2DMethodSolver(grid, replace(p, **params), SCALE, sources)


def test_half_step_of_uniform_flow_is_half_of_the_source() -> None:
    """Without gradients only gravity and friction act, for dt / 2."""
    ones = np.ones((5, 5))
    state = np.stack((2 * ones, 6 * ones, 0 * ones))
    g = np.stack((3 * ones, 0 * ones, 9 * ones))
    zero = np.zeros((2, 5, 5))
    args = (g, zero, zero, 1.0, 0.2, SCALE, 0.6, 0, 0.4)
    half = half_step(state, ones, np.zeros_like(state), *args)
    np.testing.assert_allclose(half[0], 2)
    np.testing.assert_allclose(half[1], 6 + 0.1 * 2 * (3 - 0.4 * 9))
    np.testing.assert_allclose(half[2], 0)
    # A vent adds material in the predictor as it does in the corrector.
    supply = np.stack((ones, 0 * ones, 0 * ones))
    np.testing.assert_allclose(half_step(state, ones, supply, *args)[0], 2.1)


def test_faces_use_limited_slopes_only_in_second_order() -> None:
    """A moving linear depth has the exact face flux in second order only."""
    x = np.arange(12.0) + 0.5
    h = np.broadcast_to(1 + 0.1 * x, (7, 12))
    state = np.stack((h, 50 * h, 0 * h))  # supercritical: upwind flux
    one = np.ones_like(h)
    for second, expected in ((False, 5.0), (True, 5.0)):
        transport, _ = face_transport(state, one, 9.8 * one, 1.0, 1e-4, second)
        np.testing.assert_allclose(transport[0, 2:-2, 3:-3], -expected)
    h = np.broadcast_to(1 + 0.01 * x**2, (7, 12))
    state = np.stack((h, 50 * h, 0 * h))
    exact = -50 * 0.02 * x
    error = [
        np.abs(face_transport(state, one, 9.8 * one, 1.0, 1e-4, s)[0][0, 3] - exact)[
            3:-3
        ].max()
        for s in (False, True)
    ]
    assert error[1] < 1e-9 < 0.4 < error[0]


def moving_blob(order: Order, dx: float, law: dict | None = None) -> np.ndarray:
    """A smooth thick blob after 0.5 s, averaged to 4 m cells.

    Equal friction angles keep the pressure coefficient constant. Its jumps
    between active and passive reduce either order's convergence.
    """
    grid = grid_of(dx, slope=0.3, half=32 - dx / 2)
    x, y = np.meshgrid(*(2 * [np.arange(-32 + dx / 2, 32, dx)]))
    h = 2 + np.exp(-((x**2 + y**2) / 80))
    solver = solver_of(order, grid, **(law or {"phi_int_deg": 20}))
    state = solver.initial_state(h, np.stack((6 * h, 0 * h)))
    *_, last = solver.run(state, 0.5, 0.5)
    n = round(4 / dx)
    return last.h.reshape(len(h) // n, n, -1, n).mean(axis=(1, 3))[4:-4, 4:-4]


@pytest.mark.parametrize("law", [None, VOELLMY, POULIQUEN, CORRECTED])
def test_second_order_converges_faster(law) -> None:
    fine = moving_blob(Order.SECOND, 0.5, law)
    error = {
        (o, dx): np.abs(moving_blob(o, dx, law) - fine).mean()
        for o in Order
        for dx in (2.0, 1.0)
    }
    assert error[Order.SECOND, 1.0] < 0.2 * error[Order.FIRST, 1.0]
    rates = {o: np.log2(error[o, 2.0] / error[o, 1.0]) for o in Order}
    assert rates[Order.FIRST] < 1 < 1.6 < rates[Order.SECOND]


def sliding_speed(order: Order, dt: float, law: dict) -> tuple[float, float]:
    """Speed after 2 s of a uniform 2 m layer on a slope, and the exact value."""
    grid = Grid(-5 * np.arange(9.0) * np.ones((9, 1)), 10.0, 0.0, 0.0)
    solver = solver_of(order, grid, curvature=False, **law)
    h = np.full_like(grid.b, 2.0)
    state = solver.initial_state(h, np.stack((h, 0 * h)))
    for _ in range(round(2 / dt)):
        # Far from the open edges the layer stays uniform.
        state.h[:], state.hv[:] = 2, 0
        state.hu[:] = state.hu[4, 4]
        solver.step(state, dt)
    gx, gz = solver.gravity[0, 4, 4], solver.gravity[2, 4, 4]

    def rate(v: float) -> float:
        if law["rheology"] == Rheology.VOELLMY:
            return gx - law["mu"] * gz - 9.8 * v**2 / (law["xi"] * 2)
        t1, t2 = (math.tan(math.radians(a)) for a in (15, 30))
        fr = v / math.sqrt(gz * 2)
        slow = math.tan(math.radians(18)) + (fr / 0.65) ** 0.001 * (
            t1 - math.tan(math.radians(18))
        )
        mu = (
            t1 + (t2 - t1) / (1 + 2 * 0.65 / (0.5 * fr))
            if fr >= 0.65
            else slow + (t2 - t1) / (1 + 2 / 0.5)
        )
        return gx - mu * gz

    v, n = 1.0, 20000
    for _ in range(n):  # independent midpoint integration with tiny steps
        v += 2 / n * rate(v + 1 / n * rate(v))
    return state.hu[4, 4] / 2, v


@other_laws
def test_uniform_layer_reaches_the_exact_speed_at_second_order(law) -> None:
    error = {}
    for order in Order:
        for dt in (0.1, 0.05):
            speed, exact = sliding_speed(order, dt, law)
            error[order, dt] = abs(speed - exact)
    assert error[Order.SECOND, 0.05] < 0.1 * error[Order.FIRST, 0.05]
    assert error[Order.SECOND, 0.05] < 0.35 * error[Order.SECOND, 0.1]


def test_half_step_stops_thin_flow_instead_of_reversing_it() -> None:
    """Turbulent drag on a thin fast layer exceeds its momentum."""
    ones, zero = np.ones((5, 5)), np.zeros((2, 5, 5))
    state = np.stack((0.01 * ones, 0.2 * ones, -0.2 * ones))
    g = np.stack((0 * ones, 0 * ones, 9.8 * ones))
    args = (g, zero, zero, 1.0, 0.2, SCALE, 0.0, 0, 0.1, None, 9.8 / 100)
    half = half_step(state, ones, np.zeros_like(state), *args)
    assert (half[1:] == 0).all() and (half[0] == 0.01).all()


@every_law
@pytest.mark.parametrize("order", list(Order))
def test_backends_agree_with_pile_and_vent(order: Order, law) -> None:
    grid = grid_of(1.0)
    pile = PileSource(-10, 0, 4, 9, speed=5, direction_deg=60)
    vent = FluxSource(5, 5, 6, 2.0, 0.5, 1.5, speed=4, direction_deg=90)
    h, *q = reference_pile_state(grid, [pile])
    if law is POULIQUEN and order == Order.SECOND:
        # Here 1e-14 grows to 1e-5 in 3 s, so compare each step from equal states.
        a, b = (solver_of(order, grid, backend, [vent], **law) for backend in Backend)
        one, _ = (s.initial_state(h, np.stack(q)) for s in (a, b))
        while one.t < 3:
            two, dt = deepcopy(one), a.max_dt(one)
            a.step(one, dt)
            b.step(two, dt)
            for name in ("h", "hu", "hv"):
                got, want = getattr(two, name), getattr(one, name)
                np.testing.assert_allclose(got, want, atol=1e-12)
        return
    states = []
    for backend in Backend:
        solver = solver_of(order, grid, backend, [vent], **law)
        *_, last = solver.run(solver.initial_state(h, np.stack(q)), 3.0, 1.0)
        assert solver.max_mass_residual < 1e-9
        total = solver.volume(last.h) + last.vol_out
        supplied = solver.volume(h) + last.vol_source + solver.clipped_volume
        assert total == pytest.approx(supplied, rel=1e-9)
        assert 0 <= solver.clipped_volume < 0.005 * supplied
        assert order == Order.SECOND or solver.clipped_volume == 0
        states.append(last)
    np.testing.assert_allclose(states[0].h, states[1].h, atol=1e-9)
    np.testing.assert_allclose(states[0].hu, states[1].hu, atol=1e-8)


@every_law
def test_active_window_does_not_change_second_order(law) -> None:
    grid = grid_of(1.0)
    h, *_ = reference_pile_state(grid, [PileSource(-10, 0, 4, 9)])
    small, full = (solver_of(Order.SECOND, grid, **law) for _ in range(2))
    full._window = lambda state: (slice(0, grid.ny), slice(0, grid.nx))
    a, b = (list(s.run(s.initial_state(h), 2.0, 2.0))[-1] for s in (small, full))
    np.testing.assert_allclose(a.h, b.h, rtol=0, atol=1e-13)


@pytest.mark.parametrize(
    "law", [{"phi_bed_deg": 0, "phi_int_deg": 0}, VOELLMY, CORRECTED]
)
def test_second_order_is_symmetric(law) -> None:
    """Coulomb without friction: its shear sign amplifies round-off in both orders."""
    grid = grid_of(1.0)
    flat = Grid(np.zeros_like(grid.b), 1.0, -40.0, -40.0)
    h, *_ = reference_pile_state(flat, [PileSource(0, 0, 6, 12)])
    solver = solver_of(Order.SECOND, flat, **law)
    *_, last = solver.run(solver.initial_state(h), 2.0, 2.0)
    for other in (last.h[::-1], last.h[:, ::-1], last.h.T):
        np.testing.assert_allclose(last.h, other, atol=1e-9)


@pytest.mark.parametrize("amr", [False, True])
def test_static_friction_holds_voellmy_in_second_order(amr) -> None:
    """A pile flatter than the friction angle stays where it is."""
    grid = Grid(np.zeros((64, 64)), 5.0, 0.0, 0.0)
    pile = PileSource(160, 160, 4, 60)
    p = FlowParams(
        **VOELLMY | {"mu": 0.3},
        amr=amr,
        stopping=StoppingRule.STATIC_FRICTION,
        titan2d_method=Titan2DMethodParams(100, 5, Order.SECOND),
    )
    h, *_ = reference_pile_state(grid, [pile])
    if amr:
        solver = AdaptiveTitan2DMethodSolver(grid, p, SCALE, (), [pile])
        state = solver.start()
    else:
        solver = Titan2DMethodSolver(grid, p, SCALE)
        state = solver.initial_state(h)
    frames = [replace(f, h=f.h.copy()) for f in solver.run(state, 5.0, 1.0)]
    # The adaptive mesh averages cells once, in its first update.
    start = frames[1].h if amr else h
    np.testing.assert_allclose(frames[-1].h, start, atol=1e-9)
    assert not frames[-1].hu.any() and not frames[-1].hv.any()


def test_schema_and_original_engine_input() -> None:
    numerics = {"order": "second"}
    for engine in ("titan2d-method", "titan2d"):
        ScenarioRequest.model_validate({"numerics": numerics | {"engine": engine}})
    for law in ("voellmy", "pouliquen-forterre"):
        material = {"rheology": law, "earth_pressure": "hydrostatic"}
        data = {"material": material, "numerics": numerics}
        ScenarioRequest.model_validate(data)
        data["numerics"] = numerics | {"engine": "titan2d"}
        with pytest.raises(ValidationError, match="Coulomb friction only"):
            ScenarioRequest.model_validate(data)
    for order in Order:
        scenario = Scenario(
            grid=Grid(np.zeros((9, 9)), 1.0, 0.0, 0.0),
            params=FlowParams(),
            piles=[PileSource(0, 0, 4, 12)],
            native_titan2d=NativeTitan2DParams(order=order),
        )
        assert f'order="{order.capitalize()}"' in native_input(scenario, None)
