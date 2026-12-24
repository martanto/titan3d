"""Numba kernels for the reference-scale Pitman–Le finite-volume operators."""

import numpy as np
from numba import njit, prange, get_num_threads


@njit(inline="always", fastmath=False, error_model="numpy")
def _limited_gradient(dp, dm, distance_plus, distance_minus):
    denominator = distance_plus + distance_minus
    dc = (
        (dp * distance_minus + dm * distance_plus) / denominator
        if denominator > 0
        else 0.0
    )
    sign_plus = 1.0 if dp > 1e-4 else (-1.0 if dp < -1e-4 else 0.0)
    sign_minus = 1.0 if dm > 1e-4 else (-1.0 if dm < -1e-4 else 0.0)
    return (
        0.5
        * (sign_plus + sign_minus)
        * np.minimum(np.minimum(abs(dp), abs(dm)), abs(dc))
    )


def _uniform_reference_gradients(fields, nx, ny, width, length_scale):
    """Regular reference limiter with independent row writes."""
    result = np.zeros((fields.shape[0], 2, nx * ny))
    distance = (width + width) / (2 * length_scale)
    weight = distance * width
    for row in prange(ny - 2):
        j = row + 1
        for field in range(fields.shape[0]):
            for i in range(1, nx - 1):
                cell = j * nx + i
                for axis in range(2):
                    shift = 1 if axis == 0 else nx
                    dp = (
                        (fields[field, cell + shift] - fields[field, cell])
                        * width
                        / distance
                    ) / width
                    dm = (
                        (fields[field, cell] - fields[field, cell - shift])
                        * width
                        / distance
                    ) / width
                    result[field, axis, cell] = _limited_gradient(
                        dp, dm, weight, weight
                    )
    return result


uniform_reference_gradients = njit(cache=True, fastmath=False, error_model="numpy")(
    _uniform_reference_gradients
)
parallel_uniform_reference_gradients = njit(
    parallel=True, fastmath=False, error_model="numpy"
)(_uniform_reference_gradients)


@njit(cache=True, fastmath=False, error_model="numpy")
def split_reference_gradients(
    fields, left, right, axis, length, lr, rr, width, length_scale
):
    """Accumulate the same face-length weights and slopes on adaptive leaves."""
    n, nf = len(width), fields.shape[0]
    result = np.zeros((nf, 2, n))
    boundary = np.zeros(n, np.bool_)
    for face in range(len(left)):
        if not lr[face] or not rr[face]:
            boundary[left[face]] = True
    for direction in range(2):
        dp, dm = np.zeros((nf, n)), np.zeros((nf, n))
        dxp, dxm = np.zeros(n), np.zeros(n)
        # Retain shared-face order so weighted sums match NumPy bincount.
        for face in range(len(left)):
            if axis[face] != direction or not lr[face] or not rr[face]:
                continue
            l_id, r_id = left[face], right[face]
            distance = (width[l_id] + width[r_id]) / (2 * length_scale)
            size = length[face]
            dxp[l_id] += distance * size
            dxm[r_id] += distance * size
            for field in range(nf):
                difference = (
                    (fields[field, r_id] - fields[field, l_id]) * size / distance
                )
                dp[field, l_id] += difference
                dm[field, r_id] += difference
        for field in range(nf):
            for cell in range(n):
                if boundary[cell]:
                    continue
                result[field, direction, cell] = _limited_gradient(
                    dp[field, cell] / width[cell],
                    dm[field, cell] / width[cell],
                    dxp[cell],
                    dxm[cell],
                )
    return result


@njit(inline="always", fastmath=False, error_model="numpy")
def _side_flux(u, k, shear, axis, gravity, epsilon, ratio, dry, total_dry):
    hs, hf, qsx, qsy, qfx, qfy = u
    if total_dry > 0 and hs + hf < total_dry:
        hs = hf = qsx = qsy = qfx = qfy = 0.0
    h = hs + hf
    solid = (qsx if axis == 0 else qsy) / hs if hs > dry else 0.0
    fluid = (qfx if axis == 0 else qfy) / h if h > dry else 0.0
    sound = np.sqrt(gravity * (k * hs + hf / epsilon))
    low_velocity, high_velocity = np.minimum(solid, fluid), np.maximum(solid, fluid)
    pressure = 0.5 * (1 - ratio) * gravity * hs * h
    normal, cross = pressure * k, pressure * shear
    fluid_pressure = 0.5 * gravity * (h * h)
    flux = (
        hs * solid,
        hf * fluid,
        qsx * solid + (normal if axis == 0 else cross),
        qsy * solid + (cross if axis == 0 else normal),
        qfx * fluid + (fluid_pressure if axis == 0 else 0.0),
        qfy * fluid + (fluid_pressure if axis == 1 else 0.0),
    )
    return (
        (hs, hf, qsx, qsy, qfx, qfy),
        flux,
        h,
        low_velocity,
        high_velocity,
        low_velocity - sound,
        high_velocity + sound,
    )


