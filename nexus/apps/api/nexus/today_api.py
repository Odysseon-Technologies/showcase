"""Staff day view in the workspace's local timezone."""
from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter

from .db import rows
from .foundation import Staff
from .scheduling import BOOKING_FIELDS, BOOKING_TABLE, clock, occupied_intervals, utc_boundary
from .security import Database

router = APIRouter()


def open_gaps(db, tenant, day, zone, now, end_of_day):
    resources = rows(db, """
        SELECT r.id,r.name,rule.opens,rule.closes
        FROM schedule_rules rule JOIN resources r ON (r.tenant_id,r.id)=(rule.tenant_id,rule.resource_id)
        WHERE rule.tenant_id=:tenant AND rule.weekday=:weekday
          AND NOT EXISTS (
              SELECT 1 FROM schedule_exceptions e
              WHERE (e.tenant_id,e.resource_id)=(r.tenant_id,r.id) AND e.local_date=:day
          )
          AND EXISTS (
              SELECT 1 FROM service_resources s WHERE (s.tenant_id,s.resource_id)=(r.tenant_id,r.id)
          )
    """, tenant=tenant, weekday=day.weekday(), day=day).all()
    intervals = defaultdict(list)
    for item in occupied_intervals(db, tenant, now, end_of_day, now):
        intervals[item.resource_id].append(item)

    gaps = []
    for resource in resources:
        opens = utc_boundary(day, resource.opens, zone)
        closes = utc_boundary(day, resource.closes, zone)
        if opens is None or closes is None:
            continue
        cursor = max(opens, now)
        for item in sorted(intervals[resource.id], key=lambda item: item.starts_at):
            if item.starts_at >= closes:
                break
            if item.starts_at > cursor:
                gaps.append((cursor, item.starts_at, resource.name, resource.id))
            cursor = max(cursor, item.ends_at)
        if cursor < closes:
            gaps.append((cursor, closes, resource.name, resource.id))

    return [
        {"starts_at": start, "ends_at": end, "resource_name": name, "resource_id": resource_id}
        for start, end, name, resource_id in sorted(gaps)[:25]
    ]


@router.get("/staff/today")
def staff_today(db: Database, staff: Staff):
    now = clock(db)
    zone = ZoneInfo(staff.timezone)
    day = now.astimezone(zone).date()
    start_of_day = datetime.combine(day, time.min, zone).astimezone(UTC)
    end_of_day = datetime.combine(day + timedelta(days=1), time.min, zone).astimezone(UTC)
    scope = {"tenant": staff.tenant_id, "first": start_of_day, "end": end_of_day, "now": now}

    upcoming = rows(db, f"""
        SELECT {BOOKING_FIELDS} {BOOKING_TABLE}
        WHERE b.tenant_id=:tenant AND b.status='confirmed' AND b.starts_at>=:now AND b.starts_at<:end
        ORDER BY b.starts_at,b.id LIMIT 25
    """, **scope).all()
    cancellations = rows(db, f"""
        SELECT {BOOKING_FIELDS}, e.created_at AS cancelled_at, e.actor_kind, offer.status AS waitlist_status
        {BOOKING_TABLE}
        JOIN booking_events e ON (e.tenant_id,e.booking_id)=(b.tenant_id,b.id)
        LEFT JOIN LATERAL (
            SELECT o.status FROM waitlist_offers o
            WHERE (o.tenant_id,o.opening_id)=(b.tenant_id,b.id)
            ORDER BY o.created_at DESC,o.id DESC LIMIT 1
        ) offer ON true
        WHERE b.tenant_id=:tenant AND e.kind='cancelled'
            AND e.created_at>=:first AND e.created_at<:end
        ORDER BY e.created_at DESC,e.id DESC LIMIT 25
    """, **scope).all()
    replies = rows(db, """
        SELECT c.id,c.state,t.topic,assigned.email AS assignee_email,
               CASE WHEN m.author='customer' THEN left(m.body,180) END AS preview,
               COALESCE(GREATEST(m.created_at,handoff.created_at),c.updated_at) AS waiting_since
        FROM conversations c
        LEFT JOIN tickets t ON (c.tenant_id,c.id)=(t.tenant_id,t.conversation_id) AND t.state='open'
        LEFT JOIN staff_users assigned ON assigned.id=c.assignee_id
        LEFT JOIN LATERAL (
            SELECT author,body,created_at FROM messages m
            WHERE (m.tenant_id,m.conversation_id)=(c.tenant_id,c.id) AND m.author IN ('customer','operator')
            ORDER BY m.id DESC LIMIT 1
        ) m ON true
        LEFT JOIN LATERAL (
            SELECT created_at FROM audit_events a
            WHERE (a.tenant_id,a.subject_id)=(c.tenant_id,c.id) AND a.kind='conversation.handoff_requested'
            ORDER BY a.created_at DESC LIMIT 1
        ) handoff ON true
        WHERE c.tenant_id=:tenant AND (
            c.state='queued' OR (c.state='human' AND (
                m.author='customer' OR
                (handoff.created_at IS NOT NULL AND (m.created_at IS NULL OR handoff.created_at>m.created_at))
            ))
        )
        ORDER BY waiting_since,c.id LIMIT 25
    """, tenant=staff.tenant_id).all()
    return {
        "date": day, "as_of": now, "timezone": staff.timezone, "upcoming": upcoming,
        "gaps": open_gaps(db, staff.tenant_id, day, zone, now, end_of_day),
        "cancellations": cancellations, "replies": replies,
    }
