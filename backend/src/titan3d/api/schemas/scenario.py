"""Scenario request schema: the single source of truth for run configuration.

The same model validates API requests, YAML configs and CLI runs.
"""

from enum import StrEnum
from typing import Literal, Annotated

from pydantic import (
    Field,
    BaseModel,
    ConfigDict,
    model_validator,
)

from titan3d.core.params import (
    Order,
    Backend,
    Rheology,
    FlowModel,
    PileShape,
    Precision,
    VentProfile,
    StoppingRule,
    DepthGradient,
    EarthPressure,
    ellipse_area,
)


Lon = Annotated[float, Field(ge=-180.0, le=180.0, description="Longitude [deg]")]
Lat = Annotated[float, Field(ge=-90.0, le=90.0, description="Latitude [deg]")]

SEMERU_SUMMIT = (112.9225, -8.1080)
"""Default pile position: Semeru summit area (Mahameru / Jonggring Saloko)."""

RESOLUTION_PRESETS = {"quick": 40.0, "standard": 20.0, "fine": 10.0}
"""Grid-spacing presets offered by the UI [m]."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=False)


class PileIn(_Model):
    """Pile released at ``t = 0`` as a paraboloid or cylinder."""

    lon: Lon = SEMERU_SUMMIT[0]
    lat: Lat = SEMERU_SUMMIT[1]
    height: float = Field(60.0, gt=0, le=1000, description="Peak thickness H [m]")
    radius: float = Field(300.0, gt=0, le=10_000, description="Radius R [m]")
    radius_minor: float | None = Field(
        None,
        gt=0,
        le=10_000,
        description="Radius across the orientation axis [m]; null makes the footprint circular",
    )
    orientation_deg: float = Field(
        0.0,
        ge=0,
        lt=360,
        description="Direction of the radius axis, clockwise from north [deg]",
    )
    shape: PileShape = PileShape.PARABOLOID
    speed: float = Field(0.0, ge=0, le=200, description="Initial speed [m/s]")
    direction_deg: float = Field(
        0.0, ge=0, lt=360, description="Initial direction, clockwise from north [deg]"
    )
    solid_fraction: float | None = Field(
        None,
        ge=0,
        lt=1,
        description="Solid volume fraction in a Pitman–Le release (0–1)",
    )

    @property
    def volume_m3(self) -> float:
        """Analytic volume [m³]."""
        factor = 1 if self.shape == PileShape.CYLINDER else 0.5
        return factor * self.height * ellipse_area(self.radius, self.radius_minor)


class FluxSourceIn(_Model):
    """Titan2D-style flux (vent) source."""

    lon: Lon = SEMERU_SUMMIT[0]
    lat: Lat = SEMERU_SUMMIT[1]
    radius: float = Field(100.0, gt=0, le=5000, description="Footprint radius [m]")
    radius_minor: float | None = Field(
        None,
        gt=0,
        le=5000,
        description="Radius across the orientation axis [m]; null makes the footprint circular",
    )
    orientation_deg: float = Field(
        0.0,
        ge=0,
        lt=360,
        description="Direction of the radius axis, clockwise from north [deg]",
    )
    influx: float = Field(
        1.0,
        gt=0,
        le=50,
        description="Extrusion rate at the centre when the vent opens [m/s]",
    )
    start: float = Field(0.0, ge=0, description="Start time [s]")
    duration: float = Field(60.0, gt=0, description="Duration [s]")
    profile: VentProfile = Field(
        VentProfile.LINEAR_DECAY,
        description="Rate over time: falls linearly to zero as in Titan2D, or stays constant",
    )
    speed: float = Field(0.0, ge=0, le=200, description="Initial speed [m/s]")
    direction_deg: float = Field(
        0.0, ge=0, lt=360, description="Initial direction, clockwise from north [deg]"
    )
    solid_fraction: float | None = Field(
        None,
        ge=0,
        lt=1,
        description="Solid volume fraction in a Pitman–Le release (0–1)",
    )

    @property
    def volume_m3(self) -> float:
        """Analytic total volume [m³]."""
        factor = 0.5 if self.profile == VentProfile.CONSTANT else 0.25
        area = ellipse_area(self.radius, self.radius_minor)
        return factor * area * self.influx * self.duration


class DomainIn(_Model):
    """Computational domain around an anchor point."""

    center_lon: Lon | None = Field(
        None, description="Anchor longitude; defaults to the first source"
    )
    center_lat: Lat | None = Field(
        None, description="Anchor latitude; defaults to the first source"
    )
    west_km: float = Field(6.0, gt=0, le=100, description="Extent west of anchor [km]")
    east_km: float = Field(16.0, gt=0, le=100, description="Extent east of anchor [km]")
    south_km: float = Field(14.0, gt=0, le=100, description="Extent south [km]")
    north_km: float = Field(6.0, gt=0, le=100, description="Extent north [km]")

    @property
    def extents_km(self) -> tuple[float, float, float, float]:
        """Distances from the anchor to the west, east, south and north."""
        return self.west_km, self.east_km, self.south_km, self.north_km

    def grid_shape(self, dx: float) -> tuple[int, int]:
        """``(ny, nx)`` of the grid with cells of ``dx`` metres."""
        nx = max(round((self.west_km + self.east_km) * 1000 / dx), 8)
        ny = max(round((self.south_km + self.north_km) * 1000 / dx), 8)
        return ny, nx


class TwoPhaseIn(_Model):
    """Original Pitman–Le closure settings in SI units."""

    rho_s: float = Field(
        2700.0, gt=0, allow_inf_nan=False, description="Solid density [kg/m³]"
    )
    rho_f: float = Field(
        1200.0, gt=0, allow_inf_nan=False, description="Fluid density [kg/m³]"
    )
    viscosity: float = Field(
        0.1,
        gt=0,
        allow_inf_nan=False,
        description="Fluid dynamic viscosity in terminal-velocity closure [Pa s]",
    )
    diameter: float = Field(
        0.005, gt=0, allow_inf_nan=False, description="Solid particle diameter [m]"
    )
    gravity: float = Field(
        9.8, gt=0, allow_inf_nan=False, description="Gravitational acceleration [m/s²]"
    )
    reference_length_m: float | None = Field(
        None,
        gt=0,
        allow_inf_nan=False,
        description="Titan2D compatibility length scale [m]",
    )
    reference_height_m: float | None = Field(
        None,
        gt=0,
        allow_inf_nan=False,
        description="Titan2D compatibility height scale [m]",
    )

    @model_validator(mode="after")
    def _check(self) -> "TwoPhaseIn":
        if self.rho_f >= self.rho_s:
            raise ValueError("Fluid density must be less than solid density")
        if (self.reference_length_m is None) != (self.reference_height_m is None):
            raise ValueError("Set both Titan2D reference length and height, or neither")
        return self


class BedClassIn(_Model):
    """Bed friction of one surface class of the DEM's material map."""

    code: int = Field(ge=1, le=100, description="Number of the class in the map")
    name: str = Field("", max_length=60, description="Label, for display only")
    phi_bed_deg: float = Field(gt=0, lt=60, description="Basal friction angle [deg]")


