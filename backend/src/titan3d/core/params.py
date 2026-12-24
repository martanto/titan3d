"""Parameters, state and source definitions for the granular-flow solver.

Coordinates are metres in the grid's CRS (UTM easting/northing for DEM runs, or
local metres centred on the summit for synthetic terrain). Arrays are indexed
``[j, i] = [y, x]`` with ``y`` increasing with ``j`` (north up).
"""

from enum import StrEnum
from dataclasses import field, replace, dataclass

import numpy as np
import numpy.typing as npt


FloatArray = npt.NDArray[np.floating]
ClassArray = npt.NDArray[np.uint8]


class Rheology(StrEnum):
    """Basal resistance law."""

    COULOMB = "coulomb"
    VOELLMY = "voellmy"
    POULIQUEN_FORTERRE = "pouliquen-forterre"


class FlowModel(StrEnum):
    """Governing flow equations."""

    SINGLE_PHASE = "single-phase"
    PITMAN_LE = "pitman-le"


class PileShape(StrEnum):
    """Supported initial pile geometries."""

    PARABOLOID = "paraboloid"
    CYLINDER = "cylinder"


class VentProfile(StrEnum):
    """How a vent's extrusion rate changes while it is active."""

    LINEAR_DECAY = "linear-decay"
    CONSTANT = "constant"


class Order(StrEnum):
    """Accuracy of Titan2D's calculation in space and time."""

    FIRST = "first"
    SECOND = "second"


@dataclass(frozen=True)
class Titan2DMethodParams:
    """Scales [m] and order of Titan2D 4.2.0's calculation."""

    length_m: float = 4000.0
    height_m: float | None = None
    order: Order = Order.FIRST

    def __post_init__(self) -> None:
        if not np.isfinite(self.length_m) or self.length_m <= 0:
            raise ValueError("Reference length must be positive and finite")
        if self.height_m is not None and (
            not np.isfinite(self.height_m) or self.height_m <= 0
        ):
            raise ValueError("Reference height must be positive and finite")


@dataclass(frozen=True)
class NativeTitan2DParams(Titan2DMethodParams):
    """Original Titan2D Coulomb execution controls; dx is only output spacing."""

    cells_across_axis: int = 16

    def __post_init__(self) -> None:
        super().__post_init__()
        if not 4 <= self.cells_across_axis <= 128:
            raise ValueError(
                "Native cells across the pile axis must be between 4 and 128"
            )


@dataclass(frozen=True)
class TwoPhaseParams:
    """Pitman–Le closure parameters in SI units, matching Titan2D defaults."""

    rho_s: float = 2700.0
    rho_f: float = 1200.0
    viscosity: float = 0.1
    diameter: float = 0.005
    gravity: float = 9.8
    reference_length_m: float | None = None
    reference_height_m: float | None = None

    def __post_init__(self) -> None:
        if not all(
            np.isfinite(v) and v > 0
            for v in (
                self.rho_s,
                self.rho_f,
                self.viscosity,
                self.diameter,
                self.gravity,
            )
        ):
            raise ValueError(
                "Phase densities, viscosity, diameter and gravity must be finite and positive"
            )
        if self.rho_f >= self.rho_s:
            raise ValueError("Fluid density must be less than solid density")
        if not np.isfinite(self.terminal_velocity) or self.terminal_velocity <= 0:
            raise ValueError("Invalid terminal velocity for the material")
        if (self.reference_length_m is None) != (self.reference_height_m is None):
            raise ValueError("Set both Titan2D reference length and height, or neither")
        for scale in (self.reference_length_m, self.reference_height_m):
            if scale is not None and (not np.isfinite(scale) or scale <= 0):
                raise ValueError("Titan2D reference scales must be finite and positive")

    @property
    def ratio(self) -> float:
        return self.rho_f / self.rho_s

    @property
    def terminal_velocity(self) -> float:
        """Stokes terminal velocity used in the upstream drag closure [m/s]."""
        return (
            self.diameter**2
            * (self.rho_s - self.rho_f)
            * self.gravity
            / (18 * self.viscosity)
        )

    @property
    def drag_velocity(self) -> float:
        """Effective terminal speed for the literal scaled Titan2D corrector."""
        if self.reference_length_m is None:
            return self.terminal_velocity
        return self.terminal_velocity * np.sqrt(self.gravity * self.reference_length_m)

    @property
    def reference_epsilon(self) -> float | None:
        if self.reference_length_m is None or self.reference_height_m is None:
            return None
        return self.reference_height_m / self.reference_length_m


