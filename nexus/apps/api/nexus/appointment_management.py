"""Keep customer booking changes scoped to the authenticated appointment session."""
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from .db import execute, rows
from .operations import check_version
from .scheduling import (
    BOOKING_FIELDS, BOOKING_TABLE, CUSTOMER_BOOKING_ACCESS, booking_by_id, clock, create_hold, lock_resource, record_booking_event,
    slot_for_hold,
)


def booking_record(db, tenant_id, booking_id, *, session_id=None, verified_email=None, lock=False):
    session_filter = CUSTOMER_BOOKING_ACCESS if session_id is not None else ""
    for_update = " FOR UPDATE" if lock else ""
    booking = rows(db, """
        SELECT b.id,b.resource_id,b.service_id,b.customer_id,b.starts_at,b.ends_at,b.status,b.version FROM bookings b
        WHERE b.tenant_id=:tenant AND b.id=:booking
    """ + session_filter + for_update, tenant=tenant_id, booking=booking_id, session=session_id, verified_email=verified_email).one_or_none()
    if booking is None:
        raise HTTPException(404, "Booking not found")
    return booking


def lock_booking(db, tenant_id, booking_id, *, session_id=None, verified_email=None, new_resource=None):
    initial = booking_record(db, tenant_id, booking_id, session_id=session_id, verified_email=verified_email)
    resources = {initial.resource_id}
    if new_resource is not None:
        resources.add(new_resource)
    for resource in sorted(resources):
        lock_resource(db, tenant_id, resource)
    current = booking_record(db, tenant_id, booking_id, session_id=session_id, verified_email=verified_email, lock=True)
    if current.resource_id not in resources:
        raise HTTPException(409, "This booking moved. Refresh it and try again.")
    return current


def require_future_booking(current, expected, now):
    check_version(current.version, expected)
    if current.status != "confirmed":
        raise HTTPException(409, "Only confirmed appointments can be changed.")
    if current.starts_at <= now:
        raise HTTPException(409, "This appointment has already started.")


def expire_replacement_holds(db, tenant_id, booking_id, now):
    execute(db, """
        UPDATE availability_holds SET expires_at=:now
        WHERE tenant_id=:tenant AND replacement_booking_id=:booking AND applied_at IS NULL AND expires_at>:now
    """, tenant=tenant_id, booking=booking_id, now=now)


def prepare_reschedule(db, public, booking_id, form):
    current = lock_booking(db, public.tenant_id, booking_id, session_id=public.id, verified_email=public.verified_email, new_resource=form.resource_id)
    now = clock(db)
    require_future_booking(current, form.version, now)
    expire_replacement_holds(db, public.tenant_id, booking_id, now)
    slot = slot_for_hold(db, public, current.service_id, form.resource_id, form.starts_at, now)
    email = execute(db, """
        SELECT email FROM customers WHERE tenant_id=:tenant AND id=:customer
    """, tenant=public.tenant_id, customer=current.customer_id).scalar_one()
    return create_hold(db, public, current.service_id, slot, email, now, replacement=current)


def confirm_reschedule(db, public, booking_id, token_digest, *, expected_version=None):
    conditions = {"tenant": public.tenant_id, "session": public.id, "booking": booking_id, "token": token_digest}
    query = """
        SELECT id,resource_id,starts_at,ends_at,expires_at,replacement_version,applied_at FROM availability_holds
        WHERE tenant_id=:tenant AND session_id=:session AND replacement_booking_id=:booking AND token_hash=:token
    """
    hold = rows(db, query, **conditions).one_or_none()
    if hold is None:
        raise HTTPException(404, "Reschedule confirmation not found")
    current = lock_booking(db, public.tenant_id, booking_id, session_id=public.id, verified_email=public.verified_email, new_resource=hold.resource_id)
    hold = rows(db, query + " FOR UPDATE", **conditions).one()
    now = clock(db)
    if expected_version is not None:
        check_version(current.version, expected_version)
    if public.expires_at <= now:
        raise HTTPException(401, "Public session has expired")
    if hold.applied_at is not None:
        return booking_by_id(db, public.tenant_id, booking_id)
    if hold.expires_at <= now:
        raise HTTPException(409, "The new time is no longer held. Select another time.")
    require_future_booking(current, hold.replacement_version, now)
    try:
        execute(db, """
            UPDATE bookings SET resource_id=:resource,starts_at=:start,ends_at=:end,
                version=version+1,updated_at=:now,attendance_confirmed_at=NULL
            WHERE tenant_id=:tenant AND id=:booking
        """, resource=hold.resource_id, start=hold.starts_at, end=hold.ends_at, now=now,
            tenant=public.tenant_id, booking=booking_id)
    except IntegrityError as error:
        if getattr(error.orig, "sqlstate", None) != "23P01":
            raise
        raise HTTPException(409, "That time has already been booked. Your original appointment is unchanged.") from None
    execute(db, """
        UPDATE availability_holds SET applied_at=:now WHERE tenant_id=:tenant AND id=:hold
    """, now=now, tenant=public.tenant_id, hold=hold.id)
    record_booking_event(db, public.tenant_id, booking_id, "rescheduled", "public_session", public.id, previous=current)
    result = booking_by_id(db, public.tenant_id, booking_id)
    db.commit()
    return result


def appointment_history(db, tenant_id, booking_id, *, session_id=None, verified_email=None):
    session_filter = CUSTOMER_BOOKING_ACCESS if session_id is not None else ""
    result = rows(db, f"""
        SELECT {BOOKING_FIELDS}, (
            SELECT coalesce(json_agg(event ORDER BY event.id DESC), '[]'::json)
            FROM (
                SELECT id,kind,actor_kind,created_at,slot_start,slot_end,previous_slot_start,previous_slot_end
                FROM booking_events WHERE tenant_id=b.tenant_id AND booking_id=b.id
                ORDER BY id DESC LIMIT 50
            ) event
        ) AS events
        {BOOKING_TABLE}
        WHERE b.tenant_id=:tenant AND b.id=:booking
    """ + session_filter, tenant=tenant_id, booking=booking_id, session=session_id, verified_email=verified_email).one_or_none()
    if result is None:
        raise HTTPException(404, "Booking not found")
    booking = dict(result)
    return {"events": booking.pop("events"), "booking": booking}
