"""First-order two-phase solver with shared finite-volume faces."""

from dataclasses import field, dataclass
from collections.abc import Callable, Iterator, Sequence

import numpy as np

from titan3d.core.grid import Grid
from titan3d.core.params import (
    State,
    Backend,
    FlowModel,
    FloatArray,
    FlowParams,
    FluxSource,
    PileSource,
    EarthPressure,
)
from titan3d.core.sources import FluxSources, pile_state, reference_pile_state
from titan3d.core.amr_mesh import LeafMesh, dilate
from titan3d.core.rheology import earth_pressure_coefficients
from titan3d.core.curvature import BedGeometry, bed_geometry
from titan3d.core.pitman_le_numerics import (
    REFERENCE_TINY,
    REFERENCE_FRICTION_TINY,
    REFERENCE_FRICTION_TINY_LATE,
    pressure,
    face_flux,
    apply_drag,
    hyperbolic,
    wave_bounds,
    threshold_sign,
    phase_velocities,
    reference_pressure,
    upstream_face_flux,
    upstream_wave_bounds,
    upstream_terrain_source,
)


@dataclass
class PhaseState:
    """Original six-state system with separate conserved phase volumes."""

    u: FloatArray
    t: float = 0.0
    step: int = 0
    out: FloatArray = field(default_factory=lambda: np.zeros(2))
    source: FloatArray = field(default_factory=lambda: np.zeros(2))
    box: tuple[slice, slice] | None = None

    @property
    def h(self) -> FloatArray:
        return self.u[0] + self.u[1]

    def mixture(self, dry: float) -> State:
        """Compatibility view with total depth and volume-weighted momentum."""
        h = self.h
        v = phase_velocities(self.u, dry)
        q = self.u[0] * v[:2] + self.u[1] * v[2:]
        return State(
            h,
            q[0],
            q[1],
            self.t,
            self.step,
            float(self.out.sum()),
            float(self.source.sum()),
        )

    def copy(self) -> "PhaseState":
        return PhaseState(
            self.u.copy(),
            self.t,
            self.step,
            self.out.copy(),
            self.source.copy(),
            self.box,
        )

    def fields(self, dry: float) -> dict[str, FloatArray]:
        """Equivalent phase depths, phase speed and concentration for exports."""
        h = self.h
        v = phase_velocities(self.u, dry)
        return {
            "solid_depth": self.u[0],
            "fluid_depth": self.u[1],
            "solid_speed": np.hypot(v[0], v[1]),
            "fluid_speed": np.where(self.u[1] > dry, np.hypot(v[2], v[3]), 0),
            "solid_fraction": np.divide(
                self.u[0], h, out=np.zeros_like(h), where=h > dry
            ),
        }


def phase_initial_state(
    grid: Grid,
    piles: Sequence[PileSource],
    dtype: np.dtype,
    *,
    reference_quadrature: bool = False,
) -> tuple[FloatArray, FloatArray]:
    """Partial depths from each pile's own concentration, and the phase velocities.

    Both phases start with the pile's velocity, depth-averaged where piles overlap.
    """
    depths = np.zeros((2, grid.ny, grid.nx), dtype=dtype)
    total = np.zeros((3, grid.ny, grid.nx))
    for pile in piles:
        phi = validated_fraction(pile.solid_fraction)
        state = (reference_pile_state if reference_quadrature else pile_state)(
            grid, [pile]
        )
        total += state
        h = state[0]
        depths[0] += h * phi
        depths[1] += h * (1 - phi)
    mean = np.divide(
        total[1:], total[0], out=np.zeros_like(total[1:]), where=total[0] > 0
    )
    return depths, np.concatenate((mean, mean)).astype(dtype)


def validated_fraction(value: float | None) -> float:
    """Reject the singular pure-solid closure and unspecified source fractions."""
    if value is None or not 0 <= value < 1:
        raise ValueError("Pitman–Le sources require a solid volume fraction in [0, 1)")
    return value


def phase_raster(mesh: LeafMesh, u: FloatArray) -> FloatArray:
    """Equilibrium-aware prolongation preserving each original state average."""
    h = u[0] + u[1]
    total, hs, hf = mesh.raster(h, u[0], u[1])
    _, qsx, qsy = mesh.raster(h, u[2], u[3])
    _, qfx, qfy = mesh.raster(h, u[4], u[5])
    # The two volume fractions sum to one. Use waterfilled total for the dry
    # child test, and preserve both original volume means independently.
    return np.stack((hs, hf, qsx, qsy, qfx, qfy)) * (total > 0)


def centred(mesh: LeafMesh, f: FloatArray) -> FloatArray:
    """Face-length weighted, centred derivatives on regular or split faces."""
    result = np.empty((2, mesh.n))
    for axis in (0, 1):
        mask = mesh.axis == axis
        left, right, length = mesh.left[mask], mesh.right[mask], mesh.length[mask]
        distance = (mesh.width[left] + mesh.width[right]) / 2
        diff = (f[right] - f[left]) * length / distance
        result[axis] = (
            np.bincount(left, weights=diff, minlength=mesh.n)
            + np.bincount(right, weights=diff, minlength=mesh.n)
        ) / (2 * mesh.width)
    return result


