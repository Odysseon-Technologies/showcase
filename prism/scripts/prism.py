"""One command for everything. Windows: .\\prism <command>   Linux/macOS: ./prism <command>

  bootstrap    install everything, create the private database, load the demo
  dev          start PRISM at http://localhost:8010 (Ctrl+C stops it)
  test         run the automated tests
  browser-test click through a throwaway copy in a real browser (Edge or Chrome)
  evaluate     score the extraction against the answer sheets
  fixtures     recreate the synthetic sample documents
  migrate      apply database changes
  seed         add the demo accounts and sample documents if they are missing
               (--add also completes a demo workspace that already has documents)
  reset-demo   delete demo workspaces only, then load them again
  cleanup      list finished documents whose files may be deleted, per workspace setting (--yes deletes them)
  backup       save the database and all files to a new folder in ~/.prism-dev/backups
  restore      put a backup back: prism restore <folder> --yes (saves the current state first)
  db-check     compare the database with the code (changes nothing)
  db-start     start the private database
  db-stop      stop the private database

Python packages, the database and uploaded files live in ~/.prism-dev, outside this folder,
so OneDrive or git never pick them up. To keep a second copy apart, set PRISM_HOME, PRISM_PG_PORT and PRISM_PORT
before "bootstrap" in another checkout.
"""

import glob
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API, WEB = ROOT / "apps" / "api", ROOT / "apps" / "web"
HOME = Path(os.environ.get("PRISM_HOME", Path.home() / ".prism-dev"))
WINDOWS = os.name == "nt"
BIN = "Scripts" if WINDOWS else "bin"
EXE = ".exe" if WINDOWS else ""
PYTHON = HOME / "venv" / BIN / f"python{EXE}"
UV = HOME / "tools" / BIN / f"uv{EXE}"
UV_VERSION = "0.14.0"
PG_DATA, PG_PORT = HOME / "pgdata", os.environ.get("PRISM_PG_PORT", "54329")
PORT = os.environ.get("PRISM_PORT", "8010")


def run(*command, cwd=ROOT, env=None, check=True) -> int:
    result = subprocess.run([str(c) for c in command], cwd=cwd, env={**os.environ, **(env or {})})
    if check and result.returncode:
        sys.exit(result.returncode)
    return result.returncode


def dotenv() -> dict:
    path = ROOT / ".env"
    if not path.exists():
        sys.exit("No .env file yet. Run: prism bootstrap")
    pairs = (line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines() if "=" in line and line[0] != "#")
    values = {k.strip(): v.strip() for k, v in pairs}
    return values | {k: v for k, v in os.environ.items() if k in values or k == "PRISM_STORAGE_DIR"}  # the environment wins, as in the application


def pg(tool: str) -> str:
    found = shutil.which(tool)
    folders = sorted(glob.glob(r"C:\Program Files\PostgreSQL\*\bin") + glob.glob("/usr/lib/postgresql/*/bin"), reverse=True)
    for folder in ([] if found else folders):
        found = found or shutil.which(tool, path=folder)
    if not found:
        sys.exit("PostgreSQL 16 or newer is needed. Install it, then run this again.")
    return found


def db_running() -> bool:
    return subprocess.run([pg("pg_isready"), "-q", "-h", "127.0.0.1", "-p", PG_PORT]).returncode == 0


def db_start() -> bool:
    """Returns True when this call started it."""
    if db_running():
        return False
    for attempt in range(3):
        # Output goes to a file: on Windows a captured pipe would stay open as long as the database runs.
        with open(HOME / "pg_ctl.log", "w") as log:
            started = subprocess.run([pg("pg_ctl"), "-D", str(PG_DATA), "-l", str(HOME / "postgres.log"), "-w", "start"],
                                     stdout=log, stderr=log, stdin=subprocess.DEVNULL)
        if started.returncode == 0:
            return True
        time.sleep(3)  # a database that has just stopped can hold the port for a moment
    sys.exit(f"The private database did not start. Another program may be using port {PG_PORT}. Details: {HOME / 'postgres.log'}")


def db_stop() -> None:
    if db_running():
        run(pg("pg_ctl"), "-D", PG_DATA, "-m", "fast", "-w", "stop")


def db_create() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        text = (ROOT / ".env.example").read_text(encoding="utf-8")
        text = text.replace("APP_PASSWORD", secrets.token_urlsafe(24)).replace("OWNER_PASSWORD", secrets.token_urlsafe(24))
        text = text.replace(":54329/", f":{PG_PORT}/")
        if "PRISM_HOME" in os.environ:  # a second copy must never share the first one's files, even when PRISM_HOME is forgotten later
            text = f"{text.rstrip()}\nPRISM_STORAGE_DIR={(HOME / 'storage').as_posix()}\n"
        env_path.write_text(text, encoding="utf-8")
    values = dotenv()
    if f"127.0.0.1:{PG_PORT}/" not in values["PRISM_OWNER_DATABASE_URL"]:
        print("Using the database from .env")
        return
    def password(name):
        return values[name].split("://", 1)[1].split(":", 1)[1].split("@", 1)[0]
    if not (PG_DATA / "PG_VERSION").exists():
        secret = HOME / "pw.tmp"
        secret.write_text(password("PRISM_OWNER_DATABASE_URL"))
        try:
            run(pg("initdb"), "-D", PG_DATA, "-U", "prism_owner", "--auth=scram-sha-256", f"--pwfile={secret}",
                "--encoding=UTF8", "--locale=C", "--no-instructions")
        finally:
            secret.unlink()
        with open(PG_DATA / "postgresql.conf", "a") as conf:
            conf.write(f"\nport = {PG_PORT}\nlisten_addresses = '127.0.0.1'\n")
    db_start()
    run(PYTHON, ROOT / "scripts" / "create_database.py", env=values)