class DepthGradient(StrEnum):
    """How Pouliquen–Forterre flow counts the push of the depth gradient."""

    TITAN2D = "titan2d"
    CORRECTED = "corrected"


@dataclass(frozen=True)
class PouliquenForterreParams:
    """Titan2D's Pouliquen–Forterre friction, with its defaults.

    Titan2D counts the depth gradient in the fluxes and again as a force;
    ``DepthGradient.CORRECTED`` leaves the force out.
    """

    phi1_deg: float = 32.9
    phi2_deg: float = 42.0
    phi3_deg: float = 33.9
    beta: float = 0.65
    length_m: float = 1e-3
    depth_gradient: DepthGradient = DepthGradient.TITAN2D

    def __post_init__(self) -> None:
        if not 0 < self.phi1_deg <= self.phi3_deg <= self.phi2_deg < 90:
            raise ValueError("Pouliquen–Forterre needs angles phi1 <= phi3 <= phi2")
        if self.phi1_deg == self.phi2_deg:
            raise ValueError("Pouliquen–Forterre needs phi1 smaller than phi2")
        if not (
            np.isfinite([self.beta, self.length_m]).all()
            and self.beta > 0
            and self.length_m > 0
        ):
            raise ValueError("Pouliquen–Forterre beta and length must be positive")


class EarthPressure(StrEnum):
    """Earth-pressure coefficient model."""

    HYDROSTATIC = "hydrostatic"
    SAVAGE_HUTTER = "savage-hutter"


class StoppingRule(StrEnum):
    """What brings a single-phase flow to rest.

    ``none`` and ``drag-based`` are Titan2D's. ``static-friction`` is an addition of
    the Titan2D method: it also holds material that has stopped.
    """

    NONE = "none"
    DRAG_BASED = "drag-based"
    STATIC_FRICTION = "static-friction"


class Precision(StrEnum):
    """Floating-point precision of the state arrays."""

    FLOAT64 = "float64"
    FLOAT32 = "float32"

    @property
    def dtype(self) -> np.dtype:
        """NumPy dtype for this precision."""
        return np.dtype(self.value)


class Backend(StrEnum):
    """Compute backend for the flux and friction kernels."""

    NUMPY = "numpy"
    NUMBA = "numba"


def titan2d_earth_pressure(rheology: Rheology) -> EarthPressure:
    """Earth pressure that Titan2D combines with each friction law."""
    if rheology == Rheology.COULOMB:
        return EarthPressure.SAVAGE_HUTTER
    return EarthPressure.HYDROSTATIC


