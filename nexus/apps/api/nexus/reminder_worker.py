"""Generate reminder jobs in the 24-hour window and deliver them with bounded retries."""
import logging
from html import escape
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .config import app_origin
from .db import engine, execute, rows
from .recovery_mail import MailRelay
from .scheduling import clock
from .security import issue_token

logger = logging.getLogger(__name__)

JOB = """
    SELECT r.tenant_id,r.booking_id,r.booking_version,r.delivery_code,r.expires_at,
           b.starts_at,b.timezone,c.email,s.name AS service_name,t.slug,t.name AS workspace_name,t.is_demo
    FROM appointment_reminders r
    JOIN bookings b ON (b.tenant_id,b.id)=(r.tenant_id,r.booking_id)
    JOIN customers c ON (c.tenant_id,c.id)=(b.tenant_id,b.customer_id)
    JOIN services s ON (s.tenant_id,s.id)=(b.tenant_id,b.service_id)
    JOIN tenants t ON t.id=r.tenant_id
"""
CURRENT = """r.booking_version=b.version AND b.status='confirmed' AND r.expires_at>clock_timestamp()"""


def reminder_origin():
    return app_origin("REMINDER_APP_URL")


def tick():
    origin = reminder_origin()
    if origin is None:
        return
    with Session(engine()) as db:
        execute(db, """
            UPDATE appointment_reminders r SET delivery_code=NULL FROM bookings b
            WHERE (r.tenant_id,r.booking_id)=(b.tenant_id,b.id)
              AND r.delivery_code IS NOT NULL
              AND (r.expires_at<=now() OR r.booking_version<>b.version
                   OR b.status<>'confirmed' OR (r.attempts>=3 AND r.next_attempt_at<=now()))
        """)
        now = clock(db)
        due = rows(db, """
            SELECT b.tenant_id,b.id,b.version,b.starts_at FROM bookings b
            WHERE b.status='confirmed' AND b.starts_at>:now AND b.starts_at<=:now+interval '24 hours'
              AND EXISTS (
                  SELECT 1 FROM contact_consents c WHERE (c.tenant_id,c.customer_id)=(b.tenant_id,b.customer_id)
                  AND c.purpose='appointment'
              )
              AND NOT EXISTS (
                  SELECT 1 FROM appointment_reminders r
                  WHERE (r.tenant_id,r.booking_id,r.booking_version)=(b.tenant_id,b.id,b.version)
              )
            ORDER BY b.starts_at,b.id LIMIT 10 FOR UPDATE OF b SKIP LOCKED
        """, now=now).all()
        for booking in due:
            code, hashed = issue_token()
            execute(db, """
                INSERT INTO appointment_reminders (tenant_id,booking_id,booking_version,expires_at,token_hash,delivery_code)
                VALUES (:tenant,:booking,:version,:start,:token,:code)
                ON CONFLICT (tenant_id,booking_id,booking_version) DO NOTHING
            """, tenant=booking.tenant_id, booking=booking.id, version=booking.version,
                start=booking.starts_at, token=hashed, code=code)
        db.commit()

        jobs = rows(db, f"""
            SELECT r.tenant_id,r.booking_id,r.booking_version
            FROM appointment_reminders r JOIN bookings b ON (b.tenant_id,b.id)=(r.tenant_id,r.booking_id)
            WHERE {CURRENT} AND r.delivery_code IS NOT NULL AND r.attempts<3 AND r.next_attempt_at<=now()
            ORDER BY r.next_attempt_at,r.booking_id LIMIT 3 FOR UPDATE OF r SKIP LOCKED
        """).all()
        for job in jobs:
            execute(db, """
                UPDATE appointment_reminders SET attempts=attempts+1,next_attempt_at=now()+interval '60 seconds'
                WHERE tenant_id=:tenant AND booking_id=:booking AND booking_version=:version
            """, **key(job))
        db.commit()

        for job in jobs:
            deliver(db, origin, job)


def key(job):
    return {"tenant": job.tenant_id, "booking": job.booking_id, "version": job.booking_version}


def deliver(db, origin, job):
    item = rows(db, JOB + f"""
        WHERE {CURRENT} AND (r.tenant_id,r.booking_id,r.booking_version)=(:tenant,:booking,:version)
            AND r.delivery_code IS NOT NULL
    """, **key(job)).one_or_none()
    db.commit()
    if item is None:
        return

    def link(action):
        return origin + "/#" + urlencode({"reminder": item.delivery_code, "workspace": item.slug, "action": action})

    when = item.starts_at.astimezone(ZoneInfo(item.timezone)).strftime("%a, %d %b %Y at %H:%M %Z")
    try:
        relay = MailRelay.configured(demo=item.is_demo)
        text, html = email_body(item, when, link)
        relay.deliver(item.email, "Your NEXUS appointment reminder", text, html=html)
    except (OSError, ValueError, HTTPException) as error:
        logger.warning("appointment_reminder_delivery_failed booking=%s error_type=%s",
                       item.booking_id, type(error).__name__)
        return
    execute(db, """
        UPDATE appointment_reminders SET sent_at=COALESCE(sent_at,now()),delivery_code=NULL
        WHERE tenant_id=:tenant AND booking_id=:booking AND booking_version=:version
    """, **key(item))
    db.commit()


def email_body(item, when, link):
    actions = (("Confirm attendance", "confirm"), ("Reschedule", "reschedule"), ("Cancel appointment", "cancel"))
    text = f"{item.service_name} at {item.workspace_name}\n{when}\n\n" + "\n\n".join(
        f"{label}:\n{link(action)}" for label, action in actions
    ) + "\n\nEach link opens a review screen. Your booking changes only after you confirm an action."
    links = "".join(
        f'<p style="margin:16px 0"><a href="{escape(link(action), quote=True)}" '
        f'style="color:{"#fff" if action == "confirm" else "#1643c1"};'
        f'background:{"#2457e6" if action == "confirm" else "#f7f8fa"};'
        'display:inline-block;padding:10px 14px;text-decoration:none;border-radius:5px">'
        f'{label}</a></p>' for label, action in actions
    )
    html = (
        '<div style="max-width:520px;margin:auto;padding:24px;border-top:3px solid #2457e6;'
        'background:#f7f8fa;color:#101820;font:16px Arial,sans-serif">'
        '<p style="margin:0 0 20px;font-weight:bold;letter-spacing:2px">NEXUS</p>'
        '<h1 style="font-size:24px;margin:0 0 12px">Appointment reminder</h1>'
        f'<p style="line-height:1.5"><strong>{escape(item.service_name)}</strong><br>'
        f'{escape(item.workspace_name)}<br>{escape(when)}</p>{links}'
        '<p style="font-size:14px;color:#4a586c">Your booking changes after you confirm on the review page.</p></div>'
    )
    return text, html
