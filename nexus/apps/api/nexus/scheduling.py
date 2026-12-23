from datetime import UTC, date, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from .db import execute, rows
from .security import issue_token
from .operations import record_booking_lead

MAX_RANGE_DAYS = 14
HOLD_MINUTES = 5
HOLD_INTERVAL = timedelta(minutes=HOLD_MINUTES)

BOOKING_FIELDS = """
    b.id, b.service_id, s.name AS service_name, r.name AS resource_name,
    b.starts_at, b.ends_at, b.timezone, b.status, b.version, b.attendance_confirmed_at
"""
BOOKING_TABLE = """
    FROM bookings b JOIN services s ON (s.tenant_id, s.id) = (b.tenant_id, b.service_id)
    JOIN resources r ON (r.tenant_id, r.id) = (b.tenant_id, b.resource_id)
"""


# Customer queries use the original booking session or a mailbox verified in this workspace.
CUSTOMER_BOOKING_ACCESS = """ AND (
    b.session_id=:session OR EXISTS (
        SELECT 1 FROM customers customer
        WHERE (customer.tenant_id,customer.id)=(b.tenant_id,b.customer_id)
          AND customer.email=:verified_email
    )
)"""


def clock(db):
    return execute(db, "SELECT clock_timestamp()").scalar_one()


def list_bookings(db, tenant, *, session_id=None, verified_email=None, before_start=None, before_id=None, status=None):
    if session_id is not None:
        return rows(db, f"""SELECT {BOOKING_FIELDS} {BOOKING_TABLE}
            WHERE b.tenant_id=:tenant {CUSTOMER_BOOKING_ACCESS}
            ORDER BY b.starts_at DESC, b.id DESC LIMIT 50
        """, tenant=tenant, session=session_id, verified_email=verified_email).all()
    query = f"SELECT {BOOKING_FIELDS} {BOOKING_TABLE} WHERE b.tenant_id=:tenant"
    if status is not None:
        query += " AND b.status=:status"
    if before_start is not None:
        query += " AND (b.starts_at, b.id) < (:before_start, :before_id)"
    return rows(db, query + " ORDER BY b.starts_at DESC, b.id DESC LIMIT 50",
                tenant=tenant, before_start=before_start, before_id=before_id, status=status).all()


def utc_boundary(local_date, local_time, zone):
    local = datetime.combine(local_date, local_time)
    candidate = local.replace(tzinfo=zone).astimezone(UTC)
    if candidate.astimezone(zone).replace(tzinfo=None) != local:
        return None
    return candidate


def occupied_intervals(db, tenant, first, last, now):
    return rows(db, """
        SELECT resource_id, starts_at, ends_at FROM bookings
        WHERE tenant_id=:tenant AND status='confirmed' AND starts_at < :last AND ends_at > :first
        UNION ALL
        SELECT h.resource_id, h.starts_at, h.ends_at FROM availability_holds h
        WHERE h.tenant_id=:tenant AND h.applied_at IS NULL
          AND h.starts_at < :last AND h.ends_at > :first
          AND (
              h.expires_at > :now OR (
                  h.expires_at + interval '30 seconds' > :now AND EXISTS (
                    SELECT 1 FROM waitlist_offers o WHERE (o.tenant_id,o.hold_id)=(h.tenant_id,h.id)
                    AND o.status='offered'
                  )
              )
          )
        AND NOT EXISTS (SELECT 1 FROM bookings b WHERE b.tenant_id=h.tenant_id AND b.hold_id=h.id)
    """, tenant=tenant, now=now, first=first, last=last).all()


