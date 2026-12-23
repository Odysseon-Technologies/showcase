"""Cross-platform commands. Run from a Python 3.13 installation."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "apps/api"
WEB = ROOT / "apps/web"
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
NPM = "npm.cmd" if os.name == "nt" else "npm"


def run(*arguments, cwd=ROOT):
    subprocess.run([str(value) for value in arguments], cwd=cwd, check=True)


def bootstrap():
    if not PYTHON.exists():
        venv.EnvBuilder(with_pip=True).create(VENV)
    run(PYTHON, "-m", "pip", "install", "-r", API / "requirements.lock")
    run(PYTHON, "-m", "pip", "check")
    run(NPM, "ci", cwd=WEB)


def migrate():
    run(PYTHON, "-m", "alembic", "upgrade", "head", cwd=API)


def seed():
    run(PYTHON, "-m", "nexus.seed", cwd=API)


def test():
    run(PYTHON, "-m", "pytest", "-q", "tests", cwd=API)


def web():
    run(NPM, "run", "dev", cwd=WEB)


def build():
    run(NPM, "run", "build", cwd=WEB)


def e2e():
    run(PYTHON, ROOT / "e2e/booking.py")
    run(PYTHON, ROOT / "e2e/handoff.py")


def dev():
    run(PYTHON, "-m", "uvicorn", "nexus.main:app", "--host", "127.0.0.1", "--port", "8000",
        "--no-access-log", cwd=API)


def demo():
    migrate()
    seed()
    api = subprocess.Popen([str(PYTHON), "-m", "uvicorn", "nexus.main:app", "--host", "127.0.0.1",
                            "--port", "8000", "--no-access-log"], cwd=API)
    try:
        run("node", "node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--strictPort", cwd=WEB)
    except KeyboardInterrupt:
        pass
    finally:
        api.terminate()
        api.wait(timeout=10)


def main():
    commands = {operation.__name__: operation for operation in (bootstrap, migrate, seed, test, dev, web, build, e2e, demo)}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=[*commands, "reset-demo", "evaluate"])
    parser.add_argument("--confirm-demo", action="store_true")
    parser.add_argument("--report", type=Path, default=ROOT / "docs/evaluation-results.json")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    arguments = parser.parse_args()
    try:
        if arguments.command == "reset-demo":
            if not arguments.confirm_demo:
                parser.error("reset-demo requires --confirm-demo")
            run(PYTHON, "-m", "nexus.demo_maintenance", cwd=API)
        elif arguments.command == "evaluate":
            run(PYTHON, "-m", "nexus.evaluate", "--api-url", arguments.api_url,
                "--output", arguments.report.resolve(), cwd=API)
        else:
            commands[arguments.command]()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)


if __name__ == "__main__":
    main()
