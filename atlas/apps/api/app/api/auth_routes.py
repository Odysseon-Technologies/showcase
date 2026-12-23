from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from collections import deque
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import AuditEvent, Membership, Tenant, User
from app.security import Principal, Role, hash_password, needs_rehash, verify_password
from app import second_factor as two_step
from app.auth import sign_session
from app.api.deps import COOKIE, get_db, get_signed_in, second_factor_missing
from app.config import settings
from app.db import set_login, set_tenant

log = logging.getLogger(__name__)


router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

# Verified when the user or tenant is unknown, so response time does not reveal which accounts exist.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(32))

_EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Failed sign-ins per account name and per network address. Held in memory, which suits the single API process.
MAX_FAILURES = 10
MAX_ADDRESS_FAILURES = 50  # higher, because an office may share one address
FAILURE_WINDOW = 15 * 60  # seconds
_MAX_TRACKED = 10_000
_failures: dict[tuple[str, ...], deque[float]] = {}
_failures_lock = threading.Lock()
# Each check needs 128 MB and much processor time, so a flood of sign-ins must wait here and not exhaust the server.
_hashing = threading.BoundedSemaphore(2)


def _limit(key: tuple[str, ...]) -> int:
    return MAX_ADDRESS_FAILURES if key[0] == "address" else MAX_FAILURES


def _start_attempt(*keys: tuple[str, ...]) -> float:
    """Count this attempt as failed before the password is checked, so that parallel guesses cannot pass the limit together."""
    now = time.monotonic()
    with _failures_lock:
        for key in keys:
            times = _failures.get(key)
            while times and times[0] < now - FAILURE_WINDOW:
                times.popleft()
            if times and len(times) >= _limit(key):
                raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed sign-ins. Try again in 15 minutes.")
        for key in keys:
            if key not in _failures and len(_failures) >= _MAX_TRACKED:
                _make_room(now)
            _failures.setdefault(key, deque()).append(now)
    return now


def _make_room(now: float) -> None:
    """Keep memory bounded: drop expired names first, then the oldest one that is not blocked, so a flood of names lifts no block."""
    for key in [k for k, times in _failures.items() if not times or times[-1] < now - FAILURE_WINDOW]:
        del _failures[key]
    if len(_failures) >= _MAX_TRACKED:
        _failures.pop(next((k for k, times in _failures.items() if len(times) < _limit(k)), next(iter(_failures))))


def _forget(started: float, address: tuple[str, ...]) -> None:
    with _failures_lock:
        times = _failures.get(address)
        if times and started in times:
            times.remove(started)


def _attempt_succeeded(started: float, account: tuple[str, ...], address: tuple[str, ...]) -> None:
    with _failures_lock:
        _failures.pop(account, None)
    _forget(started, address)


def _password_ok(password: str, stored_hash: str) -> bool:
    with _hashing:
        return verify_password(password, stored_hash)


def _start_session(response: Response, user: User, tenant_id: int) -> None:
    token = sign_session(user.id, tenant_id, settings.session_secret, version=user.session_version)
    response.set_cookie(
        key=COOKIE, value=token, httponly=True, secure=not settings.relaxed, samesite="strict", max_age=8 * 3600, path="/",
    )


def _audit(db: Session, tenant_id: int, user_id: int, action: str) -> None:
    db.add(AuditEvent(tenant_id=tenant_id, actor_user_id=user_id, action=action, entity="app_user", entity_id=str(user_id), detail={}))


def _email(value: str) -> str:
    if not _EMAIL_REGEX.match(value) or not value.isprintable():
        raise ValueError("Invalid email format")
    return value.lower()


Email = Annotated[str, Field(max_length=254), AfterValidator(_email)]


def _locked(db: Session, user_id: int) -> User:
    return db.scalars(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)).one()


def _use_code(user: User, code: str) -> bool:
    """True for a current code or an unused recovery code, which is then used up. The caller holds the lock on the user."""
    code = code.strip()
    if (digits := code.replace(" ", "")).isdigit():  # many apps show the code as 123 456
        code = digits
    if len(code) == 6:
        if not user.second_factor_secret:
            return False
        step = two_step.matching_step(two_step.unlock(user.second_factor_secret), code, user.second_factor_step)
        if step is None:
            return False
        user.second_factor_step = step
        return True
    used = two_step.recovery_fingerprint(code)
    if not user.second_factor_on or used not in user.recovery_hashes:
        return False
    user.recovery_hashes = [h for h in user.recovery_hashes if h != used]
    return True


