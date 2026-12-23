import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.api.routes import router
from app.config import settings
from app.db import sessions
from app.errors import ApiError

log = logging.getLogger("prism.api")
HEADERS = {
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; "
                               "form-action 'self'; frame-ancestors 'none'",
}
app = FastAPI(title="PRISM API", version="0.1.0", docs_url=None, redoc_url=None, openapi_url="/api/v1/openapi.json",
              description="Odysseon Technologies first-party demonstration. Synthetic data only.")


def problem(request: Request, status: int, code: str, message: str, **extra) -> JSONResponse:
    body = {"code": code, "message": message, "request_id": getattr(request.state, "request_id", None), **extra}
    return JSONResponse({"error": body}, status)


@app.middleware("http")
async def guard(request: Request, call_next):
    request.state.request_id = uuid.uuid4().hex
    refusal = None
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        # A page on another site cannot add this header without permission, which this API never grants.
        if request.headers.get("x-prism-request") != "1":
            refusal = problem(request, 403, "MISSING_REQUEST_HEADER", "The X-PRISM-Request header is required.")
        length = request.headers.get("content-length")
        if request.headers.get("transfer-encoding") or (length and not length.isdigit()):
            refusal = problem(request, 411, "LENGTH_REQUIRED", "The request must state its size.")
        elif length and int(length) > settings().max_upload_bytes + 64 * 1024:
            refusal = problem(request, 413, "FILE_TOO_LARGE", "The file is larger than the upload limit.")
    response = refusal or await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    for name, value in HEADERS.items():
        response.headers.setdefault(name, value)
    return response


@app.exception_handler(ApiError)
async def on_api_error(request: Request, error: ApiError):
    return problem(request, error.status, error.code, error.message)


@app.exception_handler(RequestValidationError)
async def on_invalid(request: Request, error: RequestValidationError):
    fields = [{"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in error.errors()]
    return problem(request, 422, "INVALID_REQUEST", "Some of the information sent is not valid.", fields=fields)


@app.exception_handler(Exception)
async def on_crash(request: Request, error: Exception):
    log.error("request %s failed: %s", getattr(request.state, "request_id", "-"), type(error).__name__, exc_info=error)
    return problem(request, 500, "INTERNAL_ERROR", "Something went wrong on our side.")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready(request: Request):
    try:
        with sessions()() as db:
            db.execute(text("SELECT 1"))
    except Exception:
        return problem(request, 503, "DATABASE_UNAVAILABLE", "The database is not reachable.")
    return {"status": "ready"}


app.include_router(router)

if (settings().web_dist / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=settings().web_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def web(path: str, request: Request):
        if path.startswith("api/"):
            return problem(request, 404, "NOT_FOUND", "Not found.")
        if path == "odysseon-logo.png":
            return FileResponse(settings().web_dist / path)
        return FileResponse(settings().web_dist / "index.html", headers={"Cache-Control": "no-cache"})
