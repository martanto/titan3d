"""Dimensional single-phase operators of Titan2D 4.2.0.

Friction laws: Coulomb, Voellmy and Pouliquen–Forterre. The formulation uses projected gravity, an explicit source and
HLL fluxes of first or second order. Two-phase flow has its own solver (`pitman_le`).
``titan2d_method_numba`` has compiled versions of ``cell_terms``, ``half_step``
and ``face_transport`` with the same arguments.
See docs/TITAN2D-COULOMB-PARITY.md for the nondimensional translation.
"""

import math
from dataclasses import replace, dataclass

import numpy as np

from titan3d.core.params import (
    ClassArray,
    FloatArray,
    FlowParams,
    DepthGradient,
    PouliquenForterreParams,
)
from titan3d.core.numerics import minmod


REFERENCE_GRAVITY = 9.8
REFERENCE_TINY = 1e-4
PouliquenTerms = tuple[float, float, float, float, float, float]


@dataclass(frozen=True)
class Titan2DScale:
    """The upstream length and height scales, in metres."""

    length: float
    height: float

    def __post_init__(self) -> None:
        if not all(math.isfinite(v) and v > 0 for v in (self.length, self.height)):
            raise ValueError("Reference scales must be positive and finite")

    @classmethod
    def from_release(
        cls, length: float, height: float | None, analytic_volume: float
    ) -> "Titan2DScale":
        """Resolve automatic height using the upstream rounded PI constant."""
        if height is None:
            height = (analytic_volume * (3.1415926 / math.pi)) ** (1 / 3)
        return cls(length, height)

    @property
    def velocity(self) -> float:
        return math.sqrt(REFERENCE_GRAVITY * self.length)

    @property
    def time(self) -> float:
        return self.length / self.velocity

    @property
    def dry_depth(self) -> float:
        return self.height * REFERENCE_TINY


def gravity_components(slope: FloatArray) -> FloatArray:
    """Projected gravity [gx, gy, gz], with positive downward normal gz."""
    gz = REFERENCE_GRAVITY / np.sqrt(1 + slope[0] ** 2 + slope[1] ** 2)
    return np.stack((-gz * slope[0], -gz * slope[1], gz))


def limited_derivatives(state: FloatArray, dx: float) -> FloatArray:
    """Gamma=1 slopes of conserved state; axes [x/y, component, y, x]."""
    dxu = np.zeros_like(state)
    dyu = np.zeros_like(state)
    center = state[:, 1:-1, 1:-1]
    dxu[:, 1:-1, 1:-1] = minmod(
        (state[:, 1:-1, 2:] - center) / dx,
        (center - state[:, 1:-1, :-2]) / dx,
    )
    dyu[:, 1:-1, 1:-1] = minmod(
        (state[:, 2:, 1:-1] - center) / dx,
        (center - state[:, :-2, 1:-1]) / dx,
    )
    return np.stack((dxu, dyu))


def _velocity(state: FloatArray, scale: Titan2DScale) -> FloatArray:
    h = state[0]
    return np.divide(
        state[1:], h, out=np.zeros_like(state[1:]), where=h > scale.dry_depth
    )


def _velocity_derivatives(
    state: FloatArray,
    derivatives: FloatArray,
    velocities: FloatArray,
    scale: Titan2DScale,
) -> FloatArray:
    """Quotient rule on the limited conserved-state derivatives."""
    h = state[0]
    numerator = derivatives[:, 1:] - velocities * derivatives[:, :1]
    return np.divide(
        numerator, h, out=np.zeros_like(numerator), where=h > scale.dry_depth
    )


def _threshold_sign(values: FloatArray, epsilon: float) -> FloatArray:
    return (values > epsilon).astype(values.dtype) - (values < -epsilon)


def pressure_root(phi_bed: float, phi_int: float) -> float:
    """The angles' part of the active and passive pressure coefficients."""
    return math.sqrt(max(0.0, 1 - math.cos(phi_int) ** 2 / math.cos(phi_bed) ** 2))