def _confirmed_password(password: str, request: Request, principal: Principal, db: Session, code: str | None = None) -> User:
    """The user, locked, after the password and, when given, the code were right. Wrong tries count towards the limit."""
    keys = (("password", str(principal.user_id)), ("address", request.client.host if request.client else "unknown"))
    started = _start_attempt(*keys)
    user = _locked(db, principal.user_id)
    if not _password_ok(password, user.password_hash):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The current password is wrong")
    if code is not None and not _use_code(user, code):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That code is not right")
    _attempt_succeeded(started, *keys)
    return user


def _set_password(user: User, password: str) -> None:
    """End all sessions and open links along with the old password."""
    name = user.email.split("@")[0].lower()
    if len(name) >= 4 and name in password.lower():  # "al" is in too many words
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a new password that does not contain your user name")
    with _hashing:
        user.password_hash = hash_password(password)
    user.session_version += 1
    user.link_hash = user.link_expires_at = None


class LoginRequest(BaseModel):
    email: Email
    password: str = Field(max_length=256)
    tenant_slug: str = Field(max_length=100)
    code: str | None = Field(default=None, max_length=32)


class LoginResponse(BaseModel):
    status: str  # signed_in or code_required
    tenant: str | None = None
    role: Role | None = None


class LinkRequest(BaseModel):
    tenant_slug: str = Field(max_length=100)
    token: str = Field(min_length=20, max_length=100)
    new_password: str = Field(min_length=12, max_length=256)


class PasswordOnly(BaseModel):
    password: str = Field(max_length=256)


class CodeOnly(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class PasswordAndCode(PasswordOnly, CodeOnly):
    pass


class SecretOut(BaseModel):
    secret: str
    qr: str


class RecoveryOut(BaseModel):
    recovery_codes: list[str]


class MeResponse(BaseModel):
    user_id: int
    tenant_id: int
    tenant_slug: str
    role: Role
    email: str
    second_factor: bool
    second_factor_missing: bool


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)) -> LoginResponse:
    """Check the password and the membership, then set the session cookie. The token is never part of the answer."""
    account = ("account", body.tenant_slug, body.email)
    address = ("address", request.client.host if request.client else "unknown")
    started = _start_attempt(account, address)

    # The database shows only the workspace that is named here, and users only within it.
    set_login(db, body.tenant_slug)
    tenant = db.scalar(select(Tenant).where(Tenant.slug == body.tenant_slug))
    user = membership = None
    if tenant:
        set_tenant(db, tenant.id)
        user = db.scalar(select(User).where(User.email == body.email))
    if tenant and user:
        membership = db.scalar(select(Membership).where(Membership.user_id == user.id, Membership.tenant_id == tenant.id))

    # Always the same work and the same answer, so neither time nor text reveals which accounts exist.
    password_ok = _password_ok(body.password, (user.password_hash if user else "") or _DUMMY_HASH)
    # An invited person has no password yet: the stand-in above must never open that account.
    if not (tenant and user and user.password_hash and membership and membership.active and password_ok):
        log.warning("failed sign-in from %s", address[1])
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")

    # From here the row is locked: of two requests with the same code only one can use it, and a newer password is never overwritten.
    checked = user.password_hash
    user = _locked(db, user.id)
    db.refresh(membership)
    if not membership.active or user.password_hash != checked and not _password_ok(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    if user.second_factor_on:
        if not body.code:
            _forget(started, address)  # a colleague's half sign-in must not block the office; for the account it counts until the code is right
            return LoginResponse(status="code_required")
        if not _use_code(user, body.code):
            log.warning("wrong second step from %s", address[1])
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That code is not right")

    _attempt_succeeded(started, account, address)
    if needs_rehash(user.password_hash):
        with _hashing:
            user.password_hash = hash_password(body.password)
    _audit(db, tenant.id, user.id, "auth.signed_in")
    db.commit()
    _start_session(response, user, tenant.id)
    return LoginResponse(status="signed_in", tenant=tenant.slug, role=membership.role)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request, response: Response, db: Session = Depends(get_db), authorization: str | None = Header(default=None),
) -> None:
    """End every session of this user, also on other devices. Safe to call without a session."""
    response.delete_cookie(COOKIE, path="/", httponly=True, secure=not settings.relaxed, samesite="strict")
    try:
        principal = get_signed_in(request, db, authorization)
    except HTTPException:
        return  # nothing left to end
    db.execute(update(User).where(User.id == principal.user_id).values(session_version=User.session_version + 1))
    _audit(db, principal.tenant_id, principal.user_id, "auth.signed_out")
    db.commit()


