import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PRISM_", env_file=ROOT / ".env", extra="ignore")

    env: Literal["demo", "test", "production"] = "demo"
    database_url: str
    storage_dir: Path = Path(os.environ.get("PRISM_HOME", Path.home() / ".prism-dev")) / "storage"
    web_dist: Path = ROOT / "apps" / "web" / "dist"

    session_hours: int = 8
    secure_cookies: bool = False  # must be true behind HTTPS
    login_attempts: int = 8
    login_window_seconds: int = 300

    max_upload_bytes: int = 15 * 1024 * 1024
    max_pages: int = 20
    max_image_pixels: int = 40_000_000

    inspect_timeout_seconds: float = 20
    extract_timeout_seconds: float = 180
    child_memory_mb: int = 2048
    job_max_attempts: int = 3


@lru_cache
def settings() -> Settings:
    return Settings()