def uv_env() -> dict:
    return {"UV_PROJECT_ENVIRONMENT": str(HOME / "venv"), "UV_PYTHON_INSTALL_DIR": str(HOME / "python"),
            "UV_CACHE_DIR": str(HOME / "uv-cache"), "UV_LINK_MODE": "copy", "UV_PYTHON_PREFERENCE": "only-managed",
            "UV_PYTHON_INSTALL_BIN": "0"}


def npm(*args) -> None:
    run(shutil.which("npm") or sys.exit("Node.js 22 or newer is needed."), *args, cwd=WEB)


def bootstrap() -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    if not UV.exists():
        run(sys.executable, "-m", "venv", HOME / "tools")
        run(HOME / "tools" / BIN / f"python{EXE}", "-m", "pip", "install", "-q", "--disable-pip-version-check", f"uv=={UV_VERSION}")
    run(UV, "sync", "--locked", cwd=API, env=uv_env())
    npm("ci", "--no-fund", "--no-audit")
    npm("run", "build")
    db_create()
    migrate()
    fixtures()
    seed()
    print("\nReady. Start PRISM with: prism dev")


def migrate() -> None:
    db_start()
    run(PYTHON, "-m", "alembic", "upgrade", "head", cwd=API, env=dotenv())


def db_check() -> None:
    db_start()
    run(PYTHON, "-m", "alembic", "check", cwd=API, env=dotenv())


def fixtures() -> None:
    run(PYTHON, ROOT / "scripts" / "make_fixtures.py")


def seed(*args) -> None:
    db_start()
    run(PYTHON, ROOT / "scripts" / "seed.py", *args, env=dotenv())


def dev() -> None:
    if not (WEB / "dist" / "index.html").exists():
        npm("run", "build")
    started_db = db_start()
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    processes = [
        subprocess.Popen([str(PYTHON), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", PORT,
                          "--no-server-header", "--log-level", "warning"], cwd=API, env=env),
        subprocess.Popen([str(PYTHON), "-m", "app.worker"], cwd=API, env=env),
    ]
    print(f"PRISM is starting at http://localhost:{PORT}  (press Ctrl+C to stop)", flush=True)
    try:
        while all(p.poll() is None for p in processes):
            time.sleep(0.5)
        print("One part of PRISM stopped unexpectedly, so the rest is being stopped too.")
    except KeyboardInterrupt:
        pass
    finally:
        for p in processes:
            if p.poll() is None:
                p.terminate()
        for p in processes:
            p.wait(15)
        if started_db:
            db_stop()


def test(*args) -> None:
    """All test files side by side, each with its own database. With arguments: just those, passed to pytest."""
    db_start()
    if args:
        run(PYTHON, "-m", "pytest", "-q", *args, cwd=API, env=dotenv())
        return
    running = []
    for path in sorted((API / "tests").glob("test_*.py")):
        env = {**os.environ, **dotenv(), "PRISM_TEST_DATABASE": f"prism_{path.stem}"}
        running.append((path.stem, subprocess.Popen([str(PYTHON), "-m", "pytest", "-q", "-p", "no:cacheprovider", str(path)],
                                                    cwd=API, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)))
    failed = False
    for name, process in running:
        output, _ = process.communicate()
        failed = failed or process.returncode != 0
        print(f"{'FAIL' if process.returncode else 'ok  '} {name}: {output.strip().splitlines()[-1]}")
        if process.returncode:
            print(output)
    sys.exit(1 if failed else 0)