@dataclass(frozen=True)
class FlowParams:
    """Material and numerical parameters.

    Attributes:
        rheology: Basal resistance law.
        phi_bed_deg: Basal friction angle (Coulomb) [deg].
        phi_int_deg: Internal friction angle, used by Savage–Hutter k [deg].
        bed_classes: ``(code, angle)`` pairs that replace ``phi_bed_deg`` where the
            grid's material map has that code. Titan2D has this for Coulomb only.
        mu: Voellmy dry-friction coefficient [-].
        xi: Voellmy turbulence coefficient [m/s²].
        pouliquen: Pouliquen–Forterre friction.
        earth_pressure: Earth-pressure coefficient model.
        curvature: Include the bed-curvature (centripetal) normal-stress term.
        stopping: Single-phase flow: whether friction can stop and hold it.
            Voellmy always uses at least the drag-based rule.
        cfl: Two-phase flow: Courant number for the adaptive time step.
        h_dry: Two-phase flow: depth below which velocity is treated as zero [m].
        precision: Floating-point precision; float32 is for two-phase flow only.
        backend: Kernel backend.
        amr: Adaptive mesh. Single-phase flow uses Titan2D's own rules; the
            ``amr_*`` controls belong to the two-phase mesh.
        titan2d_method: Scales and order of the single-phase calculation.
    """

    rheology: Rheology = Rheology.COULOMB
    phi_bed_deg: float = 24.0
    phi_int_deg: float = 34.0
    bed_classes: tuple[tuple[int, float], ...] = ()
    mu: float = 0.12
    xi: float = 1000.0
    pouliquen: PouliquenForterreParams = field(default_factory=PouliquenForterreParams)
    earth_pressure: EarthPressure = EarthPressure.SAVAGE_HUTTER
    curvature: bool = True
    stopping: StoppingRule = StoppingRule.NONE
    cfl: float = 0.4
    h_dry: float = 1e-3
    precision: Precision = Precision.FLOAT64
    backend: Backend = Backend.NUMBA
    amr: bool = False
    amr_gradient: float = 0.05
    amr_buffer: int = 2
    amr_regrid_every: int = 4
    amr_coarsen_delay: int = 3
    model: FlowModel = FlowModel.SINGLE_PHASE
    two_phase: TwoPhaseParams = field(default_factory=TwoPhaseParams)
    titan2d_method: Titan2DMethodParams = field(default_factory=Titan2DMethodParams)

    def __post_init__(self) -> None:
        """Reject combinations that the solver of the chosen flow model lacks."""
        if not 0 < self.amr_gradient <= 1:
            raise ValueError("amr_gradient must be in (0, 1]")
        if (
            self.amr_buffer < 1
            or self.amr_regrid_every < 1
            or self.amr_coarsen_delay < 1
        ):
            raise ValueError(
                "AMR buffer, interval and coarsening delay must be positive"
            )
        if self.bed_classes:
            if (
                self.model != FlowModel.SINGLE_PHASE
                or self.rheology != Rheology.COULOMB
            ):
                raise ValueError(
                    "A material map needs single-phase flow with Coulomb friction"
                )
            if any(not 0 <= a <= self.phi_int_deg for _, a in self.bed_classes):
                raise ValueError(
                    "Bed friction must not exceed internal friction in any class"
                )
        if self.model == FlowModel.PITMAN_LE:
            if self.rheology != Rheology.COULOMB:
                raise ValueError("Pitman–Le requires Coulomb solid friction")
            if (
                self.earth_pressure == EarthPressure.SAVAGE_HUTTER
                and self.phi_bed_deg > self.phi_int_deg
            ):
                raise ValueError(
                    "Pitman–Le bed friction must not exceed internal friction"
                )
        else:
            if (
                self.earth_pressure != titan2d_earth_pressure(self.rheology)
                or not 0 <= self.phi_bed_deg <= self.phi_int_deg < 90
            ):
                raise ValueError(
                    "Single-phase flow requires Coulomb with Savage–Hutter or another friction law with hydrostatic pressure, and valid friction angles"
                )
            if (
                self.stopping != StoppingRule.NONE
                and self.rheology == Rheology.POULIQUEN_FORTERRE
            ):
                raise ValueError(
                    "Pouliquen–Forterre friction has its own stopping rule"
                )
            if self.precision != Precision.FLOAT64:
                raise ValueError("The Titan2D method requires float64")
            if self.cfl != 0.4 or self.h_dry != 1e-3:
                raise ValueError(
                    "The Titan2D method calculates its time step and dry depth; cfl and h_dry are for two-phase flow"
                )


def ellipse_area(radius: float, radius_minor: float | None) -> float:
    """Footprint area [m²]; without a second radius it is a circle."""
    return float(np.pi * radius * (radius if radius_minor is None else radius_minor))


def ellipse_extent(
    radius: float, radius_minor: float | None, orientation_deg: float
) -> tuple[float, float]:
    """Half width (east) and half height (north) of the footprint's bounding box [m]."""
    if radius_minor is None:
        return radius, radius
    s, c = np.sin(np.radians(orientation_deg)), np.cos(np.radians(orientation_deg))
    return (
        float(np.hypot(radius * s, radius_minor * c)),
        float(np.hypot(radius * c, radius_minor * s)),
    )


