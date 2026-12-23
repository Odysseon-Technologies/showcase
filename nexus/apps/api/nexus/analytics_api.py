from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException

from .db import rows
from .foundation import Staff
from .security import Database

router = APIRouter()


@router.get("/analytics")
def analytics(start: date, end: date, db: Database, staff: Staff):
    zone = ZoneInfo(staff.timezone)
    if not 0 <= (end - start).days < 366 or end > datetime.now(zone).date():
        raise HTTPException(422, "Choose a range of up to 366 days ending today or earlier")
    first = datetime.combine(start, time.min, zone).astimezone(UTC)
    until = datetime.combine(end + timedelta(days=1), time.min, zone).astimezone(UTC)
    parameters = {"tenant": staff.tenant_id, "first": first, "until": until}
    measures = rows(db, """
        WITH first_enquiries AS (
            SELECT conversation_id,min(created_at) AS first_received FROM messages
            WHERE tenant_id=:tenant AND author='customer' GROUP BY conversation_id
        ),
        replies AS (
            SELECT e.conversation_id,extract(epoch FROM (min(m.created_at)-e.first_received)) AS seconds
            FROM first_enquiries e JOIN messages m ON m.tenant_id=:tenant AND m.conversation_id=e.conversation_id
                AND m.author IN ('assistant','operator') AND m.created_at >= e.first_received AND m.created_at < :until
            WHERE e.first_received >= :first AND e.first_received < :until GROUP BY e.conversation_id,e.first_received
        )
        SELECT
            (SELECT count(*) FROM first_enquiries WHERE first_received>=:first AND first_received<:until) AS new_enquiries,
            (SELECT count(DISTINCT conversation_id) FROM messages WHERE tenant_id=:tenant
                AND author='customer' AND created_at>=:first AND created_at<:until) AS active_conversations,
            (SELECT count(*) FROM replies) AS responded_enquiries,
            (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds) FROM replies) AS median_first_response_seconds,
            (SELECT count(*) FROM booking_events WHERE tenant_id=:tenant AND kind='confirmed'
                AND created_at>=:first AND created_at<:until) AS bookings_confirmed,
            (SELECT count(*) FROM booking_events WHERE tenant_id=:tenant AND kind='cancelled'
                AND created_at>=:first AND created_at<:until) AS bookings_cancelled,
            (SELECT count(*) FROM booking_events WHERE tenant_id=:tenant AND kind='rescheduled'
                AND created_at>=:first AND created_at<:until) AS bookings_rescheduled,
            (SELECT count(*) FROM audit_events WHERE tenant_id=:tenant AND kind='conversation.handoff_requested'
                AND created_at>=:first AND created_at<:until) AS escalation_requests
    """, **parameters).one()
    actions = rows(db, """
        SELECT count(*) AS attempts,count(*) FILTER (WHERE outcome!='ok') AS failures
        FROM tool_calls WHERE tenant_id=:tenant AND created_at>=:first AND created_at<:until
    """, **parameters).one()
    model = rows(db, """
        SELECT count(*) AS attempts,count(*) FILTER (WHERE outcome!='ok') AS failures,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) FILTER (WHERE outcome='ok') AS median_success_ms,
            sum(prompt_tokens) AS reported_prompt_tokens,sum(completion_tokens) AS reported_completion_tokens,
            count(*) FILTER (WHERE prompt_tokens IS NOT NULL AND completion_tokens IS NOT NULL) AS token_reporting_calls
        FROM usage_events WHERE tenant_id=:tenant AND created_at>=:first AND created_at<:until
    """, **parameters).one()
    return {"start": start, "end": end, "timezone": staff.timezone, "measures": dict(measures),
            "booking_actions": dict(actions), "model": dict(model)}


@router.get("/evaluation")
def evaluations(db: Database, staff: Staff):
    return rows(db, """
        SELECT id,model,provider,prompt_version,case_checksum,report,created_at FROM evaluation_runs
        WHERE tenant_id=:tenant ORDER BY created_at DESC LIMIT 10
    """, tenant=staff.tenant_id).all()
