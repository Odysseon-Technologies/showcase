from datetime import time
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field

from .conversation_api import Question
from .conversations import add_message, conversation, list_messages
from .db import execute, rows
from .foundation import Admin, Staff
from .operations import audit, check_assignment, check_version, lock_conversation, request_human, transition
from .scheduling_api import SESSION_URL, Public
from .security import Database, OPERATE_ROLES, require_roles

router = APIRouter()
Operator = Annotated[object, Depends(require_roles(OPERATE_ROLES))]
Manager = Annotated[object, Depends(require_roles({"admin","supervisor"}))]
State = Literal["open", "queued", "human"]


class Versioned(BaseModel, extra="forbid"):
    version: int = Field(ge=1, le=2147483647)


class Reply(Question, Versioned):
    pass


class TicketChange(Versioned):
    state: Literal["open", "resolved"]


class ServiceChange(Versioned):
    name: str = Field(min_length=1, max_length=120)
    duration_minutes: int = Field(ge=5, le=480)


class ScheduleChange(Versioned):
    opens: time
    closes: time


@router.post(SESSION_URL + "/handoff")
def handoff(db: Database, public: Public):
    active = conversation(db, public.tenant_id, public.id, lock=True)
    result = request_human(db, public.tenant_id, active, public.id, "Customer requested staff", "normal")
    db.commit()
    return result


@router.get("/conversations")
def inbox(db: Database, staff: Staff, state: State | None = None, assignee: UUID | None = None,
          before_time: AwareDatetime | None = None, before_id: UUID | None = None):
    if (before_time is None) != (before_id is None):
        raise HTTPException(422, "Provide both conversation cursor fields")
    filters = ["c.tenant_id=:tenant"]
    if state:
        filters.append("c.state=:state")
    if assignee is not None:
        filters.append("c.assignee_id=:assignee")
    if before_time is not None:
        filters.append("(c.updated_at,c.id)<(:time,:id)")
    return rows(db, """
        SELECT c.id,c.state,c.version,c.assignee_id,c.updated_at,t.topic,
               m.author,m.body AS latest_message
        FROM conversations c
        LEFT JOIN tickets t ON (c.tenant_id,c.id)=(t.tenant_id,t.conversation_id) AND t.state='open'
        LEFT JOIN LATERAL (SELECT author,body FROM messages m
            WHERE (c.tenant_id,c.id)=(m.tenant_id,m.conversation_id) ORDER BY m.id DESC LIMIT 1) m ON true
        WHERE
    """ + " AND ".join(filters) + " ORDER BY c.updated_at DESC,c.id DESC LIMIT 50",
        tenant=staff.tenant_id, state=state, assignee=assignee, time=before_time, id=before_id).all()


@router.get("/conversations/{conversation_id}")
def thread(conversation_id: UUID, db: Database, staff: Staff,
           after: int = Query(default=0, ge=0, le=9223372036854775807)):
    item = rows(db, """
        SELECT c.id,c.state,c.version,c.assignee_id,c.updated_at,assigned.email AS assignee_email
        FROM conversations c LEFT JOIN staff_users assigned ON assigned.id=c.assignee_id
        WHERE c.tenant_id=:tenant AND c.id=:id
    """, tenant=staff.tenant_id, id=conversation_id).one_or_none()
    if item is None:
        raise HTTPException(404, "Conversation not found")
    tickets = rows(db, """
        SELECT id,topic,priority,state,version FROM tickets WHERE tenant_id=:tenant AND conversation_id=:id
        ORDER BY created_at DESC LIMIT 50
    """, tenant=staff.tenant_id, id=conversation_id).all()
    contacts = rows(db, """
        SELECT customer.id,customer.email FROM customers customer JOIN conversations c
        ON (customer.tenant_id,customer.session_id)=(c.tenant_id,c.session_id)
        WHERE c.tenant_id=:tenant AND c.id=:id ORDER BY customer.created_at DESC LIMIT 50
    """, tenant=staff.tenant_id, id=conversation_id).all()
    operations = rows(db, """
        SELECT provider,model,outcome,latency_ms,created_at FROM usage_events
        WHERE tenant_id=:tenant AND conversation_id=:id ORDER BY id DESC LIMIT 20
    """, tenant=staff.tenant_id, id=conversation_id).all()
    return {"conversation": dict(item), "messages": list_messages(db, staff.tenant_id, conversation_id, after),
            "tickets": tickets, "contacts": contacts, "model_calls": operations}


@router.post("/conversations/{conversation_id}/takeover")
def takeover(conversation_id: UUID, form: Versioned, db: Database, staff: Operator):
    item = transition(db, staff, conversation_id, form.version, "human")
    db.commit()
    return dict(item)


