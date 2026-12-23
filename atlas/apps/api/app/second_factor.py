"""Two-step sign-in: codes of an authenticator app (RFC 6238), recovery codes, and the encryption of the shared secret."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

import segno
from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

STEP = 30  # seconds one code is valid
RECOVERY_CODES = 10


def _box() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"atlas second factor" + settings.data_key.encode()).digest()))


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def lock(secret: str) -> str:
    """Encrypted for the database, so that a stolen backup alone does not give anybody the codes."""
    return _box().encrypt(secret.encode()).decode()


def unlock(stored: str) -> str:
    try:
        return _box().decrypt(stored.encode()).decode()
    except InvalidToken:
        raise RuntimeError("A two-step secret cannot be read. Was ATLAS_DATA_KEY changed?") from None


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()  # what authenticator apps use
    start = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[start:start + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def matching_step(secret: str, code: str, last_used: int) -> int | None:
    """The time step this code belongs to, allowing for a clock that is 30 seconds off. A step that was used never counts again."""
    now = int(time.time()) // STEP
    for step in (now - 1, now, now + 1):
        if step > last_used and hmac.compare_digest(code_at(secret, step).encode(), code.encode()):
            return step
    return None


def new_recovery_codes() -> list[str]:
    raw = [base64.b32encode(secrets.token_bytes(10)).decode() for _ in range(RECOVERY_CODES)]
    return ["-".join(r[i:i + 4] for i in range(0, 16, 4)) for r in raw]


def fingerprint(value: str) -> str:
    """For random values of 80 bits or more, which nobody can guess from a fast hash."""
    return hashlib.sha256(value.encode()).hexdigest()


def recovery_fingerprint(code: str) -> str:
    return fingerprint(code.replace("-", "").replace(" ", "").upper())


def qr_image(secret: str, email: str, workspace: str) -> str:
    issuer = f"ATLAS ({workspace})"
    uri = f"otpauth://totp/{quote(issuer)}:{quote(email)}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period={STEP}"
    image: str = segno.make(uri, error="m").svg_data_uri(scale=5, border=4, light="#fff")
    return image
