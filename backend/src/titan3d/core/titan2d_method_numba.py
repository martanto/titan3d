"""Compiled uniform operators matching the independent NumPy reference."""

import math

import numpy as np
from numba import njit, prange

from titan3d.core.titan2d_method import SourceForces


@njit(cache=True, inline="always")
def _minmod(a, b):
    if a * b <= 0.0:
        return 0.0
    return math.copysign(min(abs(a), abs(b)), a)


@njit(cache=True, inline="always")
def _sign(value, epsilon):
    return int(value > epsilon) - int(value < -epsilon)


@njit(cache=True, inline="always")
def _gradient(u, q, j, i, axis, dx):
    if j == 0 or i == 0 or j == u.shape[1] - 1 or i == u.shape[2] - 1:
        return 0.0
    if axis == 0:
        return _minmod(
            (u[q, j, i + 1] - u[q, j, i]) / dx, (u[q, j, i] - u[q, j, i - 1]) / dx
        )
    return _minmod(
        (u[q, j + 1, i] - u[q, j, i]) / dx, (u[q, j, i] - u[q, j - 1, i]) / dx
    )


NO_POULIQUEN = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)


@njit(cache=True, inline="always")
def _pouliquen(h, speed, gz, terms):
    """``titan2d_method.pouliquen_friction`` of one wet, moving cell."""
    mu1, rise, mu3, beta, length, _ = terms
    froude = speed / math.sqrt(gz * h)
    if froude >= beta:
        return mu1 + rise / (1 + h * beta / (length * froude))
    return mu3 + (froude / beta) ** 0.001 * (mu1 - mu3) + rise / (1 + h / length)


@njit(cache=True)
def cell(h, qx, qy, dhx, dhy, dqxx, dqxy, dqyx, dqyy, gx, gy, gz, dgx, dgy, cx, cy, c):
    """Pressure coefficient, wave speed and forces of one wet cell.

    ``dqxy`` is the y-derivative of the x-momentum. ``c`` holds the constants
    from ``constants``. Forces are (gravity, basal, curvature, internal,
    turbulent), each as x then y. With Pouliquen–Forterre friction the internal
    force is upstream's additional depth gradient; see ``titan2d_method.cell_terms``.
    """
    vx, vy = qx / h, qy / h
    ux = (dqxx - vx * dhx) / h
    uy = (dqxy - vx * dhy) / h
    vx_deriv = (dqyx - vy * dhx) / h
    vy_deriv = (dqyy - vy * dhy) / h
    velocity_scale, time_scale, cos2, root, sin_int, threshold, friction = c[:7]
    turbulence, pouliquen = c[7], c[8:14]
    k = 1.0
    if abs(vx) >= 1e-4 * velocity_scale or abs(vy) >= 1e-4 * velocity_scale:
        k = 2 * (1 - _sign((ux + vy_deriv) * time_scale, 1e-4) * root) / cos2 - 1
    eigen = max(abs(vx), abs(vy)) + math.sqrt(k * gz * h)
    bx = by = tx = ty = rx = ry = 0.0
    speed = math.hypot(vx, vy)
    if speed > 0:
        rx, ry = turbulence * speed * vx, turbulence * speed * vy
        if pouliquen[4] > 0:
            friction = _pouliquen(h, speed, gz, pouliquen)
        acc = vx * vx * cx
        if gz + acc > 0:
            factor = h * friction * vx / speed
            bx, tx = factor * gz, factor * acc
        acc = vy * vy * cy
        if gz + acc > 0:
            factor = h * friction * vy / speed
            by, ty = factor * gz, factor * acc
    force_factor = h * k * sin_int
    ix = force_factor * _sign(time_scale * uy, threshold) * (gz * dhy + h * dgy)
    iy = force_factor * _sign(time_scale * vx_deriv, threshold) * (gz * dhx + h * dgx)
    if pouliquen[4] > 0:
        extra = pouliquen[5] * h * gz
        ix, iy = extra * dhx, extra * dhy
    return k, eigen, (h * gx, h * gy, bx, by, tx, ty, ix, iy, rx, ry)


def constants(
    scale, phi_bed, phi_int, step, friction, turbulence, pouliquen=NO_POULIQUEN
):
    """The step's constants for ``cell`` and ``half_cell``.

    A zero length in ``pouliquen`` switches that friction law off.
    """
    cos2 = math.cos(phi_int) ** 2
    root = math.sqrt(max(0.0, 1.0 - cos2 / math.cos(phi_bed) ** 2))
    threshold = 0.1 if step < 50 else 1e-9
    return (
        float(scale.velocity),
        float(scale.time),
        cos2,
        root,
        math.sin(phi_int),
        threshold,
        float(friction),
        float(turbulence),
        *pouliquen,
    )


