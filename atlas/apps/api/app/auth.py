from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any


class InvalidSession(Exception):
    """Raised when a session token is invalid, expired, or malformed."""


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def _constant_time_compare(a: bytes, b: bytes) -> bool:
    return hmac.compare_digest(a, b)


def sign_session(
    user_id: int,
    tenant_id: int,
    secret: str,
    ttl_seconds: int = 8 * 3600,
    version: int = 0,
) -> str:
    """
    Create a signed session token.

    Format: v1.<base64url(payload)>.<base64url(signature)>
    Payload: JSON with user_id, tenant_id, iat (issued at), exp (expiry), ver (the user's session number)
    Signature: HMAC-SHA256(secret, "v1.<payload>")
    """
    now = int(time.time())
    payload = {
        "user_id": user_id,
        "tenant_id": tenant_id,
        "iat": now,
        "exp": now + ttl_seconds,
        "ver": version,
    }
    payload_json = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    payload_b64 = _b64encode(payload_json.encode("utf-8"))

    signing_input = f"v1.{payload_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    sig_b64 = _b64encode(sig)

    return f"v1.{payload_b64}.{sig_b64}"


def verify_session(token: str, secret: str) -> dict[str, Any]:
    """
    Verify a session token and return the payload as a dict.

    Raises InvalidSession on:
    - Malformed token (wrong format, invalid base64, invalid JSON)
    - Invalid signature (constant-time comparison)
    - Expired token (exp < now)
    - Token issued in the future (iat > now + 60s clock skew tolerance)
    """
    if not token or not token.isascii() or not token.startswith("v1."):
        raise InvalidSession("Malformed token: missing version prefix")

    parts = token.split(".")
    if len(parts) != 3:
        raise InvalidSession("Malformed token: expected 3 parts")

    _, payload_b64, sig_b64 = parts

    # Compared in encoded form: base64 decoding ignores stray bits, so several altered signatures would decode as valid.
    signing_input = f"v1.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not _constant_time_compare(_b64encode(expected_sig).encode("ascii"), sig_b64.encode("ascii")):
        raise InvalidSession("Invalid signature")

    # Decode and parse payload
    try:
        payload_json = _b64decode(payload_b64)
        payload = json.loads(payload_json.decode("utf-8"))
    except Exception as e:
        raise InvalidSession("Malformed token: invalid payload") from e

    if not isinstance(payload, dict) or set(payload) != {"user_id", "tenant_id", "iat", "exp", "ver"}:
        raise InvalidSession("Malformed token: unexpected payload fields")

    # Validate user_id and tenant_id are positive integers (bool is rejected)
    user_id = payload["user_id"]
    tenant_id = payload["tenant_id"]
    if (
        not isinstance(user_id, int)
        or isinstance(user_id, bool)
        or user_id <= 0
    ):
        raise InvalidSession("Invalid user_id")
    if (
        not isinstance(tenant_id, int)
        or isinstance(tenant_id, bool)
        or tenant_id <= 0
    ):
        raise InvalidSession("Invalid tenant_id")

    # Validate iat and exp are integers (bool is rejected) before comparing
    iat = payload["iat"]
    exp = payload["exp"]
    if not isinstance(iat, int) or isinstance(iat, bool):
        raise InvalidSession("Invalid iat")
    if not isinstance(exp, int) or isinstance(exp, bool):
        raise InvalidSession("Invalid exp")

    if not isinstance(payload["ver"], int) or isinstance(payload["ver"], bool):
        raise InvalidSession("Invalid session number")

    now = int(time.time())

    # Check expiry
    if exp <= now:
        raise InvalidSession("Token expired")

    # Check issued-at with clock skew tolerance (60 seconds)
    if iat > now + 60:
        raise InvalidSession("Token issued in the future")

    return {
        "user_id": int(user_id),
        "tenant_id": int(tenant_id),
        "iat": int(iat),
        "exp": int(exp),
        "ver": payload["ver"],
    }