class PouliquenForterreIn(_Model):
    """Pouliquen–Forterre friction: grows with speed and falls with depth."""

    phi1_deg: float = Field(32.9, gt=0, lt=60, description="Friction angle φ1 [deg]")
    phi2_deg: float = Field(
        42.0, gt=0, lt=60, description="Friction angle φ2, larger than φ1 [deg]"
    )
    phi3_deg: float = Field(
        33.9, gt=0, lt=60, description="Friction angle φ3 at rest, φ1 to φ2 [deg]"
    )
    beta: float = Field(
        0.65,
        gt=0,
        le=10,
        description="Froude number above which the dynamic friction applies",
    )
    length_m: float = Field(1e-3, gt=0, le=10, description="Length scale L [m]")
    depth_gradient: DepthGradient = Field(
        DepthGradient.TITAN2D,
        description="titan2d: the push of the depth gradient counts twice, as in Titan2D; corrected: it counts once (engine titan2d-method only)",
    )

    @model_validator(mode="after")
    def _check(self) -> "PouliquenForterreIn":
        if (
            not self.phi1_deg <= self.phi3_deg <= self.phi2_deg
            or self.phi1_deg == self.phi2_deg
        ):
            raise ValueError("phi3_deg must lie between phi1_deg and phi2_deg")
        return self


