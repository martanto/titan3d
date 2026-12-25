"""Lahar request schema: the single source of truth for lahar zones.

A lahar needs only a DEM. It has no solver settings and no simulated time: LaharZ gives
the area that a volume covers, not its depth, speed or arrival time.
"""

from typing import Literal, Annotated

from pydantic import Field, model_validator

from titan3d.laharz.zones import COEFFICIENTS, Diagonal, FlowType
from titan3d.laharz.hydrology import FlowDirections
from titan3d.api.schemas.scenario import Lat, Lon, PointIn, DomainIn, _Model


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


class LaharRequest(_Model):
    """A complete configuration of lahar zones."""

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
    points: list[PointIn] = Field(
        default_factory=list,
        max_length=50,
        description="Starting points; they replace those of the energy cone",
    )
    snap_distance_m: float = Field(
        100.0,
        ge=0,
        le=5000,
        description="Move each point of points to the nearest stream within this distance [m]",
    )
    volumes_m3: list[Volume] = Field(
        default_factory=lambda: [1e5, 1e6, 1e7],
        min_length=1,
        max_length=6,
        description="Volumes that every starting point releases [m³]",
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

    @model_validator(mode="after")
    def _check(self) -> "LaharRequest":
        if self.energy_cone is None and not self.points:
            raise ValueError("Set energy_cone, or add at least one starting point")
        if len({p.name for p in self.points}) != len(self.points):
            raise ValueError("Give each starting point its own name")
        if len(set(self.volumes_m3)) != len(self.volumes_m3):
            raise ValueError("Each volume may occur only once in volumes_m3")
        custom = self.flow_type == "custom"
        if (self.c1 is not None, self.c2 is not None) != (custom, custom):
            raise ValueError("Set both c1 and c2 with flow_type custom, and only then")
        d = self.domain
        if (d.center_lon is None) != (d.center_lat is None):
            raise ValueError(
                "set both domain.center_lon and domain.center_lat, or neither"
            )
        return self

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
