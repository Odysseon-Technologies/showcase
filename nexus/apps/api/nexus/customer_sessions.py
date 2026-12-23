from uuid import uuid4

from .db import execute
from .security import issue_token


def create_session(db, tenant, *, verified_email=None, commit=True, with_workspace=True):
    token, encoded = issue_token()
    session_id = uuid4()
    execute(db, """
        INSERT INTO public_sessions (tenant_id,id,token_hash,expires_at,verified_email)
        VALUES (:tenant,:id,:token,now() + interval '2 hours',:email)
    """, tenant=tenant.id, id=session_id, token=encoded, email=verified_email)
    execute(db, "INSERT INTO conversations (tenant_id,id,session_id) VALUES (:tenant,:id,:session)",
            tenant=tenant.id, id=uuid4(), session=session_id)
    if commit:
        db.commit()
    result = {"id": session_id, "access_token": token}
    if with_workspace:
        result["workspace"] = dict(tenant)
    return result
