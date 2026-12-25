"""Lahar request schema: the single source of truth for lahar zones.

A lahar needs only a DEM. It has no solver settings and no simulated time: LaharZ gives
the area that a volume covers, not its depth, speed or arrival time.
"""

from typing import Any, Self, Literal, Annotated

from pydantic import Field, BaseModel, model_validator

from titan3d.laharz.zones import COEFFICIENTS, Diagonal, FlowType
from titan3d.laharz.hydrology import FlowDirections
from titan3d.core.lahar_points import MAX_POINTS
from titan3d.laharz.uncertainty import SCATTER
from titan3d.api.schemas.scenario import Lat, Lon, PointIn, DomainIn, _Model
from titan3d.api.schemas.simulation import GridOut, JobStatus, ImportErrorItem


Volume = Annotated[float, Field(gt=0, le=1e10, description="Lahar volume [m³]")]


class EnergyConeIn(_Model):
    """Cone from the summit; lahars start where streams leave it."""

    lon: Lon
    lat: Lat
    search_radius_m: float = Field(
        0.0,
        ge=0,
        le=5000,
        description="Move the apex to the highest ground within this distance north, south, east and west [m]; 0 keeps it in place",
    )
    extra_height_m: float = Field(
        0.0, ge=0, le=5000, description="Height of the cone above the apex [m]"
    )
    hl: float = Field(
        0.2,
        gt=0,
        le=2,
        description="Slope of the cone, H/L: a smaller value gives a wider cone",
    )


Fraction = Annotated[
    float,
    Field(gt=0, le=1, description="Share of the deposit that a lahar takes along"),
]


class DepositIn(_Model):
    """Deposit of a Titan3D run that feeds the lahars.

    Lahars start where streams leave the flow for the last time.
    """

    simulation_id: str = Field(
        min_length=1,
        max_length=64,
        description="Completed Titan3D run; its DEM can be another one",
    )
    fractions: list[Fraction] = Field(
        default_factory=lambda: [0.1, 0.25, 0.5],
        min_length=1,
        max_length=6,
        description="Shares of the deposit upstream that become a lahar. The defaults are examples, not measured values",
    )
    bulking_factor: float = Field(
        1.0,
        ge=1,
        le=10,
        description="Lahar volume divided by the volume of deposit in it: water and eroded ground make it larger",
    )
    min_volume_m3: float = Field(
        10_000.0,
        ge=0,
        le=1e10,
        description="Leave out lahars smaller than this [m³]",
    )
    add_deposit_to_terrain: bool = Field(
        False,
        description="Lay the deposit on the DEM before the search for streams, which it can then block or turn",
    )


Factor = Annotated[float, Field(ge=1, le=10)]


class UncertaintyIn(_Model):
    """Chance that a lahar covers a place, from the scatter of observed flows.

    It covers the scatter of the two LaharZ equations only: not the volume, the terrain
    or how likely a lahar is.
    """

    samples: int = Field(
        200,
        ge=50,
        le=1000,
        description="Lahars that run for each point and volume; more give a smoother map",
    )
    section_factor: Factor | None = Field(
        None,
        description="Factor of error of the cross-section, for one standard deviation; null: the published one of flow_type lahar (2.2) or debris (2.8)",
    )
    area_factor: Factor | None = Field(
        None,
        description="Factor of error of the covered area, for one standard deviation; null: the published one of flow_type lahar (1.9) or debris (2.1)",
    )

    @model_validator(mode="after")
    def _check(self) -> Self:
        if (self.section_factor is None) != (self.area_factor is None):
            raise ValueError("Set both section_factor and area_factor, or neither")
        return self

    @property
    def factors(self) -> tuple[float, float] | None:
        """The user's factors of error of c1 and c2."""
        if self.section_factor is None or self.area_factor is None:
            return None
        return self.section_factor, self.area_factor