def reference_gradients(
    mesh: LeafMesh, fields: FloatArray, length_scale: float, *, compiled: bool = False
) -> FloatArray:
    """Titan2D gamma=1 limited slopes in nondimensional coordinates.

    Average the two neighbours on a split side by face length. Both
    neighbours have the same normal centre distance on the 2:1 mesh.
    """
    if compiled and fields.dtype == np.float64:
        from titan3d.core.pitman_le_sparse import SparseRegularMesh, sparse_gradients

        if isinstance(mesh, SparseRegularMesh):
            return sparse_gradients(mesh, fields, length_scale)
        from titan3d.core.pitman_le_kernels import (
            reference_parallel,
            split_reference_gradients,
            uniform_reference_gradients,
            parallel_uniform_reference_gradients,
        )

        if mesh.ncoarse == 0:
            kernel = (
                parallel_uniform_reference_gradients
                if reference_parallel(mesh.n)
                else uniform_reference_gradients
            )
            return kernel(
                fields, mesh.grid.nx, mesh.grid.ny, mesh.grid.dx, length_scale
            )
        return split_reference_gradients(
            fields,
            mesh.left,
            mesh.right,
            mesh.axis,
            mesh.length,
            mesh.left_real,
            mesh.right_real,
            mesh.width,
            length_scale,
        )
    result = np.zeros((len(fields), 2, mesh.n))
    boundary = np.unique(mesh.left[~mesh.left_real | ~mesh.right_real])
    for axis in (0, 1):
        mask = (mesh.axis == axis) & mesh.left_real & mesh.right_real
        left, right, length = mesh.left[mask], mesh.right[mask], mesh.length[mask]
        distance = (mesh.width[left] + mesh.width[right]) / (2 * length_scale)
        dxp = np.bincount(left, weights=distance * length, minlength=mesh.n)
        dxm = np.bincount(right, weights=distance * length, minlength=mesh.n)
        for index, values in enumerate(fields):
            diff = (values[right] - values[left]) * length / distance
            dp = np.bincount(left, weights=diff, minlength=mesh.n) / mesh.width
            dm = np.bincount(right, weights=diff, minlength=mesh.n) / mesh.width
            # With gamma=1 the weighted central derivative cannot be smaller
            # than min(|dp|, |dm|) when the two slopes have the same sign.
            # For opposite signs the upstream sign factor is zero, except
            # one-sided values in the deadband, which still require dc.
            dc = np.divide(
                dp * dxm + dm * dxp,
                dxp + dxm,
                out=np.zeros_like(dp),
                where=dxp + dxm > 0,
            )
            result[index, axis] = (
                0.5
                * (
                    threshold_sign(dp, REFERENCE_TINY)
                    + threshold_sign(dm, REFERENCE_TINY)
                )
                * np.minimum.reduce((np.abs(dp), np.abs(dm), np.abs(dc)))
            )
    result[:, :, boundary] = 0
    return result


def accumulate_faces(left, right, lr, rr, size, area, flux, pl, pr):
    """Accumulate one shared six-field flux and side-specific pressure corrections."""
    result = np.empty((6, len(area)))
    for k in range(6):
        fl = flux[k] if k < 2 else flux[k] + pl[k - 2]
        fr = flux[k] if k < 2 else flux[k] + pr[k - 2]
        result[k] = (
            np.bincount(right, weights=fr * size * rr, minlength=len(area))
            - np.bincount(left, weights=fl * size * lr, minlength=len(area))
        ) / area
    out = np.sum(flux[:2] * size * (lr.astype(np.int64) - rr.astype(np.int64)), axis=1)
    return result, out


def accumulate_faces_loop(left, right, lr, rr, size, area, flux, pl, pr):
    """Numba-compatible shared-face scatter with independent phase budgets."""
    result = np.zeros((6, len(area)))
    out = np.zeros(2)
    for f in range(len(left)):
        l_id, r_id = left[f], right[f]
        for k in range(6):
            fl = flux[k, f] if k < 2 else flux[k, f] + pl[k - 2, f]
            fr = flux[k, f] if k < 2 else flux[k, f] + pr[k - 2, f]
            if lr[f]:
                result[k, l_id] -= fl * size[f] / area[l_id]
            elif k < 2:
                out[k] -= fl * size[f]
            if rr[f]:
                result[k, r_id] += fr * size[f] / area[r_id]
            elif k < 2:
                out[k] += fr * size[f]
    return result, out


