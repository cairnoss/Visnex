"""Application settings for DeepStream Studio backend and orchestrator."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "DeepStream Studio"
    app_version: str = "0.1.0"
    engine_mode: Literal["deepstream", "simulation"] = "simulation"

    host: str = "0.0.0.0"
    port: int = 8080
    log_level: str = "INFO"

    data_dir: Path = Path("./data")
    database_url: str = "sqlite+aiosqlite:///./data/db/deepstream_studio.db"

    jwt_secret: str = "change-this-jwt-secret-in-production-min-32-chars"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 720
    encryption_key: str = ""
    internal_worker_token: str = "ds-internal-worker-secret"

    default_admin_user: str = "admin"
    default_admin_password: str = "changeme123"

    max_upload_mb: int = 512
    event_retention_days: int = 30
    snapshot_retention_days: int = 14

    worker_heartbeat_interval_sec: float = 3.0
    worker_heartbeat_timeout_sec: float = 15.0
    worker_base_port: int = 9100

    webrtc_whep_base_url: str = "http://localhost:8889"

    @property
    def db_dir(self) -> Path:
        return self.data_dir / "db"

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def engines_dir(self) -> Path:
        return self.data_dir / "engines"

    @property
    def plugins_dir(self) -> Path:
        return self.data_dir / "plugins"

    @property
    def native_plugins_dir(self) -> Path:
        return self.data_dir / "plugins" / "native"

    @property
    def configs_dir(self) -> Path:
        return self.data_dir / "configs"

    @property
    def snapshots_dir(self) -> Path:
        return self.data_dir / "snapshots"

    @property
    def recordings_dir(self) -> Path:
        return self.data_dir / "recordings"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def ensure_directories(self) -> None:
        for p in (
            self.data_dir,
            self.db_dir,
            self.models_dir,
            self.engines_dir,
            self.plugins_dir,
            self.native_plugins_dir,
            self.configs_dir,
            self.snapshots_dir,
            self.recordings_dir,
            self.logs_dir,
        ):
            p.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
