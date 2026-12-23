"""Allow an email link to manage only the appointment revision it was issued for."""
from datetime import date as LocalDate
from typing import Literal
from types import SimpleNamespace
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import AwareDatetime, Field

from .appointment_management import confirm_reschedule, lock_booking, prepare_reschedule, require_future_booking
from .cancellation import cancel
from .db import execute, rows
from .scheduling import booking_by_id, clock, record_booking_event, scheduled_slots
from .scheduling_api import Booking, Hold, Slot, StartSession
from .security import Database, digest, limit

router = APIRouter(prefix="/public/appointment-reminders")


class ReminderLink(StartSession):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class ReminderApproval(ReminderLink):
    approved: Literal[True]


class ReminderDate(ReminderLink):
    date: LocalDate


class ReminderSlot(ReminderLink):
    resource_id: UUID
    starts_at: AwareDatetime


class ReminderReschedule(ReminderApproval):
    confirmation_token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


def open_reminder(db, request, form):
    limit(db, request, "reminder-link", 50)
    appointment = rows(db, """
        SELECT r.tenant_id,r.booking_id,r.booking_version,r.expires_at,b.session_id,b.version,
               b.status,b.starts_at,b.service_id,b.timezone
        FROM appointment_reminders r JOIN bookings b ON (b.tenant_id,b.id)=(r.tenant_id,r.booking_id)
        JOIN tenants t ON t.id=r.tenant_id WHERE t.slug=:workspace AND r.token_hash=:token
    """, workspace=form.workspace, token=digest(form.code)).one_or_none()
    if appointment is None:
        raise HTTPException(404, "Reminder link not found.")
    if appointment.version != appointment.booking_version or appointment.status != "confirmed":
        raise HTTPException(409, "This appointment has changed. Use Find my bookings for its current details.")
    if appointment.expires_at <= clock(db):
        raise HTTPException(410, "This reminder link has expired. Use Find my bookings for your appointment history.")
    return appointment


def booking_actor(appointment):
    # The email proof stays scoped to the booking resolved by open_reminder. No session bearer is issued.
    return SimpleNamespace(
        id=appointment.session_id, tenant_id=appointment.tenant_id, expires_at=appointment.expires_at,
        verified_email=None, timezone=appointment.timezone,
    )


@router.post("/review", response_model=Booking)
def review(form: ReminderLink, request: Request, db: Database):
    item = open_reminder(db, request, form)
    booking = booking_by_id(db, item.tenant_id, item.booking_id)
    if booking.version != item.booking_version:
        raise HTTPException(409, "This appointment has changed. Use Find my bookings for its current details.")
    return booking


@router.post("/confirm", response_model=Booking)
def confirm_attendance(form: ReminderApproval, request: Request, db: Database):
    item = open_reminder(db, request, form)
    current = lock_booking(db, item.tenant_id, item.booking_id, session_id=item.session_id)
    now = clock(db)
    require_future_booking(current, item.booking_version, now)
    confirmed = execute(db, """
        UPDATE bookings SET attendance_confirmed_at=:now,updated_at=:now
        WHERE tenant_id=:tenant AND id=:id AND attendance_confirmed_at IS NULL
    """, tenant=item.tenant_id, id=item.booking_id, now=now).rowcount
    if confirmed:
        record_booking_event(db, item.tenant_id, item.booking_id, "attendance_confirmed", "public_session", item.session_id)
    booking = booking_by_id(db, item.tenant_id, item.booking_id)
    db.commit()
    return booking


@router.post("/availability", response_model=list[Slot])
def availability(form: ReminderDate, request: Request, db: Database):
    item = open_reminder(db, request, form)
    return scheduled_slots(db, item.tenant_id, item.service_id, form.date, form.date, item.timezone, clock(db))


@router.post("/reschedule/hold", response_model=Hold)
def hold(form: ReminderSlot, request: Request, db: Database):
    item = open_reminder(db, request, form)
    selection = SimpleNamespace(resource_id=form.resource_id, starts_at=form.starts_at, version=item.booking_version)
    return prepare_reschedule(db, booking_actor(item), item.booking_id, selection)


@router.post("/reschedule/confirm", response_model=Booking)
def reschedule(form: ReminderReschedule, request: Request, db: Database):
    item = open_reminder(db, request, form)
    return confirm_reschedule(db, booking_actor(item), item.booking_id, digest(form.confirmation_token),
                              expected_version=item.booking_version)


@router.post("/cancel", response_model=Booking)
def cancel_appointment(form: ReminderApproval, request: Request, db: Database):
    item = open_reminder(db, request, form)
    return cancel(db, booking_actor(item), item.booking_id, item.booking_version, customer=True)