class LaharPreviewRequest(_Model):
    """Settings of lahar zones. A preview shows the streams before any point is set."""

    schema_version: Literal[1] = 1
    name: str = Field("Lahar", min_length=1, max_length=120)
    dem_id: str = Field(min_length=1, max_length=64)
    domain: DomainIn = Field(default_factory=DomainIn)
    dx: float | None = Field(
        None,
        ge=2.5,
        le=500,
        description="Grid spacing [m]; null: the resolution of the DEM. Coarser cells lose channels",
    )
    energy_cone: EnergyConeIn | None = Field(
        None,
        description="Finds the starting points, unless points gives them",
    )
    source: DepositIn | None = Field(
        None,
        description="Start from the deposit of a Titan3D run, instead of energy_cone, points and volumes_m3; needs domain.center_lon and domain.center_lat",
    )
    points: list[PointIn] = Field(
        default_factory=list,
        max_length=MAX_POINTS,
        description="Starting points; they replace those of the energy cone",
    )
    snap_distance_m: float = Field(
        100.0,
        ge=0,
        le=5000,
        description="Move each point of points to the nearest stream within this distance [m]",
    )
    volumes_m3: list[Volume] = Field(
        default_factory=lambda data: [] if data.get("source") else [1e5, 1e6, 1e7],
        max_length=6,
        description="Volumes that every starting point releases [m³]: 100,000, 1 million and 10 million by default; empty with source",
    )
    flow_type: FlowType | Literal["custom"] = Field(
        "lahar",
        description="Sets c1 and c2: lahar 0.05 and 200, debris 0.1 and 20, pyroclastic 0.05 and 35; custom needs both",
    )
    c1: float | None = Field(
        None,
        gt=0,
        le=10,
        description="Custom flow type: cross-section area divided by V^(2/3)",
    )
    c2: float | None = Field(
        None,
        gt=0,
        le=10_000,
        description="Custom flow type: planimetric area divided by V^(2/3)",
    )
    diagonal: Diagonal = Field(
        "corrected",
        description="Cross-sections of diagonal channels. corrected: across the valley, with true cell widths; laharz: as in LaharZ 2.1.4",
    )
    flow_directions: FlowDirections = Field(
        "laharz",
        description="laharz: water runs to the lowest neighbour, as in LaharZ 2.1.4; steepest: down the steepest slope",
    )
    stream_threshold: int = Field(
        1000,
        ge=1,
        le=10_000_000,
        description="A stream has more cells than this upstream",
    )
    sea_level_m: float = Field(
        0.0,
        ge=-500,
        le=9000,
        description="Ground at or below this height is sea, where lahars stop [m]",
    )
    level_step_m: float = Field(
        1.0,
        ge=0.01,
        le=100,
        description="Step in which the level rises while a cross-section fills [m]",
    )
    uncertainty: UncertaintyIn | None = Field(
        None,
        description="Also map the chance that a lahar of each volume covers a place; a preview ignores it",
    )

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.source is not None:
            if self.energy_cone or self.points or self.volumes_m3:
                raise ValueError(
                    "source sets the starting points and volumes: leave out "
                    "energy_cone, points and volumes_m3"
                )
            if not self._centred:
                raise ValueError(
                    "With source, set domain.center_lon and domain.center_lat"
                )
            if len(set(self.source.fractions)) != len(self.source.fractions):
                raise ValueError("Each fraction may occur only once in fractions")
        elif not self.volumes_m3:
            raise ValueError("volumes_m3 needs at least 1 volume")
        elif self.energy_cone is None and not self.points and not self._centred:
            raise ValueError(
                "Set energy_cone, or add at least one starting point; a preview also "
                "accepts domain.center_lon and domain.center_lat"
            )
        if len({p.name for p in self.points}) != len(self.points):
            raise ValueError("Give each starting point its own name")
        if len(set(self.volumes_m3)) != len(self.volumes_m3):
            raise ValueError("Each volume may occur only once in volumes_m3")
        custom = self.flow_type == "custom"
        if (self.c1 is not None, self.c2 is not None) != (custom, custom):
            raise ValueError("Set both c1 and c2 with flow_type custom, and only then")
        u = self.uncertainty
        if u is not None and u.factors is None and self.flow_type not in SCATTER:
            raise ValueError(
                f"No scatter is published for flow_type {self.flow_type}: set "
                "section_factor and area_factor in uncertainty, or leave it out"
            )
        d = self.domain
        if (d.center_lon is None) != (d.center_lat is None):
            raise ValueError(
                "set both domain.center_lon and domain.center_lat, or neither"
            )
        return self

    @property
    def _centred(self) -> bool:
        return self.domain.center_lon is not None and self.domain.center_lat is not None

    @property
    def coefficients(self) -> tuple[float, float]:
        """c1 (cross-section) and c2 (planimetric area)."""
        if self.c1 is not None and self.c2 is not None:
            return self.c1, self.c2
        assert self.flow_type != "custom"
        return COEFFICIENTS[self.flow_type]

    @property
    def anchor(self) -> tuple[float, float]:
        """Domain anchor ``(lon, lat)``: its centre, else the apex or first point."""
        d = self.domain
        if d.center_lon is not None and d.center_lat is not None:
            return d.center_lon, d.center_lat
        at = self.energy_cone or self.points[0]
        return at.lon, at.lat


class LaharRequest(LaharPreviewRequest):
    """A complete configuration of lahar zones."""

    @model_validator(mode="after")
    def _check_start(self) -> Self:
        if self.source is None and self.energy_cone is None and not self.points:
            raise ValueError(
                "Set energy_cone or source, or add at least one starting point"
            )
        return self


class PointLayerOut(BaseModel):
    """A point layer of a GeoPackage."""

    name: str
    features: int


class LaharPointsOut(BaseModel):
    """Starting points of a file, or what is needed to read them."""

    points: list[PointIn] = Field(
        description="Points in longitude and latitude, each with its own name; empty when needs is set"
    )
    needs: Literal["layer", "epsg"] | None = Field(
        description="Send the file again with this parameter; null when the points are complete"
    )
    layer: str | None = Field(description="Layer that was read; null without layers")
    layers: list[PointLayerOut] = Field(description="Point layers of a GeoPackage")
    skipped: int = Field(description="Features without a point, such as lines")