def scheduled_slots(db, tenant, service_id, start_date, end_date, timezone, now, *, resource_id=None):
    if not 0 <= (end_date - start_date).days < MAX_RANGE_DAYS:
        raise HTTPException(422, "Choose an inclusive date range of up to 14 days")
    zone = ZoneInfo(timezone)
    today = now.astimezone(zone).date()
    if start_date < today or end_date > today + timedelta(days=90):
        raise HTTPException(422, "Choose dates from today through the next 90 days")
    mapping = rows(db, """
        SELECT sr.resource_id, r.name AS resource_name, s.duration_minutes,
               sc.weekday, sc.opens, sc.closes
        FROM service_resources sr
        JOIN services s ON (s.tenant_id, s.id) = (sr.tenant_id, sr.service_id)
        JOIN resources r ON (r.tenant_id, r.id) = (sr.tenant_id, sr.resource_id)
        LEFT JOIN schedule_rules sc ON sc.tenant_id=sr.tenant_id AND sc.resource_id=sr.resource_id
        WHERE sr.tenant_id = :tenant AND sr.service_id = :service
    """, tenant=tenant, service=service_id).all()
    if not mapping:
        exists = execute(db, "SELECT 1 FROM services WHERE tenant_id=:tenant AND id=:id",
                         tenant=tenant, id=service_id).first()
        if exists is None:
            raise HTTPException(404, "Service not found")
        return []

    closures = set(execute(db, """
        SELECT resource_id, local_date FROM schedule_exceptions
        WHERE tenant_id=:tenant AND local_date BETWEEN :start AND :end
    """, tenant=tenant, start=start_date, end=end_date).all())
    first = datetime.combine(start_date, time.min, zone).astimezone(UTC)
    last = datetime.combine(end_date + timedelta(days=1), time.min, zone).astimezone(UTC)
    occupied = occupied_intervals(db, tenant, first, last, now)
    slots = []
    for offset in range((end_date - start_date).days + 1):
        day = start_date + timedelta(days=offset)
        for rule in mapping:
            if rule.weekday != day.weekday() or (rule.resource_id, day) in closures:
                continue
            if resource_id is not None and rule.resource_id != resource_id:
                continue
            starts = utc_boundary(day, rule.opens, zone)
            closes = utc_boundary(day, rule.closes, zone)
            if starts is None or closes is None:
                continue
            duration = timedelta(minutes=rule.duration_minutes)
            while (ends := starts + duration) <= closes:
                if starts > now and not any(busy.resource_id == rule.resource_id and
                                            busy.starts_at < ends and busy.ends_at > starts
                                            for busy in occupied):
                    slots.append({"resource_id": rule.resource_id, "resource_name": rule.resource_name,
                                  "starts_at": starts, "ends_at": ends})
                starts = ends
    return sorted(slots, key=lambda slot: (slot["starts_at"], slot["resource_name"], slot["resource_id"]))


def lock_resource(db, tenant, resource):
    locked = rows(db, "SELECT id FROM resources WHERE tenant_id=:tenant AND id=:resource FOR UPDATE",
                  tenant=tenant, resource=resource).one_or_none()
    if locked is None:
        raise HTTPException(404, "Resource not found")


def prepare(db, public, form):
    tenant = public.tenant_id
    lock_resource(db, tenant, form.resource_id)
    now = clock(db)
    slot = slot_for_hold(db, public, form.service_id, form.resource_id, form.starts_at, now)
    return create_hold(db, public, form.service_id, slot, form.email.lower(), now)


def slot_for_hold(db, public, service_id, resource_id, starts_at, now):
    if public.expires_at <= now:
        raise HTTPException(401, "Public session has expired")
    day = starts_at.astimezone(ZoneInfo(public.timezone)).date()
    slots = scheduled_slots(db, public.tenant_id, service_id, day, day, public.timezone, now,
                            resource_id=resource_id)
    slot = next((candidate for candidate in slots if candidate["starts_at"] == starts_at), None)
    if slot is None:
        raise HTTPException(409, "That slot is unavailable. Refresh availability and choose a new slot.")
    return slot


def create_hold(db, public, service_id, slot, email, now, *, replacement=None, interval=HOLD_INTERVAL, commit=True):
    expires = min(now + interval, public.expires_at, slot["starts_at"])
    if replacement is not None:
        expires = min(expires, replacement.starts_at)
    token, encoded = issue_token()
    hold_id = uuid4()
    execute(db, """
        INSERT INTO availability_holds
        (tenant_id,id,session_id,service_id,resource_id,starts_at,ends_at,expires_at,token_hash,contact_email,
         replacement_booking_id,replacement_version)
        VALUES (:tenant,:id,:session,:service,:resource,:starts,:ends,:expires,:token,:email,:booking,:version)
    """, tenant=public.tenant_id, id=hold_id, session=public.id, service=service_id, resource=slot["resource_id"],
        starts=slot["starts_at"], ends=slot["ends_at"], expires=expires, token=encoded, email=email,
        booking=replacement.id if replacement is not None else None,
        version=replacement.version if replacement is not None else None)
    if commit:
        db.commit()
    return {"id": hold_id, "confirmation_token": token, "expires_at": expires, "slot": slot}


