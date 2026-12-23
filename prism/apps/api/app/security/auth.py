"""Sign-in, sessions and roles. The tenant always comes from the session, never from the browser."""

import hashlib
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.errors import ApiError
from app.models import AppUser, Membership, Tenant, UserSession

COOKIE = "prism_session"
hasher = PasswordHasher()
_DUMMY = hasher.hash(secrets.token_hex(16))


@dataclass
class Actor:
    user: AppUser
    tenant: Tenant
    role: str


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class LoginLimiter:
    """Counts failed sign-ins in memory. Enough for one API process; see docs/SECURITY.md."""

    def __init__(self):
        self.failures: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, key: str) -> None:
        with self.lock:
            recent = self.failures[key]
            while recent and recent[0] < time.monotonic() - settings().login_window_seconds:
                recent.popleft()
            if len(recent) >= settings().login_attempts:
                raise ApiError(429, "TOO_MANY_ATTEMPTS", "Too many failed sign-ins. Wait a few minutes and try again.")

    def fail(self, key: str) -> None:
        with self.lock:
            self.failures[key].append(time.monotonic())

    def clear(self, key: str) -> None:
        with self.lock:
            self.failures.pop(key, None)


limiter = LoginLimiter()


def sign_in(db: Session, email: str, password: str, address: str) -> tuple[str, Actor]:
    email = email.strip().lower()
    key = f"{address}|{email}"
    limiter.check(key)
    user = db.scalar(select(AppUser).where(AppUser.email == email))
    try:
        hasher.verify(user.password_hash if user else _DUMMY, password)
        valid = user is not None and user.is_active
    except (VerificationError, InvalidHashError):
        valid = False
    membership = db.scalar(select(Membership).where(Membership.user_id == user.id).limit(1)) if valid else None
    if membership is None:
        limiter.fail(key)
        raise ApiError(401, "SIGN_IN_FAILED", "The email or password is not correct.")
    limiter.clear(key)
    token = secrets.token_urlsafe(32)
    db.execute(delete(UserSession).where(UserSession.expires_at < func.now()))
    db.add(UserSession(token_hash=_digest(token), tenant_id=membership.tenant_id, user_id=user.id,
                       expires_at=datetime.now(UTC) + timedelta(hours=settings().session_hours)))
    db.commit()
    return token, Actor(user, db.get_one(Tenant, membership.tenant_id), membership.role)


def sign_out(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(UserSession).where(UserSession.token_hash == _digest(token)))
        db.commit()


def current_actor(request: Request, db: Session = Depends(get_db)) -> Actor:
    token = request.cookies.get(COOKIE)
    row = token and db.execute(
        select(AppUser, Tenant, Membership.role)
        .join(UserSession, UserSession.user_id == AppUser.id)
        .join(Membership, (Membership.user_id == AppUser.id) & (Membership.tenant_id == UserSession.tenant_id))
        .join(Tenant, Tenant.id == UserSession.tenant_id)
        .where(UserSession.token_hash == _digest(token), UserSession.expires_at > func.now(), AppUser.is_active)
    ).first()
    if not row:
        raise ApiError(401, "NOT_SIGNED_IN", "Sign in to continue.")
    return Actor(*row)


def allow(*roles: str):
    def check_role(actor: Actor = Depends(current_actor)) -> Actor:
        if actor.role not in roles:
            raise ApiError(403, "NOT_ALLOWED", "Your role does not allow this action.")
        return actor

    return check_role


CAN_UPLOAD = ("tenant_admin", "uploader", "reviewer")
CAN_CORRECT = ("tenant_admin", "reviewer")
CAN_IMPORT = ("tenant_admin", "reviewer")
CAN_DECIDE = ("tenant_admin", "approver")  # and never on an invoice they worked on themselves
CAN_EXPORT = ("tenant_admin", "approver")
CAN_DOWNLOAD = ("tenant_admin", "approver", "auditor")


def demo_accounts(db: Session) -> list[dict]:
    if settings().env == "production":
        return []
    rows = db.execute(select(AppUser.email, AppUser.display_name, Membership.role, Tenant.name)
                      .join(Membership, Membership.user_id == AppUser.id).join(Tenant, Tenant.id == Membership.tenant_id)
                      .where(Tenant.is_demo).order_by(Tenant.name.desc(), AppUser.email))
    return [{"email": e, "name": n, "role": r, "workspace": t} for e, n, r, t in rows]


def valid_id(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ApiError(404, "NOT_FOUND", "Not found.") from None
