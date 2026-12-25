"""Application settings, read from ``TITAN3D_*`` environment variables or ``.env``."""

import os
from typing import Any, Literal
from pathlib import Path
from functools import lru_cache

from pydantic import Field, BaseModel, SecretStr, AliasChoices, model_validator
from pydantic_settings import (
    BaseSettings,
    SettingsConfigDict,
    PydanticBaseSettingsSource,
)


_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_REPO_ROOT = _BACKEND_ROOT.parent
# Web UI and .env template inside the published package (see packaging.py).
BUNDLE = Path(__file__).resolve().parent / "_bundle"
# False when titan3d is installed from a wheel.
IS_CHECKOUT = (_BACKEND_ROOT / "pyproject.toml").is_file()
COMMAND = "uv run titan3d" if IS_CHECKOUT else "titan3d"


def project_root() -> Path:
    """Folder holding ``.env`` and ``output/``.

    ``TITAN3D_HOME`` (or ``titan3d --home``) if set, else the repository in a
    checkout, else the current directory.
    """
    if home := os.environ.get("TITAN3D_HOME"):
        return Path(home).resolve()
    return _REPO_ROOT if IS_CHECKOUT else Path.cwd()


def env_template() -> Path:
    """The ``.env.example`` that ``titan3d env init`` copies."""
    return _REPO_ROOT / ".env.example" if IS_CHECKOUT else BUNDLE / "env.example"


def _env_files() -> tuple[Path, ...]:
    root = project_root()
    if root == _REPO_ROOT:
        return (_BACKEND_ROOT / ".env", root / ".env")
    return (root / ".env",)


def _frontend_dist() -> Path:
    return _REPO_ROOT / "frontend" / "dist" if IS_CHECKOUT else BUNDLE / "web"


class MySQLConfig(BaseModel):
    """Validated connection parameters, used only in MySQL mode."""

    host: str = Field(min_length=1)
    port: int = Field(ge=1, le=65535)
    database: str = Field(min_length=1)
    username: str = Field(min_length=1)
    password: SecretStr
    model_config = {"hide_input_in_errors": True}


def _legacy_source(source: PydanticBaseSettingsSource) -> dict:
    values = source()
    variables = getattr(source, "env_vars", {})
    if "titan3d_output_dir" not in variables and variables.get("titan3d_data_dir"):
        values["TITAN3D_OUTPUT_DIR"] = Path(variables["titan3d_data_dir"]).resolve()
    return values