def bed_terms(classes: ClassArray, params: FlowParams) -> FloatArray:
    """``pressure_root`` and ``tan(phi_bed)`` of each cell of a material map."""
    phi_int = math.radians(params.phi_int_deg)
    angles = np.full(256, params.phi_bed_deg)
    for code, angle in params.bed_classes:
        angles[code] = angle
    table = np.array(
        [
            (pressure_root(phi, phi_int), math.tan(phi))
            for phi in map(math.radians, angles)
        ]
    ).T
    return table[:, classes]


def pouliquen_terms(params: PouliquenForterreParams) -> PouliquenTerms:
    """``tan`` of the angles, as ``mu1, mu2 - mu1, mu3``, then ``beta`` and ``L``.

    The last value is the weight of Titan2D's additional depth gradient, 1 or 0.
    """
    mu1, mu2, mu3 = (
        math.tan(math.radians(a))
        for a in (params.phi1_deg, params.phi2_deg, params.phi3_deg)
    )
    extra = float(params.depth_gradient == DepthGradient.TITAN2D)
    return mu1, mu2 - mu1, mu3, params.beta, params.length_m, extra


def pouliquen_friction(
    state: FloatArray, gz: FloatArray, scale: Titan2DScale, terms: PouliquenTerms
) -> FloatArray:
    """Upstream's Pouliquen–Forterre coefficient; zero in dry cells.

    It depends on the Froude number ``|u| / sqrt(gz h)`` and on ``h / L``.
    """
    mu1, rise, mu3, beta, length, _ = terms
    h = state[0]
    wet = h > scale.dry_depth
    depth = np.where(wet, h, 1.0)
    froude = np.hypot(*_velocity(state, scale)) / np.sqrt(gz * depth)
    fast = np.where(froude > 0, froude, 1.0)
    dynamic = mu1 + rise / (1 + depth * beta / (length * fast))
    slow = (
        mu3
        + np.where(froude > 0, (fast / beta) ** 0.001, 0.0) * (mu1 - mu3)
        + rise / (1 + depth / length)
    )
    return np.where(wet, np.where(froude >= beta, dynamic, slow), 0.0)


def pressure_coefficient(
    state: FloatArray,
    derivatives: FloatArray,
    scale: Titan2DScale,
    phi_bed: float,
    phi_int: float,
    root: FloatArray | None = None,
) -> FloatArray:
    """Upstream stationary/active/neutral/passive coefficient in SI fluxes.

    ``root`` holds ``pressure_root`` per cell and replaces ``phi_bed``.
    """
    velocities = _velocity(state, scale)
    gradients = _velocity_derivatives(state, derivatives, velocities, scale)
    divergence = gradients[0, 0] + gradients[1, 1]
    cos2_int = math.cos(phi_int) ** 2
    if root is None:
        root = np.asarray(pressure_root(phi_bed, phi_int))
    sign = _threshold_sign(divergence * scale.time, REFERENCE_TINY)
    k = 2 * (1 - sign * root) / cos2_int - 1
    stationary = np.all(np.abs(velocities) < REFERENCE_TINY * scale.velocity, axis=0)
    return np.where(stationary, 1.0, k)


