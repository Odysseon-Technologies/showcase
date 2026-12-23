"""ATLAS developer commands, the same on Windows, Linux and macOS.

    uv run scripts/atlas.py <command>

bootstrap   install the locked API and web dependencies
db          start PostgreSQL in Docker and wait until it is ready
migrate     bring the database schema up to date
seed        generate the synthetic data and load both demo workspaces (safe to repeat)
users       create the demo users; asks for a password without showing it
dev         run the API (port 8000) and the web app (port 5173); Ctrl+C stops both
test        run the API tests, the web build and the web tests
evaluate    measure the forecast models on held-out data
reset-demo  drop and recreate every table; only for ATLAS_ENV=demo or test on this computer
"""

from __future__ import annotations

import getpass
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "apps" / "api"
WEB = ROOT / "apps" / "web"
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def tool(name: str) -> str:
    path = shutil.which(name)  # finds npm.cmd on Windows, which a bare "npm" does not
    if path is None:
        sys.exit(f"'{name}' is not installed or not on PATH.")
    return path


def run(folder: Path, *command: str, env: dict[str, str] | None = None) -> None:
    code = subprocess.run([tool(command[0]), *command[1:]], cwd=folder, env={**os.environ, **(env or {})}).returncode
    if code:
        sys.exit(code)


def bootstrap() -> None:
    run(API, "uv", "sync", "--locked")
    run(WEB, "npm", "ci")


def db() -> None:
    run(ROOT, "docker", "compose", "up", "-d", "--wait", "db")


def migrate() -> None:
    run(API, "uv", "run", "alembic", "upgrade", "head")


def seed() -> None:
    run(API, "uv", "run", "python", "scripts/generate_synthetic.py")
    run(API, "uv", "run", "python", "scripts/seed_db.py")


def users() -> None:
    password = getpass.getpass("Password for the demo users (12 characters or more): ")
    if len(password) < 12:
        sys.exit("Too short. Nothing was created.")
    if password != getpass.getpass("Repeat it: "):
        sys.exit("The two entries differ. Nothing was created.")
    run(API, "uv", "run", "python", "scripts/seed_db.py", env={"ATLAS_DEMO_PASSWORD": password})


def dev() -> None:
    commands = [
        (API, [tool("uv"), "run", "uvicorn", "app.main:app", "--reload", "--host", "127.0.0.1", "--port", "8000"]),
        (WEB, [tool("npm"), "run", "dev"]),
    ]
    running = [subprocess.Popen(command, cwd=folder) for folder, command in commands]
    try:
        while all(process.poll() is None for process in running):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass  # Ctrl+C has already reached both programs
    finally:
        for process in running:
            if process.poll() is None:
                process.terminate()
        for process in running:
            process.wait()


def test() -> None:
    run(API, "uv", "run", "pytest", "-q")
    run(WEB, "npm", "run", "build")
    run(WEB, "npm", "test")


def evaluate() -> None:
    run(API, "uv", "run", "python", "scripts/evaluate.py", *sys.argv[2:])


def reset_demo() -> None:
    env = os.environ.get("ATLAS_ENV", "")
    if env not in ("demo", "test"):
        sys.exit(f"Refused: set ATLAS_ENV to demo or test first (now: {env or 'not set'}).")
    # Ask the app which database it would use, so a value from .env is checked too.
    url = subprocess.run(
        [tool("uv"), "run", "python", "-c", "from app.config import settings; print(settings.owner_url)"],
        cwd=API, capture_output=True, text=True, check=True,
    ).stdout.strip()
    target = urlsplit(url)
    if target.hostname not in LOCAL_HOSTS:
        sys.exit("Refused: the database is not on this computer.")
    name = target.path.lstrip("/")
    if input(f"This deletes everything in the local database '{name}'. Type its name to continue: ") != name:
        sys.exit("Nothing was changed.")
    run(API, "uv", "run", "alembic", "downgrade", "base")
    migrate()


COMMANDS = {
    "bootstrap": bootstrap, "db": db, "migrate": migrate, "seed": seed, "users": users, "dev": dev, "test": test,
    "evaluate": evaluate, "reset-demo": reset_demo,
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]]()
