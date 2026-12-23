"""Human handoff, optimistic staff updates and appointment CRM records."""
from uuid import uuid4

from fastapi import HTTPException

from .db import execute, rows


def audit(db, tenant, subject, kind, actor_kind, actor):
    execute(db, """
        INSERT INTO audit_events (tenant_id,kind,subject_id,actor_kind,actor_id)
        VALUES (:tenant,:kind,:subject,:actor_kind,:actor)
    """, tenant=tenant, kind=kind, subject=subject, actor_kind=actor_kind, actor=actor)


def lock_conversation(db, tenant, conversation_id):
    record = rows(db, """
        SELECT id,state,version,assignee_id FROM conversations WHERE tenant_id=:tenant AND id=:id FOR UPDATE
    """, tenant=tenant, id=conversation_id).one_or_none()
    if record is None:
        raise HTTPException(404, "Conversation not found")
    return record


def request_human(db, tenant, active, session_id, topic, priority):
    if active.state == "open":
        updated = rows(db, """
            UPDATE conversations SET state='queued',version=version+1,updated_at=now()
            WHERE tenant_id=:tenant AND id=:id RETURNING id,state,version,assignee_id
        """, tenant=tenant, id=active.id).one()
        audit(db, tenant, active.id, "conversation.handoff_requested", "public_session", session_id)
    else:
        updated = active
    ticket = rows(db, """
        INSERT INTO tickets (tenant_id,id,conversation_id,topic,priority)
        VALUES (:tenant,:id,:conversation,:topic,:priority)
        ON CONFLICT (tenant_id,conversation_id) WHERE state='open' DO UPDATE
        SET priority=CASE WHEN excluded.priority='high' THEN 'high' ELSE tickets.priority END
        RETURNING id,priority,state
    """, tenant=tenant, id=uuid4(), conversation=active.id, topic=topic, priority=priority).one()
    return {"state": updated.state, "ticket": dict(ticket)}


def check_version(current, expected):
    if current != expected:
        raise HTTPException(409, "This record changed. Refresh and try again.")


def check_assignment(active, staff):
    if active.assignee_id not in (None, staff.user_id) and staff.role == "operator":
        raise HTTPException(403, "Only the assigned operator or a supervisor can update this conversation")


def transition(db, staff, conversation_id, expected, state):
    active = lock_conversation(db, staff.tenant_id, conversation_id)
    check_version(active.version, expected)
    check_assignment(active, staff)
    if active.state == state and (state != "human" or active.assignee_id == staff.user_id):
        return active
    assert state in {"open", "human"}
    assignee = staff.user_id if state == "human" else None
    updated = rows(db, """
        UPDATE conversations SET state=:state,assignee_id=:assignee,version=version+1,updated_at=now()
        WHERE tenant_id=:tenant AND id=:id RETURNING id,state,version,assignee_id
    """, state=state, assignee=assignee, tenant=staff.tenant_id, id=conversation_id).one()
    execute(db, """
        UPDATE tickets SET assignee_id=:assignee,version=version+1,updated_at=now()
        WHERE tenant_id=:tenant AND conversation_id=:id AND state='open'
    """, assignee=assignee, tenant=staff.tenant_id, id=conversation_id)
    audit(db, staff.tenant_id, conversation_id,
          "conversation.takeover" if state == "human" else "conversation.resumed", "staff", staff.user_id)
    return updated


def record_booking_lead(db, tenant, booking, customer, session):
    execute(db, """
        INSERT INTO leads (tenant_id,id,customer_id,conversation_id,booking_id)
        SELECT :tenant,:id,:customer,c.id,:booking
        FROM conversations c WHERE c.tenant_id=:tenant AND c.session_id=:session
        ON CONFLICT (tenant_id,booking_id) DO NOTHING
    """, tenant=tenant, id=booking, customer=customer, booking=booking, session=session)
