"""Match verified requests to cancelled slots and confirm offers through scheduling."""
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .config import app_origin
from .customer_sessions import create_session
from .db import execute, rows
from .scheduling import booking_by_hold, clock, confirm, create_hold, lock_resource, scheduled_slots
from .security import issue_token

OFFER_INTERVAL = timedelta(minutes=10)
OFFER_FIELDS = """
    SELECT o.id,o.tenant_id,o.entry_id,o.opening_id,o.status,o.sent_at,o.attempts,o.delivery_code,
           h.id AS hold_id,h.session_id,h.token_hash AS hold_token,h.resource_id,h.starts_at,h.ends_at,h.expires_at,
           e.email,s.name AS service_name,r.name AS resource_name,
           t.id AS workspace_id,t.slug,t.name AS workspace_name,t.timezone,t.is_demo
    FROM waitlist_offers o
    JOIN availability_holds h ON (h.tenant_id,h.id)=(o.tenant_id,o.hold_id)
    JOIN waitlist_entries e ON (e.tenant_id,e.id)=(o.tenant_id,o.entry_id)
    JOIN tenants t ON t.id=o.tenant_id
    JOIN services s ON (s.tenant_id,s.id)=(e.tenant_id,e.service_id)
    JOIN resources r ON (r.tenant_id,r.id)=(h.tenant_id,h.resource_id)
"""


def app_url():
    return app_origin("WAITLIST_APP_URL")


def offer_opening(db, tenant_id, opening_id, now):
    """Run with the cancelled booking's resource locked, before releasing the slot."""
    if not app_url():
        return
    opening = rows(db, """
        SELECT b.service_id,b.resource_id,b.starts_at,b.ends_at,b.timezone,c.email
        FROM bookings b
        JOIN customers c ON (c.tenant_id,c.id)=(b.tenant_id,b.customer_id)
        WHERE b.tenant_id=:tenant AND b.id=:booking AND b.status='cancelled'
    """, tenant=tenant_id, booking=opening_id).one_or_none()
    if opening is None or opening.starts_at <= now:
        return
    local = opening.starts_at.astimezone(ZoneInfo(opening.timezone))
    if local.date() > now.astimezone(ZoneInfo(opening.timezone)).date() + timedelta(days=90):
        return
    entry = rows(db, """
        SELECT e.id,e.email FROM waitlist_entries e
        WHERE e.tenant_id=:tenant AND e.service_id=:service AND e.closed_at IS NULL
          AND :day BETWEEN e.date_from AND e.date_until
          AND e.period IN ('any',:period) AND e.email<>:cancelled_email
          AND NOT EXISTS (
            SELECT 1 FROM waitlist_offers o WHERE (o.tenant_id,o.entry_id)=(e.tenant_id,e.id)
              AND (o.opening_id=:opening OR o.status='offered')
          )
        ORDER BY e.created_at,e.id LIMIT 1 FOR UPDATE OF e SKIP LOCKED
    """, tenant=tenant_id, service=opening.service_id, day=local.date(),
        period="morning" if local.hour < 12 else "afternoon", cancelled_email=opening.email,
        opening=opening_id).one_or_none()
    if entry is None:
        return
    slots = scheduled_slots(db, tenant_id, opening.service_id, local.date(), local.date(),
                            opening.timezone, now, resource_id=opening.resource_id)
    slot = next((item for item in slots if item["starts_at"] == opening.starts_at
                 and item["ends_at"] == opening.ends_at), None)
    if slot is None:
        return
    tenant = SimpleNamespace(id=tenant_id)
    # The claim uses the email code. The backing session and hold bearer tokens stay server-side.
    session_id = create_session(db, tenant, verified_email=entry.email, commit=False, with_workspace=False)["id"]
    public = SimpleNamespace(id=session_id, tenant_id=tenant_id, expires_at=now + timedelta(hours=2))
    hold = create_hold(db, public, opening.service_id, slot, entry.email, now, interval=OFFER_INTERVAL, commit=False)
    code, encoded = issue_token()
    execute(db, """
        INSERT INTO waitlist_offers (tenant_id,id,entry_id,opening_id,hold_id,token_hash,delivery_code)
        VALUES (:tenant,:id,:entry,:opening,:hold,:token,:code)
    """, tenant=tenant_id, id=uuid4(), entry=entry.id, opening=opening_id, hold=hold["id"], token=encoded, code=code)


def lookup_offer(db, workspace, token_hash):
    offer = rows(db, OFFER_FIELDS + " WHERE t.slug=:workspace AND o.token_hash=:token",
                 workspace=workspace, token=token_hash).one_or_none()
    if offer is None:
        raise HTTPException(404, "Waitlist offer not found.")
    return offer


def lock_offer(db, offer):
    lock_resource(db, offer.tenant_id, offer.resource_id)
    return rows(db, OFFER_FIELDS + " WHERE o.tenant_id=:tenant AND o.id=:id FOR UPDATE OF o",
                tenant=offer.tenant_id, id=offer.id).one()


def advance_offer(db, offer, now, status):
    execute(db, """
        UPDATE waitlist_offers SET status=:status,delivery_code=NULL WHERE tenant_id=:tenant AND id=:id
    """, tenant=offer.tenant_id, id=offer.id, status=status)
    execute(db, """
        UPDATE availability_holds SET expires_at=LEAST(expires_at,:now) WHERE tenant_id=:tenant AND id=:hold
    """, tenant=offer.tenant_id, hold=offer.hold_id, now=now)
    offer_opening(db, offer.tenant_id, offer.opening_id, now)


def act_on_offer(db, offer, action):
    offer = lock_offer(db, offer)
    now = clock(db)
    if offer.status == "claimed" and action == "claim":
        return booking_by_hold(db, offer.tenant_id, offer.hold_id)
    if offer.status == "passed" and action == "pass":
        return {"status": "passed"}
    if offer.status != "offered" or offer.expires_at <= now:
        raise HTTPException(409, "This offer is no longer available.")
    if action == "pass":
        advance_offer(db, offer, now, "passed")
        db.commit()
        return {"status": "passed"}
    public = SimpleNamespace(id=offer.session_id, tenant_id=offer.tenant_id,
                             expires_at=offer.expires_at, timezone=offer.timezone)
    booking = confirm(db, public, offer.hold_token, commit=False)
    execute(db, """
        UPDATE waitlist_offers SET status='claimed',delivery_code=NULL WHERE tenant_id=:tenant AND id=:id
    """, tenant=offer.tenant_id, id=offer.id)
    execute(db, """
        UPDATE waitlist_entries SET closed_at=:now WHERE tenant_id=:tenant AND id=:entry
    """, tenant=offer.tenant_id, entry=offer.entry_id, now=now)
    db.commit()
    return booking