def stable_dt(dx_over_eigen, max_h):
    """Upstream's time step from the smallest cell-crossing time and the depth."""
    if not math.isfinite(dx_over_eigen):
        return math.inf
    return min(0.25 * dx_over_eigen, 0.45 * math.sqrt(max_h / 9.8))


@njit(cache=True, inline="always")
def with_bed(c, root, friction):
    """The step's constants with one cell's ``bed_terms``."""
    return (c[0], c[1], c[2], root, c[4], c[5], friction) + c[7:]


@njit(cache=True, parallel=True)
def _cells(u, g, dg, curvature, dx, dry, c, bed):
    ny, nx = u.shape[1:]
    k = np.ones((ny, nx), dtype=u.dtype)
    forces = np.zeros((5, 2, ny, nx), dtype=u.dtype)
    max_eigen, max_h = 0.0, 0.0
    for j in prange(ny):
        for i in range(nx):
            h = u[0, j, i]
            if h <= dry:
                continue
            k[j, i], eigen, f = cell(
                h,
                u[1, j, i],
                u[2, j, i],
                _gradient(u, 0, j, i, 0, dx),
                _gradient(u, 0, j, i, 1, dx),
                _gradient(u, 1, j, i, 0, dx),
                _gradient(u, 1, j, i, 1, dx),
                _gradient(u, 2, j, i, 0, dx),
                _gradient(u, 2, j, i, 1, dx),
                g[0, j, i],
                g[1, j, i],
                g[2, j, i],
                dg[0, j, i],
                dg[1, j, i],
                curvature[0, j, i],
                curvature[1, j, i],
                with_bed(c, bed[0, j, i], bed[1, j, i]) if bed.size else c,
            )
            max_eigen = max(max_eigen, eigen)
            max_h = max(max_h, h)
            for n in range(10):
                forces[n // 2, n % 2, j, i] = f[n]
    return k, forces, max_eigen, max_h


@njit(cache=True, inline="always")
def _side(u, j, i, axis, sign, dx, dry, second):
    """State of a cell at one of its faces; zero when the cell is dry."""
    if u[0, j, i] < dry:
        return 0.0, 0.0, 0.0
    if not second:
        return u[0, j, i], u[1, j, i], u[2, j, i]
    half = 0.5 * sign * dx
    return (
        u[0, j, i] + half * _gradient(u, 0, j, i, axis, dx),
        u[1, j, i] + half * _gradient(u, 1, j, i, axis, dx),
        u[2, j, i] + half * _gradient(u, 2, j, i, axis, dx),
    )


@njit(cache=True, inline="always")
def _face(hl, qxl, qyl, kl, gl, hr, qxr, qyr, kr, gr, axis):
    wet_l, wet_r = hl > 0.0, hr > 0.0
    if not wet_l and not wet_r:
        return 0.0, 0.0, 0.0
    ul = (qxl if axis == 0 else qyl) / hl if wet_l else 0.0
    ur = (qxr if axis == 0 else qyr) / hr if wet_r else 0.0
    cl, cr = math.sqrt(kl * gl * hl), math.sqrt(kr * gr * hr)
    if not wet_l:
        sl, sr = min(0.0, ur - 2 * cr), max(0.0, ur + 2 * cr)
    elif not wet_r:
        sl, sr = min(0.0, ul - 2 * cl), max(0.0, ul + 2 * cl)
    else:
        sl, sr = min(0.0, ul - cl, ur - cr), max(0.0, ul + cl, ur + cr)
    if sr <= sl:
        return 0.0, 0.0, 0.0
    pl, pr = 0.5 * hl * cl * cl, 0.5 * hr * cr * cr
    inv = 1.0 / (sr - sl)
    f0 = (sr * hl * ul - sl * hr * ur + sl * sr * (hr - hl)) * inv
    f1l = qxl * ul + (pl if axis == 0 else 0.0)
    f1r = qxr * ur + (pr if axis == 0 else 0.0)
    f2l = qyl * ul + (pl if axis == 1 else 0.0)
    f2r = qyr * ur + (pr if axis == 1 else 0.0)
    f1 = (sr * f1l - sl * f1r + sl * sr * (qxr - qxl)) * inv
    f2 = (sr * f2l - sl * f2r + sl * sr * (qyr - qyl)) * inv
    return f0, f1, f2


@njit(cache=True, inline="always")
def _still(u, j, i, dry):
    """Whether a cell is dry or without momentum."""
    return u[0, j, i] < dry or (u[1, j, i] == 0.0 and u[2, j, i] == 0.0)


@njit(cache=True, inline="always")
def resting_pressure(ha, hb, ga, gb):
    """Pressure between two cells at rest; see ``titan2d_method.face_transport``."""
    return 0.25 * (ga + gb) * ha * hb


@njit(cache=True, parallel=True)
def _fluxes(u, k, gz, dx, dry, second, hold):
    ny, nx = u.shape[1:]
    fx = np.empty((3, ny, nx + 1), dtype=u.dtype)
    fy = np.empty((3, ny + 1, nx), dtype=u.dtype)
    for j in prange(ny):
        for i in range(nx + 1):
            left, right = max(0, i - 1), min(i, nx - 1)
            hl, qxl, qyl = _side(u, j, left, 0, 1, dx, dry, second)
            hr, qxr, qyr = _side(u, j, right, 0, -1, dx, dry, second)
            if i == 0:
                hl, qxl, qyl = 0.0, 0.0, 0.0
            if i == nx:
                hr, qxr, qyr = 0.0, 0.0, 0.0
            f0, f1, f2 = _face(
                hl,
                qxl,
                qyl,
                k[j, left],
                gz[j, left],
                hr,
                qxr,
                qyr,
                k[j, right],
                gz[j, right],
                0,
            )
            if hold and (i == 0 or _still(u, j, left, dry)):
                if i == nx or _still(u, j, right, dry):
                    f0 = f1 = f2 = 0.0
                    if hl > 0.0 and hr > 0.0:
                        f1 = resting_pressure(
                            u[0, j, left], u[0, j, right], gz[j, left], gz[j, right]
                        )
            fx[0, j, i], fx[1, j, i], fx[2, j, i] = f0, f1, f2
    for j in prange(ny + 1):
        row = np.int64(j)
        for i in range(nx):
            left, right = max(0, row - 1), min(row, ny - 1)
            hl, qxl, qyl = _side(u, left, i, 1, 1, dx, dry, second)
            hr, qxr, qyr = _side(u, right, i, 1, -1, dx, dry, second)
            if j == 0:
                hl, qxl, qyl = 0.0, 0.0, 0.0
            if j == ny:
                hr, qxr, qyr = 0.0, 0.0, 0.0
            f0, f1, f2 = _face(
                hl,
                qxl,
                qyl,
                k[left, i],
                gz[left, i],
                hr,
                qxr,
                qyr,
                k[right, i],
                gz[right, i],
                1,
            )
            if hold and (j == 0 or _still(u, left, i, dry)):
                if j == ny or _still(u, right, i, dry):
                    f0 = f1 = f2 = 0.0
                    if hl > 0.0 and hr > 0.0:
                        f2 = resting_pressure(
                            u[0, left, i], u[0, right, i], gz[left, i], gz[right, i]
                        )
            fy[0, j, i], fy[1, j, i], fy[2, j, i] = f0, f1, f2
    transport = np.empty_like(u)
    for j in prange(ny):
        for i in range(nx):
            for q in range(3):
                transport[q, j, i] = (
                    -((fx[q, j, i + 1] - fx[q, j, i]) + (fy[q, j + 1, i] - fy[q, j, i]))
                    / dx
                )
    outflow = (
        fx[0, :, -1].sum() - fx[0, :, 0].sum() + fy[0, -1, :].sum() - fy[0, 0, :].sum()
    ) * dx
    return transport, outflow


@njit(cache=True)
def half_cell(
    h0, q0, dh, dq, s0, s1, s2, k, g0, g1, gz, dg0, dg1, c0, c1, half_dt, dry, c
):
    """The predictor for one cell; ``dh`` and ``dq[a][b]`` are derivatives.

    See ``titan2d_method.half_step``.
    """
    time_scale, sin_int, threshold, friction = c[1], c[4], c[5], c[6]
    turbulence, pouliquen = c[7], c[8:14]
    law = pouliquen[4] > 0
    stops = law or turbulence > 0
    v = (q0[0] / h0, q0[1] / h0) if h0 > dry else (0.0, 0.0)
    speed = math.hypot(v[0], v[1])
    c2 = k * gz * h0
    h = max(h0 - half_dt * (dq[0][0] + dq[1][1] - s0), 0.0)
    if h <= dry:
        return h, q0[0], q0[1]
    if law and speed > 0:
        friction = _pouliquen(h0, speed, gz, pouliquen)
    supply, g, dg, curvature = (s1, s2), (g0, g1), (dg0, dg1), (c0, c1)
    out0 = out1 = 0.0
    for a in range(2):
        b = 1 - a
        q = q0[a] - half_dt * (
            (c2 - v[a] ** 2) * dh[a]
            + 2 * v[a] * dq[a][a]
            - v[a] * v[b] * dh[b]
            + v[b] * dq[a][b]
            + v[a] * dq[b][b]
            - supply[a]
        )
        shear = (
            _sign(time_scale * (dq[a][b] - v[a] * dh[b]) / h, threshold)
            * h
            * k
            * (gz * dh[b] + dg[b] * h)
            * sin_int
        )
        basal = 0.0
        if speed > 0:
            normal = max(gz * h + v[a] * q * curvature[a], 0.0)
            basal = v[a] / speed * friction * normal
        drag = basal + shear + turbulence * speed * v[a]
        if law:
            drag += pouliquen[5] * h * gz * dh[a]
        q += half_dt * g[a] * h
        if stops and abs(q) <= half_dt * abs(drag):
            q = 0.0
        else:
            q -= half_dt * drag
        if a == 0:
            out0 = q
        else:
            out1 = q
    return h, out0, out1


@njit(cache=True, parallel=True)
def _half_step(u, k, supply, g, dg, curvature, dx, half_dt, dry, c, bed):
    ny, nx = u.shape[1:]
    half = np.empty_like(u)
    for j in prange(ny):
        for i in range(nx):
            half[0, j, i], half[1, j, i], half[2, j, i] = half_cell(
                u[0, j, i],
                (u[1, j, i], u[2, j, i]),
                (_gradient(u, 0, j, i, 0, dx), _gradient(u, 0, j, i, 1, dx)),
                (
                    (_gradient(u, 1, j, i, 0, dx), _gradient(u, 1, j, i, 1, dx)),
                    (_gradient(u, 2, j, i, 0, dx), _gradient(u, 2, j, i, 1, dx)),
                ),
                supply[0, j, i],
                supply[1, j, i],
                supply[2, j, i],
                k[j, i],
                g[0, j, i],
                g[1, j, i],
                g[2, j, i],
                dg[0, j, i],
                dg[1, j, i],
                curvature[0, j, i],
                curvature[1, j, i],
                half_dt,
                dry,
                with_bed(c, bed[0, j, i], bed[1, j, i]) if bed.size else c,
            )
    return half


NO_MAP = np.empty((2, 0, 0))


def cell_terms(
    u,
    g,
    dg,
    curvature,
    dx,
    scale,
    phi_bed,
    phi_int,
    step,
    friction,
    turbulence,
    bed=None,
    pouliquen=None,
):
    """Compiled ``titan2d_method.cell_terms``."""
    law = NO_POULIQUEN if pouliquen is None else pouliquen
    c = constants(scale, phi_bed, phi_int, step, friction, turbulence, law)
    k, forces, max_eigen, max_h = _cells(
        u, g, dg, curvature, dx, scale.dry_depth, c, NO_MAP if bed is None else bed
    )
    dt = stable_dt(dx / max_eigen if max_eigen > 0 else math.inf, max_h)
    return k, SourceForces(*forces), dt


def half_step(
    u,
    k,
    supply,
    g,
    dg,
    curvature,
    dx,
    dt,
    scale,
    phi_int,
    step,
    friction,
    bed=None,
    turbulence=0.0,
    pouliquen=None,
):
    """Compiled ``titan2d_method.half_step``."""
    law = NO_POULIQUEN if pouliquen is None else pouliquen
    c = constants(scale, 0.0, phi_int, step, friction, turbulence, law)
    bed = NO_MAP if bed is None else bed
    dry = scale.dry_depth
    return _half_step(u, k, supply, g, dg, curvature, dx, 0.5 * dt, dry, c, bed)


def face_transport(u, k, gz, dx, h_dry, second, hold=False):
    """Compiled ``titan2d_method.face_transport``."""
    transport, outflow = _fluxes(u, k, gz, dx, h_dry, second, hold)
    return transport, float(outflow)
