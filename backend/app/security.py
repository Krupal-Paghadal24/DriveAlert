from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Literal

from app.config import Settings, normalize_email

Role = Literal["student", "spc", "admin"]


def clean_email_input(raw: str) -> str | None:
    """Reject control characters/newlines, trim outer spaces, and lowercase."""
    if not isinstance(raw, str):
        return None
    if "\n" in raw or "\r" in raw or "\x00" in raw:
        return None
    cleaned = normalize_email(raw)
    if not cleaned or len(cleaned) > 255:
        return None
    return cleaned


def derive_role(email: str, settings: Settings) -> Role | None:
    """Derive a user's current role directly from env lists on each request."""
    cleaned = clean_email_input(email)
    if cleaned is None:
        return None
    if cleaned in settings.admin_emails:
        return "admin"
    if cleaned in settings.spc_emails:
        return "spc"
    if settings.student_email_pattern.fullmatch(cleaned) is not None:
        return "student"
    return None


def generate_login_code() -> str:
    """Generate a cryptographically secure 6-digit login code."""
    return f"{secrets.randbelow(1_000_000):06d}"


def _derive_subkey(secret: str, purpose: bytes) -> bytes:
    return hmac.new(secret.encode("utf-8"), purpose, hashlib.sha256).digest()


def hash_login_code(secret: str, email: str, code: str) -> str:
    """Hash a login code using domain-separated HMAC-SHA256 tied to the email."""
    key = _derive_subkey(secret, b"drivealert:login_code:v1")
    message = f"{email}:{code}".encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def verify_login_code_hash(secret: str, email: str, code: str, expected_hash: str) -> bool:
    computed = hash_login_code(secret, email, code)
    return hmac.compare_digest(computed, expected_hash)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def create_session_token(
    secret: str,
    user_id: int,
    ttl_seconds: int,
    *,
    now: int | None = None,
) -> str:
    issued_at = int(time.time()) if now is None else int(now)
    payload = {"uid": user_id, "iat": issued_at, "exp": issued_at + ttl_seconds}
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_part = _b64url_encode(payload_bytes)
    key = _derive_subkey(secret, b"drivealert:session:v1")
    sig = hmac.new(key, payload_part.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_part}.{_b64url_encode(sig)}"


def verify_session_token(
    secret: str,
    token: str | None,
    *,
    now: int | None = None,
) -> int | None:
    """Verify signature and expiry; return user_id or None."""
    if not token or not isinstance(token, str):
        return None
    parts = token.split(".")
    if len(parts) != 2:
        return None
    payload_part, sig_part = parts
    if not payload_part or not sig_part:
        return None

    key = _derive_subkey(secret, b"drivealert:session:v1")
    expected_sig = _b64url_encode(
        hmac.new(key, payload_part.encode("ascii"), hashlib.sha256).digest()
    )
    if not hmac.compare_digest(sig_part, expected_sig):
        return None

    try:
        payload = json.loads(_b64url_decode(payload_part).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None

    if not isinstance(payload, dict):
        return None
    uid = payload.get("uid")
    exp = payload.get("exp")
    if not isinstance(uid, int) or isinstance(uid, bool) or uid <= 0:
        return None
    if not isinstance(exp, int) or isinstance(exp, bool):
        return None

    current_ts = int(time.time()) if now is None else int(now)
    if current_ts >= exp:
        return None
    return uid