@njit(cache=True, fastmath=False, error_model="numpy")
def literal_upstream_flux(
    ul, ur, kl, kr, shear_l, shear_r, axis, gl, gr, epsilon, ratio, dry, total_dry
):
    """The same literal HLL arithmetic with scalar phase velocities per face."""
    result = np.zeros_like(ul)
    for face in range(ul.shape[1]):
        left, flux_left, hl, sl, fl, ll, lh = _side_flux(
            ul[:, face],
            kl[face],
            shear_l[face],
            axis[face],
            gl[face],
            epsilon,
            ratio,
            dry,
            total_dry,
        )
        right, flux_right, hr, sr, fr, rl, rh = _side_flux(
            ur[:, face],
            kr[face],
            shear_r[face],
            axis[face],
            gr[face],
            epsilon,
            ratio,
            dry,
            total_dry,
        )
        low = np.minimum(np.minimum(ll, rl), 0.0)
        high = np.maximum(np.maximum(lh, rh), 0.0)
        if hl <= 0:
            low, high = np.minimum(low, 2 * rl - sr), np.maximum(high, 2 * rh - fr)
        if hr <= 0:
            low, high = np.minimum(low, 2 * ll - sl), np.maximum(high, 2 * lh - fl)
        if high > low:
            for component in range(6):
                result[component, face] = (
                    high * flux_left[component]
                    - low * flux_right[component]
                    + low * high * (right[component] - left[component])
                ) / (high - low)
    return result


@njit(cache=True, fastmath=False, error_model="numpy")
def guarded_upstream_bounds(u, k, axis, normal_g, epsilon, ratio, dry):
    """The same Gershgorin and native wave bounds used for the reference CFL."""
    low, high = np.zeros(u.shape[1]), np.zeros(u.shape[1])
    for cell in range(u.shape[1]):
        hs, hf, qsx, qsy, qfx, qfy = u[:, cell]
        h, gravity, coefficient = hs + hf, normal_g[cell], k[cell]
        phi = hs / h if h > 0 else 0.0
        fluid_fraction = 1 - phi
        solid = (qsx if axis[cell] == 0 else qsy) / hs if hs > dry else 0.0
        fluid = (qfx if axis[cell] == 0 else qfy) / h if h > dry else 0.0
        a0 = 0.5 * (1 - ratio) * gravity * coefficient
        a = -(solid * solid) + a0 * (2 * hs + hf) + ratio * gravity * hs
        b = (a0 + ratio * gravity) * hs
        c = gravity * h - fluid * fluid
        scale = np.maximum(
            np.maximum(
                np.maximum(abs(solid), abs(fluid)),
                np.sqrt(gravity * h * np.maximum(coefficient, 1.0)),
            ),
            1e-12,
        )
        radius2 = fluid_fraction * (abs(fluid) + scale)
        radius3 = (abs(a) + abs(b)) / scale
        radius4 = 2 * abs(c) / scale
        lo = (
            np.minimum(
                np.minimum(
                    np.minimum(
                        np.minimum(
                            np.minimum(-scale, phi * fluid - radius2),
                            2 * solid - radius3,
                        ),
                        2 * fluid - radius4,
                    ),
                    solid,
                ),
                fluid,
            )
            if h > 0
            else 0.0
        )
        hi = (
            np.maximum(
                np.maximum(
                    np.maximum(
                        np.maximum(
                            np.maximum(scale, phi * fluid + radius2),
                            2 * solid + radius3,
                        ),
                        2 * fluid + radius4,
                    ),
                    solid,
                ),
                fluid,
            )
            if h > 0
            else 0.0
        )
        sound = np.sqrt(gravity * (coefficient * hs + hf / epsilon))
        low[cell] = np.minimum(lo, np.minimum(solid, fluid) - sound)
        high[cell] = np.maximum(hi, np.maximum(solid, fluid) + sound)
    return low, high


