"""Time-limited public boundary for the synthetic NEXUS demonstration."""
from collections import Counter
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .config import database_url, demo_enabled
from .main import app as nexus

QUESTIONS = {
    "auto": [
        "Is the local shuttle complimentary, and what distance does the shuttle cover?",
        "What does the routine inspection check?",
        "I want to book an oil and filter service appointment.",
    ],
    "hospitality": [
        "What time is breakfast served and where?",
        "Which rooms and outdoor areas are included in a guesthouse tour?",
        "I want to book a guesthouse tour appointment.",
    ],
}
ALLOWED_QUESTIONS = frozenset(question for options in QUESTIONS.values() for question in options)
DEMO_EMAIL = "visitor@example.test"
PUBLIC_SESSION = re.compile(r"/api/v1/public/sessions/[0-9a-f-]{36}/(.+)")
CONFIRMATION = re.compile(r"confirmations/[A-Za-z0-9_-]{43}")
SESSION_API = "/api/v1/public/sessions"
READ_PATHS = {"/api/v1/demo/workspaces", "/api/v1/model-status", "/api/v1/preview"}
READ_SESSION = {"services", "availability", "bookings", "events"}
WRITE_SESSION = {"holds": "hold", "messages": "message"}
LIMITS = {"access": (180, 30000), "start": (12, 300), "hold": (12, 160),
          "confirm": (12, 180), "message": (4, 240)}


def category(method, path):
    if method == "GET" and path in READ_PATHS:
        return "access"
    if method == "POST" and path == SESSION_API:
        return "start"
    match = PUBLIC_SESSION.fullmatch(path)
    if not match:
        return None
    suffix = match[1]
    if method == "GET" and suffix in READ_SESSION:
        return "access"
    if method == "POST":
        if CONFIRMATION.fullmatch(suffix):
            return "confirm"
        return WRITE_SESSION.get(suffix)
    return None


def config():
    url = make_url(database_url())
    if not demo_enabled() or url.database != "nexus_public_preview" or url.host not in {"127.0.0.1", "::1"}:
        raise RuntimeError("Public preview requires its own loopback nexus_public_preview database")
    origin = os.environ["NEXUS_PREVIEW_ORIGIN"]
    parsed = urlsplit(origin)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.path or parsed.query or parsed.fragment:
        raise RuntimeError("Configure the exact public preview origin")
    if parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "::1"}:
        raise RuntimeError("Public preview requires HTTPS")
    expires = datetime.fromisoformat(os.environ["NEXUS_PREVIEW_EXPIRES"])
    if expires.tzinfo is None or expires > datetime.now(UTC) + timedelta(hours=24, minutes=1):
        raise RuntimeError("Preview expiry must be timezone-aware and within 24 hours")
    return origin, parsed.hostname, expires


def create_app():
    origin, hostname, expires = config()
    assets = Path(os.environ["NEXUS_PREVIEW_DIST"]).resolve(strict=True)
    if not (assets / "index.html").is_file():
        raise RuntimeError("Build the public preview frontend first")
    total = Counter()
    current = Counter()
    minute = None

    async def index(_request):
        return FileResponse(assets / "index.html", media_type="text/html")

    async def details(_request):
        return JSONResponse({"questions": QUESTIONS, "email": DEMO_EMAIL, "expires_at": expires.isoformat()})

    async def robots(_request):
        return PlainTextResponse("User-agent: *\nDisallow: /\n")

    preview = Starlette(routes=[
        Route("/", index), Route("/robots.txt", robots), Route("/api/v1/preview", details),
        Mount("/assets", StaticFiles(directory=assets / "assets")),
        Mount("/", nexus),
    ])
    preview.add_middleware(TrustedHostMiddleware, allowed_hosts=[hostname], www_redirect=False)

    async def boundary(request, call_next):
        nonlocal minute
        path = request.url.path
        now = datetime.now(UTC)
        kind = category(request.method, path)
        static = request.method in {"GET", "HEAD"} and (path in {"/", "/robots.txt"} or path.startswith("/assets/"))
        request_origin = request.headers.get("origin")
        if now >= expires:
            response = JSONResponse({"detail": "This public preview has expired."}, status_code=410)
        elif request_origin and request_origin != origin:
            response = JSONResponse({"detail": "Origin is not allowed."}, status_code=403)
        elif static:
            response = await call_next(request)
        elif kind is None:
            response = JSONResponse({"detail": "Not found."}, status_code=404)
        else:
            bucket = int(now.timestamp()) // 60
            if minute != bucket:
                current.clear()
                minute = bucket
            per_minute, lifetime = LIMITS[kind]
            if current[kind] >= per_minute or total[kind] >= lifetime:
                response = JSONResponse({"detail": "This preview has reached its request limit."},
                                        status_code=429, headers={"Retry-After": "60"})
            else:
                current[kind] += 1
                total[kind] += 1
                error = await validate_write(request, kind) if request.method == "POST" else None
                response = error if error is not None else await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
            "img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        return response

    preview.add_middleware(BaseHTTPMiddleware, dispatch=boundary)
    return preview


async def validate_write(request, kind):
    length = request.headers.get("content-length", "")
    if request.headers.get("transfer-encoding") or not re.fullmatch(r"[0-9]{1,4}", length) or int(length) > 2048:
        return JSONResponse({"detail": "Send a fixed-length JSON request under 2 KiB."}, status_code=413)
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        data = None
    if not isinstance(data, dict):
        return JSONResponse({"detail": "Expected a JSON object."}, status_code=422)
    if kind == "message" and (set(data) != {"text"} or not isinstance(data["text"], str)
                              or data["text"] not in ALLOWED_QUESTIONS):
        return JSONResponse({"detail": "Choose a sample question."}, status_code=422)
    if kind == "hold" and data.get("email") != DEMO_EMAIL:
        return JSONResponse({"detail": "Use the supplied demo contact."}, status_code=422)
    return None
