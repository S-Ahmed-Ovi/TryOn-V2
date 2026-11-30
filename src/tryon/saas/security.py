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
