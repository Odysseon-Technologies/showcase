"""Run a bounded Cloudflare preview with a fresh local PostgreSQL cluster."""
from argparse import ArgumentParser
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import re
from secrets import token_hex
import shutil
import socket
import subprocess
import sys
from time import sleep
from urllib.parse import urlsplit

import httpx
import psycopg
from dotenv import dotenv_values
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "apps/api"
DATABASE = "nexus_public_preview"
TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
WINDOWS_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def wait_for(service, check, timeout):
    end = datetime.now(UTC) + timedelta(seconds=timeout)
    while datetime.now(UTC) < end and service.poll() is None:
        if value := check():
            return value
        sleep(0.5)
    raise RuntimeError("Preview service did not become ready. Check its logs.")


def configure_database(cli, directory, environment):
    data = directory / "postgres"
    password = directory / "database-password"
    password.write_text(environment["NEXUS_PREVIEW_DB_PASSWORD"] + "\n", encoding="ascii")
    try:
        subprocess.run([str(cli.pg_bin / "initdb.exe"), "-D", str(data), "-U", "preview_owner",
                        "--auth=scram-sha-256", "--encoding=UTF8", "--locale=C", "--pwfile=" + str(password)],
                       check=True, creationflags=WINDOWS_FLAGS)
    finally:
        password.unlink(missing_ok=True)
    subprocess.run([str(cli.pg_bin / "pg_ctl.exe"), "-D", str(data), "-l", str(directory / "postgres.log"),
                    "-o", f"-h 127.0.0.1 -p {cli.pg_port} -c shared_buffers=32MB -c max_connections=18",
                    "-w", "start"], check=True, creationflags=WINDOWS_FLAGS)


def seed_database(cli, environment):
    owner = environment["DATABASE_URL"].replace("postgresql+psycopg:", "postgresql:")
    with psycopg.connect(owner.rsplit("/", 1)[0] + "/postgres", autocommit=True) as db:
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DATABASE)))
    environment["MIGRATION_DATABASE_URL"] = environment["DATABASE_URL"]
    for args in (["-m", "alembic", "upgrade", "head"], ["-m", "nexus.seed"]):
        subprocess.run([sys.executable, *args], cwd=API, env=environment, check=True, creationflags=WINDOWS_FLAGS)
    role = "preview_runtime"
    runtime_password = token_hex(24)
    with psycopg.connect(owner) as db:
        db.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role), sql.Literal(runtime_password)))
        db.execute("REVOKE CONNECT ON DATABASE nexus_public_preview FROM PUBLIC")
        db.execute("GRANT CONNECT ON DATABASE nexus_public_preview TO preview_runtime")
        db.execute("GRANT USAGE ON SCHEMA public TO preview_runtime")
        db.execute("GRANT SELECT ON tenants,services,resources,service_resources,schedule_rules,schedule_exceptions,knowledge_documents,knowledge_chunks,document_versions TO preview_runtime")
        db.execute("GRANT UPDATE (id) ON resources TO preview_runtime")
        db.execute("GRANT SELECT, INSERT, UPDATE ON public_sessions,conversations,messages,availability_holds,bookings,customers,contact_consents,leads,request_buckets TO preview_runtime")
        db.execute("GRANT INSERT ON booking_events,audit_events,tool_calls,usage_events TO preview_runtime")
        db.execute("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO preview_runtime")
    environment["DATABASE_URL"] = f"postgresql+psycopg://{role}:{runtime_password}@127.0.0.1:{cli.pg_port}/{DATABASE}"
    for sensitive in ("NEXUS_PREVIEW_DB_PASSWORD", "DEMO_STAFF_PASSWORD", "MIGRATION_DATABASE_URL", "TEST_DATABASE_URL"):
        environment[sensitive] = ""


