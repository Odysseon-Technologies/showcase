"""Send persisted waitlist offers and hand expired seats to the next match."""
import logging
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .db import engine, execute, rows
from .recovery_mail import MailRelay
from .scheduling import clock
from .waitlist import OFFER_FIELDS, advance_offer, app_url, lock_offer

logger = logging.getLogger(__name__)


def tick():
    base = app_url()
    if base is None:
        return
    with Session(engine()) as db:
        due = rows(db, OFFER_FIELDS + """
            WHERE o.status='offered' AND (h.expires_at<=now()
                 OR (o.delivery_code IS NOT NULL AND o.attempts>=3 AND o.next_attempt_at<=now()))
            ORDER BY h.expires_at LIMIT 10
        """).all()
        for old in due:
            current = lock_offer(db, old)
            now = clock(db)
            if current.status == "offered":
                if current.expires_at <= now:
                    advance_offer(db, current, now, "expired")
                elif current.delivery_code and current.attempts >= 3:
                    advance_offer(db, current, now, "delivery_failed")
            db.commit()

        deliveries = rows(db, OFFER_FIELDS + """
            WHERE o.status='offered' AND o.delivery_code IS NOT NULL
                AND o.attempts<3 AND o.next_attempt_at<=now() AND h.expires_at>now()
            ORDER BY o.next_attempt_at LIMIT 4 FOR UPDATE OF o SKIP LOCKED
        """).all()
        for offer in deliveries:
            execute(db, """
                UPDATE waitlist_offers
                SET attempts=attempts+1,next_attempt_at=now()+interval '45 seconds'
                WHERE tenant_id=:tenant AND id=:id
            """, tenant=offer.tenant_id, id=offer.id)
        db.commit()
        for offer in deliveries:
            deliver(db, base, offer)


def deliver(db, base, offer):
    link = base + "/#" + urlencode({"waitlist": offer.delivery_code, "workspace": offer.slug})
    zone = ZoneInfo(offer.timezone)
    when = offer.starts_at.astimezone(zone).strftime("%a, %d %b %Y at %H:%M %Z")
    deadline = offer.expires_at.astimezone(zone).strftime("%H:%M %Z")
    try:
        relay = MailRelay.configured(demo=offer.is_demo)
        relay.deliver(offer.email, "A NEXUS waitlist appointment is available",
                      f"{offer.workspace_name} has an opening for {offer.service_name} on {when}.\n\n"
                      f"Review and confirm by {deadline}:\n{link}\n\n"
                      "You can pass on the offer from the same page.")
    except (OSError, ValueError, HTTPException) as error:
        logger.warning("waitlist_delivery_failed offer=%s error_type=%s", offer.id, type(error).__name__)
        return
    execute(db, """
        UPDATE waitlist_offers SET sent_at=COALESCE(sent_at,now()),delivery_code=NULL
        WHERE tenant_id=:tenant AND id=:id
    """, tenant=offer.tenant_id, id=offer.id)
    db.commit()
