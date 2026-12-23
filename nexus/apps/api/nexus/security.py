from datetime import UTC, datetime
from functools import lru_cache
from hashlib import sha256
from secrets import token_urlsafe
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash

from .db import execute, rows, session

passwords = PasswordHash.recommended()
bearer = HTTPBearer(auto_error=False)
Database = Annotated[object, Depends(session)]
READ_ROLES = frozenset({"admin", "supervisor", "operator", "viewer"})
OPERATE_ROLES = frozenset({"admin", "supervisor", "operator"})


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


@lru_cache(maxsize=1)
def dummy_password_hash() -> str:
    return passwords.hash(token_urlsafe(32))


def issue_token() -> tuple[str, str]:
    token = token_urlsafe(32)
    return token, digest(token)


def token_hash(credentials) -> str:
    if not credentials or len(credentials.credentials) != 43:
        raise HTTPException(401, "Valid session required", headers={"WWW-Authenticate": "Bearer"})
    return digest(credentials.credentials)


Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def limit(db, request: Request, scope: str, maximum: int, subject: str | None = None):
    key = subject if subject else request.client.host if request.client else "local"
    minute = int(datetime.now(UTC).timestamp()) // 60
    hits = execute(db, """
        INSERT INTO request_buckets(scope, key_hash, minute, hits) VALUES (:scope, :key, :minute, 1)
        ON CONFLICT (scope, key_hash, minute) DO UPDATE SET hits = request_buckets.hits + 1
        RETURNING hits
    """, scope=scope, key=digest(key), minute=minute).scalar_one()
    db.commit()
    if hits > maximum:
        raise HTTPException(429, "Too many requests", headers={"Retry-After": "60"})


def require_roles(roles):
    def authorize(db: Database, credentials: Credentials):
        staff = rows(db, """
            SELECT s.tenant_id, s.user_id, m.role, t.slug, t.name, t.timezone, t.is_demo
            FROM staff_sessions s JOIN memberships m USING (tenant_id, user_id)
            JOIN tenants t ON t.id = s.tenant_id
            WHERE s.token_hash = :token AND s.expires_at > now()
        """, token=token_hash(credentials)).one_or_none()
        if staff is None:
            raise HTTPException(401, "Valid session required", headers={"WWW-Authenticate": "Bearer"})
        if staff.role not in roles:
            raise HTTPException(403, "This role cannot perform that action")
        return staff

    return authorize
