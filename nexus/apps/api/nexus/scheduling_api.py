from datetime import date, datetime
from email.errors import MessageError
from email.headerregistry import Address
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Request
from pydantic import AwareDatetime, BaseModel, Field, field_validator

from .appointment_management import appointment_history, confirm_reschedule, prepare_reschedule
from .cancellation import cancel
from .customer_sessions import create_session
from .db import execute, rows
from .foundation import Service, Staff, Workspace, catalogue
from .recovery_mail import MailRelay
from .scheduling import clock, confirm, list_bookings, prepare, scheduled_slots
from .security import Credentials, Database, OPERATE_ROLES, digest, issue_token, limit, require_roles, token_hash

from .telemetry import observe

SchedulingStaff = Annotated[object, Depends(require_roles(OPERATE_ROLES))]

router = APIRouter()
SESSION_URL = "/public/sessions/{session_id}"


class StartSession(BaseModel, extra="forbid"):
    workspace: str = Field(pattern=r"^[a-z0-9-]{1,60}$")


class SessionStarted(BaseModel):
    id: UUID
    access_token: str
    workspace: Workspace


class RecoveryRequest(StartSession):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

    @field_validator("email")
    @classmethod
    def normalize_email(cls, email: str):
        try:
            parsed = Address(addr_spec=email)
        except (ValueError, MessageError) as error:
            raise ValueError("Enter a valid email address") from error
        if parsed.addr_spec != email or not email.isascii():
            raise ValueError("Enter a valid email address")
        return email.lower()


class VerifyRecovery(StartSession):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class Slot(BaseModel):
    resource_id: UUID
    resource_name: str
    starts_at: datetime
    ends_at: datetime


class PrepareBooking(BaseModel, extra="forbid"):
    service_id: UUID
    resource_id: UUID
    starts_at: AwareDatetime
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    consent: Literal[True]


class Hold(BaseModel):
    confirmation_token: str
    expires_at: datetime
    slot: Slot


class ApproveBooking(BaseModel, extra="forbid"):
    approved: Literal[True]


class CancelBooking(ApproveBooking):
    version: int = Field(ge=1, le=2147483647)


class RescheduleBooking(BaseModel, extra="forbid"):
    resource_id: UUID
    starts_at: AwareDatetime
    version: int = Field(ge=1, le=2147483647)


class Booking(BaseModel):
    id: UUID
    service_id: UUID
    service_name: str
    resource_name: str
    starts_at: datetime
    ends_at: datetime
    timezone: str
    status: Literal["confirmed", "cancelled"]
    version: int
    attendance_confirmed_at: datetime | None = None


class BookingEvent(BaseModel):
    id: int
    kind: str
    actor_kind: str | None
    created_at: datetime
    slot_start: datetime | None
    slot_end: datetime | None
    previous_slot_start: datetime | None
    previous_slot_end: datetime | None


class BookingDetail(BaseModel):
    booking: Booking
    events: list[BookingEvent]


def public_session(session_id: UUID, credentials: Credentials, db: Database, request: Request):
    public = rows(db, """
        SELECT p.id,p.tenant_id,p.expires_at,p.verified_email,t.slug,t.name,t.timezone,t.is_demo
        FROM public_sessions p JOIN tenants t ON t.id=p.tenant_id
        WHERE p.id=:id AND p.token_hash=:token AND p.expires_at > now()
    """, id=session_id, token=token_hash(credentials)).one_or_none()
    if public is None:
        raise HTTPException(401, "Valid public session required", headers={"WWW-Authenticate": "Bearer"})
    limit(db, request, "public-session", 60, str(public.id))
    return public


Public = Annotated[object, Depends(public_session)]


def workspace_for_session(db, slug):
    tenant = rows(db, "SELECT id,slug,name,timezone,is_demo FROM tenants WHERE slug=:slug", slug=slug).one_or_none()
    if tenant is None:
        raise HTTPException(404, "Workspace not found")
    return tenant


@router.post("/public/sessions", status_code=201, response_model=SessionStarted)
def start_session(form: StartSession, request: Request, db: Database):
    limit(db, request, "public-start", 20)
    return create_session(db, workspace_for_session(db, form.workspace))


@router.post("/public/booking-recovery/requests", status_code=202)
def request_booking_recovery(form: RecoveryRequest, request: Request, db: Database, tasks: BackgroundTasks):
    limit(db, request, "recovery-source", 5)
    tenant = workspace_for_session(db, form.workspace)
    if tenant.is_demo and not form.email.endswith("@example.test"):
        raise HTTPException(422, "Use a synthetic example.test address in this demo")
    relay = MailRelay.configured(demo=tenant.is_demo)
    limit(db, request, "recovery-recipient", 2, form.email)
    token, encoded = issue_token()
    execute(db, "DELETE FROM booking_recovery_challenges WHERE expires_at<=now()")
    execute(db, """
        INSERT INTO booking_recovery_challenges (tenant_id,token_hash,email,expires_at)
        VALUES (:tenant,:token,:email,now() + interval '10 minutes')
    """, tenant=tenant.id, token=encoded, email=form.email)
    db.commit()
    tasks.add_task(relay.send, form.email, tenant.name, token)
    return {"status": "accepted"}


