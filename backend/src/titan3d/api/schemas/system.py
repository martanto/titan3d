"""System health response models."""

from typing import Literal

from pydantic import Field, BaseModel

from titan3d.api.schemas.scenario import Engine


Health = Literal["normal", "warning", "critical"]


class Thresholds(BaseModel):
    """Usage fractions at which a resource turns warning / critical."""

    warning: float
    critical: float


class ResourceOut(BaseModel):
    """One server resource (disk, memory, CPU)."""

    key: Literal["disk", "memory", "cpu"]
    label: str
    detail: str = Field(description="What is measured, e.g. the partition path")
    fraction: float = Field(description="Used fraction (0–1)")
    used: str
    capacity: str
    free: str
    status: Health
    thresholds: Thresholds


class ServiceItem(BaseModel):
    """A labelled value shown in a service's details."""

    label: str
    value: str


class ServiceOut(BaseModel):
    """An application service and its health."""

    key: str
    name: str
    version: str | None = None
    status: Health
    response_ms: float | None = Field(None, description="Time of one light probe")
    details: list[ServiceItem] = Field(default_factory=list)
    note: str | None = None


class RequirementOut(BaseModel):
    """Something the original Titan2D engine needs."""

    key: Literal["docker", "engine", "image", "toolchain"]
    name: str
    ok: bool | None = Field(description="null: not checked, Docker does not answer")
    detail: str
    fix: str | None = Field(None, description="What to do when it is missing")


class StorageItem(BaseModel):
    """A category of data on disk."""

    key: str
    label: str
    description: str
    files: int
    bytes: int
    size: str
    regenerable: bool = Field(description="Can be deleted and rebuilt on demand")


class SystemOut(BaseModel):
    """System health snapshot."""

    condition: Health
    measured_at: str = Field(description="ISO-8601 UTC time of the reading")
    cache_seconds: int = Field(description="Readings are reused for this long")
    host: str
    os: str
    environment: str = Field(
        description="How the app is served (production build or API only)"
    )
    python: str
    titan3d: str
    commit: str
    output_dir: str
    data_dir: str = Field(description="Compatibility alias for output_dir")
    app_env: Literal["local", "staging", "production"]
    app_debug: bool
    server_uptime_s: float
    app_uptime_s: float
    resources: list[ResourceOut]
    services: list[ServiceOut]
    titan2d: list[RequirementOut] = Field(
        description="Checklist of the optional original Titan2D engine"
    )
    storage: list[StorageItem]
    notes: list[str]


class CacheClearOut(BaseModel):
    """Result of clearing regenerable caches."""

    files: int
    bytes: int
    size: str


class QueueOut(BaseModel):
    """Current simulation queue and worker capacity."""

    status: Health
    queued: int
    running: int
    completed: int
    failed: int
    cancelled: int
    interrupted: int
    failed_or_interrupted_24h: int
    worker_slots: int
    active_workers: int
    available_slots: int
    dispatcher_ready: bool


class CpuOut(BaseModel):
    """Values allowed for ``numerics.n_jobs``."""

    total: int = Field(description="CPUs of the server")
    limit: int = Field(description="Most CPUs one run may use")
    default: int = Field(
        description="CPUs of a run that does not choose, in the Titan3D engine"
    )


class EngineOut(BaseModel):
    """A solver engine and whether it can run now."""

    key: Engine = Field(description="Value for `numerics.engine`")
    name: str
    available: bool
    reason: str | None = Field(None, description="What is missing when unavailable")


class LimitsOut(BaseModel):
    """Largest run this server accepts."""

    max_cells: int = Field(description="Grid cells; larger grids are refused")
    max_lahar_cells: int = Field(description="Grid cells of a lahar run")
    max_run_hours: float = Field(
        description="A run is stopped as failed after this time [h]; 0 means no limit"
    )


class CapabilitiesOut(BaseModel):
    """What this server can run now."""

    cpu: CpuOut
    engines: list[EngineOut]
    limits: LimitsOut
