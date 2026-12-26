"""Runtime settings loaded from the process environment."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_SONARR_URL = "http://sonarr:8989/sonarr"
DEFAULT_RADARR_URL = "http://radarr:7878/radarr"
CONFIG_DIR = Path("/config")
DATA_ROOT = Path("/data")


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


@dataclass(frozen=True)
class Settings:
    config_dir: Path
    data_root: Path
    sonarr_url: str
    sonarr_api_key: str
    radarr_url: str
    radarr_api_key: str
    jev_api_key: str
    host: str
    port: int
    scheduler_enabled: bool
    tz: str

    @property
    def db_path(self) -> Path:
        return self.config_dir / "jevarroperator.db"


def load_settings() -> Settings:
    sonarr_url = _env("SONARR_URL", DEFAULT_SONARR_URL).rstrip("/")
    radarr_url = _env("RADARR_URL", DEFAULT_RADARR_URL).rstrip("/")
    return Settings(
        config_dir=CONFIG_DIR,
        data_root=DATA_ROOT,
        sonarr_url=sonarr_url,
        sonarr_api_key=_env("SONARR_API_KEY"),
        radarr_url=radarr_url.rstrip("/"),
        radarr_api_key=_env("RADARR_API_KEY"),
        jev_api_key=_env("JEV_API_KEY"),
        host=_env("HOST", "0.0.0.0"),
        port=int(_env("PORT", "8787") or "8787"),
        scheduler_enabled=_env("SCHEDULER_ENABLED", "0") in {"1", "true", "yes"},
        tz=_env("TZ", "America/Toronto"),
    )