class PitmanLeSolver:
    """Uniform active-window reference and opt-in one-level adaptive mesh."""

    def __init__(
        self,
        grid: Grid,
        params: FlowParams,
        flux_sources: Sequence[FluxSource] = (),
        fixed_refinement: np.ndarray | None = None,
        *,
        reference_acceleration: bool = True,
        reference_normal_floor: bool = True,
        reference_face_cfl: bool = False,
        reference_sparse: bool = True,
    ):
        if params.model != FlowModel.PITMAN_LE:
            raise ValueError("PitmanLeSolver needs Pitman–Le parameters")
        self.grid, self.p = grid, params
        self.material = params.two_phase
        self.reference_acceleration = (
            reference_acceleration
            and params.backend == Backend.NUMBA
            and self.material.reference_epsilon is not None
        )
        self.reference_normal_floor = reference_normal_floor
        self.reference_face_cfl = (
            reference_face_cfl and self.material.reference_epsilon is not None
        )
        self.dtype = params.precision.dtype
        from titan3d.core.pitman_le_sparse import SparseReferenceWindow

        self._sparse_reference = (
            SparseReferenceWindow(self)
            if reference_sparse
            and self.reference_acceleration
            and self.reference_face_cfl
            and not params.amr
            and not flux_sources
            and self.dtype == np.float64
            else None
        )
        self.backend = Backend.NUMPY
        self.sources = FluxSources(grid, flux_sources, self.dtype)
        for source in flux_sources:
            validated_fraction(source.solid_fraction)
        if (
            self.material.reference_epsilon is not None
            and grid.reference_terrain is not None
        ):
            self.bed_gradient = grid.reference_terrain.gradient
            self.geom = grid.reference_terrain.geometry
            if not params.curvature:
                zero = np.zeros_like(self.geom.cos_theta)
                self.geom = BedGeometry(self.geom.cos_theta, zero, zero, zero, False)
        else:
            self.geom = bed_geometry(grid.b, grid.dx, params.curvature)
            by, bx = np.gradient(grid.b, grid.dx)
            self.bed_gradient = np.stack((bx, by))
        self.ka, self.kp = earth_pressure_coefficients(
            params.phi_int_deg, params.phi_bed_deg
        )
        self.kmax = (
            1.0
            if params.earth_pressure == EarthPressure.HYDROSTATIC
            else max(1.0, self.ka, self.kp)
        )
        self.sin_int = np.sin(np.radians(params.phi_int_deg))
        self.tan_bed = np.tan(np.radians(params.phi_bed_deg))
        self.reference_dry = (
            REFERENCE_TINY * self.material.reference_height_m
            if self.material.reference_height_m is not None
            else 0.0
        )
        self.h_max = np.zeros_like(grid.b, dtype=self.dtype)
        self.u_max = np.zeros_like(self.h_max)
        self.phase_max = {
            name: np.zeros_like(self.h_max)
            for name in (
                "solid_depth",
                "fluid_depth",
                "solid_speed",
                "fluid_speed",
            )
        }
        self.mesh: LeafMesh | None = None
        self.window: tuple[slice, slice] | None = None
        self.fixed_refinement = fixed_refinement
        self.cooldown = np.zeros(
            ((grid.ny + 1) // 2, (grid.nx + 1) // 2), dtype=np.int64
        )
        if (
            fixed_refinement is not None
            and fixed_refinement.shape != self.cooldown.shape
        ):
            raise ValueError(f"Refinement mask must have shape {self.cooldown.shape}")
        self.refinement: np.ndarray | None = None
        self.regrids = 0
        self.mass_error = np.zeros(2)
        self.nonhyperbolic_steps = 0
        self.nonhyperbolic_max_depth = 0.0
        self.nonhyperbolic_max_cells = 0
        self.initial_volume = np.zeros(2)
        self.scatter = accumulate_faces
        if params.backend == Backend.NUMBA:
            from numba import njit

            self.scatter = njit(cache=True, fastmath=False)(accumulate_faces_loop)
            self.backend = Backend.NUMBA

    def volume(self, s: PhaseState) -> FloatArray:
        values = s.u[(slice(0, 2), *s.box)] if s.box else np.zeros((2, 1, 1))
        return values.sum(axis=(1, 2), dtype=np.float64) * self.grid.dx**2

    def initial_state(
        self, depths: FloatArray, velocities: FloatArray | None = None
    ) -> PhaseState:
        """Construct phase states from partial depths and optional four velocities."""
        if depths.shape != (2, self.grid.ny, self.grid.nx):
            raise ValueError("Expected two partial-depth arrays on the solver grid")
        u = np.zeros((6, self.grid.ny, self.grid.nx), dtype=self.dtype)
        u[:2] = depths
        if velocities is not None:
            if velocities.shape != (4, self.grid.ny, self.grid.nx):
                raise ValueError("Expected four phase velocity arrays")
            u[2:4] = u[0] * velocities[:2]
            u[4:6] = (u[0] + u[1]) * velocities[2:]
        s = PhaseState(u)
        self._validate(u)
        s.box = self._wet_box(s.u, (slice(0, self.grid.ny), slice(0, self.grid.nx)))
        self.initial_volume = self.volume(s)
        if self.p.amr:
            self.regrid(s)
        self._maxima(s)
        return s

    def _validate(self, u: FloatArray) -> None:
        if not np.isfinite(u).all():
            raise FloatingPointError("Nonfinite Pitman–Le state")
        scale = max(float(np.max(np.abs(u[:2]))), 1.0)
        tolerance = 16 * np.finfo(self.dtype).eps * scale
        if float(np.min(u[:2])) < -tolerance:
            raise FloatingPointError("Negative Pitman–Le partial depth")
        np.maximum(u[:2], 0, out=u[:2])

    def _maxima(self, s: PhaseState) -> None:
        if self._sparse_reference is not None:
            self._sparse_reference.maxima(s)
            return
        win = s.box
        if win is None:
            return
        local = PhaseState(s.u[(slice(None), *win)])
        h = local.h
        mix = local.mixture(self.p.h_dry)
        np.maximum(self.h_max[win], h, out=self.h_max[win])
        np.maximum(
            self.u_max[win],
            np.divide(
                np.hypot(mix.hu, mix.hv),
                h,
                out=np.zeros_like(h),
                where=h > self.p.h_dry,
            ),
            out=self.u_max[win],
        )
        fields = local.fields(self.p.h_dry)
        for name, maxima in self.phase_max.items():
            np.maximum(maxima[win], fields[name], out=maxima[win])

    def _wet_box(
        self, u: FloatArray, win: tuple[slice, slice]
    ) -> tuple[slice, slice] | None:
        """Exact wet bounding box inside the only region that can change."""
        j, i = win
        wet = (u[0, j, i] > 0) | (u[1, j, i] > 0)
        rows = np.flatnonzero(wet.any(axis=1))
        if not len(rows):
            return None
        cols = np.flatnonzero(wet.any(axis=0))
        return (
            slice(j.start + int(rows[0]), j.start + int(rows[-1]) + 1),
            slice(i.start + int(cols[0]), i.start + int(cols[-1]) + 1),
        )

    def _active_window(
        self, s: PhaseState, margin: int = 1
    ) -> tuple[slice, slice] | None:
        if s.box is None:
            return None
        j, i = s.box
        return (
            slice(max(0, j.start - margin), min(self.grid.ny, j.stop + margin)),
            slice(max(0, i.start - margin), min(self.grid.nx, i.stop + margin)),
        )

    def _blocks(self, a: FloatArray, maximum: bool) -> FloatArray:
        ny, nx = a.shape
        padded = np.pad(a, ((0, ny % 2), (0, nx % 2)), mode="edge")
        blocks = padded.reshape((ny + 1) // 2, 2, (nx + 1) // 2, 2)
        return blocks.max(axis=(1, 3)) if maximum else blocks.min(axis=(1, 3))

    def _amr_window(self, s: PhaseState, margin: int) -> tuple[slice, slice] | None:
        """Cover all wet cells and sources, aligned to global 2×2 blocks."""
        boxes = [f.window for f in self.sources.footprints]
        if s.box is not None:
            boxes.append(s.box)
        if not boxes:
            return None
        result = []
        for axis, size in enumerate((self.grid.ny, self.grid.nx)):
            lo = min(box[axis].start for box in boxes) - margin
            hi = max(box[axis].stop for box in boxes) + margin
            result.append(slice(max(0, 2 * (lo // 2)), min(size, 2 * ((hi + 1) // 2))))
        return result[0], result[1]

    def _ensure_amr_mesh(self, s: PhaseState) -> bool:
        """Keep dry exterior leaves implicit; expand with a dry coarse-cell halo."""
        required = self._amr_window(s, 4)
        if required is None:
            return False
        assert self.refinement is not None
        win = self.window
        if win is None or any(
            old.start > need.start or old.stop < need.stop
            for old, need in zip(win, required, strict=True)
        ):
            # Reserve extra aligned cells to avoid rebuilding on each new wet cell.
            win = self._amr_window(s, 16)
            assert win is not None
        j, i = win
        refined = self.refinement[
            j.start // 2 : (j.stop + 1) // 2, i.start // 2 : (i.stop + 1) // 2
        ]
        if (
            self.mesh is not None
            and win == self.window
            and np.array_equal(refined, self.mesh.refined)
        ):
            return False
        grid = Grid(
            self.grid.b[win], self.grid.dx, self.grid.x[i.start], self.grid.y[j.start]
        )
        self.mesh = LeafMesh(grid, refined)
        self.window = win
        self.regrids += 1
        return True

    def _project_amr(self, s: PhaseState) -> None:
        """Conservatively transfer partial depths and momenta on the active mesh."""
        assert self.mesh is not None and self.window is not None
        local = s.u[(slice(None), *self.window)]
        local[:] = phase_raster(
            self.mesh, np.stack([self.mesh.restrict(a) for a in local])
        )
        self._validate(local)
        s.box = self._wet_box(s.u, self.window)

    def regrid(self, s: PhaseState) -> None:
        """Refine phase fronts and gradients, with source footprints and hysteresis."""
        refined = self.fixed_refinement
        if refined is None:
            # Tagging also needs only the wet/source region and its neighbour
            # and dilation halo. Keep hysteresis on the global block grid.
            win = self._amr_window(s, 2 * (self.p.amr_buffer + 2))
            np.maximum(self.cooldown - 1, 0, out=self.cooldown)
            if win is None:
                refined = self.cooldown > 0
            else:
                j, i = win
                coarse = (
                    slice(j.start // 2, (j.stop + 1) // 2),
                    slice(i.start // 2, (i.stop + 1) // 2),
                )
                local = s.u[(slice(0, 2), *win)]
                tag = np.zeros_like(self.cooldown[coarse], dtype=bool)
                for field in (local[0], local[1], local.sum(axis=0)):
                    hi, lo = self._blocks(field, True), self._blocks(field, False)
                    pad = np.pad(hi, 1, mode="edge")
                    max_near = np.maximum.reduce(
                        [
                            pad[y : y + hi.shape[0], x : x + hi.shape[1]]
                            for y, x in ((0, 1), (1, 0), (1, 1), (1, 2), (2, 1))
                        ]
                    )
                    tag |= (max_near > self.p.h_dry) & (
                        (lo <= self.p.h_dry)
                        | ((max_near - lo) > self.p.amr_gradient * max_near)
                    )
                for f in self.sources.footprints:
                    fj, fi = f.window
                    wet = np.zeros_like(local[0])
                    wet[
                        fj.start - j.start : fj.stop - j.start,
                        fi.start - i.start : fi.stop - i.start,
                    ] = f.profile
                    tag |= self._blocks(wet, True) > 0
                tag = dilate(tag, self.p.amr_buffer)
                cooldown = self.cooldown[coarse]
                cooldown[tag] = self.p.amr_coarsen_delay
                refined = self.cooldown > 0
                refined[coarse] |= tag
        refined = refined.copy()
        if self.grid.ny % 2:
            refined[-1, :] = True
        if self.grid.nx % 2:
            refined[:, -1] = True
        self.refinement = refined
        if self._ensure_amr_mesh(s):
            self._project_amr(s)
            self._maxima(s)

    def _leaf_state(
        self, s: PhaseState
    ) -> tuple[LeafMesh, FloatArray, tuple[slice, slice]] | None:
        if self._sparse_reference is not None:
            return self._sparse_reference.leaf_state(s)
        if self.p.amr:
            if s.box is None:
                return None
            self._ensure_amr_mesh(s)
            assert self.mesh is not None and self.window is not None
            local = s.u[(slice(None), *self.window)]
            return (
                self.mesh,
                np.stack([self.mesh.restrict(a) for a in local]),
                self.window,
            )
        required = self._active_window(s)
        if required is None:
            return None
        win = self.window
        if (
            win is None
            or self.mesh is None
            or any(
                old.start > need.start or old.stop < need.stop
                for old, need in zip(win, required, strict=True)
            )
        ):
            win = self._active_window(s, 8)
            assert win is not None
            j, i = win
            grid = Grid(
                self.grid.b[win],
                self.grid.dx,
                self.grid.x[i.start],
                self.grid.y[j.start],
            )
            self.mesh = LeafMesh(
                grid, np.ones(((grid.ny + 1) // 2, (grid.nx + 1) // 2), dtype=bool)
            )
            self.window = win
        return (
            self.mesh,
            s.u[(slice(None), *win)].reshape(6, -1).astype(np.float64),
            win,
        )

    def _centred_pressure(
        self, mesh: LeafMesh, u: FloatArray
    ) -> tuple[FloatArray, FloatArray]:
        v = phase_velocities(u, self.p.h_dry)
        us, vs = centred(mesh, v[0]), centred(mesh, v[1])
        if self.p.earth_pressure == EarthPressure.HYDROSTATIC:
            k = np.ones(mesh.n)
        else:
            div = us[0] + vs[1]
            k = np.where(div >= 0, self.ka, self.kp)
            k[(np.abs(v[0]) + np.abs(v[1])) <= 1e-12] = 1
        strain = np.stack((us[1], vs[0]))
        shear = -self.sin_int * k * np.where(np.abs(strain) > 1e-10, np.sign(strain), 0)
        return k, shear

    def _reference_derivatives(
        self, mesh: LeafMesh, u: FloatArray, step_index: int = 0
    ) -> tuple[FloatArray, FloatArray, FloatArray, FloatArray]:
        length = self.material.reference_length_m
        height = self.material.reference_height_m
        assert length is not None and height is not None
        speed = np.sqrt(self.material.gravity * length)
        fields = np.vstack(
            ((u[0] + u[1]) / height, u[0] / height, u[2:4] / (height * speed))
        )
        gradients = reference_gradients(
            mesh, fields, length, compiled=self.reference_acceleration
        )
        k, face_shear, source_shear = reference_pressure(
            fields[1],
            fields[2:],
            gradients[1],
            gradients[2:],
            np.radians(self.p.phi_int_deg),
            np.radians(self.p.phi_bed_deg),
            self.p.earth_pressure == EarthPressure.HYDROSTATIC,
            REFERENCE_FRICTION_TINY
            if step_index < 50
            else REFERENCE_FRICTION_TINY_LATE,
            compiled=self.reference_acceleration,
        )
        return k, face_shear, source_shear, gradients[0] * height / length

    def _pressure(self, mesh: LeafMesh, u: FloatArray) -> tuple[FloatArray, FloatArray]:
        if self.material.reference_epsilon is None:
            return self._centred_pressure(mesh, u)
        k, shear, _, _ = self._reference_derivatives(mesh, u)
        return k, shear

    def _reference_face_dt(self, mesh: LeafMesh, u: FloatArray, win) -> float:
        """Sum conservative shared-face bounds and apply the native time-step cap."""
        h = u[0] + u[1]
        wet = h >= self.reference_dry
        if not wet.any():
            return np.inf
        k, _ = self._pressure(mesh, u)
        normal = self.material.gravity * mesh.restrict(self.geom.cos_theta[win])[wet]
        epsilon = self.material.reference_epsilon
        assert epsilon is not None
        velocity = phase_velocities(u[:, wet], self.p.h_dry)
        sound = np.sqrt(normal * (k[wet] * u[0, wet] + u[1, wet] / epsilon))
        denom = np.zeros(mesh.n)
        eigen = np.zeros(int(wet.sum()))
        if self.reference_acceleration:
            from titan3d.core.pitman_le_kernels import (
                reference_dry_neighbors,
                reference_shared_face_bounds,
            )

            dry_neighbors = reference_dry_neighbors(
                wet, mesh.left, mesh.right, mesh.axis, mesh.left_real, mesh.right_real
            )
        for axis in (0, 1):
            direction = np.full(int(wet.sum()), axis)
            low, high = upstream_wave_bounds(
                u[:, wet],
                k[wet],
                direction,
                normal,
                epsilon,
                self.material.ratio,
                self.p.h_dry,
                compiled=self.reference_acceleration,
            )
            if self.reference_acceleration:
                dry_neighbor = dry_neighbors[axis]
            else:
                mask = (mesh.axis == axis) & mesh.left_real & mesh.right_real
                left, right = mesh.left[mask], mesh.right[mask]
                dry_neighbor = np.zeros(mesh.n, dtype=bool)
                dry_neighbor[left[wet[left] & ~wet[right]]] = True
                dry_neighbor[right[wet[right] & ~wet[left]]] = True
            solid, fluid = velocity[axis], velocity[axis + 2]
            marked = dry_neighbor[wet]
            # Add the literal doubled sound increment only at wet/dry faces,
            # retaining the conservative Jacobian interval for each state.
            low[marked] = np.minimum(
                low[marked], np.minimum(solid, fluid)[marked] - 2 * sound[marked]
            )
            high[marked] = np.maximum(
                high[marked], np.maximum(solid, fluid)[marked] + 2 * sound[marked]
            )
            velocity_bound = np.zeros(mesh.n)
            velocity_bound[wet] = np.maximum(np.abs(low), np.abs(high))
            if self.reference_acceleration:
                cell_bound = reference_shared_face_bounds(
                    velocity_bound,
                    mesh.left,
                    mesh.right,
                    mesh.axis,
                    mesh.left_real,
                    mesh.right_real,
                    axis,
                )
            else:
                face_bound = np.maximum(velocity_bound[left], velocity_bound[right])
                cell_bound = velocity_bound.copy()
                np.maximum.at(cell_bound, left, face_bound)
                np.maximum.at(cell_bound, right, face_bound)
            denom += cell_bound
            eigen = np.maximum(
                eigen, np.maximum(np.abs(solid + sound), np.abs(fluid + sound))
            )
        active = denom > 0
        guarded = float(np.min(self.p.cfl * mesh.width[active] / denom[active]))
        native = float(
            min(
                0.25 * np.min(mesh.width[wet] / np.maximum(eigen, 1e-12)),
                0.45 * np.sqrt(h[wet].max() / 9.8),
            )
        )
        return min(guarded, native)

    def max_dt(self, s: PhaseState) -> float:
        leaf = self._leaf_state(s)
        dt = np.inf
        if leaf is not None and self.reference_face_cfl:
            dt = self._reference_face_dt(*leaf)
        elif leaf is not None:
            mesh, u, win = leaf
            h = u[0] + u[1]
            wet = (
                h >= self.reference_dry
                if self.material.reference_epsilon is not None
                else h > 0
            )
            denom = np.zeros(np.count_nonzero(wet))
            k, _ = self._pressure(mesh, u)
            epsilon = self.material.reference_epsilon
            if epsilon is not None:
                normal_g = (
                    self.material.gravity * mesh.restrict(self.geom.cos_theta[win])[wet]
                )
            for axis in (0, 1):
                direction = np.full(denom.size, axis)
                if epsilon is None:
                    low, high = wave_bounds(
                        u[:, wet],
                        k[wet],
                        direction,
                        self.material.gravity,
                        self.material.ratio,
                        self.p.h_dry,
                    )
                else:
                    low, high = upstream_wave_bounds(
                        u[:, wet],
                        k[wet],
                        direction,
                        normal_g,
                        epsilon,
                        self.material.ratio,
                        self.p.h_dry,
                        compiled=self.reference_acceleration,
                    )
                    # Include the doubled dry-neighbour wave estimate.
                    low, high = 2 * low, 2 * high
                denom += np.maximum(np.abs(low), np.abs(high))
            if wet.any():
                dt = float(
                    np.min(self.p.cfl * mesh.width[wet] / np.maximum(denom, 1e-12))
                )
        for f in self.sources.footprints:
            if f.source.start <= s.t < f.source.end:
                speed = abs(f.source.speed) + np.sqrt(
                    self.material.gravity
                    * self.kmax
                    * (f.source.influx + np.max(s.h[f.window]))
                )
                dt = min(dt, self.p.cfl * self.grid.dx / (8 * max(speed, 1e-12)), 1.0)
        return dt

    def _rhs(
        self,
        mesh: LeafMesh,
        u: FloatArray,
        dt: float,
        win: tuple[slice, slice] | None = None,
        step_index: int = 0,
        *,
        record_characteristics: bool = True,
    ) -> tuple[FloatArray, FloatArray]:
        epsilon = self.material.reference_epsilon
        if epsilon is None:
            k, shear = self._centred_pressure(mesh, u)
        else:
            k, shear, source_shear, depth_grad = self._reference_derivatives(
                mesh, u, step_index
            )
        normal_g = np.full(mesh.n, self.material.gravity)
        if epsilon is not None:
            assert win is not None
            normal_g *= mesh.restrict(self.geom.cos_theta[win])
        if record_characteristics:
            mixed = (u[0] > self.p.h_dry) & (u[1] > self.p.h_dry)
            invalid = np.zeros(mesh.n, dtype=bool)
            if mixed.any():
                for direction in (0, 1):
                    invalid[mixed] |= ~hyperbolic(
                        u[:, mixed],
                        k[mixed],
                        np.full(np.count_nonzero(mixed), direction),
                        normal_g[mixed],
                        self.material.ratio,
                        self.p.h_dry,
                        compiled=self.reference_acceleration,
                    )
            if invalid.any():
                self.nonhyperbolic_steps += 1
                self.nonhyperbolic_max_cells = max(
                    self.nonhyperbolic_max_cells, int(invalid.sum())
                )
                self.nonhyperbolic_max_depth = max(
                    self.nonhyperbolic_max_depth, float(np.max((u[0] + u[1])[invalid]))
                )
                if epsilon is None:
                    raise FloatingPointError(
                        "Pitman–Le state outside the supported directional hyperbolic regime"
                    )
                # Explicit reference-scale profile reproduces the upstream
                # numerical experiment, which does not reject complex roots.
                # Its violations are recorded and prevent scientific verification.
        h = u[0] + u[1]
        # Both local face states are identically zero below the reference
        # cutoff. Omitting those zero-flux faces preserves the cell inventory.
        wet_face = h >= self.reference_dry if self.reference_acceleration else h > 0
        active = wet_face[mesh.left] | wet_face[mesh.right]
        left, right, axis = mesh.left[active], mesh.right[active], mesh.axis[active]
        lr, rr, length = (
            mesh.left_real[active],
            mesh.right_real[active],
            mesh.length[active],
        )
        if epsilon is None:
            flux, pl, pr, jump = face_flux(
                u[:, left],
                u[:, right],
                mesh.b[left],
                mesh.b[right],
                k[left],
                k[right],
                shear[axis, left],
                shear[axis, right],
                axis,
                self.material.gravity,
                self.material.ratio,
                self.p.h_dry,
            )
        else:
            flux = upstream_face_flux(
                u[:, left],
                u[:, right],
                k[left],
                k[right],
                shear[axis, left],
                shear[axis, right],
                axis,
                normal_g[left],
                normal_g[right],
                epsilon,
                self.material.ratio,
                self.p.h_dry,
                total_dry=self.reference_dry,
                compiled=self.reference_acceleration,
            )
            pl = pr = np.zeros_like(flux[2:])
        for phase in range(2):
            mass = flux[phase]
            # No incoming material through the transmissive exterior.
            blocked = ((mass > 0) & ~lr) | ((mass < 0) & ~rr)
            mass[blocked] = 0
            outgoing = np.bincount(
                left, weights=np.maximum(mass, 0) * length * lr, minlength=mesh.n
            )
            outgoing += np.bincount(
                right, weights=np.maximum(-mass, 0) * length * rr, minlength=mesh.n
            )
            theta = np.minimum(
                1, u[phase] * mesh.area / np.maximum(dt * outgoing, 1e-300)
            )
            donor = np.where(mass >= 0, theta[left], theta[right])
            donor[blocked] = 0
            flux[phase] *= donor
            flux[2 + 2 * phase : 4 + 2 * phase] *= donor
            if blocked.any():
                # Suppress inward advection only. The exterior still exerts
                # hydrostatic pressure, including at an equilibrium boundary.
                nodes = left[blocked]
                p = pressure(
                    u[:, nodes],
                    k[nodes],
                    shear[axis[blocked], nodes],
                    axis[blocked],
                    normal_g[nodes],
                    self.material.ratio,
                )
                flux[2 + 2 * phase : 4 + 2 * phase, blocked] = p[
                    2 * phase : 2 * phase + 2
                ]
        rhs, out = self.scatter(left, right, lr, rr, length, mesh.area, flux, pl, pr)
        if epsilon is not None:
            assert win is not None
            bed_grad = np.stack([mesh.restrict(a[win]) for a in self.bed_gradient])
            source = upstream_terrain_source(
                u,
                k,
                source_shear,
                normal_g,
                bed_grad,
                depth_grad,
                epsilon,
                self.material.ratio,
                reference_gravity=self.material.gravity,
                compiled=self.reference_acceleration,
            )
            transported_depth = u[0] + u[1] + dt * (rhs[0] + rhs[1])
            rhs[2:] += source * (transported_depth > self.reference_dry)
            return rhs, out
        # Path across the hydrostatically reconstructed interface. Each adjacent
        # owner receives its half of the free-surface difference.
        for direction in (0, 1):
            match = axis == direction
            ll, ri, ln = left[match], right[match], length[match]
            value = 0.5 * jump[match] * ln
            grad = (
                np.bincount(ll, weights=value * lr[match], minlength=mesh.n)
                + np.bincount(ri, weights=value * rr[match], minlength=mesh.n)
            ) / mesh.area
            rhs[2 + direction] -= (
                self.material.ratio * self.material.gravity * u[0] * grad
            )
        return rhs, out

    def _friction(
        self, mesh: LeafMesh, u: FloatArray, win: tuple[slice, slice], dt: float
    ) -> None:
        cos, bxx, bxy, byy = (
            mesh.restrict(a[win])
            for a in (self.geom.cos_theta, self.geom.bxx, self.geom.bxy, self.geom.byy)
        )
        if self.material.reference_epsilon is not None:
            # The upstream corrector gates all sources on the transported
            # total depth and its solid velocity/drag on negligible solid
            # depth. Retain the inactive momenta as the original does.
            source_dry = max(self.p.h_dry, self.reference_dry)
            active = (u[0] + u[1] > self.reference_dry) & (u[0] > source_dry)
            local = u[:, active]
            v = phase_velocities(local, source_dry)
            normal = cos[active] * self.material.gravity + v[:2] ** 2 * np.stack(
                (bxx[active], byy[active])
            )
            if self.reference_normal_floor:
                normal = np.maximum(normal, 0)
            resist = (1 - self.material.ratio) * local[0] * normal * self.tan_bed
            mag = np.hypot(local[2], local[3])
            local[2:4] *= np.maximum(mag - dt * resist, 0) / np.maximum(mag, 1e-300)
            apply_drag(local, dt, self.material, source_dry)
            u[2:, active] = local[2:]
            return
        v = phase_velocities(u, self.p.h_dry)
        normal = np.maximum(
            cos
            * (
                self.material.gravity
                + v[0] ** 2 * bxx
                + 2 * v[0] * v[1] * bxy
                + v[1] ** 2 * byy
            ),
            0,
        )
        resist = (1 - self.material.ratio) * u[0] * normal * self.tan_bed
        mag = np.hypot(u[2], u[3])
        factor = np.maximum(mag - dt * resist, 0) / np.maximum(mag, 1e-300)
        u[2:4] *= factor
        apply_drag(u, dt, self.material, self.p.h_dry)

    def _inject(self, s: PhaseState, dt: float) -> None:
        for f in self.sources.footprints:
            on = f.source.emission(s.t, s.t + dt)
            if on <= 0:
                continue
            phi = validated_fraction(f.source.solid_fraction)
            depth = f.profile * (f.source.influx * on)
            add_s, add_f = depth * phi, depth * (1 - phi)
            u = s.u[(slice(None), *f.window)]
            v = phase_velocities(u, self.p.h_dry)
            fluid_momentum = u[1] * v[2:]
            speed = np.array([f.ux, f.uy])[:, None, None]
            u[0] += add_s
            u[1] += add_f
            u[2:4] += add_s * speed
            fluid_momentum += add_f * speed
            u[4:6] = np.divide(
                fluid_momentum, u[1], out=np.zeros_like(fluid_momentum), where=u[1] > 0
            ) * (u[0] + u[1])
            s.source += (
                np.array([add_s.sum(dtype=np.float64), add_f.sum(dtype=np.float64)])
                * self.grid.dx**2
            )
            if s.box is None:
                s.box = self._wet_box(s.u, f.window)
            else:
                j, i = s.box
                fj, fi = f.window
                union = (
                    slice(min(j.start, fj.start), max(j.stop, fj.stop)),
                    slice(min(i.start, fi.start), max(i.stop, fi.stop)),
                )
                s.box = self._wet_box(s.u, union)

    def step(self, s: PhaseState, dt: float) -> PhaseState:
        if not np.isfinite(dt) or dt <= 0:
            raise ValueError("Step duration must be finite and positive")
        leaf = self._leaf_state(s)
        if self._sparse_reference is not None:
            self._sparse_reference.record_characteristics(s, leaf)
        if leaf is not None:
            mesh, u, win = leaf
            rhs, out = self._rhs(
                mesh,
                u,
                dt,
                win,
                s.step,
                record_characteristics=self._sparse_reference is None,
            )
            u = u + dt * rhs
            self._validate(u)
            self._friction(mesh, u, win, dt)
            self._validate(u)
            s.out += dt * out
            if self.p.amr:
                s.u[(slice(None), *win)] = phase_raster(mesh, u)
            elif self._sparse_reference is not None:
                from titan3d.core.pitman_le_sparse import SparseRegularMesh

                assert isinstance(mesh, SparseRegularMesh)
                s.u[(slice(None), *win)][:, mesh.j, mesh.i] = u
            else:
                s.u[(slice(None), *win)] = u.reshape(6, mesh.grid.ny, mesh.grid.nx)
            self._validate(s.u[(slice(None), *win)])
            s.box = self._wet_box(s.u, win)
        self._inject(s, dt)
        s.t += dt
        s.step += 1
        if self.p.amr and s.step % self.p.amr_regrid_every == 0:
            self.regrid(s)
        elif self.p.amr and self.sources:
            self._ensure_amr_mesh(s)
            self._project_amr(s)
        if s.box is not None:
            self._validate(s.u[(slice(None), *s.box)])
        self._maxima(s)
        released = self.initial_volume + s.source
        error = np.abs(self.volume(s) + s.out - released) / np.maximum(released, 1e-12)
        np.maximum(self.mass_error, error, out=self.mass_error)
        return s

    def run(
        self,
        s: PhaseState,
        t_end: float,
        output_every: float,
        on_step: Callable[[PhaseState], None] | None = None,
        *,
        cache_reference_diagnostics: bool = False,
    ) -> Iterator[PhaseState]:
        """Advance and yield independent output states.

        The optional reference diagnostic cache is valid for an observational
        on_step callback. Arbitrary callbacks retain full diagnostic checks.
        """
        yield s.copy()
        next_out = s.t + output_every
        sparse = self._sparse_reference
        use_cache = on_step is None or cache_reference_diagnostics
        if sparse is not None:
            sparse.reset_cache(use_cache)
        try:
            while s.t < t_end - 1e-9:
                event = min(
                    (
                        time
                        for f in self.sources.footprints
                        for time in (f.source.start, f.source.end)
                        if time > s.t
                    ),
                    default=np.inf,
                )
                dt = min(self.max_dt(s), event - s.t, next_out - s.t, t_end - s.t)
                self.step(s, dt)
                if on_step:
                    on_step(s)
                if s.t >= next_out - 1e-9 or s.t >= t_end - 1e-9:
                    if sparse is not None:
                        sparse.reset_cache(False)
                    yield s.copy()
                    if sparse is not None:
                        sparse.reset_cache(use_cache)
                    next_out += output_every
        finally:
            if sparse is not None:
                sparse.reset_cache(False)