@router.post("/public/booking-recovery/verifications", status_code=201, response_model=SessionStarted)
def verify_booking_recovery(form: VerifyRecovery, request: Request, db: Database):
    limit(db, request, "recovery-verify", 10)
    tenant = workspace_for_session(db, form.workspace)
    email = execute(db, """
        DELETE FROM booking_recovery_challenges
        WHERE tenant_id=:tenant AND token_hash=:token AND expires_at>clock_timestamp()
        RETURNING email
    """, tenant=tenant.id, token=digest(form.code)).scalar_one_or_none()
    if email is None:
        raise HTTPException(400, "This code is invalid, expired, or already used. Request a new code.")
    return create_session(db, tenant, verified_email=email)


@router.get(SESSION_URL + "/services", response_model=list[Service])
def public_services(db: Database, public: Public):
    return catalogue(db, public.tenant_id)


@router.get(SESSION_URL + "/availability", response_model=list[Slot])
def public_availability(service_id: UUID, start: date, end: date, db: Database, public: Public):
    return scheduled_slots(db, public.tenant_id, service_id, start, end, public.timezone, clock(db))


@router.get(SESSION_URL + "/bookings", response_model=list[Booking])
def public_bookings(db: Database, public: Public):
    return list_bookings(db, public.tenant_id, session_id=public.id, verified_email=public.verified_email)


@router.get(SESSION_URL + "/bookings/{booking_id}", response_model=BookingDetail)
def public_booking_detail(booking_id: UUID, db: Database, public: Public):
    return appointment_history(db, public.tenant_id, booking_id, session_id=public.id, verified_email=public.verified_email)


@router.post(SESSION_URL + "/bookings/{booking_id}/cancel", response_model=Booking)
def cancel_public_booking(booking_id: UUID, form: CancelBooking, db: Database, public: Public):
    return observe(db, public.tenant_id, "cancel_booking",
                   lambda: cancel(db, public, booking_id, form.version, customer=True))


@router.post(SESSION_URL + "/bookings/{booking_id}/reschedule/holds", status_code=201, response_model=Hold)
def hold_reschedule(booking_id: UUID, form: RescheduleBooking, db: Database, public: Public):
    return observe(db, public.tenant_id, "prepare_reschedule", lambda: prepare_reschedule(db, public, booking_id, form))


@router.post(SESSION_URL + "/bookings/{booking_id}/reschedule/confirmations/{token}", response_model=Booking)
def confirm_public_reschedule(booking_id: UUID, token: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{43}$")],
                              approval: ApproveBooking, db: Database, public: Public):
    return observe(db, public.tenant_id, "confirm_reschedule",
                   lambda: confirm_reschedule(db, public, booking_id, digest(token)))


@router.post(SESSION_URL + "/holds", status_code=201, response_model=Hold)
def hold_booking(form: PrepareBooking, db: Database, public: Public):
    if public.is_demo and not form.email.lower().endswith("@example.test"):
        raise HTTPException(422, "Use a synthetic example.test address in this demo")
    return observe(db, public.tenant_id, "prepare_booking", lambda: prepare(db, public, form))


@router.post(SESSION_URL + "/confirmations/{token}", response_model=Booking)
def confirm_booking(token: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{43}$")],
                    approval: ApproveBooking, db: Database, public: Public):
    return observe(db, public.tenant_id, "confirm_booking", lambda: confirm(db, public, digest(token)))


@router.get("/availability", response_model=list[Slot])
def staff_availability(service_id: UUID, start: date, end: date, db: Database, staff: Staff):
    return scheduled_slots(db, staff.tenant_id, service_id, start, end, staff.timezone, clock(db))


@router.get("/bookings", response_model=list[Booking])
def staff_bookings(db: Database, staff: Staff, before_start: AwareDatetime | None = None,
                   before_id: UUID | None = None, status: Literal["confirmed", "cancelled"] | None = None):
    if (before_start is None) != (before_id is None):
        raise HTTPException(422, "Provide both booking cursor fields")
    return list_bookings(db, staff.tenant_id, before_start=before_start, before_id=before_id, status=status)

@router.get("/bookings/{booking_id}", response_model=BookingDetail)
def staff_booking_detail(booking_id: UUID, db: Database, staff: Staff):
    return appointment_history(db, staff.tenant_id, booking_id)


@router.post("/bookings/{booking_id}/cancel", response_model=Booking)
def cancel_booking(booking_id: UUID, form: CancelBooking, db: Database, staff: SchedulingStaff):
    return observe(db, staff.tenant_id, "cancel_booking", lambda: cancel(db, staff, booking_id, form.version))
