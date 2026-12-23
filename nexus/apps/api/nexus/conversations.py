"""Persist customer messages and constrain model proposals to an allowlist."""
from functools import lru_cache
import json
import re

from fastapi import HTTPException

from .config import ROOT
from .db import execute, rows
from .knowledge import retrieve
from .model import PROMPT_VERSION, config, decide
from .operations import request_human

MESSAGE_FIELDS = "id, author, body, channel, citations, action, created_at"


def conversation(db, tenant, public_session, *, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    return rows(db, """
        SELECT id,state,version FROM conversations WHERE tenant_id=:tenant AND session_id=:session
    """ + suffix, tenant=tenant, session=public_session).one()


def list_messages(db, tenant, conversation_id, after=0):
    return rows(db, f"""
        SELECT {MESSAGE_FIELDS} FROM messages
        WHERE tenant_id=:tenant AND conversation_id=:id AND id>:after ORDER BY id LIMIT 100
    """, tenant=tenant, id=conversation_id, after=after).all()


def add_message(db, tenant, conversation_id, author, body, *, citations=None, action=None):
    record = rows(db, f"""
        INSERT INTO messages (tenant_id,conversation_id,author,body,citations,action)
        VALUES (:tenant,:id,:author,:body,CAST(:citations AS jsonb),:action)
        RETURNING {MESSAGE_FIELDS}
    """, tenant=tenant, id=conversation_id, author=author, body=body,
        citations=json.dumps(citations or []), action=action).one()
    execute(db, """
        UPDATE conversations SET updated_at=now() WHERE tenant_id=:tenant AND id=:id
    """, tenant=tenant, id=conversation_id)
    return record


def interpret(result, sources):
    decision = result.decision
    if result.outcome == "disabled":
        return ("The AI assistant is disabled. You can check availability and book using the appointment form.",
                [], "model_disabled")
    if result.outcome != "ok" or decision is None:
        return ("The AI assistant is temporarily unavailable. The appointment form is available.",
                [], "model_unavailable")
    if decision.action == "booking" and decision.source == 0:
        return ("Use the appointment form to check available times and confirm a booking.", [], "open_booking")
    if decision.action == "answer" and 0 < decision.source <= len(sources):
        evidence = sources[decision.source - 1]
        citation = {field: evidence[field] for field in ("title", "section", "version", "page", "ordinal")}
        citation["document_id"] = str(evidence.document_id)
        citation["quote"] = evidence.body
        return (evidence.body, [citation], None)

    return ("I could not verify that from the approved workspace information.", [], "abstained")


DIRECT_BOOKING_REQUEST = re.compile(
    r"^(?:i (?:want|would like) to|can you|could you|please)\b[^.!?]{0,120}"
    r"\b(?:book|booking form|check appointment availability|schedule|check availability)\b[^.!?]{0,100}",
    re.I,
)


HUMAN_REQUEST = re.compile(r"\b(?:talk to a (?:person|human)|speak to (?:staff|a (?:person|human)))\b", re.I)


@lru_cache(maxsize=1)
def escalation_topics():
    packs = json.loads((ROOT / "fixtures/workspaces.json").read_text(encoding="utf-8"))
    return {pack["slug"]: tuple(pack.get("escalation_topics", ())) for pack in packs}


def should_handoff(workspace, text):
    return HUMAN_REQUEST.search(text) or any(
        re.search(r"(?<!\w)" + re.escape(topic) + r"(?!\w)", text, re.I)
        for topic in escalation_topics().get(workspace, ())
    )


def answer(db, public, question):
    active = conversation(db, public.tenant_id, public.id, lock=True)
    customer_message = add_message(db, public.tenant_id, active.id, "customer", question)
    if active.state == "open" and should_handoff(public.slug, question):
        result = request_human(db, public.tenant_id, active, public.id, "Requires staff review", "high")
        db.commit()
        return {"customer": customer_message, "assistant": None, "state": result["state"]}
    settings = config()
    if active.state != "open":
        db.commit()
        return {"customer": customer_message, "assistant": None, "state": active.state}
    sources = retrieve(db, public.tenant_id, question) if settings.configured else []
    db.commit()

    result = decide(settings, question, sources)
    latest = conversation(db, public.tenant_id, public.id, lock=True)
    if latest.id != active.id:
        raise HTTPException(409, "Conversation changed")
    if settings.configured:
        execute(db, """
            INSERT INTO usage_events (tenant_id,conversation_id,provider,model,prompt_version,outcome,
                                     latency_ms,prompt_tokens,completion_tokens)
            VALUES (:tenant,:id,:provider,:model,:prompt,:outcome,:latency,:input,:output)
        """, tenant=public.tenant_id, id=active.id, provider=settings.provider, model=settings.name,
            prompt=PROMPT_VERSION, outcome=result.outcome, latency=result.latency_ms,
            input=result.prompt_tokens, output=result.completion_tokens)
    if latest.state != "open" or latest.version != active.version:
        db.commit()
        return {"customer": customer_message, "assistant": None, "state": latest.state}
    body, citations, action = interpret(result, sources)
    author = "assistant" if result.outcome == "ok" else "system"
    if action != "open_booking" and result.outcome == "ok" and DIRECT_BOOKING_REQUEST.match(question) and re.search(
        r"\b(?:appointment|service|tour|inspection)\b", question, re.I
    ):
        body, citations, action = "Use the appointment form to check available times and confirm a booking.", [], "open_booking"
        author = "system"
    reply = add_message(db, public.tenant_id, active.id, author,
                        body, citations=citations, action=action)
    db.commit()
    return {"customer": customer_message, "assistant": reply, "state": latest.state}
