"""Passwords, API keys and signed tokens. Standard library only (no extra dependencies)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

_SCRYPT = (2 ** 14, 8, 1)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# ── passwords ──────────────────────────────────────────────────────────────
def hash_password(password: str) -> str:
    salt = os.urandom(16)
    n, r, p = _SCRYPT
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(got, _unb64(digest))
    except (ValueError, TypeError):
        return False


# ── API keys ───────────────────────────────────────────────────────────────
def new_public_key() -> str:
    return "pk_test_" + secrets.token_urlsafe(18).replace("-", "x").replace("_", "y")


def new_secret_key() -> str:
    return "sk_test_" + secrets.token_urlsafe(32).replace("-", "x").replace("_", "y")


def hash_secret(secret: str) -> str:
    """Secret keys are long random strings, so a plain SHA-256 is enough (they are never user-chosen)."""
    return hashlib.sha256(secret.encode()).hexdigest()


def secret_matches(secret: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_secret(secret), stored_hash)


def new_tenant_public_id() -> str:
    return "tnt_" + secrets.token_hex(5)


# ── signed tokens (dashboard login, widget session) ────────────────────────
def sign_token(kind: str, payload: dict, secret_key: str, ttl_seconds: int) -> str:
    body = {**payload, "k": kind, "exp": int(time.time()) + int(ttl_seconds)}
    raw = _b64(json.dumps(body, separators=(",", ":")).encode())
    sig = _b64(hmac.new(secret_key.encode(), raw.encode(), hashlib.sha256).digest())
    return f"{raw}.{sig}"


def read_token(token: str | None, kind: str, secret_key: str) -> dict | None:
    """The payload when the token is genuine, of this kind and not expired; otherwise None."""
    if not token or token.count(".") != 1:
        return None
    raw, sig = token.split(".")
    want = _b64(hmac.new(secret_key.encode(), raw.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, want):
        return None
    try:
        body = json.loads(_unb64(raw))
    except (ValueError, json.JSONDecodeError):
        return None
    if body.get("k") != kind or body.get("exp", 0) < time.time():
        return None
    return body


# ── password rules, one-time links ─────────────────────────────────────────
_COMMON = {"password", "password1", "password123", "12345678", "123456789", "1234567890", "qwerty123", "qwertyuiop", "11111111",
           "iloveyou", "admin123", "welcome1", "letmein1", "tryon123", "abc12345", "00000000", "87654321", "passw0rd"}


def password_problem(password: str, email: str = "") -> str | None:
    """A reason the password is not acceptable, or None."""
    if len(password) < 10:
        return "Use at least 10 characters for your password."
    if len(password) > 200:
        return "That password is too long (200 characters at most)."
    low = password.lower()
    if low in _COMMON or len(set(low)) < 4:
        return "That password is too easy to guess. Choose another one."
    if email and low == email.lower():
        return "Your password must not be your email address."
    return None


def fingerprint(value: str) -> str:
    """A short, non-reversible tag of a value (e.g. the current password hash): a reset link stops working once it changes."""
    return hashlib.sha256(value.encode()).hexdigest()[:16]


# ── 3.1: stable, cacheable addresses for 3D model files ──────────────────────
ASSET_URL_DAYS = 7          # an address stays the same for a week (browsers can reuse the download) ...
ASSET_URL_GRACE = 1         # ... and keeps working for one more week after that


def asset_signature(secret_key: str, tenant_id: int, asset_id: int, version: str, period: int) -> str:
    raw = f"asset:{int(tenant_id)}:{int(asset_id)}:{version}:{int(period)}"
    return _b64(hmac.new(secret_key.encode(), raw.encode(), hashlib.sha256).digest()[:18])


def asset_period(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // 86400) // ASSET_URL_DAYS


def asset_signature_ok(secret_key: str, tenant_id: int, asset_id: int, version: str, period: int, sig: str,
                       now: float | None = None) -> bool:
    current = asset_period(now)
    if not (current - ASSET_URL_GRACE <= int(period) <= current):
        return False
    return hmac.compare_digest(sig or "", asset_signature(secret_key, tenant_id, asset_id, version, period))