@dataclass(frozen=True)
class PileSource:
    """Initial pile: paraboloid ``h = H (1 - r²/R²)`` or cylinder ``h = H``.

    Attributes:
        x: Centre easting [m].
        y: Centre northing [m].
        height: Peak thickness H [m].
        radius: Radius R, along the orientation axis if the pile is elliptical [m].
        radius_minor: Radius across that axis [m]; None makes the pile circular.
        orientation_deg: Azimuth of the ``radius`` axis, clockwise from north [deg].
        speed: Initial speed [m/s].
        direction_deg: Azimuth of that velocity, clockwise from north [deg].
    """

    x: float
    y: float
    height: float
    radius: float
    solid_fraction: float | None = None
    shape: PileShape = PileShape.PARABOLOID
    radius_minor: float | None = None
    orientation_deg: float = 0.0
    speed: float = 0.0
    direction_deg: float = 0.0

    @property
    def volume(self) -> float:
        """Analytic volume of the selected release geometry [m³]."""
        factor = 1.0 if self.shape == PileShape.CYLINDER else 0.5
        return factor * self.height * ellipse_area(self.radius, self.radius_minor)


@dataclass(frozen=True)
class FluxSource:
    """Titan2D-style flux (vent) source with a paraboloid footprint.

    Material is added at ``influx · (1 - r²/R²) · f(t)`` metres of depth per
    second between ``start`` and ``start + duration``. As in Titan2D, ``f``
    falls linearly from 1 to 0; with a constant profile it stays 1.

    Attributes:
        x: Centre easting [m].
        y: Centre northing [m].
        radius: Footprint radius R, along the orientation axis if elliptical [m].
        radius_minor: Radius across that axis [m]; None makes the vent circular.
        orientation_deg: Azimuth of the ``radius`` axis, clockwise from north [deg].
        influx: Peak extrusion rate at the centre, at the start [m/s].
        start: Start time [s].
        duration: Duration [s].
        speed: Initial speed of the added material [m/s].
        direction_deg: Azimuth of that velocity, clockwise from north [deg].
        profile: Change of the rate over time.
    """

    x: float
    y: float
    radius: float
    influx: float
    start: float = 0.0
    duration: float = 60.0
    speed: float = 0.0
    direction_deg: float = 0.0
    solid_fraction: float | None = None
    profile: VentProfile = VentProfile.LINEAR_DECAY
    radius_minor: float | None = None
    orientation_deg: float = 0.0

    @property
    def end(self) -> float:
        """End time [s]."""
        return self.start + self.duration

    def rate(self, t: float) -> float:
        """Influx at the centre at time ``t`` [m/s]."""
        if not self.start <= t <= self.end:
            return 0.0
        if self.profile == VentProfile.CONSTANT:
            return self.influx
        return self.influx * (1.0 - (t - self.start) / self.duration)

    def emission(self, t0: float, t1: float) -> float:
        """Integral of the rate factor ``f`` over ``[t0, t1]`` [s]."""
        a, b = max(t0, self.start), min(t1, self.end)
        if b <= a:
            return 0.0
        if self.profile == VentProfile.CONSTANT:
            return b - a
        return (b - a) * (1.0 - ((a + b) / 2.0 - self.start) / self.duration)

    def released(self, t: float) -> float:
        """Analytic volume released up to time ``t`` [m³]."""
        area = ellipse_area(self.radius, self.radius_minor) / 2.0
        return float(area * self.influx * self.emission(self.start, t))

    @property
    def volume(self) -> float:
        """Analytic total volume: ``π R² · influx · duration`` / 2 (constant) or / 4 [m³]."""
        return self.released(self.end)


@dataclass
class State:
    """Conserved variables and bookkeeping at one instant.

    Attributes:
        h: Flow depth [m].
        hu: x-momentum per unit area [m²/s].
        hv: y-momentum per unit area [m²/s].
        t: Simulation time [s].
        step: Number of completed time steps.
        vol_out: Cumulative volume that left the domain [m³].
        vol_source: Cumulative volume added by flux sources [m³].
    """

    h: FloatArray
    hu: FloatArray
    hv: FloatArray
    t: float = 0.0
    step: int = 0
    vol_out: float = 0.0
    vol_source: float = 0.0
    box: tuple[int, int, int, int] | None = None

    def copy(self) -> "State":
        """Deep copy of the arrays (the solver updates states in place)."""
        return replace(self, h=self.h.copy(), hu=self.hu.copy(), hv=self.hv.copy())
