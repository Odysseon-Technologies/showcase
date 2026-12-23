import logging
from contextlib import asynccontextmanager
from threading import Event, Thread
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from .analytics_api import router as analytics_router
from .config import public_origins
from .conversation_api import router as conversation_router
from .db import execute
from .foundation import router
from .knowledge_api import router as knowledge_router
from .operator_api import router as operator_router
from .reminders_api import router as reminders_router
from .reminder_worker import reminder_origin, tick as tick_reminders
from .scheduling_api import router as scheduling_router
from .security import Database
from .today_api import router as today_router
from .waitlist import app_url
from .waitlist_api import router as waitlist_router
from .waitlist_worker import tick as tick_waitlist

MAX_BODY_BYTES = 384 * 1024
logger = logging.getLogger("uvicorn.error")


def watch_delivery(stop, name, tick):
    while not stop.wait(3):
        try:
            tick()
        except Exception as error:
            logger.error("%s_worker_failure error_type=%s", name, type(error).__name__)


@asynccontextmanager
async def lifespan(app):
    stop = Event()
    for origin, name, tick in (
        (app_url, "waitlist", tick_waitlist), (reminder_origin, "reminders", tick_reminders),
    ):
        if origin():
            Thread(target=watch_delivery, args=(stop, name, tick), daemon=True).start()
    try:
        yield
    finally:
        stop.set()


app = FastAPI(title="NEXUS API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=public_origins(), allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Authorization", "Content-Type"], expose_headers=["X-Request-ID"],
)
for api in (
    router, scheduling_router, knowledge_router, conversation_router, operator_router,
    analytics_router, waitlist_router, today_router, reminders_router,
):
    app.include_router(api, prefix="/api/v1")


def body_error(request: Request):
    if request.method not in {"POST", "PATCH"}:
        return None
    raw = request.headers.get("content-length")
    if request.headers.get("transfer-encoding") or raw is None:
        return 411, "Send a request with a fixed Content-Length"
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 10:
        return 400, "Invalid Content-Length"
    if int(raw) > MAX_BODY_BYTES:
        return 413, "Request exceeds the upload limit"
    return None


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = str(uuid4())
    request.state.request_id = request_id
    origin = request.headers.get("origin")
    error = body_error(request)
    if origin and origin not in public_origins() and origin != str(request.base_url).rstrip("/"):
        error = (403, "Origin is not allowed")
    if error:
        status_code, detail = error
        response = JSONResponse({"detail": detail, "request_id": request_id}, status_code=status_code)
    else:
        response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.exception_handler(RequestValidationError)
def invalid_request(request: Request, exception: RequestValidationError):
    errors = [{key: violation[key] for key in ("loc", "msg", "type")} for violation in exception.errors()]
    return JSONResponse({"detail": errors, "request_id": request.state.request_id}, status_code=422)


@app.exception_handler(SQLAlchemyError)
def database_failure(request: Request, exception: SQLAlchemyError):
    request_id = request.state.request_id
    logger.error("database_failure request_id=%s error_type=%s", request_id, type(exception).__name__)
    return JSONResponse({"detail": "Database request failed", "request_id": request_id}, status_code=503)


@app.get("/health/live")
def live():
    return {"status": "live"}


@app.get("/health/ready")
def ready(db: Database):
    execute(db, "SELECT replacement_booking_id FROM availability_holds LIMIT 1")
    execute(db, "SELECT verified_email FROM public_sessions LIMIT 1")
    execute(db, "SELECT 1 FROM booking_recovery_challenges LIMIT 1")
    execute(db, "SELECT 1 FROM waitlist_offers LIMIT 1")
    execute(db, "SELECT 1 FROM appointment_reminders LIMIT 1")
    return {"status": "ready"}
