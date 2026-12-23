"""People of a workspace: add, change role, turn access off, hand out password links. Admins only."""

from __future__ import annotations

import datetime as dt
import secrets
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import insert, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.auth_routes import Email
from app.api.deps import get_db, get_principal
from app.models import AuditEvent, Membership, Tenant, User
from app.second_factor import fingerprint
from app.security import Permission, Principal, Role, require

router = APIRouter(prefix="/api/v1/members", tags=["members"])

LINK_LIFE = dt.timedelta(hours=72)


class MemberOut(BaseModel):
    user_id: int
    email: str
    role: Role
    active: bool
    status: str
    second_factor: bool


class MemberIn(BaseModel):
    email: Email
    role: Role


class MemberChange(BaseModel):
    role: Role | None = None
    active: bool | None = None


class LinkOut(BaseModel):
    user_id: int
    link_path: str
    expires_at: dt.datetime


class RuleIn(BaseModel):
    required: bool


def _admin(principal: Principal, db: Session) -> Tenant:
    """One change of members at a time per workspace, so two admins cannot remove each other in the same moment."""
    require(principal, Permission.manage_settings)
    tenant = db.scalars(select(Tenant).where(Tenant.id == principal.tenant_id).with_for_update()
                        .execution_options(populate_existing=True)).one()
    still = db.scalar(select(Membership.id).where(
        Membership.user_id == principal.user_id, Membership.tenant_id == tenant.id, Membership.active, Membership.role == Role.admin))
    if still is None:
        raise HTTPException(403, "You are no longer an admin")
    return tenant


def _other(principal: Principal, db: Session, user_id: int) -> tuple[User, Membership]:
    if user_id == principal.user_id:
        raise HTTPException(409, "You cannot do this to your own account. Ask another admin.")
    found = db.execute(
        select(User, Membership).join(Membership, Membership.user_id == User.id)
        .where(Membership.tenant_id == principal.tenant_id, User.id == user_id).with_for_update()
        .execution_options(populate_existing=True)).one_or_none()
    if found is None:
        raise HTTPException(404, "Member not found")
    return found[0], found[1]


def _out(user: User, member: Membership) -> dict[str, Any]:
    status = "off" if not member.active else "active" if user.password_hash else "invited"
    return {"user_id": user.id, "email": user.email, "role": member.role, "active": member.active, "status": status,
            "second_factor": user.second_factor_on}


def _audit(db: Session, principal: Principal, action: str, user_id: int, detail: dict[str, Any]) -> None:
    db.add(AuditEvent(tenant_id=principal.tenant_id, actor_user_id=principal.user_id, action=action, entity="app_user",
                      entity_id=str(user_id), detail=detail))


def new_link(slug: str) -> tuple[str, str, dt.datetime]:
    """The path to hand over, the fingerprint to store and the end of its life. The token itself is kept nowhere."""
    token = secrets.token_urlsafe(32)
    return "/set-password#" + urlencode({"workspace": slug, "token": token}), fingerprint(token), dt.datetime.now(dt.UTC) + LINK_LIFE


@router.get("", response_model=list[MemberOut])
def list_members(principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    require(principal, Permission.manage_settings)
    return [_out(u, m) for u, m in db.execute(
        select(User, Membership).join(Membership, Membership.user_id == User.id)
        .where(Membership.tenant_id == principal.tenant_id).order_by(User.email))]


@router.post("", response_model=LinkOut, status_code=201)
def add_member(body: MemberIn, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    """The account has no password until its owner chooses one through the link."""
    tenant = _admin(principal, db)
    path, link_hash, expires = new_link(tenant.slug)
    # The database hides a user who has no membership yet, so the number is drawn first and nothing is read back.
    user_id: int = db.execute(text("SELECT nextval(pg_get_serial_sequence('app_user', 'id'))")).scalar_one()
    try:
        db.execute(insert(User.__table__).values(  # type: ignore[arg-type]
            id=user_id, email=body.email, password_hash="", link_hash=link_hash, link_expires_at=expires))
        db.add(Membership(tenant_id=tenant.id, user_id=user_id, role=body.role))
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This address cannot be added. It already has an account.") from None
    _audit(db, principal, "member.added", user_id, {"email": body.email, "role": body.role.value})
    db.commit()
    return {"user_id": user_id, "link_path": path, "expires_at": expires}


@router.put("/second-factor-rule", status_code=204)
def set_rule(body: RuleIn, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> None:
    tenant = _admin(principal, db)
    if body.required and not db.scalar(select(User.second_factor_on).where(User.id == principal.user_id).with_for_update()):
        raise HTTPException(409, "Set up two-step sign-in for yourself first")
    if tenant.second_factor_required != body.required:
        tenant.second_factor_required = body.required
        db.add(AuditEvent(tenant_id=tenant.id, actor_user_id=principal.user_id, action="settings.second_factor_rule", entity="tenant",
                          entity_id=str(tenant.id), detail={"old": not body.required, "new": body.required}))
    db.commit()


@router.patch("/{user_id}", response_model=MemberOut)
def change_member(
    user_id: int, body: MemberChange, principal: Principal = Depends(get_principal), db: Session = Depends(get_db),
) -> dict[str, Any]:
    _admin(principal, db)
    user, member = _other(principal, db, user_id)
    old = {"role": member.role.value, "active": member.active}
    if body.role is not None:
        member.role = body.role
    if body.active is not None and body.active != member.active:
        member.active = body.active
        user.session_version += 1  # sessions and links from before stay dead when access is given back
        user.link_hash = user.link_expires_at = None
    new = {"role": member.role.value, "active": member.active}
    if new != old:
        _audit(db, principal, "member.changed", user.id, {"old": old, "new": new})
    db.commit()
    return _out(user, member)


@router.post("/{user_id}/link", response_model=LinkOut)
def password_link(user_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> dict[str, Any]:
    """A one-time link to choose a new password. The old password works until the link is used."""
    tenant = _admin(principal, db)
    user, member = _other(principal, db, user_id)
    if not member.active:
        raise HTTPException(409, "Turn access on first")
    path, link_hash, expires = new_link(tenant.slug)
    user.link_hash, user.link_expires_at = link_hash, expires
    _audit(db, principal, "member.password_link", user.id, {})
    db.commit()
    return {"user_id": user.id, "link_path": path, "expires_at": expires}


@router.post("/{user_id}/second-factor/reset", status_code=204)
def reset_second_factor(user_id: int, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> None:
    """For a lost phone. Ends the sessions of that person."""
    _admin(principal, db)
    user, _ = _other(principal, db, user_id)
    user.clear_second_factor()
    user.session_version += 1
    _audit(db, principal, "member.second_factor_reset", user.id, {})
    db.commit()
