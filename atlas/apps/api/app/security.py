"""Security primitives for ATLAS: password hashing, roles, permissions and tenant guards.

Design notes
------------
* Password hashing uses ``hashlib.scrypt`` with parameters fixed by this module.
  Verification accepts the current parameters and the ones this module used before,
  never others, so a stored hash cannot request a cheaper KDF. An older hash is
  replaced at the next sign-in.
* The active tenant is always taken from the authenticated :class:`Principal`
  (derived server-side from membership); :func:`assert_same_tenant` exists so
  that resource tenant ids are compared against it and never trusted from a
  client-supplied field.
* Approval is separated from authorship: no principal may approve a plan they
  created, regardless of role.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from enum import Enum
from typing import Final


class Role(str, Enum):
    planner = "planner"
    approver = "approver"
    analyst = "analyst"
    viewer = "viewer"
    admin = "admin"


class Permission(str, Enum):
    import_data = "import_data"
    run_forecast = "run_forecast"
    view = "view"
    edit_plan = "edit_plan"
    override_line = "override_line"
    approve_plan = "approve_plan"
    export_plan = "export_plan"
    manage_settings = "manage_settings"


# ---------------------------------------------------------------------------
# Password hashing (scrypt)
# ---------------------------------------------------------------------------

_SCRYPT_N: Final[int] = 2**17  # the OWASP minimum for scrypt
_OLDER_N: Final[tuple[int, ...]] = (2**15,)  # still accepted, and replaced at the next sign-in
_SCRYPT_R: Final[int] = 8
_SCRYPT_P: Final[int] = 1
_SCRYPT_DKLEN: Final[int] = 32
_SCRYPT_MAXMEM: Final[int] = 256 * 1024 * 1024  # 256 MB
_SALT_LEN: Final[int] = 16
_MIN_PASSWORD_LEN: Final[int] = 12
_ENCODING_PREFIX: Final[str] = "scrypt"
_ENCODING_PARTS: Final[int] = 6


def hash_password(password: str) -> str:
    """Hash ``password`` with scrypt and return a self-describing encoding.

    The encoding is ``scrypt$n$r$p$salt_b64$hash_b64``. A fresh 16-byte salt is
    generated per call, so two hashes of the same password always differ.

    Raises:
        ValueError: if the password is shorter than 12 characters.
    """
    if len(password) < _MIN_PASSWORD_LEN:
        raise ValueError("Password must be at least 12 characters long")

    salt = secrets.token_bytes(_SALT_LEN)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
        maxmem=_SCRYPT_MAXMEM,
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    hash_b64 = base64.b64encode(dk).decode("ascii")
    return f"{_ENCODING_PREFIX}${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt_b64}${hash_b64}"


def needs_rehash(encoded: str) -> bool:
    """True when a verified hash was made at an older, cheaper cost."""
    return not encoded.startswith(f"{_ENCODING_PREFIX}${_SCRYPT_N}$")


def verify_password(password: str, encoded: str) -> bool:
    """Return ``True`` only if ``password`` matches the scrypt encoding.

    Malformed, truncated, tampered or downgraded encodings return ``False``
    rather than raising. Parameter and length checks are enforced before any
    KDF work is performed, and the comparison is constant time.
    """
    try:
        parts = encoded.split("$")
        if len(parts) != _ENCODING_PARTS:
            return False
        prefix, n_str, r_str, p_str, salt_b64, hash_b64 = parts
        if prefix != _ENCODING_PREFIX:
            return False

        n = int(n_str)
        r = int(r_str)
        p = int(p_str)
        # Reject any encoding that does not use the current policy parameters:
        # accepting a stored 'n'/'r'/'p' would allow a cheap-KDF downgrade.
        if n not in (_SCRYPT_N, *_OLDER_N) or (r, p) != (_SCRYPT_R, _SCRYPT_P):
            return False

        salt = base64.b64decode(salt_b64, validate=True)
        expected_hash = base64.b64decode(hash_b64, validate=True)
    except (ValueError, TypeError):  # a base64 error is a ValueError
        return False

    if len(salt) != _SALT_LEN or len(expected_hash) != _SCRYPT_DKLEN:
        return False

    try:
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=_SCRYPT_DKLEN,
            maxmem=_SCRYPT_MAXMEM,
        )
    except (ValueError, TypeError, MemoryError):
        return False

    return hmac.compare_digest(dk, expected_hash)


# ---------------------------------------------------------------------------
# Roles and permissions
# ---------------------------------------------------------------------------

# Explicitly enumerated so that adding a member to ``Permission`` never grants
# it to ``admin`` implicitly; the guard below forces a deliberate review.
_ADMIN_PERMISSIONS: Final[frozenset[Permission]] = frozenset(
    {
        Permission.import_data,
        Permission.run_forecast,
        Permission.view,
        Permission.edit_plan,
        Permission.override_line,
        Permission.approve_plan,
        Permission.export_plan,
        Permission.manage_settings,
    }
)

_UNREVIEWED_PERMISSIONS: Final[frozenset[Permission]] = (
    frozenset(Permission) - _ADMIN_PERMISSIONS
)
if _UNREVIEWED_PERMISSIONS:  # pragma: no cover - import-time invariant
    raise RuntimeError(
        "New Permission members must be explicitly reviewed for the admin role "
        f"before being granted; unreviewed: {sorted(p.value for p in _UNREVIEWED_PERMISSIONS)}"
    )

ROLE_PERMISSIONS: Final[dict[Role, set[Permission]]] = {
    Role.viewer: {Permission.view},
    Role.analyst: {Permission.view, Permission.run_forecast},
    Role.planner: {
        Permission.view,
        Permission.import_data,
        Permission.run_forecast,
        Permission.edit_plan,
        Permission.override_line,
        Permission.export_plan,
    },
    Role.approver: {Permission.view, Permission.approve_plan, Permission.export_plan},
    Role.admin: set(_ADMIN_PERMISSIONS),
}


def has_permission(role: Role, perm: Permission) -> bool:
    """Return whether ``role`` grants ``perm``. Unknown roles are denied."""
    return perm in ROLE_PERMISSIONS.get(role, set())


# ---------------------------------------------------------------------------
# Principal and enforcement helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Principal:
    """Authenticated caller. ``tenant_id`` is derived server-side from
    membership and must never be taken from a client-supplied field."""

    user_id: int
    tenant_id: int
    role: Role


class TenantAccessError(Exception):
    """Raised when a resource belongs to a different tenant than the principal."""


class PermissionDenied(Exception):
    """Raised when a principal's role lacks the required permission."""


def require(principal: Principal, perm: Permission) -> None:
    """Raise :class:`PermissionDenied` unless ``principal`` grants ``perm``."""
    if not has_permission(principal.role, perm):
        raise PermissionDenied(f"Role {principal.role.value} lacks permission {perm.value}")


def assert_same_tenant(principal: Principal, resource_tenant_id: int) -> None:
    """Raise :class:`TenantAccessError` on any tenant mismatch.

    The comparison target is always the principal's server-derived tenant; the
    resource tenant id is only ever the value being checked.
    """
    if principal.tenant_id != resource_tenant_id:
        raise TenantAccessError("Tenant mismatch")


def can_approve(principal: Principal, plan_created_by_user_id: int) -> bool:
    """Return whether ``principal`` may approve a plan they did not create.

    Self-approval is refused for every role, including ``admin``.
    """
    if principal.user_id == plan_created_by_user_id:
        return False
    return has_permission(principal.role, Permission.approve_plan)