class MaterialIn(_Model):
    """Material model."""

    rheology: Rheology = Field(
        Rheology.COULOMB,
        description="Friction law",
    )
    phi_bed_deg: float = Field(
        24.0, gt=0, lt=60, description="Basal friction angle [deg]"
    )
    phi_int_deg: float = Field(
        34.0, gt=0, lt=60, description="Internal friction angle [deg]"
    )
    bed_classes: list[BedClassIn] = Field(
        default_factory=list,
        max_length=100,
        description="Coulomb friction, single-phase flow: basal friction angle per class of the DEM's material map; phi_bed_deg applies to all other ground. Empty: the map is not used",
    )
    mu: float = Field(0.12, gt=0, lt=1, description="Voellmy friction coefficient")
    xi: float = Field(
        1000.0, gt=0, le=10_000, description="Voellmy turbulence coefficient [m/s²]"
    )
    pouliquen_forterre: PouliquenForterreIn = Field(default_factory=PouliquenForterreIn)
    earth_pressure: EarthPressure = EarthPressure.SAVAGE_HUTTER
    curvature: bool = Field(True, description="Bed-curvature (centripetal) term")
    stopping: StoppingRule = Field(
        StoppingRule.NONE,
        description="Single-phase flow: drag-based stops the flow where friction exceeds its inertia (always on with the other friction laws); static-friction, an addition to Titan2D for engine titan2d-method, also holds material that has stopped",
    )
    two_phase: TwoPhaseIn = Field(default_factory=TwoPhaseIn)


class LocationIn(_Model):
    """Geographic location."""

    lon: Lon
    lat: Lat


Name = Annotated[
    str, Field(min_length=1, max_length=60, description="Label in the results")
]


class PlaneIn(_Model):
    """Line on the map across which the discharge is measured."""

    name: Name
    a: LocationIn = Field(description="Start of the line")
    b: LocationIn = Field(
        description="End of the line; flow to the right of A to B counts as positive"
    )

    @model_validator(mode="after")
    def _check(self) -> "PlaneIn":
        if self.a == self.b:
            raise ValueError("The two ends of a discharge line must differ")
        return self


class PointIn(LocationIn):
    """Point at which depth and speed are recorded."""

    name: Name


class MeasurementsIn(_Model):
    """What to measure, from the saved states: a shorter output_every is more accurate."""

    planes: list[PlaneIn] = Field(default_factory=list, max_length=20)
    points: list[PointIn] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _check(self) -> "MeasurementsIn":
        for items in (self.planes, self.points):
            if len({i.name for i in items}) != len(items):
                raise ValueError("Give each line and each point its own name")
        return self


class Engine(StrEnum):
    """Solver engine."""

    TITAN2D_METHOD = "titan2d-method"
    TITAN2D = "titan2d"