@router.post("/conversations/{conversation_id}/resume")
def resume(conversation_id: UUID, form: Versioned, db: Database, staff: Operator):
    item = transition(db, staff, conversation_id, form.version, "open")
    db.commit()
    return dict(item)


@router.post("/conversations/{conversation_id}/reply")
def reply(conversation_id: UUID, form: Reply, db: Database, staff: Operator):
    item = lock_conversation(db, staff.tenant_id, conversation_id)
    check_version(item.version, form.version)
    check_assignment(item, staff)
    if item.state != "human" or item.assignee_id != staff.user_id:
        raise HTTPException(409, "Take over the conversation before replying")
    record = add_message(db, staff.tenant_id, conversation_id, "operator", form.text)
    db.commit()
    return dict(record)


@router.get("/tickets")
def tickets(db: Database, staff: Staff, state: Literal["open","resolved"] | None = None):
    where = " AND state=:state" if state else ""
    return rows(db, """
        SELECT id,conversation_id,topic,priority,state,version,assignee_id,updated_at
        FROM tickets WHERE tenant_id=:tenant
    """ + where + " ORDER BY updated_at DESC,id DESC LIMIT 50", tenant=staff.tenant_id, state=state).all()


@router.patch("/tickets/{ticket_id}")
def update_ticket(ticket_id: UUID, form: TicketChange, db: Database, staff: Operator):
    ticket = rows(db, "SELECT conversation_id FROM tickets WHERE tenant_id=:tenant AND id=:id",
                  tenant=staff.tenant_id, id=ticket_id).one_or_none()
    if ticket is None:
        raise HTTPException(404, "Ticket not found")
    active = lock_conversation(db, staff.tenant_id, ticket.conversation_id)
    check_assignment(active, staff)
    current = rows(db, "SELECT version,state FROM tickets WHERE tenant_id=:tenant AND id=:id FOR UPDATE",
                   tenant=staff.tenant_id, id=ticket_id).one()
    check_version(current.version, form.version)
    if form.state == "open" and current.state == "resolved" and rows(db, """
        SELECT id FROM tickets WHERE tenant_id=:tenant AND conversation_id=:id AND state='open'
    """, tenant=staff.tenant_id, id=active.id).one_or_none() is not None:
        raise HTTPException(409, "An open ticket already exists for this conversation")
    updated = rows(db, """
        UPDATE tickets SET state=:state,version=version+1,updated_at=now()
        WHERE tenant_id=:tenant AND id=:id RETURNING id,state,version
    """, state=form.state, tenant=staff.tenant_id, id=ticket_id).one()
    audit(db, staff.tenant_id, ticket_id, "ticket." + form.state, "staff", staff.user_id)
    db.commit()
    return dict(updated)


@router.get("/customers")
def customers(db: Database, staff: Staff, before: UUID | None = None):
    where = " AND c.id < :before" if before is not None else ""
    return rows(db, """
        SELECT c.id,c.email,c.created_at,count(b.id) AS booking_count
        FROM customers c LEFT JOIN bookings b ON (c.tenant_id,c.id)=(b.tenant_id,b.customer_id)
        WHERE c.tenant_id=:tenant
    """ + where + " GROUP BY c.tenant_id,c.id ORDER BY c.id DESC LIMIT 50",
        tenant=staff.tenant_id, before=before).all()


@router.get("/leads")
def leads(db: Database, staff: Staff, before: UUID | None = None):
    where = " AND l.id < :before" if before is not None else ""
    return rows(db, """
        SELECT l.id,l.stage,l.source,l.conversation_id,l.booking_id,l.created_at,c.email
        FROM leads l JOIN customers c ON (l.tenant_id,l.customer_id)=(c.tenant_id,c.id)
        WHERE l.tenant_id=:tenant
    """ + where + " ORDER BY l.id DESC LIMIT 50", tenant=staff.tenant_id, before=before).all()


@router.get("/settings")
def settings(db: Database, staff: Staff):
    services = rows(db, """
        SELECT id,name,duration_minutes,version FROM services WHERE tenant_id=:tenant ORDER BY name
    """, tenant=staff.tenant_id).all()
    schedule = rows(db, """
        SELECT r.id AS resource_id,r.name,sc.weekday,sc.opens,sc.closes,sc.version
        FROM schedule_rules sc JOIN resources r ON (sc.tenant_id,sc.resource_id)=(r.tenant_id,r.id)
        WHERE sc.tenant_id=:tenant ORDER BY r.name,sc.weekday
    """, tenant=staff.tenant_id).all()
    return {"timezone": staff.timezone, "services": services, "schedule": schedule}


