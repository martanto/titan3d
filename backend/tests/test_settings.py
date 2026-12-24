"""Storage defaults and explicit overrides."""

from pathlib import Path

from titan3d.config import Settings


def test_default_storage_is_project_root(monkeypatch) -> None:
    monkeypatch.delenv("TITAN3D_HOME", raising=False)
    monkeypatch.delenv("TITAN3D_DATA_DIR", raising=False)
    monkeypatch.delenv("TITAN3D_OUTPUT_DIR", raising=False)
    settings = Settings(_env_file=None)
    root = Path(__file__).resolve().parents[2] / "output"
    assert settings.data_dir == root
    assert settings.db_path == root / "titan3d.db"
    assert settings.dems_dir == root / "dems"
    assert settings.runs_dir == root / "runs"
    assert settings.logs_dir == root / "logs"
    assert settings.output_dir == root
    assert settings.backups_dir == root / "backups"


def test_storage_environment_override(monkeypatch, out_path) -> None:
    custom = out_path("custom-data")
    monkeypatch.setenv("TITAN3D_DATA_DIR", str(custom))
    settings = Settings(_env_file=None)
    settings.ensure_dirs()
    assert settings.data_dir == custom
    assert settings.db_path == custom / "titan3d.db"
    assert all(
        p.is_dir() for p in (settings.dems_dir, settings.runs_dir, settings.logs_dir)
    )


def test_application_access_settings(monkeypatch):
    monkeypatch.delenv("APP_TRUSTED_HOSTS", raising=False)
    monkeypatch.delenv("APP_CORS_ORIGIN", raising=False)
    monkeypatch.setenv("TITAN3D_CORS_ORIGINS", '["https://retired.example.org"]')
    default = Settings(_env_file=None)
    assert default.trusted_hosts == default.app_cors_origin == ["*"]
    monkeypatch.setenv("APP_TRUSTED_HOSTS", '["api.example.org","127.0.0.1"]')
    monkeypatch.setenv("APP_CORS_ORIGIN", '["https://dashboard.example.org"]')
    configured = Settings(_env_file=None)
    assert configured.trusted_hosts == ["api.example.org", "127.0.0.1"]
    assert configured.app_cors_origin == ["https://dashboard.example.org"]
