from datetime import date, timedelta
from typing import Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .db import execute, rows
from .foundation import Staff
from .recovery_mail import MailRelay
from .scheduling import clock
from .scheduling_api import Booking, Public, SESSION_URL, StartSession
from .security import Database, digest, limit
from .waitlist import act_on_offer, app_url, lookup_offer

router = APIRouter()
ENTRIES = """
    SELECT e.id,e.email,s.name AS service_name,e.date_from,e.date_until,e.period,e.created_at,
           e.closed_at,o.status AS offer_status,o.sent_at,h.starts_at,h.expires_at
    FROM waitlist_entries e JOIN services s ON (s.tenant_id,s.id)=(e.tenant_id,e.service_id)
    LEFT JOIN LATERAL (
       SELECT offer.status,offer.sent_at,offer.hold_id FROM waitlist_offers offer
       WHERE (offer.tenant_id,offer.entry_id)=(e.tenant_id,e.id)
       ORDER BY offer.created_at DESC,offer.id DESC LIMIT 1
    ) o ON true
    LEFT JOIN availability_holds h ON (h.tenant_id,h.id)=(e.tenant_id,o.hold_id)
    WHERE e.tenant_id=:tenant
"""


class WaitlistRequest(BaseModel, extra="forbid"):
    service_id: UUID
    date_from: date
    date_until: date
    period: Literal["any", "morning", "afternoon"]
    consent: Literal[True]


class OfferCode(StartSession):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class ApproveOffer(OfferCode):
    approved: Literal[True]


def require_verified(public):
    if not public.verified_email:
        raise HTTPException(403, "Verify your email to use the waitlist.")


@router.get(SESSION_URL + "/waitlist")
def customer_waitlist(db: Database, public: Public):
    require_verified(public)
    return rows(db, ENTRIES + " AND e.email=:email ORDER BY e.created_at DESC LIMIT 30",
                tenant=public.tenant_id, email=public.verified_email).all()


@router.post(SESSION_URL + "/waitlist", status_code=201)
def join_waitlist(form: WaitlistRequest, db: Database, public: Public):
    require_verified(public)
    if not app_url():
        raise HTTPException(503, "The waitlist is temporarily unavailable.")
    MailRelay.configured(demo=public.is_demo)
    today = clock(db).astimezone(ZoneInfo(public.timezone)).date()
    if not today <= form.date_from <= form.date_until <= today + timedelta(days=90):
        raise HTTPException(422, "Choose dates from today through the next 90 days.")
    if (form.date_until - form.date_from).days > 13:
        raise HTTPException(422, "Choose a date range of up to 14 days.")
    if not execute(db, """
        SELECT 1 FROM service_resources WHERE tenant_id=:tenant AND service_id=:service
    """, tenant=public.tenant_id, service=form.service_id).first():
        raise HTTPException(404, "Service not found.")
    execute(db, """
        UPDATE waitlist_entries SET closed_at=now()
        WHERE tenant_id=:tenant AND email=:email AND closed_at IS NULL AND date_until<:today
    """, tenant=public.tenant_id, email=public.verified_email, today=today)
    entry = execute(db, """
        INSERT INTO waitlist_entries (tenant_id,id,service_id,email,date_from,date_until,period)
        VALUES (:tenant,:id,:service,:email,:start,:end,:period)
        ON CONFLICT (tenant_id,email,service_id) WHERE closed_at IS NULL DO NOTHING RETURNING id
    """, tenant=public.tenant_id, id=uuid4(), service=form.service_id, email=public.verified_email,
        start=form.date_from, end=form.date_until, period=form.period).scalar_one_or_none()
    if entry is None:
        raise HTTPException(409, "You already have a waitlist request for this service.")
    db.commit()
    return {"id": entry}


@router.post(SESSION_URL + "/waitlist/{entry_id}/leave")
def leave_waitlist(entry_id: UUID, db: Database, public: Public):
    require_verified(public)
    entry = rows(db, """
        SELECT closed_at FROM waitlist_entries
        WHERE tenant_id=:tenant AND id=:id AND email=:email FOR UPDATE
    """, tenant=public.tenant_id, id=entry_id, email=public.verified_email).one_or_none()
    if entry is None:
        raise HTTPException(404, "Waitlist request not found.")
    if execute(db, """
        SELECT 1 FROM waitlist_offers WHERE tenant_id=:tenant AND entry_id=:id AND status='offered'
    """, tenant=public.tenant_id, id=entry_id).first():
        raise HTTPException(409, "Pass on the active offer from your email first.")
    execute(db, """
        UPDATE waitlist_entries SET closed_at=COALESCE(closed_at,now()) WHERE tenant_id=:tenant AND id=:id
    """, tenant=public.tenant_id, id=entry_id)
    db.commit()
    return {"status": "closed"}


@router.post("/public/waitlist/offers/review")
def review_offer(form: OfferCode, request: Request, db: Database):
    limit(db, request, "waitlist-review", 30)
    offer = lookup_offer(db, form.workspace, digest(form.code))
    status = offer.status
    if status == "offered" and offer.expires_at <= clock(db):
        status = "expired"
    return {
        "service_name": offer.service_name, "resource_name": offer.resource_name, "status": status,
        "starts_at": offer.starts_at, "expires_at": offer.expires_at, "timezone": offer.timezone,
    }


@router.post("/public/waitlist/offers/claim", response_model=Booking)
def claim_offer(form: ApproveOffer, request: Request, db: Database):
    limit(db, request, "waitlist-action", 20)
    return act_on_offer(db, lookup_offer(db, form.workspace, digest(form.code)), "claim")


@router.post("/public/waitlist/offers/pass")
def pass_offer(form: OfferCode, request: Request, db: Database):
    limit(db, request, "waitlist-action", 20)
    return act_on_offer(db, lookup_offer(db, form.workspace, digest(form.code)), "pass")


@router.get("/waitlist")
def staff_waitlist(db: Database, staff: Staff):
    today = clock(db).astimezone(ZoneInfo(staff.timezone)).date()
    return {
        "entries": rows(db, ENTRIES + " ORDER BY e.created_at DESC LIMIT 50", tenant=staff.tenant_id).all(),
        "summary": dict(rows(db, """
            SELECT
              (SELECT count(*) FROM waitlist_entries e WHERE e.tenant_id=:tenant AND e.closed_at IS NULL
                  AND e.date_until>=:today AND NOT EXISTS (
                      SELECT 1 FROM waitlist_offers o WHERE (o.tenant_id,o.entry_id)=(e.tenant_id,e.id)
                      AND o.status='offered')) AS waiting,
              count(*) FILTER (WHERE status='offered') AS offered,
              count(*) FILTER (WHERE status='claimed') AS recovered
            FROM waitlist_offers WHERE tenant_id=:tenant
        """, tenant=staff.tenant_id, today=today).one()),
    }
