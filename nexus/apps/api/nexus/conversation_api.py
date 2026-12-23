import json

from fastapi import APIRouter, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from .db import engine
from pydantic import BaseModel, StringConstraints
from typing import Annotated

from .conversations import answer, conversation, list_messages
from .model import config
from .scheduling_api import SESSION_URL, Public
from .security import Database

router = APIRouter()


class Question(BaseModel, extra="forbid"):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]


@router.get("/model-status")
def model_status():
    settings = config()
    status = "configured" if settings.configured else "disabled" if settings.provider == "disabled" else "unavailable"
    return {"status": status, "provider": settings.provider if settings.configured else None,
            "model": settings.name if settings.configured else None, "retrieval": "postgresql-full-text"}


@router.post(SESSION_URL + "/messages")
def post_message(form: Question, db: Database, public: Public):
    return answer(db, public, form.text)


@router.get(SESSION_URL + "/events")
def events(db: Database, public: Public, after: int = Query(default=0, ge=0, le=9223372036854775807)):
    active = conversation(db, public.tenant_id, public.id)
    return {"state": active.state, "messages": list_messages(db, public.tenant_id, active.id, after)}

@router.post(SESSION_URL + "/messages/stream")
def stream_message(form: Question, public: Public):
    def stream():
        yield "event: accepted\ndata: {}\n\n"
        with Session(engine()) as db:
            result = answer(db, public, form.text)
            encoded = json.dumps(jsonable_encoder(result), ensure_ascii=False)
        yield "event: result\ndata: " + encoded + "\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"X-Accel-Buffering": "no"})
