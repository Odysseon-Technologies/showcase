from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import date
from typing import Annotated

import anyio
import anyio.to_thread
from fastapi import Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import CONNECTIONS, app_session_factory, set_tenant
from app.models import Membership, Tenant, User
from app.security import Principal
from app.auth import verify_session, InvalidSession


# The __Host- prefix makes browsers refuse a cookie of this name set by a sibling domain or over plain HTTP.
COOKIE = "atlas_session" if settings.relaxed else "__Host-atlas_session"


AsOf = Annotated[date | None, Query(ge=date(2000, 1, 1), le=date(2100, 1, 1))]
Latest = Annotated[int, Query(ge=1, le=200)]  # how many of the newest entries a list returns


# A request holds its connection until the answer is sent, and each of its steps needs a thread of the server (40 in all).
# If requests waited for a connection inside a thread, a crowd would fill all threads and nobody could finish. They wait here instead.
_turns = asyncio.Semaphore(CONNECTIONS)
MAX_WAIT = 20  # seconds


async def get_db() -> AsyncGenerator[Session, None]:
    """A database session for one request. The caller commits; anything not committed is rolled back at the end."""
    try:
        async with asyncio.timeout(MAX_WAIT):
            await _turns.acquire()
    except TimeoutError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "ATLAS is very busy. Try again in a moment.") from None
    db = app_session_factory()
    try:
        yield db
    finally:
        with anyio.CancelScope(shield=True):  # also when the browser has gone away
            await anyio.to_thread.run_sync(db.close)
        _turns.release()


def _extract_token(request: Request, authorization: str | None) -> str | None:
    """
    Extract session token from Authorization header or cookie.

    Priority: Authorization: Bearer <token> > session cookie
    """
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and token:
            return token

    cookie_token = request.cookies.get(COOKIE)
    if cookie_token:
        return cookie_token

    return None


def get_signed_in(
    request: Request,
    db: Session = Depends(get_db),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> Principal:
    """
    FastAPI dependency that resolves the current authenticated principal.

    - Extracts token from Authorization header or 'atlas_session' cookie
    - Verifies token signature and expiry
    - Loads membership from database for (user_id, tenant_id)
    - Returns Principal with role FROM THE DATABASE (never from token)
    - Raises 401 for missing/invalid/expired token
    - Raises 403 if membership no longer exists or user/tenant missing
    """
    token = _extract_token(request, authorization)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = verify_session(token, settings.session_secret)
    except InvalidSession as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(e),
            headers={"WWW-Authenticate": "Bearer"},
        ) from e

    set_tenant(db, payload["tenant_id"])  # from here the database itself hides every other tenant

    # Load membership from database - this is the source of truth for role
    membership = (
        db.query(Membership)
        .filter(
            Membership.user_id == payload["user_id"],
            Membership.tenant_id == payload["tenant_id"],
        )
        .first()
    )

    if not membership or not membership.active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Membership not found or revoked",
        )

    # Verify user and tenant still exist (prevent orphaned references)
    user = db.query(User).filter(User.id == membership.user_id).first()
    tenant = db.query(Tenant).filter(Tenant.id == membership.tenant_id).first()

    if not user or not tenant:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User or tenant not found",
        )

    if user.session_version != payload["ver"]:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This session has ended. Sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return Principal(
        user_id=membership.user_id,
        tenant_id=membership.tenant_id,
        role=membership.role,
    )


def second_factor_missing(db: Session, principal: Principal) -> bool:
    return bool(db.scalar(select(Tenant.second_factor_required).where(Tenant.id == principal.tenant_id))
                and not db.scalar(select(User.second_factor_on).where(User.id == principal.user_id)))


def get_principal(principal: Principal = Depends(get_signed_in), db: Session = Depends(get_db)) -> Principal:
    """What every route uses, except those that a person needs to set up two-step sign-in."""
    if second_factor_missing(db, principal):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This workspace requires two-step sign-in. Set it up first.")
    return principal
