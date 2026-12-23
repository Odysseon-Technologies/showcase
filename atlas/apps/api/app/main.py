from __future__ import annotations

import hmac
import importlib
import logging
import pkgutil
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from psycopg.errors import QueryCanceled
from sqlalchemy import func, select, text
from sqlalchemy.exc import DataError, OperationalError, SQLAlchemyError

from . import __version__, api, traffic
from .config import settings
from .db import app_engine, app_session_factory
from .models import Job
from .security import PermissionDenied, TenantAccessError

log = logging.getLogger(__name__)

app = FastAPI(
    title="ATLAS",
    version=__version__,
    # The API reference maps every route for an attacker and loads a script from a CDN, so it exists in development only.
    openapi_url="/api/v1/openapi.json" if settings.relaxed else None,
    docs_url="/api/v1/docs" if settings.relaxed else None,
    redoc_url="/api/v1/redoc" if settings.relaxed else None,
)

# Every module in app.api that defines `router` is served, so adding an endpoint file needs no edit here.
for _name in sorted(m.name for m in pkgutil.iter_modules(api.__path__)):
    _router = getattr(importlib.import_module(f"{api.__name__}.{_name}"), "router", None)
    if isinstance(_router, APIRouter):
        app.include_router(_router)


DOCS_PATHS = ("/api/v1/docs", "/api/v1/redoc")
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; "
        "manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
if not settings.relaxed:
    SECURITY_HEADERS["Strict-Transport-Security"] = "max-age=31536000"
MAX_JSON_BYTES = 64 * 1024
MAX_FORM_BYTES = 21 * 1024 * 1024  # a 20 MB file and its form fields


def _flood(request: Request) -> JSONResponse | None:
    if traffic.too_many(request.client.host if request.client else "unknown", settings.requests_per_minute):
        return JSONResponse(status_code=429, content={"detail": "Too many requests. Wait a minute."}, headers={"Retry-After": "60"})
    return None


def _refusal(request: Request) -> JSONResponse | None:
    """Stop requests sent by other websites, and bodies too large to be honest, before any other work."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    site, origin = request.headers.get("sec-fetch-site"), request.headers.get("origin")
    foreign = site not in ("same-origin", "none") if site else bool(origin) and urlsplit(origin).netloc != request.headers.get("host")
    if foreign:
        return JSONResponse(status_code=403, content={"detail": "Requests from other websites are refused"})
    if "transfer-encoding" in request.headers:
        return JSONResponse(status_code=411, content={"detail": "Send a Content-Length"})
    length = request.headers.get("content-length", "0")
    limit = MAX_FORM_BYTES if request.url.path in ("/api/v1/imports", "/api/v1/imports/columns") else MAX_JSON_BYTES
    if not length.isdigit() or int(length) > limit:
        return JSONResponse(status_code=413, content={"detail": "The request is too large"})
    return None


@app.middleware("http")
async def _security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    reference = uuid4().hex[:12]
    started = time.perf_counter()
    counted = request.url.path.startswith("/api/") and request.url.path not in traffic.QUIET_PATHS
    try:
        response = (_flood(request) if request.url.path.startswith("/api/") else None) or _refusal(request) or await call_next(request)
    except Exception:  # the person gets a number to report, the log gets the cause under the same number
        log.exception("request %s failed: %s %s", reference, request.method, request.url.path)
        response = JSONResponse(status_code=500, content={"detail": f"Something went wrong on the server. Reference: {reference}"})
    if counted:
        traffic.record(response.status_code, time.perf_counter() - started)
    response.headers["X-Request-ID"] = reference
    for name, value in SECURITY_HEADERS.items():
        # The interactive API docs load their script from a CDN, which the policy for the app does not allow.
        if name != "Content-Security-Policy" or request.url.path not in DOCS_PATHS:
            response.headers.setdefault(name, value)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")  # tenant data must not stay in shared caches
    return response


@app.exception_handler(PermissionDenied)
def _permission_denied(_: Request, exc: PermissionDenied) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(DataError)
def _out_of_range(_: Request, exc: DataError) -> JSONResponse:
    """A number or date that no column can hold, such as a record id of 20 digits."""
    return JSONResponse(status_code=422, content={"detail": "A number or date is outside the supported range"})


@app.exception_handler(TenantAccessError)
def _tenant_mismatch(_: Request, exc: TenantAccessError) -> JSONResponse:
    # 404, not 403: another tenant's resource must look like it does not exist.
    return JSONResponse(status_code=404, content={"detail": "Not found"})


@app.exception_handler(OperationalError)
def _database_gave_up(_: Request, exc: OperationalError) -> JSONResponse:
    """A statement that ran into its time limit. Every other database error stays an unexpected error."""
    if isinstance(exc.orig, QueryCanceled):
        return JSONResponse(status_code=503, content={"detail": "The database took too long to answer. Try again, or ask for less."})
    raise exc


@app.get("/api/v1/health", response_model=dict)
def health() -> dict:
    return {"status": "ok", "version": __version__}


@app.get("/api/v1/ready", response_model=dict)
def ready() -> dict:
    """Also asks the database, which /health does not."""
    try:
        with app_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(503, "The database does not answer") from None
    return {"status": "ready"}


@app.get("/api/v1/metrics", include_in_schema=False)
def metrics(request: Request) -> PlainTextResponse:
    """For a monitoring server that knows ATLAS_METRICS_TOKEN. To everybody else it does not exist."""
    given = request.headers.get("authorization", "").encode()
    if not settings.metrics_token or not hmac.compare_digest(given, f"Bearer {settings.metrics_token}".encode()):
        raise HTTPException(404, "Not found")
    with app_session_factory() as db:
        db.info["worker"] = True  # the count of jobs in all workspaces
        jobs = {status.value: count for status, count in db.execute(select(Job.status, func.count()).group_by(Job.status))}
    return PlainTextResponse(traffic.report(jobs))


class _BuiltFiles(StaticFiles):
    """Their names change with their content, so a browser may keep them."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def serve_web(target: FastAPI, folder: Path) -> None:
    """Serve the built web app. Page addresses such as /planner all return index.html; the browser does the routing."""
    target.mount("/assets", _BuiltFiles(directory=folder / "assets"), name="assets")
    root_files = {f.name: f for f in folder.iterdir() if f.is_file()}

    @target.get("/{path:path}", include_in_schema=False)
    def page(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not found")
        # Checked on every visit: an old index.html would ask for files that the next version no longer has.
        return FileResponse(root_files.get(path, folder / "index.html"), headers={"Cache-Control": "no-cache"})


if settings.web_dir:
    serve_web(app, Path(settings.web_dir))
