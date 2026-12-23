from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .config import demo_enabled
from .db import execute, rows
from .security import (
    Credentials, Database, READ_ROLES, dummy_password_hash, issue_token,
    limit, passwords, require_roles, token_hash,
)

router = APIRouter()
Staff = Annotated[object, Depends(require_roles(READ_ROLES))]
Admin = Annotated[object, Depends(require_roles({"admin"}))]


class Login(BaseModel, extra="forbid"):
    workspace: str = Field(pattern=r"^[a-z0-9-]{1,60}$")
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class StaffSession(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"


class Workspace(BaseModel):
    slug: str
    name: str
    timezone: str
    is_demo: bool


class Identity(Workspace):
    user_id: UUID
    role: str


class Service(BaseModel):
    id: UUID
    slug: str
    name: str
    duration_minutes: int


@router.get("/demo/workspaces", response_model=list[Workspace])
def workspaces(db: Database):
    if not demo_enabled():
        raise HTTPException(404, "Demo mode is disabled")
    return rows(db, "SELECT slug, name, timezone, is_demo FROM tenants WHERE is_demo ORDER BY slug").all()


@router.post("/auth/login", response_model=StaffSession)
def login(form: Login, request: Request, db: Database):
    limit(db, request, "staff-login", 12)
    identity = rows(db, """
        SELECT u.password_hash, u.id AS user_id, m.tenant_id
        FROM staff_users u JOIN memberships m ON m.user_id = u.id
        JOIN tenants t ON t.id = m.tenant_id
        WHERE u.email = :email AND t.slug = :slug
    """, email=form.email.strip().lower(), slug=form.workspace).one_or_none()
    encoded = identity.password_hash if identity else dummy_password_hash()
    if not passwords.verify(form.password, encoded) or identity is None:
        raise HTTPException(401, "Invalid workspace or credentials")

    token, encoded_token = issue_token()
    execute(db, """
        INSERT INTO staff_sessions (token_hash, tenant_id, user_id, expires_at)
        VALUES (:token, :tenant, :user_id, now() + interval '8 hours')
    """, token=encoded_token, tenant=identity.tenant_id, user_id=identity.user_id)
    db.commit()
    return StaffSession(access_token=token)


@router.post("/auth/logout", status_code=204)
def logout(db: Database, credentials: Credentials):
    execute(db, "DELETE FROM staff_sessions WHERE token_hash = :token", token=token_hash(credentials))
    db.commit()
    return Response(status_code=204)


@router.get("/staff/me", response_model=Identity)
def me(staff: Staff):
    return dict(staff)


@router.get("/services", response_model=list[Service])
def services(db: Database, staff: Staff):
    return catalogue(db, staff.tenant_id)


def catalogue(db, tenant):
    return rows(db, """
        SELECT id, slug, name, duration_minutes FROM services
        WHERE tenant_id = :tenant ORDER BY name
    """, tenant=tenant).all()


@router.get("/audit-events")
def audit_events(db: Database, staff: Admin, before: int | None = None):
    return rows(db, """
        SELECT id, kind, subject_id, actor_kind, actor_id, created_at FROM audit_events
        WHERE tenant_id = :tenant AND id < :before ORDER BY id DESC LIMIT 50
    """, tenant=staff.tenant_id, before=before if before is not None else 9223372036854775807).all()