class Settings(BaseSettings):
    """Runtime configuration for the API, worker and CLI."""

    model_config = SettingsConfigDict(
        env_prefix="TITAN3D_",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
        hide_input_in_errors=True,
    )

    app_env: Literal["local", "staging", "production"] = Field(
        "local", validation_alias="APP_ENV"
    )
    app_debug: bool = Field(True, validation_alias="APP_DEBUG")
    db_connection: Literal["sqlite", "mysql"] = Field(
        "sqlite", validation_alias="DB_CONNECTION"
    )
    db_host: str = Field("127.0.0.1", validation_alias="DB_HOST")
    db_port: str | int = Field(3306, validation_alias="DB_PORT")
    db_database: str = Field("", validation_alias="DB_DATABASE")
    db_username: str = Field("", validation_alias="DB_USERNAME")
    db_password: SecretStr | None = Field(None, validation_alias="DB_PASSWORD")

    output_dir: Path = Field(
        default_factory=lambda: project_root() / "output",
        validation_alias=AliasChoices(
            "TITAN3D_OUTPUT_DIR", "TITAN3D_DATA_DIR", "data_dir"
        ),
        description="Root for the SQLite DB, uploaded DEMs, run artifacts and logs.",
    )
    max_concurrent_runs: int = Field(default=1, ge=1)
    max_cells: int = Field(
        default=5_000_000, ge=1, description="Largest grid the API accepts."
    )
    max_lahar_cells: int = Field(
        default=25_000_000, ge=1, description="Largest lahar grid the API accepts."
    )
    max_run_hours: float = Field(
        default=6, ge=0, description="Time limit of a run in the queue; 0 for none."
    )
    max_upload_file_mb: int = Field(default=1024, ge=1)
    max_upload_files: int = Field(default=64, ge=1)
    trusted_hosts: list[str] = Field(
        default_factory=lambda: ["*"], validation_alias="APP_TRUSTED_HOSTS"
    )
    app_cors_origin: list[str] = Field(
        default_factory=lambda: ["*"], validation_alias="APP_CORS_ORIGIN"
    )
    frontend_dist: Path = Field(
        default_factory=_frontend_dist,
        description="Built frontend served at '/' by FastAPI (skipped if missing).",
    )
    api_auth: Literal["none", "token"] | None = Field(
        default=None,
        description="Whether requests need a token (default: yes unless APP_ENV=local).",
    )
    basic_auth_user: str | None = Field(
        default=None,
        description="Enable HTTP basic auth when user and password are set.",
    )
    basic_auth_password: str | None = None
    log_level: str = "INFO"
    host: str = "127.0.0.1"
    port: int = 8000
    native_titan2d_toolchain: Path | None = None
    native_titan2d_image: str = (
        # Ubuntu 18.04. Without the tag: Docker sometimes fails to find an installed
        # image by tag and digest together.
        "ubuntu@sha256:152dc042452c496007f07ca9127571cb9c29697f42acbfad72324b2bb2e43c98"
    )
    native_titan2d_threads: int = Field(4, ge=1, le=64)

    def __init__(self, **values: Any) -> None:
        # Looked up here, not at import: ``--home`` is parsed after this module loads.
        values.setdefault("_env_file", _env_files())
        super().__init__(**values)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls,
        init_settings,
        env_settings,
        dotenv_settings,
        file_secret_settings,
    ):
        return (
            init_settings,
            lambda: _legacy_source(env_settings),
            lambda: _legacy_source(dotenv_settings),
            file_secret_settings,
        )

    @model_validator(mode="after")
    def validate_config(self) -> "Settings":
        self.output_dir = (project_root() / self.output_dir).resolve()
        if self.db_connection == "mysql":
            _ = self.mysql_config
        return self

    @property
    def mysql_config(self) -> MySQLConfig:
        """Validate MySQL fields without requiring them in SQLite mode."""
        if self.db_password is None:
            raise ValueError("DB_PASSWORD must be set when DB_CONNECTION=mysql")
        return MySQLConfig.model_validate(
            {
                "host": self.db_host,
                "port": self.db_port,
                "database": self.db_database,
                "username": self.db_username,
                "password": self.db_password,
            }
        )

    @property
    def data_dir(self) -> Path:
        """Compatibility alias for older callers."""
        return self.output_dir

    @property
    def db_path(self) -> Path:
        """Path of the SQLite database file."""
        return self.output_dir / "titan3d.db"

    @property
    def dems_dir(self) -> Path:
        """Directory holding one sub-directory per registered DEM."""
        return self.output_dir / "dems"

    @property
    def runs_dir(self) -> Path:
        """Directory holding one sub-directory of artifacts per simulation."""
        return self.output_dir / "runs"

    @property
    def logs_dir(self) -> Path:
        """Directory for rotating log files."""
        return self.output_dir / "logs"

    @property
    def backups_dir(self) -> Path:
        return self.output_dir / "backups"

    @property
    def titan2d_toolchain(self) -> Path:
        """Original Titan2D installation (default: ``titan2d-toolchain`` in output)."""
        configured = self.native_titan2d_toolchain
        if configured is None:
            return self.output_dir / "titan2d-toolchain"
        return (project_root() / configured).resolve()

    @property
    def legacy_data_root(self) -> Path | None:
        if not IS_CHECKOUT or self.output_dir != _REPO_ROOT / "output":
            return None
        if self.db_path.exists():
            return None
        for root in (_REPO_ROOT / "data", _BACKEND_ROOT / "data"):
            if (root / "titan3d.db").is_file():
                return root
        return None

    def store_path(self, path: Path) -> str:
        """Persist managed files relative to output; preserve external paths."""
        path = path.resolve()
        if path.is_relative_to(self.output_dir):
            return path.relative_to(self.output_dir).as_posix()
        return str(path)

    def resolve_path(self, path: str) -> Path:
        """Resolve a stored DEM path against the configured output directory."""
        value = Path(path)
        if value.is_absolute():
            return value
        resolved = (self.output_dir / value).resolve()
        if not resolved.is_relative_to(self.output_dir):
            raise ValueError("Relative DEM path escapes the output directory.")
        return resolved

    @property
    def basic_auth_enabled(self) -> bool:
        """Whether HTTP basic auth protects the API and UI."""
        return bool(self.basic_auth_user and self.basic_auth_password)

    @property
    def token_auth_enabled(self) -> bool:
        """Whether requests need a token, or the basic auth password if one is set."""
        if self.api_auth is None:
            return self.app_env != "local"
        return self.api_auth == "token"

    def ensure_dirs(self) -> None:
        """Create the data directories if they do not exist."""
        for d in (
            self.output_dir,
            self.dems_dir,
            self.runs_dir,
            self.logs_dir,
            self.backups_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    return Settings()


class FileSettings(Settings):
    """Load named transfer configurations independently of process environment."""

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return init_settings, dotenv_settings
