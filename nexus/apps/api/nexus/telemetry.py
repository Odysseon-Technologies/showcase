from time import perf_counter

from fastapi import HTTPException

from .db import execute


def observe(db, tenant, action, operation):
    started = perf_counter()
    try:
        result = operation()
    except HTTPException as failure:
        db.rollback()
        record(db, tenant, action, str(failure.status_code), started)
        raise
    record(db, tenant, action, "ok", started)
    return result


def record(db, tenant, action, outcome, started):
    execute(db, """
        INSERT INTO tool_calls(tenant_id,action,outcome,latency_ms) VALUES (:tenant,:action,:outcome,:latency)
    """, tenant=tenant, action=action, outcome=outcome, latency=round((perf_counter() - started) * 1000))
    db.commit()