@router.patch("/settings/services/{service_id}")
def change_service(service_id: UUID, form: ServiceChange, db: Database, staff: Manager):
    item = rows(db, """
        SELECT id,version FROM services WHERE tenant_id=:tenant AND id=:id FOR UPDATE
    """, tenant=staff.tenant_id, id=service_id).one_or_none()
    if item is None:
        raise HTTPException(404, "Service not found")
    check_version(item.version, form.version)
    updated = rows(db, """
        UPDATE services SET name=:name,duration_minutes=:duration,version=version+1,updated_at=now()
        WHERE tenant_id=:tenant AND id=:id RETURNING id,name,duration_minutes,version
    """, tenant=staff.tenant_id, id=service_id, name=form.name.strip(), duration=form.duration_minutes).one()
    audit(db, staff.tenant_id, service_id, "settings.service_updated", "staff", staff.user_id)
    db.commit()
    return dict(updated)


@router.patch("/settings/resources/{resource_id}/hours/{weekday}")
def change_hours(resource_id: UUID, weekday: int, form: ScheduleChange, db: Database, staff: Manager):
    if not 0 <= weekday <= 6 or form.closes <= form.opens or form.opens.tzinfo or form.closes.tzinfo:
        raise HTTPException(422, "Choose valid opening and closing times in the workspace timezone")
    resource = rows(db, """
        SELECT id FROM resources WHERE tenant_id=:tenant AND id=:id FOR UPDATE
    """, tenant=staff.tenant_id, id=resource_id).one_or_none()
    if resource is None:
        raise HTTPException(404, "Resource not found")
    item = rows(db, """
        SELECT version FROM schedule_rules WHERE tenant_id=:tenant AND resource_id=:id AND weekday=:weekday
    """, tenant=staff.tenant_id, id=resource_id, weekday=weekday).one_or_none()
    if item is None:
        raise HTTPException(404, "Hours not found")
    check_version(item.version, form.version)
    updated = rows(db, """
        UPDATE schedule_rules SET opens=:opens,closes=:closes,version=version+1,updated_at=now()
        WHERE tenant_id=:tenant AND resource_id=:id AND weekday=:weekday
        RETURNING resource_id,weekday,opens,closes,version
    """, opens=form.opens, closes=form.closes, tenant=staff.tenant_id, id=resource_id, weekday=weekday).one()
    audit(db, staff.tenant_id, resource_id, "settings.hours_updated", "staff", staff.user_id)
    db.commit()
    return dict(updated)


class MembershipChange(BaseModel, extra="forbid"):
    role: Literal["admin", "supervisor", "operator", "viewer"]
    last_updated: AwareDatetime


@router.get("/settings/memberships")
def memberships(db: Database, staff: Admin):
    return rows(db, """
        SELECT m.user_id,u.email,m.role,m.updated_at
        FROM memberships m JOIN staff_users u ON u.id=m.user_id
        WHERE m.tenant_id=:tenant ORDER BY u.email LIMIT 100
    """, tenant=staff.tenant_id).all()


@router.patch("/settings/memberships/{user_id}")
def change_membership(user_id: UUID, form: MembershipChange, db: Database, staff: Admin):
    execute(db, "SELECT id FROM tenants WHERE id=:tenant FOR UPDATE", tenant=staff.tenant_id)
    actor = rows(db, """
        SELECT role FROM memberships WHERE tenant_id=:tenant AND user_id=:id
    """, tenant=staff.tenant_id, id=staff.user_id).one_or_none()
    if actor is None or actor.role != "admin":
        raise HTTPException(403, "An administrator can change workspace roles")
    member = rows(db, """
        SELECT user_id,role,updated_at FROM memberships WHERE tenant_id=:tenant AND user_id=:id
    """, tenant=staff.tenant_id, id=user_id).one_or_none()
    if member is None:
        raise HTTPException(404, "Workspace member not found")
    check_version(member.updated_at, form.last_updated)
    if member.role == "admin" and form.role != "admin" and execute(db, """
        SELECT count(*) FROM memberships WHERE tenant_id=:tenant AND role='admin'
    """, tenant=staff.tenant_id).scalar_one() == 1:
        raise HTTPException(409, "The workspace requires at least one administrator")
    updated = rows(db, """
        UPDATE memberships SET role=:role,updated_at=clock_timestamp()
        WHERE tenant_id=:tenant AND user_id=:id RETURNING user_id,role,updated_at
    """, role=form.role, tenant=staff.tenant_id, id=user_id).one()
    audit(db, staff.tenant_id, user_id, "settings.role_updated", "staff", staff.user_id)
    db.commit()
    return dict(updated)
