from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .db import execute


def seed_schedule(db, pack, tenant, stable_id):
    resource = stable_id(f"{pack['slug']}/primary-resource")
    execute(db, """
        INSERT INTO resources (tenant_id,id,name) VALUES (:tenant,:id,:name) ON CONFLICT DO NOTHING
    """, tenant=tenant, id=resource, name=pack["resource"])
    for day in pack["days"]:
        execute(db, """
            INSERT INTO schedule_rules (tenant_id,resource_id,weekday,opens,closes)
            VALUES (:tenant,:resource,:day,:opens,:closes) ON CONFLICT DO NOTHING
        """, tenant=tenant, resource=resource, day=day, opens=pack["opens"], closes=pack["closes"])
    closure = datetime.now(ZoneInfo(pack["timezone"])).date() + timedelta(days=7)
    execute(db, """
        INSERT INTO schedule_exceptions (tenant_id,resource_id,local_date,reason)
        VALUES (:tenant,:resource,:closure,'Synthetic staff training day')
        ON CONFLICT DO NOTHING
    """, tenant=tenant, resource=resource, closure=closure)
    for service in pack["services"]:
        execute(db, """
            INSERT INTO service_resources (tenant_id,service_id,resource_id)
            VALUES (:tenant,:service,:resource) ON CONFLICT DO NOTHING
        """, tenant=tenant, service=stable_id(f"{pack['slug']}/{service['slug']}"), resource=resource)