@njit(inline="always", fastmath=False, error_model="numpy")
def _pressure_sign(value, tiny):
    return 1.0 if value > tiny else (-1.0 if value < -tiny else 0.0)


def _reference_pressure_kernel(
    hs, qs, dhs, dqs, cos2, root, negative_sin, hydrostatic, friction_tiny
):
    """Compute the native coefficient and the two shear deadbands cellwise."""
    n = len(hs)
    k = np.ones(n)
    face = np.zeros((2, n))
    source = np.zeros((2, n))
    for i in prange(n):
        h = hs[i]
        if h <= 0:
            continue
        vx, vy = qs[0, i] / h, qs[1, i] / h
        dvx_dx = (dqs[0, 0, i] - vx * dhs[0, i]) / h
        dvy_dy = (dqs[1, 1, i] - vy * dhs[1, i]) / h
        if not hydrostatic and h > 1e-4 and (abs(vx) >= 1e-4 or abs(vy) >= 1e-4):
            k[i] = 2 / cos2 * (1 - _pressure_sign(dvx_dx + dvy_dy, 1e-4) * root) - 1
        scale = negative_sin * k[i]
        cross_x = (dqs[0, 1, i] - vx * dhs[1, i]) / h
        cross_y = (dqs[1, 0, i] - vy * dhs[0, i]) / h
        face[0, i] = scale * _pressure_sign(cross_x, 1e-4)
        face[1, i] = scale * _pressure_sign(cross_y, 1e-4)
        if h <= 1e-4:
            cross_x = (dqs[0, 1, i] - 0.0 * dhs[1, i]) / h
            cross_y = (dqs[1, 0, i] - 0.0 * dhs[0, i]) / h
        source[0, i] = scale * _pressure_sign(cross_x, friction_tiny)
        source[1, i] = scale * _pressure_sign(cross_y, friction_tiny)
    return k, face, source


def _reference_terrain_kernel(
    u, k, shear, normal, bed, depth, epsilon, ratio, y_gravity
):
    """Evaluate native terrain source components in the original order."""
    result = np.empty((4, len(k)))
    for i in prange(len(k)):
        for d in range(2):
            tensor = k[i] * bed[d, i] - shear[d, i] * bed[1 - d, i]
            solid = (
                -normal[i]
                * u[0, i]
                * (bed[d, i] + epsilon * ((1 - ratio) * tensor + ratio * bed[d, i]))
            )
            solid -= (
                ratio * u[0, i] * depth[d, i] * (normal[i] if d == 0 else y_gravity[i])
            )
            result[d, i] = solid
            result[2 + d, i] = -normal[i] * (u[0, i] + u[1, i]) * bed[d, i]
    return result


