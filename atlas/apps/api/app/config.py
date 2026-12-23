from __future__ import annotations

from urllib.parse import unquote, urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-secret-do-not-use-in-production"  # noqa: S105  refused outside dev and test
DEV_DB_PASSWORDS = ("", "atlas", "atlas-app-dev")


def _password(url: str) -> str:
    return unquote(urlsplit(url).password or "")


class Settings(BaseSettings):
    env: str = Field(default="dev", validation_alias="ATLAS_ENV")
    database_url: str = "postgresql+psycopg://atlas:atlas@localhost:5433/atlas"
    owner_database_url: str = ""  # for migrations and scripts; empty means database_url. Do not give it to the API.
    session_secret: str = DEV_SECRET
    data_key: str = DEV_SECRET  # encrypts the two-step secrets in the database
    requests_per_minute: int = 600  # per network address; 0 turns the limit off
    metrics_token: str = ""  # empty: /api/v1/metrics does not exist
    web_dir: str = ""  # folder of the built web app; empty when Vite serves it

    model_config = SettingsConfigDict(env_prefix="ATLAS_", env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @model_validator(mode="after")
    def require_real_secret_outside_dev(self) -> Settings:
        """A model validator, because field validators are skipped for defaults, which is the case to catch."""
        if not self.session_secret:
            raise ValueError("ATLAS_SESSION_SECRET must not be empty")
        if self.env not in ("dev", "test") and (self.session_secret == DEV_SECRET or len(self.session_secret) < 32):
            raise ValueError("ATLAS_SESSION_SECRET must be set to a random value of at least 32 characters outside dev/test")
        if self.env not in ("dev", "test") and (self.data_key == DEV_SECRET or len(self.data_key) < 32):
            raise ValueError("ATLAS_DATA_KEY must be set to a random value of at least 32 characters outside dev/test")
        if self.env not in ("dev", "test") and self.data_key == self.session_secret:
            raise ValueError("ATLAS_DATA_KEY and ATLAS_SESSION_SECRET must differ")
        if self.metrics_token and len(self.metrics_token) < 32:
            raise ValueError("ATLAS_METRICS_TOKEN must have at least 32 characters")
        if self.env not in ("dev", "test") and _password(self.database_url) in DEV_DB_PASSWORDS:
            raise ValueError("ATLAS_DATABASE_URL still has a development password")
        return self

    @property
    def owner_url(self) -> str:
        return self.owner_database_url or self.database_url

    @property
    def relaxed(self) -> bool:
        """True on a developer's computer: plain HTTP cookies and the interactive API reference are allowed."""
        return self.env in ("dev", "test")


settings = Settings()