def run(cli):
    for port in (cli.port, cli.pg_port):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))
    timestamp = datetime.now(UTC)
    expires = timestamp + timedelta(hours=cli.hours)
    directory = cli.work.resolve(strict=True) / ("run-" + token_hex(8))
    directory.mkdir()
    os.environ.pop("DATABASE_URL", None)
    for name in ("MIGRATION_DATABASE_URL", "TEST_DATABASE_URL"):
        os.environ.pop(name, None)
    environment = os.environ.copy()
    source = dotenv_values(ROOT / ".env")
    password = token_hex(24)
    environment.update(
        NEXUS_PREVIEW_DB_PASSWORD=password, NEXUS_DEMO="1", DEMO_STAFF_PASSWORD=token_hex(24),
        DATABASE_URL=f"postgresql+psycopg://preview_owner:{password}@127.0.0.1:{cli.pg_port}/{DATABASE}",
        MODEL_PROVIDER="disabled", MODEL_NAME="", MODEL_API_KEY="", MODEL_BASE_URL="",
        NEXUS_PREVIEW_DIST=str(cli.dist.resolve(strict=True)),
        NEXUS_PREVIEW_EXPIRES=expires.isoformat(),
    )
    model_url = urlsplit(source.get("MODEL_BASE_URL") or "")
    if source.get("MODEL_PROVIDER") == "llama_cpp" and model_url.hostname in {"127.0.0.1", "::1"}:
        key = source.get("MODEL_API_KEY") or ""
        try:
            with httpx.Client(timeout=3, trust_env=False) as http:
                http.get(model_url.geturl() + "/health", headers={"Authorization": "Bearer " + key}).raise_for_status()
            environment.update({key: source.get(key) or "" for key in
                                ("MODEL_PROVIDER", "MODEL_NAME", "MODEL_API_KEY", "MODEL_BASE_URL")})
        except httpx.HTTPError:
            pass
    services = []
    cluster_started = False
    checked_paths = directory.resolve(), cli.work.resolve()
    try:
        configure_database(cli, directory, environment)
        cluster_started = True
        seed_database(cli, environment)
        tunnel_log = directory / "tunnel.log"
        with tunnel_log.open("wb") as logs:
            tunnel = subprocess.Popen([str(cli.cloudflared), "tunnel", "--protocol", "http2", "--no-autoupdate",
                                       "--url", f"http://127.0.0.1:{cli.port}"],
                                      stdout=logs, stderr=subprocess.STDOUT, env=os.environ,
                                      creationflags=WINDOWS_FLAGS)
        services.append(tunnel)

        def find_url():
            match = TUNNEL_URL.search(tunnel_log.read_text(encoding="utf-8", errors="replace"))
            return match[0] if match else None

        origin = wait_for(tunnel, find_url, 75)
        environment.update(NEXUS_PREVIEW_ORIGIN=origin, PUBLIC_ORIGINS=origin)
        with (directory / "api.log").open("wb") as logs:
            api = subprocess.Popen([sys.executable, "-m", "uvicorn", "nexus.public_preview:create_app", "--factory",
                                    "--host", "127.0.0.1", "--port", str(cli.port), "--no-access-log", "--no-proxy-headers"],
                                   cwd=API, env=environment, stdout=logs, stderr=subprocess.STDOUT,
                                   creationflags=WINDOWS_FLAGS)
        services.append(api)
        with httpx.Client(timeout=3, trust_env=False) as http:
            def ready():
                try:
                    return http.get(f"http://127.0.0.1:{cli.port}/api/v1/demo/workspaces",
                                    headers={"Host": urlsplit(origin).netloc}).status_code == 200
                except httpx.RequestError:
                    return False

            wait_for(api, ready, 35)
        (cli.work / "active.json").write_text(json.dumps({
            "url": origin, "expires_at": expires.isoformat(), "model": environment["MODEL_NAME"] or None,
            "run_directory": str(directory), "process_id": os.getpid(),
        }, indent=2) + "\n")
        print(f"Preview ready at {origin} through {expires.isoformat()}", flush=True)
        while datetime.now(UTC) < expires and not (directory / "stop").exists():
            if any(service.poll() is not None for service in services):
                raise RuntimeError("A preview process exited")
            sleep(3)
    finally:
        for service in reversed(services):
            if service.poll() is None:
                service.terminate()
                try:
                    service.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    service.kill()
                    service.wait()
        if cluster_started:
            result = subprocess.run([str(cli.pg_bin / "pg_ctl.exe"), "-D", str(directory / "postgres"),
                                     "-m", "fast", "-w", "stop"], creationflags=WINDOWS_FLAGS)
            database = (directory / "postgres").resolve()
            if result.returncode == 0 and database.parent == checked_paths[0] and database.parent.parent == checked_paths[1]:
                shutil.rmtree(database)


def main():
    parser = ArgumentParser(description=__doc__)
    for option in ("work", "pg-bin", "dist", "cloudflared"):
        parser.add_argument("--" + option, required=True, type=lambda value: Path(value).resolve())
    parser.add_argument("--hours", type=int, choices=range(1, 25), default=24)
    parser.add_argument("--port", type=int, default=8051)
    parser.add_argument("--pg-port", type=int, default=55439)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
