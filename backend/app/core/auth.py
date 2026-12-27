from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from app.core.config import Settings, get_settings

_PASSWORD_ALGORITHM = "pbkdf2_sha256"
_PASSWORD_ITERATIONS = 310_000
PASSWORD_MIN_LENGTH = 8


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def hash_password(password: str) -> str:
    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"password must contain at least {PASSWORD_MIN_LENGTH} characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PASSWORD_ITERATIONS)
    return f"{_PASSWORD_ALGORITHM}${_PASSWORD_ITERATIONS}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        algorithm, iterations_text, salt_text, digest_text = encoded.split("$", 3)
        if algorithm != _PASSWORD_ALGORITHM:
            return False
        iterations = int(iterations_text)
        expected = _unb64(digest_text)
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), _unb64(salt_text), iterations
        )
        return hmac.compare_digest(actual, expected)
    except (TypeError, ValueError):
        return False


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _sign(payload: dict[str, Any], settings: Settings | None = None) -> str:
    runtime_settings = settings or get_settings()
    encoded = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = hmac.new(
        runtime_settings.auth_secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{encoded}.{_b64(signature)}"


def _decode_signed(token: str, settings: Settings | None = None) -> dict[str, Any] | None:
    runtime_settings = settings or get_settings()
    try:
        encoded, signature = token.split(".", 1)
        expected = hmac.new(
            runtime_settings.auth_secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256
        )
        if not hmac.compare_digest(_b64(expected.digest()), signature):
            return None
        payload = json.loads(_unb64(encoded))
        if not isinstance(payload, dict):
            return None
        if int(payload.get("exp", 0)) <= int(datetime.now(UTC).timestamp()):
            return None
        return payload
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def issue_access_token(
    user_id: str, session_id: str, *, settings: Settings | None = None
) -> str:
    runtime_settings = settings or get_settings()
    now = datetime.now(UTC)
    return _sign(
        {
            "sub": user_id,
            "sid": session_id,
            "typ": "access",
            "iat": int(now.timestamp()),
            "exp": int(
                (now + timedelta(seconds=runtime_settings.auth_access_ttl_seconds)).timestamp()
            ),
        },
        runtime_settings,
    )


def issue_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def decode_access_token(token: str, *, settings: Settings | None = None) -> dict[str, Any] | None:
    payload = _decode_signed(token, settings)
    if not payload or payload.get("typ") != "access":
        return None
    return payload


def refresh_expiry(*, settings: Settings | None = None) -> datetime:
    runtime_settings = settings or get_settings()
    return datetime.now(UTC) + timedelta(days=runtime_settings.auth_refresh_ttl_days)


def new_session_id() -> str:
    return f"sess_{uuid4().hex[:20]}"


def public_user(user: dict[str, Any], permissions: list[str] | None = None) -> dict[str, Any]:
    return {
        "id": str(user["id"]),
        "name": str(user.get("name", "")),
        "email": str(user.get("email", "")),
        "role": str(user.get("role", "")),
        "status": str(user.get("status", "enabled")),
        "permissions": permissions or [],
    }