def confirm(db, public, token_digest, *, commit=True):
    hold = rows(db, """
        SELECT * FROM availability_holds WHERE tenant_id=:tenant AND session_id=:session AND token_hash=:token AND replacement_booking_id IS NULL
    """, tenant=public.tenant_id, session=public.id, token=token_digest).one_or_none()
    if hold is None:
        raise HTTPException(404, "Confirmation not found")
    lock_resource(db, public.tenant_id, hold.resource_id)
    now = clock(db)
    if public.expires_at <= now:
        raise HTTPException(401, "Public session has expired")

    existing = booking_by_hold(db, hold.tenant_id, hold.id)
    if existing is not None:
        return existing
    if hold.expires_at <= now:
        raise HTTPException(409, "The hold expired. Please select another slot.")

    customer = execute(db, """
        INSERT INTO customers (tenant_id, id, session_id, email) VALUES (:tenant,:id,:session,:email)
        ON CONFLICT (tenant_id, session_id, email) DO UPDATE SET updated_at=now()
        RETURNING id
    """, tenant=hold.tenant_id, id=uuid4(), session=hold.session_id, email=hold.contact_email).scalar_one()
    execute(db, """
        INSERT INTO contact_consents (tenant_id, customer_id, purpose)
        VALUES (:tenant,:customer,'appointment') ON CONFLICT DO NOTHING
    """, tenant=hold.tenant_id, customer=customer)
    booking_id = uuid4()
    try:
        execute(db, """
            INSERT INTO bookings
            (tenant_id,id,session_id,service_id,resource_id,customer_id,hold_id,starts_at,ends_at,timezone)
            VALUES (:tenant,:id,:session,:service,:resource,:customer,:hold,:starts,:ends,:timezone)
        """, tenant=hold.tenant_id, id=booking_id, session=hold.session_id, service=hold.service_id,
            resource=hold.resource_id, customer=customer, hold=hold.id, starts=hold.starts_at,
            ends=hold.ends_at, timezone=public.timezone)
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) != "23P01":
            raise
        raise HTTPException(409, "That slot has already been booked") from None

    record_booking_lead(db, hold.tenant_id, booking_id, customer, hold.session_id)
    record_booking_event(db, hold.tenant_id, booking_id, "confirmed", "public_session", public.id)
    result = booking_by_hold(db, hold.tenant_id, hold.id)
    if commit:
        db.commit()
    return result


def booking_by_hold(db, tenant, hold_id):
    return rows(db, f"""
        SELECT {BOOKING_FIELDS} {BOOKING_TABLE}
        WHERE b.tenant_id=:tenant AND b.hold_id=:hold
    """, tenant=tenant, hold=hold_id).one_or_none()


def booking_by_id(db, tenant, booking_id):
    return rows(db, f"""
        SELECT {BOOKING_FIELDS} {BOOKING_TABLE} WHERE b.tenant_id=:tenant AND b.id=:booking
    """, tenant=tenant, booking=booking_id).one_or_none()


def record_booking_event(db, tenant, booking_id, kind, actor_kind, actor_id, *, previous=None):
    execute(db, """
        INSERT INTO booking_events (tenant_id,booking_id,kind,actor_id,actor_kind,slot_start,slot_end,
                                    previous_slot_start,previous_slot_end)
        SELECT tenant_id,id,:kind,:actor,:actor_kind,starts_at,ends_at,:previous_start,:previous_end
        FROM bookings WHERE tenant_id=:tenant AND id=:booking
    """, tenant=tenant, booking=booking_id, kind=kind, actor=actor_id, actor_kind=actor_kind,
        previous_start=previous.starts_at if previous is not None else None,
        previous_end=previous.ends_at if previous is not None else None)
    execute(db, """
        INSERT INTO audit_events (tenant_id, kind, subject_id, actor_kind, actor_id)
        VALUES (:tenant,:kind,:booking,:actor_kind,:actor)
    """, tenant=tenant, booking=booking_id, kind=f"booking.{kind}", actor_kind=actor_kind, actor=actor_id)