class NumericsIn(_Model):
    """Grid and solver settings."""

    engine: Engine = Field(
        Engine.TITAN2D_METHOD,
        description="titan2d-method: Titan2D's calculation in Python; titan2d: the original Titan2D 4.2.0 in Docker",
    )
    dx: float = Field(
        20.0,
        ge=2.5,
        le=500,
        description="Grid spacing [m]; for the original Titan2D this is only the output raster spacing",
    )
    cfl: float = Field(
        0.4, gt=0.05, le=0.9, description="Two-phase flow only: Courant number"
    )
    backend: Backend = Backend.NUMBA
    n_jobs: int | None = Field(
        None,
        ge=1,
        description="CPUs for this run, at most all but two of the computer that runs it; null: as many as allowed (original Titan2D: the server's setting, 4 by default)",
    )
    precision: Precision = Field(
        Precision.FLOAT64,
        description="Floating-point precision; float32 is for two-phase flow only",
    )
    h_dry: float = Field(
        1e-3, gt=0, le=0.1, description="Two-phase flow only: dry threshold [m]"
    )
    amr: bool = Field(
        False,
        description="Adaptive mesh; dx is the finest cell. Single-phase flow uses Titan2D's own multilevel mesh and rules; two-phase flow has an experimental mesh with two cell sizes",
    )
    amr_gradient: float = Field(
        0.05,
        gt=0,
        le=1,
        description="Two-phase flow only: relative depth/velocity variation triggering refinement",
    )
    amr_buffer: int = Field(
        2,
        ge=1,
        le=8,
        description="Two-phase flow only: refinement buffer in parent cells",
    )
    amr_regrid_every: int = Field(
        4,
        ge=1,
        le=32,
        description="Two-phase flow only: complete RK steps between mesh updates",
    )
    amr_coarsen_delay: int = Field(
        3,
        ge=1,
        le=16,
        description="Two-phase flow only: quiet mesh updates required before coarsening",
    )
    length_scale_m: float = Field(
        4000,
        gt=0,
        allow_inf_nan=False,
        description="Single-phase flow: Titan2D's length scale [m]",
    )
    height_scale_m: float | None = Field(
        None,
        gt=0,
        allow_inf_nan=False,
        description="Single-phase flow: Titan2D's height scale [m]; null derives it from the released volume",
    )
    order: Order = Field(
        Order.FIRST,
        description="Order of the single-phase calculation. Titan2D has second order for Coulomb friction only; engine titan2d-method extends it to the other friction laws",
    )
    cells_across_axis: int = Field(
        16,
        ge=4,
        le=128,
        description="Original Titan2D only: mesh cells across the smallest pile or vent",
    )


_TWO_PHASE_ONLY = (
    "cfl",
    "h_dry",
    "precision",
    "amr_gradient",
    "amr_buffer",
    "amr_regrid_every",
    "amr_coarsen_delay",
)