def browser_test(*args) -> None:
    """A separate database, folder and port, so nobody's documents are touched. "--hold" keeps the copy running instead of testing."""
    db_start()
    values, name, port = dotenv(), "prism_test_browser", os.environ.get("PRISM_TEST_PORT", "8012")
    home = Path(tempfile.mkdtemp(prefix="prism-browser-"))
    env = {k: v.rsplit("/", 1)[0] + f"/{name}" for k, v in values.items() if k.endswith("DATABASE_URL")}
    env |= {"PRISM_DEMO_PASSWORD": values["PRISM_DEMO_PASSWORD"], "PRISM_STORAGE_DIR": str(home / "storage"), "PRISM_ENV": "demo"}
    drop = ("import os, psycopg; url = os.environ['PRISM_OWNER_DATABASE_URL'].replace('+psycopg', '').rsplit('/', 1)[0] + '/postgres'; "
            f"psycopg.connect(url, autocommit=True).execute('DROP DATABASE IF EXISTS {name} WITH (FORCE)')")
    processes = []
    try:
        npm("run", "build")
        run(PYTHON, "-c", drop, env=env)
        run(PYTHON, ROOT / "scripts" / "create_database.py", env=env)
        run(PYTHON, "-m", "alembic", "upgrade", "head", cwd=API, env=env)
        run(PYTHON, ROOT / "scripts" / "seed.py", env=env)
        everything = {**os.environ, **env}
        processes = [subprocess.Popen([str(PYTHON), *command], cwd=API, env=everything) for command in (
            ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", port, "--log-level", "warning"], ["-m", "app.worker"])]
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/ready", timeout=2)
                break
            except OSError:
                time.sleep(0.5)
        if "--hold" in args:
            print(f"The copy runs at http://localhost:{port}", flush=True)
            while all(p.poll() is None for p in processes):
                time.sleep(0.5)
            return
        run(shutil.which("npx"), "playwright", "test", *args, cwd=WEB, env={"PRISM_URL": f"http://localhost:{port}", "PRISM_DEMO_PASSWORD": env["PRISM_DEMO_PASSWORD"]})
    finally:
        for p in processes:
            p.terminate()
        for p in processes:
            p.wait(15)
        run(PYTHON, "-c", drop, env=env, check=False)
        shutil.rmtree(home, ignore_errors=True)


def storage_dir(values: dict) -> Path:
    return Path(values.get("PRISM_STORAGE_DIR", HOME / "storage"))


def pg_target(values: dict) -> tuple[list[str], dict, str]:
    """Connection options for the PostgreSQL tools. The password goes in the environment, never on the command line."""
    from urllib.parse import unquote, urlsplit
    url = urlsplit(values["PRISM_OWNER_DATABASE_URL"].replace("+psycopg", ""))
    return ["-h", url.hostname, "-p", str(url.port or 5432), "-U", url.username], {"PGPASSWORD": unquote(url.password or "")}, url.path[1:]


def digest(path: Path) -> str:
    total = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(1 << 20):
            total.update(chunk)
    return total.hexdigest()


def backup() -> Path:
    """The database first, then the files: a document can be saved without its record, but no record without its file."""
    db_start()
    values = dotenv()
    connection, secret, database = pg_target(values)
    folder = HOME / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True)
    run(pg("pg_dump"), *connection, "-Fc", "-f", folder / "database.dump", database, env=secret)
    files = 0
    with zipfile.ZipFile(folder / "files.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(storage_dir(values).rglob("*")):
            if path.is_file() and "quarantine" not in path.parts:
                archive.write(path, path.relative_to(storage_dir(values)))
                files += 1
    about = {"made": datetime.now().isoformat(timespec="seconds"), "files": files,
             "sha256": {name: digest(folder / name) for name in ("database.dump", "files.zip")}}
    (folder / "backup.json").write_text(json.dumps(about, indent=1), encoding="utf-8")
    print(f"Saved the database and {files} files in {folder}")
    return folder


def restore(*args) -> None:
    names = [a for a in args if a != "--yes"]
    if len(names) != 1 or "--yes" not in args:
        sys.exit("This replaces everything PRISM holds now. Stop PRISM, then run: prism restore <folder> --yes")
    folder = Path(names[0])
    if not (folder / "backup.json").exists():
        sys.exit("That folder does not hold a finished backup, so nothing was changed.")
    about = json.loads((folder / "backup.json").read_text(encoding="utf-8"))
    for name, expected in about["sha256"].items():
        if digest(folder / name) != expected:
            sys.exit(f"{name} is damaged, so nothing was changed.")
    print("First, a backup of the current state:")
    backup()
    values = dotenv()
    connection, secret, database = pg_target(values)
    run(pg("pg_restore"), *connection, "-d", database, "--clean", "--if-exists", "--single-transaction", "--exit-on-error", folder / "database.dump", env=secret)
    home = storage_dir(values)
    aside = home.with_name(f"{home.name}-before-{datetime.now():%Y%m%d-%H%M%S}")
    if home.exists():
        home.rename(aside)
    with zipfile.ZipFile(folder / "files.zip") as archive:
        archive.extractall(home)  # Python drops ".." and absolute paths here
    migrate()  # the backup may be from an older version
    print(f"Restored the backup of {about['made']}. The files from before are in {aside}")


COMMANDS = {
    "browser-test": browser_test, "backup": backup, "restore": restore,
    "cleanup": lambda *a: run(PYTHON, ROOT / "scripts" / "cleanup.py", *a, env=dotenv()),
    "bootstrap": bootstrap, "dev": dev, "test": test, "fixtures": fixtures, "migrate": migrate, "seed": seed,
    "evaluate": lambda *a: run(PYTHON, ROOT / "scripts" / "evaluate.py", *a, env=dotenv()),
    "reset-demo": lambda: seed("--reset"), "db-start": db_start, "db-stop": db_stop, "db-check": db_check, "db-create": db_create,
}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](*sys.argv[2:])