def _reference_hyperbolic_kernel(u, k, axes, gravity, ratio, dry):
    """Classify normalized quartics; flag close/degenerate cases for NumPy."""
    n = u.shape[1]
    result = np.ones(n, np.bool_)
    fallback = np.zeros(n, np.bool_)
    tol = 1e-10
    margin = 1e-8
    for i in prange(n):
        hs, hf = u[0, i], u[1, i]
        if hs <= dry or hf <= dry:
            continue
        h = hs + hf
        phi = hs / h
        f = 1 - phi
        s = u[2 + axes[i], i] / hs
        w = u[4 + axes[i], i] / h
        g = gravity[i]
        a0 = 0.5 * (1 - ratio) * g * k[i]
        a = -(s * s) + a0 * (2 * hs + hf) + ratio * g * hs
        b = (a0 + ratio * g) * hs
        c = g * h - w * w
        scale = max(abs(s), abs(w), np.sqrt(g * h * max(k[i], 1.0)), 1e-9)
        s, w = s / scale, w / scale
        a, b, c = a / (scale * scale), b / (scale * scale), c / (scale * scale)
        p1, p0 = -2 * s, -a
        q1, q0 = -(2 + phi) * w, 2 * phi * (w * w) - f * c
        d3 = p1 + q1
        d2 = p0 + p1 * q1 + q0
        d1 = p0 * q1 + p1 * q0 + b * f * w
        d0 = p0 * q0 - b * f * (2 * (w * w) + c)
        aa, bb, cc = 0.75 * d3, 0.5 * d2, 0.25 * d1
        pp = bb - aa * aa / 3
        qq = 2 * (aa * aa * aa) / 27 - aa * bb / 3 + cc
        amplitude = np.sqrt(max(-pp / 3, 0.0))
        denom = 2 * (amplitude * amplitude * amplitude)
        if (
            not np.isfinite(pp)
            or not np.isfinite(qq)
            or not np.isfinite(denom)
            or abs(pp - tol) < margin
            or abs(abs(qq) - (denom + tol)) < margin
        ):
            fallback[i] = True
            continue
        if pp > tol or abs(qq) > denom + tol:
            result[i] = False
            continue
        arg = -qq / denom if denom > 0 else 0.0
        angle = np.arccos(min(max(arg, -1.0), 1.0)) / 3
        root1 = 2 * amplitude * np.cos(angle) - aa / 3
        root2 = 2 * amplitude * np.cos(angle + 2 * np.pi / 3) - aa / 3
        root3 = 2 * amplitude * np.cos(angle + 4 * np.pi / 3) - aa / 3
        x0 = min(root1, root2, root3)
        x2 = max(root1, root2, root3)
        x1 = root1
        if root2 >= x0 and root2 <= x2 and root2 != x0 and root2 != x2:
            x1 = root2
        elif root3 >= x0 and root3 <= x2 and root3 != x0 and root3 != x2:
            x1 = root3
        # Stationary points coincide near a degenerate cubic. Use the
        # original vector implementation for those cells.
        if x0 == x1 or x1 == x2:
            fallback[i] = True
            continue
        v0 = (((x0 + d3) * x0 + d2) * x0 + d1) * x0 + d0
        v1 = (((x1 + d3) * x1 + d2) * x1 + d1) * x1 + d0
        v2 = (((x2 + d3) * x2 + d2) * x2 + d1) * x2 + d0
        if (
            not np.isfinite(v0)
            or not np.isfinite(v1)
            or not np.isfinite(v2)
            or abs(v0 - tol) < margin
            or abs(v1 + tol) < margin
            or abs(v2 - tol) < margin
        ):
            fallback[i] = True
            continue
        result[i] = v0 <= tol and v1 >= -tol and v2 <= tol
    return result, fallback


@njit(cache=True, fastmath=False, error_model="numpy")
def reference_dry_neighbors(wet, left, right, axes, left_real, right_real):
    """Mark wet leaves with a real dry neighbour on each axis."""
    mask = np.zeros((2, len(wet)), np.bool_)
    for i in range(len(left)):
        if left_real[i] and right_real[i]:
            left_id, right_id = left[i], right[i]
            if wet[left_id] and not wet[right_id]:
                mask[axes[i], left_id] = True
            elif wet[right_id] and not wet[left_id]:
                mask[axes[i], right_id] = True
    return mask


@njit(cache=True, fastmath=False, error_model="numpy")
def reference_shared_face_bounds(
    velocity_bound, left, right, axes, left_real, right_real, direction
):
    """Take the maximum shared-face bound per leaf without changing the CFL."""
    cell_bound = velocity_bound.copy()
    for i in range(len(left)):
        if axes[i] == direction and left_real[i] and right_real[i]:
            left_id, right_id = left[i], right[i]
            face_bound = max(velocity_bound[left_id], velocity_bound[right_id])
            cell_bound[left_id] = max(cell_bound[left_id], face_bound)
            cell_bound[right_id] = max(cell_bound[right_id], face_bound)
    return cell_bound


# Keep the serial and parallel arithmetic identical. Small arrays and
# oversized thread pools use the serial dispatcher to avoid scheduling cost.
def reference_parallel(size: int) -> bool:
    return size >= 32768 and 1 < get_num_threads() <= 8


reference_pressure_kernel = njit(cache=True, fastmath=False, error_model="numpy")(
    _reference_pressure_kernel
)
parallel_reference_pressure_kernel = njit(
    parallel=True, fastmath=False, error_model="numpy"
)(_reference_pressure_kernel)
reference_terrain_kernel = njit(cache=True, fastmath=False, error_model="numpy")(
    _reference_terrain_kernel
)
parallel_reference_terrain_kernel = njit(
    parallel=True, fastmath=False, error_model="numpy"
)(_reference_terrain_kernel)
reference_hyperbolic_kernel = njit(cache=True, fastmath=False, error_model="numpy")(
    _reference_hyperbolic_kernel
)
parallel_reference_hyperbolic_kernel = njit(
    parallel=True, fastmath=False, error_model="numpy"
)(_reference_hyperbolic_kernel)