class SectionLevelOut(BaseModel):
    """How far one lahar fills a line across its channel."""

    volume_m3: float
    fraction: float | None = Field(description="Share of the deposit, or null")
    status: Literal["filled", "edge", "area", "before"] = Field(
        description="filled: up to its limit; edge: the terrain ended first; area: the lahar had covered all its area; before: it ended upstream, so the numbers are null"
    )
    level_m: float | None = Field(
        description="Height of the level [m a.s.l.]; not a forecast of the flow depth"
    )
    from_m: float | None = Field(description="Left end of the filled ground [m]")
    to_m: float | None = Field(description="Right end of the filled ground [m]")
    width_m: float | None
    area_m2: float | None = Field(description="Cross-section up to the level")
    limit_m2: float = Field(description="c1 V^(2/3), at which the level stops rising")


class SectionLineOut(BaseModel):
    """Ground along one of the lines that LaharZ fills, and the levels on it."""

    name: Literal[
        "north-south", "west-east", "southwest-northeast", "northwest-southeast"
    ] = Field(description="From the left to the right end")
    across: bool = Field(description="Whether it lies across the channel")
    spacing_m: float = Field(description="Distance between two values")
    ends: list[list[float]] = Field(description="[x, y] of both ends [m]")
    distance_m: list[float] = Field(
        description="From the channel, negative to the left"
    )
    elevation_m: list[float | None] = Field(description="Ground; null in a gap")
    levels: list[SectionLevelOut] = Field(description="Smallest volume first")


class LaharSectionOut(BaseModel):
    """Cross-sections of the valley at one cell of a lahar's channel."""

    point: str = Field(description="Starting point of the lahars")
    points: list[str] = Field(description="All starting points whose lahars pass here")
    distance_km: float = Field(description="Distance along the channel from point")
    length_km: float = Field(description="Channel length of the longest lahar")
    lon: float
    lat: float
    x: float = Field(description="Place in the CRS of the grid [m]")
    y: float
    elevation_m: float = Field(description="Ground in the channel")
    moved_m: float | None = Field(
        description="Distance from the place that the request gave, or null"
    )
    lines: list[SectionLineOut] = Field(
        description="The line across comes first, if LaharZ fills it"
    )
    note: str


class LaharImportOut(BaseModel):
    """Result of importing the settings of a lahar."""

    ok: bool
    lahar: LaharRequest | None = None
    errors: list[ImportErrorItem] = Field(default_factory=list)


class LaharProgressOut(BaseModel):
    """Live progress of a lahar run."""

    fraction: float = Field(description="Finished share of the work, 0 to 1")
    elapsed_s: float = Field(description="Calculation time so far [s]")
    eta_s: float | None = Field(description="Rough remaining time [s], or null")


class _LaharJob(BaseModel):
    id: str
    name: str
    dem_id: str
    status: JobStatus
    progress: LaharProgressOut
    parent_job_id: str | None = Field(None, description="The run this one repeats")
    external_ref: str | None = Field(
        None, description="The client's own ID, given when the lahar was submitted"
    )
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None
    cancel_requested: bool = False


class LaharOut(_LaharJob):
    """A lahar run."""

    request: LaharRequest = Field(description="The settings, with all defaults")
    provenance: dict[str, Any] | None = Field(
        None, description="Versions and DEM checksum; null until the run starts"
    )
    grid: GridOut | None = Field(None, description="Null until the run starts")
    artifacts: list[str] = Field(
        default_factory=list, description="Downloadable artifact names"
    )


class LaharSummary(_LaharJob):
    """A lahar run in the list; get the run itself for its settings and files."""

    flow_type: str | None = Field(description="Flow type; null when unreadable")
    volumes_m3: list[float] | None = Field(
        description="Volumes; null when unreadable, empty when a deposit sets them"
    )
    fractions: list[float] | None = Field(
        description="Shares of the deposit; null without a Titan3D run"
    )
    simulation_id: str | None = Field(
        description="Titan3D run whose deposit feeds the lahars, or null"
    )
    dx: float | None = Field(description="Grid spacing [m]; null until the run starts")
    grid_shape: tuple[int, int] | None = Field(
        description="Rows and columns; null until the run starts"
    )


class LaharPage(BaseModel):
    """One page of the list of lahars, newest first."""

    items: list[LaharSummary]
    total: int = Field(description="Lahars that match the filter, on all pages")
    limit: int
    offset: int


class LaharCreated(BaseModel):
    """Response to a submitted lahar."""

    id: str
    status: JobStatus
    dx: float = Field(description="Grid spacing [m]")
    grid_shape: tuple[int, int] = Field(description="Rows and columns")
    estimated_cells: int