class ScenarioRequest(_Model):
    """A complete simulation configuration."""

    schema_version: Literal[1] = 1
    model: FlowModel = FlowModel.SINGLE_PHASE
    name: str = Field("Semeru summit collapse", min_length=1, max_length=120)
    dem_id: str = Field("semeru", min_length=1, max_length=64)
    piles: list[PileIn] = Field(default_factory=lambda: [PileIn()])
    flux_sources: list[FluxSourceIn] = Field(default_factory=list)
    domain: DomainIn = Field(default_factory=DomainIn)
    material: MaterialIn = Field(default_factory=MaterialIn)
    measurements: MeasurementsIn = Field(default_factory=MeasurementsIn)
    numerics: NumericsIn = Field(default_factory=NumericsIn)
    t_end: float = Field(300.0, gt=0, le=86_400, description="Simulated time [s]")
    output_every: float = Field(2.0, gt=0, le=3600, description="Output interval [s]")

    @model_validator(mode="after")
    def _check(self) -> "ScenarioRequest":
        if not self.piles and not self.flux_sources:
            raise ValueError("add at least one pile or flux source")
        if len(self.piles) + len(self.flux_sources) > 32:
            raise ValueError("at most 32 sources")
        if self.output_every > self.t_end:
            raise ValueError("output_every must not exceed t_end")
        if self.t_end / self.output_every > 2000:
            raise ValueError("too many output frames (t_end / output_every > 2000)")
        d = self.domain
        if (d.center_lon is None) != (d.center_lat is None):
            raise ValueError(
                "set both domain.center_lon and domain.center_lat, or neither"
            )
        self._check_bed_classes()
        if self.model == FlowModel.PITMAN_LE:
            self._check_two_phase()
        else:
            self._check_single_phase()
        return self

    def _check_bed_classes(self) -> None:
        m = self.material
        if not m.bed_classes:
            return
        if self.model != FlowModel.SINGLE_PHASE or m.rheology != Rheology.COULOMB:
            raise ValueError(
                "bed_classes need single-phase flow with Coulomb friction, as in Titan2D"
            )
        codes = [c.code for c in m.bed_classes]
        if len(set(codes)) != len(codes):
            raise ValueError("Each code may occur only once in bed_classes")
        if any(c.phi_bed_deg > m.phi_int_deg for c in m.bed_classes):
            raise ValueError(
                "phi_bed_deg of a bed class must not exceed the internal friction angle"
            )

    def _check_two_phase(self) -> None:
        m, n = self.material, self.numerics
        if self.measurements.planes or self.measurements.points:
            raise ValueError("Measurements are for single-phase flow only")
        if m.rheology != Rheology.COULOMB:
            raise ValueError("Pitman–Le requires Coulomb solid friction")
        if (
            m.earth_pressure == EarthPressure.SAVAGE_HUTTER
            and m.phi_bed_deg > m.phi_int_deg
        ):
            raise ValueError("Pitman–Le bed friction must not exceed internal friction")
        if any(s.solid_fraction is None for s in [*self.piles, *self.flux_sources]):
            raise ValueError("Set the solid volume fraction of each Pitman–Le source")
        if n.engine == Engine.TITAN2D:
            self._check_original_two_phase()
        elif n.dx < 10:
            raise ValueError("Two-phase flow needs a grid spacing of at least 10 m")
        if n.order != Order.FIRST:
            raise ValueError("Second order is for single-phase flow only")
        if m.stopping != StoppingRule.NONE:
            raise ValueError("Stopping rules are for single-phase flow only")

    def _check_original_two_phase(self) -> None:
        self._check_unused_numerics()
        self._check_original()
        if self.flux_sources:
            raise ValueError(
                "The original Titan2D has no vents with two-phase flow; use piles only"
            )
        if self.material.two_phase != TwoPhaseIn():
            raise ValueError(
                "The original Titan2D fixes densities, viscosity, grain size and gravity; leave material.two_phase at the default and set the scales in numerics"
            )
        if self.material.earth_pressure != EarthPressure.SAVAGE_HUTTER:
            raise ValueError(
                "The original Titan2D uses Savage–Hutter earth pressure with two-phase flow"
            )
        if len({p.solid_fraction for p in self.piles}) > 1:
            raise ValueError(
                "The original Titan2D gives every pile the highest solid fraction; use the same fraction for all piles"
            )
        if any(p.speed for p in self.piles):
            raise ValueError(
                "The original Titan2D starts two-phase piles with a wrong speed; set speed to 0"
            )

    def _check_unused_numerics(self) -> None:
        n = self.numerics
        changed = [
            name
            for name in _TWO_PHASE_ONLY
            if getattr(n, name) != NumericsIn.model_fields[name].default
        ]
        if changed:
            raise ValueError(
                f"Leave {', '.join(changed)} at the default: only the two-phase solver of engine titan2d-method uses it. "
                "Titan2D's calculation sets its own time step, dry depth, precision and mesh rules"
            )

    def _check_single_phase(self) -> None:
        m, n = self.material, self.numerics
        self._check_unused_numerics()
        if m.rheology == Rheology.COULOMB:
            if (
                m.earth_pressure != EarthPressure.SAVAGE_HUTTER
                or m.phi_bed_deg > m.phi_int_deg
            ):
                raise ValueError(
                    "Coulomb friction requires Savage–Hutter earth pressure and a bed angle no larger than the internal angle"
                )
        elif m.earth_pressure != EarthPressure.HYDROSTATIC:
            raise ValueError(
                "Titan2D uses hydrostatic earth pressure with Voellmy and Pouliquen–Forterre friction"
            )
        if (
            m.stopping != StoppingRule.NONE
            and m.rheology == Rheology.POULIQUEN_FORTERRE
        ):
            raise ValueError(
                "Pouliquen–Forterre friction has its own stopping rule; set stopping to none"
            )
        if n.engine == Engine.TITAN2D:
            self._check_original()
        elif n.amr and n.backend != Backend.NUMBA:
            raise ValueError("The adaptive mesh needs the numba backend")

    def _check_original(self) -> None:
        m = self.material
        if self.numerics.order == Order.SECOND and m.rheology != Rheology.COULOMB:
            raise ValueError(
                "The original Titan2D has second order for Coulomb friction only; set order to first, or use engine titan2d-method"
            )
        if m.stopping == StoppingRule.STATIC_FRICTION:
            raise ValueError(
                "The original Titan2D has no static friction; use engine titan2d-method"
            )
        if (
            m.rheology == Rheology.POULIQUEN_FORTERRE
            and m.pouliquen_forterre.depth_gradient != DepthGradient.TITAN2D
        ):
            raise ValueError(
                "The original Titan2D always counts the depth gradient twice with Pouliquen–Forterre friction; set depth_gradient to titan2d, or use engine titan2d-method"
            )
        if self.numerics.amr:
            raise ValueError(
                "The original Titan2D always uses its own adaptive mesh; leave amr off and set cells_across_axis instead"
            )
        if any(f.profile != VentProfile.LINEAR_DECAY for f in self.flux_sources):
            raise ValueError(
                "Original Titan2D vents always decay linearly; set profile to linear-decay"
            )
        if not self.piles and all(f.start > 0 for f in self.flux_sources):
            raise ValueError(
                "The original Titan2D stops at once when nothing is released at 0 s; add a pile, start a vent at 0 s, or use engine titan2d-method"
            )
        if len(self.piles) > 1 and any(p.speed for p in self.piles):
            raise ValueError(
                "The original Titan2D loses initial speed when there are several piles; use one pile, or engine titan2d-method"
            )
        if not m.curvature:
            raise ValueError(
                "The original Titan2D always uses bed curvature; enable curvature"
            )

    @property
    def uses_titan2d_method(self) -> bool:
        """Whether the Python version of Titan2D's single-phase method runs this."""
        return (
            self.model == FlowModel.SINGLE_PHASE
            and self.numerics.engine == Engine.TITAN2D_METHOD
        )

    @property
    def anchor(self) -> tuple[float, float]:
        """Domain anchor ``(lon, lat)``: explicit centre, else the first source."""
        d = self.domain
        if d.center_lon is not None and d.center_lat is not None:
            return d.center_lon, d.center_lat
        src = self.piles[0] if self.piles else self.flux_sources[0]
        return src.lon, src.lat

    def grid_shape(self) -> tuple[int, int]:
        """Estimated ``(ny, nx)`` of the computational grid."""
        return self.domain.grid_shape(self.numerics.dx)

    def released_volume_m3(self) -> float:
        """Analytic released volume of all piles and sources [m³]."""
        return sum(s.volume_m3 for s in [*self.piles, *self.flux_sources])

    def solid_volume_m3(self) -> float:
        """Analytic solid volume of a two-phase release [m³]."""
        return sum(
            s.volume_m3 * (s.solid_fraction or 0)
            for s in [*self.piles, *self.flux_sources]
        )


class StoredNumerics(NumericsIn):
    """Numerics of a saved run, which may name an engine that has been removed."""

    engine: Engine | Literal["titan3d"] = Engine.TITAN2D_METHOD  # ty: ignore[incompatible-attribute-override]


class StoredScenario(ScenarioRequest):
    """Scenario of a saved run, for display.

    It was checked when it was submitted. Later versions may reject it, for example
    because its engine is gone, but its results must stay readable.
    """

    numerics: StoredNumerics = Field(default_factory=StoredNumerics)  # ty: ignore[incompatible-mutable-override]

    @model_validator(mode="after")
    def _check(self) -> "StoredScenario":
        return self