@router.post("/link", status_code=status.HTTP_204_NO_CONTENT)
def use_link(body: LinkRequest, request: Request, db: Session = Depends(get_db)) -> None:
    """Choose a password with the one-time link of an admin. The person signs in afterwards, with the second step if there is one."""
    address = ("address", request.client.host if request.client else "unknown")
    started = _start_attempt(address)
    set_login(db, body.tenant_slug)
    tenant_id = db.scalar(select(Tenant.id).where(Tenant.slug == body.tenant_slug))
    user = None
    if tenant_id:
        set_tenant(db, tenant_id)
        user = db.scalar(
            select(User).join(Membership, Membership.user_id == User.id)
            .where(Membership.tenant_id == tenant_id, Membership.active, User.link_hash == two_step.fingerprint(body.token),
                   User.link_expires_at > datetime.now(UTC)).with_for_update(of=User))
    if tenant_id is None or user is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "This link has expired or was used. Ask an admin for a new one.")
    _set_password(user, body.new_password)
    _audit(db, tenant_id, user.id, "auth.password_set_by_link")
    db.commit()
    _attempt_succeeded(started, ("link", str(user.id)), address)


@router.post("/second-factor/start", response_model=SecretOut)
def start_second_factor(
    body: PasswordOnly, request: Request, principal: Principal = Depends(get_signed_in), db: Session = Depends(get_db),
) -> SecretOut:
    """A new secret for the authenticator app. It counts only after a code from the app confirms it."""
    user = _confirmed_password(body.password, request, principal, db)
    if user.second_factor_on:
        raise HTTPException(status.HTTP_409_CONFLICT, "Two-step sign-in is already on")
    secret = two_step.new_secret()
    user.second_factor_secret = two_step.lock(secret)
    slug = db.scalars(select(Tenant.slug).where(Tenant.id == principal.tenant_id)).one()
    db.commit()
    return SecretOut(secret=secret, qr=two_step.qr_image(secret, user.email, slug))


@router.post("/second-factor/confirm", response_model=RecoveryOut)
def confirm_second_factor(
    body: CodeOnly, request: Request, response: Response,
    principal: Principal = Depends(get_signed_in), db: Session = Depends(get_db),
) -> RecoveryOut:
    keys = (("confirm", str(principal.user_id)), ("address", request.client.host if request.client else "unknown"))
    started = _start_attempt(*keys)
    user = _locked(db, principal.user_id)
    if user.second_factor_on or not user.second_factor_secret:
        raise HTTPException(status.HTTP_409_CONFLICT, "Start the setup again")
    if not _use_code(user, body.code):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That code is not right. Check that the clock of your phone is correct.")
    _attempt_succeeded(started, *keys)
    codes = two_step.new_recovery_codes()
    user.second_factor_on = True
    user.recovery_hashes = [two_step.recovery_fingerprint(c) for c in codes]
    user.session_version += 1
    _audit(db, principal.tenant_id, user.id, "auth.second_factor_on")
    db.commit()
    _start_session(response, user, principal.tenant_id)
    return RecoveryOut(recovery_codes=codes)


@router.post("/second-factor/off", status_code=status.HTTP_204_NO_CONTENT)
def stop_second_factor(
    body: PasswordAndCode, request: Request, response: Response,
    principal: Principal = Depends(get_signed_in), db: Session = Depends(get_db),
) -> None:
    # Locked, so that an admin cannot switch the rule on in the same moment.
    if db.scalar(select(Tenant.second_factor_required).where(Tenant.id == principal.tenant_id).with_for_update()):
        raise HTTPException(status.HTTP_409_CONFLICT, "This workspace requires two-step sign-in")
    user = _confirmed_password(body.password, request, principal, db, body.code)
    user.clear_second_factor()
    user.session_version += 1
    _audit(db, principal.tenant_id, user.id, "auth.second_factor_off")
    db.commit()
    _start_session(response, user, principal.tenant_id)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: PasswordChange, request: Request, response: Response,
    principal: Principal = Depends(get_signed_in), db: Session = Depends(get_db),
) -> None:
    """Replace the password, end all other sessions and keep this one."""
    user = _confirmed_password(body.current_password, request, principal, db)
    if body.new_password == body.current_password:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose a new password that differs from the current one")
    _set_password(user, body.new_password)
    _audit(db, principal.tenant_id, user.id, "auth.password_changed")
    db.commit()
    _start_session(response, user, principal.tenant_id)


@router.get("/me", response_model=MeResponse)
def me(
    principal: Principal = Depends(get_signed_in),
    db: Session = Depends(get_db),
) -> MeResponse:
    """
    Return the current authenticated principal's information.

    Requires valid session token (via Authorization header or cookie).
    """
    tenant = db.query(Tenant).filter(Tenant.id == principal.tenant_id).first()
    if not tenant:
        # This should not happen if membership exists, but defensive
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant not found",
        )

    user = db.get_one(User, principal.user_id)
    return MeResponse(
        email=user.email,
        second_factor=user.second_factor_on,
        second_factor_missing=second_factor_missing(db, principal),
        user_id=principal.user_id,
        tenant_id=principal.tenant_id,
        tenant_slug=tenant.slug,
        role=principal.role,
    )