def physical_flux(
    state: FloatArray, k: FloatArray, gz: FloatArray, axis: int, h_dry: float
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Physical flux, sound speed, and signed normal velocity."""
    h = state[0]
    wet = h >= h_dry
    normal_velocity = np.divide(
        state[axis + 1], h, out=np.zeros_like(h), where=wet & (h > 0)
    )
    sound = np.sqrt(k * gz * np.where(wet, h, 0.0))
    flux = np.where(wet, state * normal_velocity, 0.0)
    flux[axis + 1] += 0.5 * np.where(wet, h, 0.0) * sound**2
    return flux, sound, normal_velocity


def hll_flux(
    left: FloatArray,
    right: FloatArray,
    k_left: FloatArray,
    k_right: FloatArray,
    gz_left: FloatArray,
    gz_right: FloatArray,
    axis: int,
    h_dry: float,
) -> FloatArray:
    """Reference HLL flux, including the rarefaction envelope at dry edges."""
    fl, cl, ul = physical_flux(left, k_left, gz_left, axis, h_dry)
    fr, cr, ur = physical_flux(right, k_right, gz_right, axis, h_dry)
    wet_l, wet_r = left[0] >= h_dry, right[0] >= h_dry
    sl = np.minimum(ul - cl, ur - cr)
    sr = np.maximum(ul + cl, ur + cr)
    sl = np.where(~wet_l, ur - 2 * cr, np.where(~wet_r, ul - 2 * cl, sl))
    sr = np.where(~wet_l, ur + 2 * cr, np.where(~wet_r, ul + 2 * cl, sr))
    sl, sr = np.minimum(sl, 0), np.maximum(sr, 0)
    jump = np.where(wet_r, right, 0) - np.where(wet_l, left, 0)
    numerator = sr * fl - sl * fr + sl * sr * jump
    return np.divide(numerator, sr - sl, out=np.zeros_like(numerator), where=sr > sl)


def reference_dt(
    state: FloatArray, k: FloatArray, gz: FloatArray, dx: float, scale: Titan2DScale
) -> float:
    """Dimensional form of the reference cell-eigenvalue and freefall caps."""
    wet = state[0] > scale.dry_depth
    if not wet.any():
        return math.inf
    h = state[0, wet]
    speed = np.max(np.abs(state[1:, wet] / h), axis=0)
    wave = np.sqrt(k[wet] * gz[wet] * h)
    cfl_dt = 0.25 * dx / np.max(speed + wave)
    freefall_dt = 0.45 * math.sqrt(float(h.max()) / REFERENCE_GRAVITY)
    return float(min(cfl_dt, freefall_dt))


@dataclass(frozen=True)
class SourceForces:
    """Signed driving and resistance components [m²/s²] on projected cells."""

    gravity: FloatArray
    basal: FloatArray
    curvature: FloatArray
    shear: FloatArray
    turbulence: FloatArray

    @property
    def total(self) -> FloatArray:
        return self.gravity - self.drag

    @property
    def drag(self) -> FloatArray:
        """All friction forces, as compared with inertia by the stopping test."""
        return self.basal + self.curvature + self.turbulence + self.shear


def source_terms(
    state: FloatArray,
    derivatives: FloatArray,
    gravity: FloatArray,
    gravity_gradient: FloatArray,
    curvature: FloatArray,
    k: FloatArray,
    scale: Titan2DScale,
    phi_bed: float,
    phi_int: float,
    step: int,
    friction: float | FloatArray | None = None,
    turbulence: float = 0.0,
) -> SourceForces:
    """Frozen old-state single-phase source, excluding face transport.

    ``friction`` replaces ``tan(phi_bed)``. With zero angles, Voellmy's ``mu`` as
    ``friction`` and ``turbulence = g / xi`` this is the Voellmy source: pressure
    coefficient 1 and no internal shear. The turbulent drag is ``g |u| u / xi``.
    """
    h = state[0]
    wet = h > scale.dry_depth
    velocities = _velocity(state, scale)
    gradients = _velocity_derivatives(state, derivatives, velocities, scale)
    speed = np.hypot(velocities[0], velocities[1])
    unit_velocity = np.divide(
        velocities, speed, out=np.zeros_like(velocities), where=speed > 0
    )
    if friction is None:
        friction = math.tan(phi_bed)
    factor = np.where(wet, h, 0) * friction * unit_velocity
    normal = gravity[2]
    curvature_acc = velocities**2 * curvature
    contact = (normal + curvature_acc) > 0
    basal = np.where(contact, factor * normal, 0.0)
    curvature_force = np.where(contact, factor * curvature_acc, 0.0)
    threshold = 0.1 if step < 50 else 1e-9
    cross_derivative = np.stack((gradients[1, 0], gradients[0, 1]))
    signs = _threshold_sign(scale.time * cross_derivative, threshold)
    normal_depth_gradient = normal * derivatives[:, 0] + h * gravity_gradient
    shear = np.where(
        wet, h * k * math.sin(phi_int) * signs * normal_depth_gradient[::-1], 0
    )
    driving = np.where(wet, h * gravity[:2], 0)
    drag = turbulence * speed * velocities
    return SourceForces(driving, basal, curvature_force, shear, drag)


def static_friction(
    trial: FloatArray, moved: FloatArray, impulse: FloatArray, resting: FloatArray
) -> FloatArray:
    """Momentum when friction can hold material; not part of Titan2D.

    Args:
        trial: Momentum ``(2, ...)`` after all forces except friction.
        moved: The same with Titan2D's friction, which needs a velocity.
        impulse: Largest momentum change that friction can cause in the step.
        resting: Cells without velocity, where Titan2D's friction is zero.

    Returns:
        Zero where friction can absorb all momentum. Elsewhere ``moved``, but in
        resting cells ``trial`` reduced by the friction that opposes it.
    """
    size = np.hypot(trial[0], trial[1])
    left = np.maximum(size - impulse, 0)
    kept = np.divide(left, size, out=np.zeros_like(size), where=size > 0)
    return np.where(left == 0, 0.0, np.where(resting, trial * kept, moved))


def at_rest(state: FloatArray) -> FloatArray:
    """Cells whose momentum is exactly zero."""
    return (state[1] == 0) & (state[2] == 0)


def cell_terms(
    state: FloatArray,
    gravity: FloatArray,
    gravity_gradient: FloatArray,
    curvature: FloatArray,
    dx: float,
    scale: Titan2DScale,
    phi_bed: float,
    phi_int: float,
    step: int,
    friction: float,
    turbulence: float,
    bed: FloatArray | None = None,
    pouliquen: PouliquenTerms | None = None,
) -> tuple[FloatArray, SourceForces, float]:
    """Pressure coefficient, source forces and stable time step of ``state``.

    ``bed`` holds ``bed_terms`` per cell and replaces ``phi_bed`` and ``friction``.
    ``pouliquen`` replaces ``friction``; use it with zero angles. Upstream then adds
    a force ``gz h grad(h)``, which the fluxes already contain. It is kept, in
    ``SourceForces.shear``, unless its weight in ``pouliquen`` is 0.
    """
    d = limited_derivatives(state, dx)
    root, mu = (None, friction) if bed is None else bed
    if pouliquen is not None:
        mu = pouliquen_friction(state, gravity[2], scale, pouliquen)
    k = pressure_coefficient(state, d, scale, phi_bed, phi_int, root)
    forces = source_terms(
        state,
        d,
        gravity,
        gravity_gradient,
        curvature,
        k,
        scale,
        phi_bed,
        phi_int,
        step,
        mu,
        turbulence,
    )
    if pouliquen is not None:
        wet = state[0] > scale.dry_depth
        gradient = np.where(wet, pouliquen[5] * state[0] * gravity[2] * d[:, 0], 0.0)
        forces = replace(forces, shear=gradient)
    return k, forces, reference_dt(state, k, gravity[2], dx, scale)


def half_step(
    state: FloatArray,
    k: FloatArray,
    supply: FloatArray,
    gravity: FloatArray,
    gravity_gradient: FloatArray,
    curvature: FloatArray,
    dx: float,
    dt: float,
    scale: Titan2DScale,
    phi_int: float,
    step: int,
    friction: float,
    bed: FloatArray | None = None,
    turbulence: float = 0.0,
    pouliquen: PouliquenTerms | None = None,
) -> FloatArray:
    """Titan2D's Coulomb predictor: the state after half of ``dt``.

    ``supply`` is the vents' rate. Titan2D 4.2.0 subtracts it here although its
    corrector adds it; this version adds it in both.

    Titan2D has no predictor for the other laws. Here they use the same one, with
    zero angles and the friction of ``cell_terms``. As in their corrector, friction
    at least as large as the inertia stops a momentum component.
    """
    half_dt = 0.5 * dt
    mu = friction if bed is None else bed[1]
    if pouliquen is not None:
        mu = pouliquen_friction(state, gravity[2], scale, pouliquen)
    stops = turbulence > 0 or pouliquen is not None
    d = limited_derivatives(state, dx)
    velocities = _velocity(state, scale)
    speed = np.hypot(velocities[0], velocities[1])
    unit = np.divide(velocities, speed, out=np.zeros_like(velocities), where=speed > 0)
    normal = gravity[2]
    half = state.copy()
    half[0] = np.maximum(
        state[0] - half_dt * (d[0, 1] + d[1, 2] - supply[0]),
        0,
    )
    h = half[0]
    wet = h > scale.dry_depth
    c2 = k * normal * state[0]
    threshold = 0.1 if step < 50 else 1e-9
    for a in range(2):
        b = 1 - a
        va, vb = velocities[a], velocities[b]
        transport = (
            (c2 - va**2) * d[a, 0]
            + 2 * va * d[a, a + 1]
            - va * vb * d[b, 0]
            + vb * d[b, a + 1]
            + va * d[b, b + 1]
            - supply[a + 1]
        )
        q = state[a + 1] - half_dt * transport
        cross = np.divide(
            d[b, a + 1] - va * d[b, 0], h, out=np.zeros_like(h), where=wet
        )
        shear = (
            _threshold_sign(scale.time * cross, threshold)
            * h
            * k
            * (normal * d[b, 0] + gravity_gradient[b] * h)
            * math.sin(phi_int)
        )
        basal = unit[a] * mu * np.maximum(normal * h + va * q * curvature[a], 0)
        drag = basal + shear + turbulence * speed * va
        if pouliquen is not None:
            drag = drag + pouliquen[5] * h * normal * d[a, 0]
        pushed = q + half_dt * gravity[a] * h
        moved = pushed - half_dt * drag
        if stops:
            moved = np.where(np.abs(pushed) <= half_dt * np.abs(drag), 0, moved)
        half[a + 1] = np.where(wet, moved, state[a + 1])
    return half


def face_transport(
    state: FloatArray,
    k: FloatArray,
    gz: FloatArray,
    dx: float,
    h_dry: float,
    second: bool,
    hold: bool = False,
) -> tuple[FloatArray, float]:
    """Flux divergence [per s] and outflow [m³/s] with dry cells outside the grid.

    ``second`` evaluates the state at the faces from its limited slopes. With
    ``hold``, a face between two cells that are at rest or dry passes no volume, where
    the HLL flux would still level their depths. Its pressure is ``g h_a h_b / 2``, so
    each cell is pushed by ``g h`` times the depth slope, however thin it is.
    """
    offset = np.zeros((2, *state.shape), dtype=state.dtype)
    if second:
        offset = 0.5 * dx * limited_derivatives(state, dx)
    wet = state[0] >= h_dry
    low, high = (np.where(wet, state + s * offset, 0) for s in (-1, 1))
    low, high = (np.pad(u, ((0, 0), (0, 0), (1, 1), (1, 1))) for u in (low, high))
    pk = np.pad(k, 1, mode="edge")
    pg = np.pad(gz, 1, mode="edge")
    tiny = float(np.finfo(state.dtype).tiny)  # dry cells are exactly zero by now
    fx = hll_flux(
        high[0][:, 1:-1, :-1],
        low[0][:, 1:-1, 1:],
        pk[1:-1, :-1],
        pk[1:-1, 1:],
        pg[1:-1, :-1],
        pg[1:-1, 1:],
        0,
        tiny,
    )
    fy = hll_flux(
        high[1][:, :-1, 1:-1],
        low[1][:, 1:, 1:-1],
        pk[:-1, 1:-1],
        pk[1:, 1:-1],
        pg[:-1, 1:-1],
        pg[1:, 1:-1],
        1,
        tiny,
    )
    if hold:
        still = np.pad(at_rest(state) | ~wet, 1, constant_values=True)
        h = np.pad(np.where(wet, state[0], 0), 1)
        for axis, flux, a, b in (
            (0, fx, (slice(1, -1), slice(None, -1)), (slice(1, -1), slice(1, None))),
            (1, fy, (slice(None, -1), slice(1, -1)), (slice(1, None), slice(1, -1))),
        ):
            both = still[a] & still[b]
            flux[:, both] = 0
            flux[axis + 1][both] = (0.25 * (pg[a] + pg[b]) * h[a] * h[b])[both]
    transport = -((fx[:, :, 1:] - fx[:, :, :-1]) + (fy[:, 1:, :] - fy[:, :-1, :])) / dx
    outflow = (
        fx[0, :, -1].sum(dtype=np.float64)
        - fx[0, :, 0].sum(dtype=np.float64)
        + fy[0, -1, :].sum(dtype=np.float64)
        - fy[0, 0, :].sum(dtype=np.float64)
    )
    return transport, float(outflow) * dx
