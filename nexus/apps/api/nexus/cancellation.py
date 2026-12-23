from fastapi import HTTPException

from .appointment_management import expire_replacement_holds, lock_booking, require_future_booking
from .db import execute
from .operations import check_version
from .scheduling import booking_by_id, clock, record_booking_event
from .waitlist import offer_opening


def cancel(db, actor, booking_id, expected, *, customer=False):
    tenant = actor.tenant_id
    current = lock_booking(
        db, tenant, booking_id, session_id=actor.id if customer else None,
        verified_email=actor.verified_email if customer else None,
    )
    now = clock(db)
    if customer and actor.expires_at <= now:
        raise HTTPException(401, "Public session has expired")
    if current.status == "cancelled" and expected == current.version - 1:
        return booking_by_id(db, tenant, booking_id)
    if customer:
        require_future_booking(current, expected, now)
    else:
        check_version(current.version, expected)
        if current.status != "confirmed":
            raise HTTPException(409, "This booking is already cancelled")
    execute(db, """
        UPDATE bookings SET status='cancelled',version=version+1,updated_at=:now WHERE tenant_id=:tenant AND id=:id
    """, tenant=tenant, id=booking_id, now=now)
    execute(db, """
        UPDATE leads SET stage='cancelled',updated_at=:now WHERE tenant_id=:tenant AND booking_id=:id
    """, tenant=tenant, id=booking_id, now=now)
    expire_replacement_holds(db, tenant, booking_id, now)
    record_booking_event(db, tenant, booking_id, "cancelled", "public_session" if customer else "staff",
                         actor.id if customer else actor.user_id)
    offer_opening(db, tenant, booking_id, now)
    result = booking_by_id(db, tenant, booking_id)
    db.commit()
    return result
