"""Dimensional first-order face and drag kernels for the original Pitman–Le model."""

import numpy as np

from titan3d.core.params import FloatArray, TwoPhaseParams
from titan3d.core.numerics import velocity


REFERENCE_TINY = 1e-4
REFERENCE_FRICTION_TINY = 0.1
REFERENCE_FRICTION_TINY_LATE = 1e-9


def threshold_sign(value: FloatArray, tiny: float) -> FloatArray:
    """Titan2D c_sgn/sgn_tiny, including the neutral interval."""
    return np.where(np.abs(value) > tiny, np.sign(value), 0.0)


def reference_pressure(
    hs: FloatArray,
    qs: FloatArray,
    dhs: FloatArray,
    dqs: FloatArray,
    phi_int: float,
    phi_bed: float,
    hydrostatic: bool = False,
    friction_tiny: float = REFERENCE_FRICTION_TINY,
    *,
    compiled: bool = False,
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Native-scale gmfggetcoef2ph and the two distinct shear deadbands.

    Inputs are nondimensional conserved variables and limited derivatives.
    The returned coefficients exclude epsilon, which cancels in the SI flux.
    dqs is indexed [momentum component, derivative direction, cell].
    """
    if compiled and hs.dtype == np.float64:
        from titan3d.core.pitman_le_kernels import (
            reference_parallel,
            reference_pressure_kernel,
            parallel_reference_pressure_kernel,
        )

        cos2 = np.cos(phi_int) ** 2
        root = np.sqrt(abs(1 - (1 + np.tan(phi_bed) ** 2) * cos2))
        kernel = (
            parallel_reference_pressure_kernel
            if reference_parallel(hs.size)
            else reference_pressure_kernel
        )
        return kernel(
            hs, qs, dhs, dqs, cos2, root, -np.sin(phi_int), hydrostatic, friction_tiny
        )
    v = np.divide(qs, hs, out=np.zeros_like(qs), where=hs > 0)
    dv = np.divide(
        dqs - v[:, None, :] * dhs,
        hs,
        out=np.zeros_like(dqs),
        where=hs > 0,
    )
    k = np.ones_like(hs)
    if not hydrostatic:
        cos2 = np.cos(phi_int) ** 2
        root = np.sqrt(abs(1 - (1 + np.tan(phi_bed) ** 2) * cos2))
        sign = threshold_sign(dv[0, 0] + dv[1, 1], REFERENCE_TINY)
        yielding = (hs > REFERENCE_TINY) & (np.abs(v) >= REFERENCE_TINY).any(axis=0)
        k[yielding] = (2 / cos2 * (1 - sign * root) - 1)[yielding]
    strain = np.stack((dv[0, 1], dv[1, 0]))
    source_v = np.where(hs > REFERENCE_TINY, v, 0)
    source_dv = np.divide(
        dqs - source_v[:, None, :] * dhs,
        hs,
        out=np.zeros_like(dqs),
        where=hs > 0,
    )
    source_strain = np.stack((source_dv[0, 1], source_dv[1, 0]))
    scale = -np.sin(phi_int) * k
    return (
        k,
        scale * threshold_sign(strain, REFERENCE_TINY),
        scale * threshold_sign(source_strain, friction_tiny),
    )


def phase_velocities(u: FloatArray, dry: float) -> FloatArray:
    """Return solid and fluid x/y velocities from their different depth normalizations."""
    h = u[0] + u[1]
    return np.stack(
        (
            velocity(u[0], u[2], dry),
            velocity(u[0], u[3], dry),
            velocity(h, u[4], dry),
            velocity(h, u[5], dry),
        )
    )


def pressure(
    u: FloatArray,
    k: FloatArray,
    shear: FloatArray,
    axis: np.ndarray,
    gravity: float | FloatArray,
    ratio: float,
) -> FloatArray:
    """Solid tensor column and fluid normal pressure for a face direction."""
    h = u[0] + u[1]
    p = 0.5 * (1 - ratio) * gravity * u[0] * h
    normal = p * k
    cross = p * shear
    fluid = 0.5 * gravity * h**2
    return np.stack(
        (
            np.where(axis == 0, normal, cross),
            np.where(axis == 0, cross, normal),
            np.where(axis == 0, fluid, 0),
            np.where(axis == 1, fluid, 0),
        )
    )


def physical_flux(
    u: FloatArray,
    k: FloatArray,
    shear: FloatArray,
    axis: np.ndarray,
    gravity: float | FloatArray,
    ratio: float,
    dry: float,
) -> FloatArray:
    """Flux of two partial depths, two solid and two full-depth fluid momenta."""
    v = phase_velocities(u, dry)
    sn = np.where(axis == 0, v[0], v[1])
    fn = np.where(axis == 0, v[2], v[3])
    result = np.stack(
        (u[0] * sn, u[1] * fn, u[2] * sn, u[3] * sn, u[4] * fn, u[5] * fn)
    )
    result[2:] += pressure(u, k, shear, axis, gravity, ratio)
    return result


def longitudinal_coefficients(
    u: FloatArray,
    k: FloatArray,
    axis: np.ndarray,
    gravity: float | FloatArray,
    ratio: float,
    dry: float,
) -> tuple[FloatArray, ...]:
    """Coefficients of the coupled normal flux/source Jacobian."""
    h = u[0] + u[1]
    phi = np.divide(u[0], h, out=np.zeros_like(h), where=h > 0)
    f = 1 - phi
    v = phase_velocities(u, dry)
    s = np.where(axis == 0, v[0], v[1])
    w = np.where(axis == 0, v[2], v[3])
    a0 = 0.5 * (1 - ratio) * gravity * k
    a = -(s**2) + a0 * (2 * u[0] + u[1]) + ratio * gravity * u[0]
    b = (a0 + ratio * gravity) * u[0]
    c = gravity * h - w**2
    return h, phi, f, s, w, a, b, c


def wave_bounds(
    u: FloatArray,
    k: FloatArray,
    axis: np.ndarray,
    gravity: float | FloatArray,
    ratio: float,
    dry: float,
) -> tuple[FloatArray, FloatArray]:
    """Scaled Gershgorin intervals including both phase velocities and pressure coupling."""
    h, phi, f, s, w, a, b, c = longitudinal_coefficients(
        u, k, axis, gravity, ratio, dry
    )
    scale = np.maximum.reduce(
        (np.abs(s), np.abs(w), np.sqrt(gravity * h * np.maximum(k, 1)))
    )
    scale = np.maximum(scale, 1e-12)
    radius2 = f * (np.abs(w) + scale)
    radius3 = (np.abs(a) + np.abs(b)) / scale
    radius4 = 2 * np.abs(c) / scale
    low = np.minimum.reduce(
        (-scale, phi * w - radius2, 2 * s - radius3, 2 * w - radius4, s, w)
    )
    high = np.maximum.reduce(
        (scale, phi * w + radius2, 2 * s + radius3, 2 * w + radius4, s, w)
    )
    return np.where(h > 0, low, 0), np.where(h > 0, high, 0)


def hyperbolic(
    u: FloatArray,
    k: FloatArray,
    axis: np.ndarray,
    gravity: float | FloatArray,
    ratio: float,
    dry: float,
    *,
    compiled: bool = False,
) -> np.ndarray:
    """Check real longitudinal characteristics via extrema of the normalized quartic.

    Four real roots require three real stationary points and alternating signs
    at the two minima and the maximum. Degenerate absent-phase cells use the
    documented limiting treatment rather than the mixed-phase polynomial.
    """
    if compiled and u.dtype == np.float64:
        from titan3d.core.pitman_le_kernels import (
            reference_parallel,
            reference_hyperbolic_kernel,
            parallel_reference_hyperbolic_kernel,
        )

        normal = np.broadcast_to(gravity, k.shape)
        kernel = (
            parallel_reference_hyperbolic_kernel
            if reference_parallel(k.size)
            else reference_hyperbolic_kernel
        )
        result, fallback = kernel(u, k, axis, normal, ratio, dry)
        if fallback.any():
            # Preserve the original quartic test around its classification
            # thresholds and degenerate stationary points.
            result[fallback] = hyperbolic(
                u[:, fallback],
                k[fallback],
                axis[fallback],
                normal[fallback],
                ratio,
                dry,
            )
        return result
    h, phi, f, s, w, a, b, c = longitudinal_coefficients(
        u.astype(np.float64), k, axis, gravity, ratio, dry
    )
    mixed = (u[0] > dry) & (u[1] > dry)
    scale = np.maximum.reduce(
        (
            np.abs(s),
            np.abs(w),
            np.sqrt(gravity * h * np.maximum(k, 1)),
            np.full_like(h, 1e-9),
        )
    )
    s, w, a, b, c = s / scale, w / scale, a / scale**2, b / scale**2, c / scale**2
    p1, p0 = -2 * s, -a
    q1, q0 = -(2 + phi) * w, 2 * phi * w**2 - f * c
    d3 = p1 + q1
    d2 = p0 + p1 * q1 + q0
    d1 = p0 * q1 + p1 * q0 + b * f * w
    d0 = p0 * q0 - b * f * (2 * w**2 + c)
    # Derivative divided by four: x^3 + A x^2 + B x + C.
    aa, bb, cc = 0.75 * d3, 0.5 * d2, 0.25 * d1
    pp = bb - aa**2 / 3
    qq = 2 * aa**3 / 27 - aa * bb / 3 + cc
    amplitude = np.sqrt(np.maximum(-pp / 3, 0))
    denom = 2 * amplitude**3
    arg = np.divide(-qq, denom, out=np.zeros_like(qq), where=denom > 0)
    angle = np.arccos(np.clip(arg, -1, 1)) / 3
    roots = np.sort(
        np.stack(
            [
                2 * amplitude * np.cos(angle + 2 * np.pi * j / 3) - aa / 3
                for j in range(3)
            ]
        ),
        axis=0,
    )
    values = (((roots + d3) * roots + d2) * roots + d1) * roots + d0
    tolerance = 1e-10
    real = (pp <= tolerance) & (np.abs(qq) <= denom + tolerance)
    real &= (
        (values[0] <= tolerance) & (values[1] >= -tolerance) & (values[2] <= tolerance)
    )
    return ~mixed | real


def reconstruct(u: FloatArray, bed: FloatArray, common_bed: FloatArray) -> FloatArray:
    """Hydrostatic height scaling, preserving fraction and both velocities."""
    h = u[0] + u[1]
    new_h = np.maximum(h + bed - common_bed, 0)
    factor = np.divide(new_h, h, out=np.zeros_like(h), where=h > 0)
    return u * factor


def face_flux(
    left: FloatArray,
    right: FloatArray,
    bl: FloatArray,
    br: FloatArray,
    kl: FloatArray,
    kr: FloatArray,
    shear_l: FloatArray,
    shear_r: FloatArray,
    axis: np.ndarray,
    gravity: float,
    ratio: float,
    dry: float,
) -> tuple[FloatArray, FloatArray, FloatArray, FloatArray]:
    """Shared HLL flux, side pressure corrections and reconstructed height jump."""
    common_bed = np.maximum(bl, br)
    ul = reconstruct(left, bl, common_bed)
    ur = reconstruct(right, br, common_bed)
    ll, lh = wave_bounds(ul, kl, axis, gravity, ratio, dry)
    rl, rh = wave_bounds(ur, kr, axis, gravity, ratio, dry)
    low, high = np.minimum(np.minimum(ll, rl), 0), np.maximum(np.maximum(lh, rh), 0)
    fl = physical_flux(ul, kl, shear_l, axis, gravity, ratio, dry)
    fr = physical_flux(ur, kr, shear_r, axis, gravity, ratio, dry)
    denom = high - low
    flux = np.divide(
        high * fl - low * fr + low * high * (ur - ul),
        denom,
        out=np.zeros_like(fl),
        where=denom > 0,
    )
    pl = pressure(left, kl, shear_l, axis, gravity, ratio) - pressure(
        ul, kl, shear_l, axis, gravity, ratio
    )
    pr = pressure(right, kr, shear_r, axis, gravity, ratio) - pressure(
        ur, kr, shear_r, axis, gravity, ratio
    )
    return flux, pl, pr, (ur[0] + ur[1]) - (ul[0] + ul[1])


def upstream_wave_bounds(
    u: FloatArray,
    k: FloatArray,
    axis: np.ndarray,
    normal_g: FloatArray,
    epsilon: float,
    ratio: float,
    dry: float,
    *,
    compiled: bool = False,
) -> tuple[FloatArray, FloatArray]:
    """Dimensionalize Titan2D's scaled wave estimates and encompass the Jacobian."""
    if compiled and u.dtype == np.float64:
        from titan3d.core.pitman_le_kernels import guarded_upstream_bounds

        return guarded_upstream_bounds(u, k, axis, normal_g, epsilon, ratio, dry)
    v = phase_velocities(u, dry)
    sn = np.where(axis == 0, v[0], v[1])
    fn = np.where(axis == 0, v[2], v[3])
    sound = np.sqrt(normal_g * (k * u[0] + u[1] / epsilon))
    low, high = wave_bounds(u, k, axis, normal_g, ratio, dry)
    return (
        np.minimum(low, np.minimum(sn, fn) - sound),
        np.maximum(high, np.maximum(sn, fn) + sound),
    )


def upstream_face_flux(
    ul: FloatArray,
    ur: FloatArray,
    kl: FloatArray,
    kr: FloatArray,
    shear_l: FloatArray,
    shear_r: FloatArray,
    axis: np.ndarray,
    gl: FloatArray,
    gr: FloatArray,
    epsilon: float,
    ratio: float,
    dry: float,
    *,
    total_dry: float = 0.0,
    guarded: bool = False,
    compiled: bool = False,
) -> FloatArray:
    """Upstream pressure flux and HLL envelope, with optional wave guard.

    Cut off the local face states, retaining the actual cell inventories.
    """
    if compiled and not guarded and ul.dtype == ur.dtype == np.float64:
        from titan3d.core.pitman_le_kernels import literal_upstream_flux

        return literal_upstream_flux(
            ul,
            ur,
            kl,
            kr,
            shear_l,
            shear_r,
            axis,
            gl,
            gr,
            epsilon,
            ratio,
            dry,
            total_dry,
        )
    if total_dry > 0:
        ul = np.where(ul[0] + ul[1] >= total_dry, ul, 0.0)
        ur = np.where(ur[0] + ur[1] >= total_dry, ur, 0.0)
    vl, vr = phase_velocities(ul, dry), phase_velocities(ur, dry)
    sl = np.minimum(
        np.where(axis == 0, vl[0], vl[1]), np.where(axis == 0, vl[2], vl[3])
    )
    sr = np.minimum(
        np.where(axis == 0, vr[0], vr[1]), np.where(axis == 0, vr[2], vr[3])
    )
    fl = np.maximum(
        np.where(axis == 0, vl[0], vl[1]), np.where(axis == 0, vl[2], vl[3])
    )
    fr = np.maximum(
        np.where(axis == 0, vr[0], vr[1]), np.where(axis == 0, vr[2], vr[3])
    )
    if guarded:
        ll, lh = upstream_wave_bounds(ul, kl, axis, gl, epsilon, ratio, dry)
        rl, rh = upstream_wave_bounds(ur, kr, axis, gr, epsilon, ratio, dry)
    else:
        al = np.sqrt(gl * (kl * ul[0] + ul[1] / epsilon))
        ar = np.sqrt(gr * (kr * ur[0] + ur[1] / epsilon))
        ll, lh = sl - al, fl + al
        rl, rh = sr - ar, fr + ar
    # The upstream dry-neighbour Riemann estimate doubles the wave increment.
    dry_l, dry_r = ul[0] + ul[1] <= 0, ur[0] + ur[1] <= 0
    low = np.minimum(np.minimum(ll, rl), 0)
    high = np.maximum(np.maximum(lh, rh), 0)
    low = np.where(dry_l, np.minimum(low, 2 * rl - sr), low)
    low = np.where(dry_r, np.minimum(low, 2 * ll - sl), low)
    high = np.where(dry_l, np.maximum(high, 2 * rh - fr), high)
    high = np.where(dry_r, np.maximum(high, 2 * lh - fl), high)
    flux_l = physical_flux(ul, kl, shear_l, axis, gl, ratio, dry)
    flux_r = physical_flux(ur, kr, shear_r, axis, gr, ratio, dry)
    return np.divide(
        high * flux_l - low * flux_r + low * high * (ur - ul),
        high - low,
        out=np.zeros_like(flux_l),
        where=high > low,
    )


def upstream_terrain_source(
    u: FloatArray,
    k: FloatArray,
    shear: FloatArray,
    normal_g: FloatArray,
    bed_gradient: FloatArray,
    depth_gradient: FloatArray,
    epsilon: float,
    ratio: float,
    reference_gravity: float | None = None,
    *,
    compiled: bool = False,
) -> FloatArray:
    """Dimensional t1–t4 of Titan2D's corrector, excluding friction and drag."""
    if compiled and u.dtype == np.float64:
        from titan3d.core.pitman_le_kernels import (
            reference_parallel,
            reference_terrain_kernel,
            parallel_reference_terrain_kernel,
        )

        y_gravity = (
            normal_g
            if reference_gravity is None
            else np.full_like(normal_g, reference_gravity)
        )
        kernel = (
            parallel_reference_terrain_kernel
            if reference_parallel(k.size)
            else reference_terrain_kernel
        )
        return kernel(
            u,
            k,
            shear,
            normal_g,
            bed_gradient,
            depth_gradient,
            epsilon,
            ratio,
            y_gravity,
        )
    # The upstream corrector uses the opposite sign of the transverse
    # coefficient used in the xdirflux/ydirflux functions.
    tensor_bed = k * bed_gradient - shear * bed_gradient[::-1]
    solid = (
        -normal_g
        * u[0]
        * (bed_gradient + epsilon * ((1 - ratio) * tensor_bed + ratio * bed_gradient))
    )
    # integrators.C (v4.2.0) uses g_z in t2 for x but omits it for y.
    # In SI the literal y coefficient is therefore the reference gravity.
    y_gravity = (
        normal_g
        if reference_gravity is None
        else np.full_like(normal_g, reference_gravity)
    )
    solid -= ratio * u[0] * depth_gradient * np.stack((normal_g, y_gravity))
    fluid = -normal_g * (u[0] + u[1]) * bed_gradient
    return np.concatenate((solid, fluid), axis=0)


def apply_drag(u: FloatArray, dt: float, material: TwoPhaseParams, dry: float) -> None:
    """Analytical exponential relaxation preserving the original model momentum."""
    h = u[0] + u[1]
    r = material.ratio
    vs, vf = phase_velocities(u, dry).reshape((2, 2, *h.shape))
    mixed = (u[0] > dry) & (h > dry)
    f = np.divide(u[1], h, out=np.zeros_like(h), where=h > 0)
    weight = np.divide(u[0], u[0] + r * h, out=np.zeros_like(h), where=h > 0)
    # exp(-infinity) is the well-defined stiff equilibrium limit.
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        rate = material.gravity * (1 - r) / material.drag_velocity
        rate = rate * (1 + np.divide(u[0], r * h, out=np.zeros_like(h), where=h > 0))
        decay = np.exp(-dt * rate / f**2)
    equilibrium = weight * vs + (1 - weight) * vf
    difference = (vf - vs) * decay
    u[2:4] = np.where(mixed, u[0] * (equilibrium - (1 - weight) * difference), 0)
    u[4:6] = np.where(mixed, h * (equilibrium + weight * difference), u[4:6])
    u[4:6] = np.where(h > dry, u[4:6], 0)
