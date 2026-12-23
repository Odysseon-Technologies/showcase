import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")


def database_url(*, migration: bool = False) -> str:
    url = (os.environ.get("MIGRATION_DATABASE_URL") if migration else None) or os.environ.get("DATABASE_URL", "")
    if not url or make_url(url).drivername != "postgresql+psycopg":
        raise RuntimeError("Set DATABASE_URL to a postgresql+psycopg URL")
    return url


def public_origins() -> list[str]:
    return list(filter(None, map(str.strip, os.getenv("PUBLIC_ORIGINS", "http://127.0.0.1:5173").split(","))))


def demo_enabled() -> bool:
    return os.getenv("NEXUS_DEMO") == "1"


def app_origin(variable: str) -> str | None:
    value = os.getenv(variable, "").strip().rstrip("/")
    try:
        parsed = urlsplit(value)
        is_loopback = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        parsed.port
    except ValueError:
        return None
    if (not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path or (parsed.scheme != "https" and (parsed.scheme != "http" or not is_loopback))):
        return None
    return value
