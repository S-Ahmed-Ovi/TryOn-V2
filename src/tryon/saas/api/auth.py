"""Accounts: sign-up, one sign-in page for everyone (with lock-out), sign-out everywhere, password change, reset links.

3.2.1: TryOn sends no email. A forgotten password is reset by a platform admin (admin console, Users -> Set password or a
reset link they pass on) or on the server (reset_password.bat / deploy/reset_password.sh). A platform admin who belongs
to no store signs in to a platform session: the admin console only. New stores wait for approval
(TRYON_REQUIRE_STORE_APPROVAL): they can sign in and set up, but the try-on works on their website once approved."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from tryon.platform import categories
from tryon.saas import security, services
from tryon.saas.deps import (
    DashCtx,
    any_ctx,
    audit,
    client_ip,
    database,
    issue_dash_token,
    issue_platform_token,
    rate_limit,
    store_blocked_message,
)
from tryon.saas.models import Tenant, TenantMember, User

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_FAILED = 5                       # wrong passwords in a row before the account is locked for a while
LOCK_MINUTES = 15
RESET_HOURS = 24                     # reset links are made by a platform admin and passed on by hand, so they live a day


class RegisterBody(BaseModel):
    company: str = Field(min_length=2, max_length=160, description="The retailer's name; becomes the tenant")
    name: str = Field("", max_length=160)
    email: str = Field(max_length=255)
    password: str = Field(min_length=1, max_length=200)
    sells: list[str] = Field(default_factory=list, description="Category keys the store sells (sunglasses, headwear, earrings, clothing)")
    accept_terms: bool = False


class LoginBody(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=200)


class PasswordChange(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


class EmailBody(BaseModel):
    email: str = Field(max_length=255)


class ResetBody(BaseModel):
    token: str = Field(max_length=600)
    new_password: str = Field(max_length=200)


class TokenBody(BaseModel):
    token: str = Field(max_length=600)


def _me(ctx: DashCtx, user: User | None = None, tenant: Tenant | None = None) -> dict:
    out = {"user": {"email": ctx.email, "name": ctx.name, "is_platform_admin": ctx.is_admin},
           "home": "/admin" if ctx.platform else "/app"}
    if ctx.platform:                                  # 3.2.1: the admin's own session - no store
        out["platform"] = True
        out["tenant"] = None
        return out
    out["tenant"] = {"id": ctx.tenant_id, "public_id": ctx.tenant_public_id, "name": ctx.tenant_name, "role": ctx.role}
    if tenant is not None:
        out["tenant"]["sells"] = [c for c in (tenant.sells or "").split(",") if c]
        out["tenant"]["ai_enabled"] = bool(tenant.ai_enabled)
        out["tenant"]["status"] = tenant.status              # pending: waiting for approval (the workspace shows a banner)
        out["tenant"]["status_reason"] = tenant.status_reason or ""
    if ctx.view_as:
        out["view_as"] = True                         # 3.1: the dashboard shows a "viewing read-only" banner
    return out


def _email(raw: str) -> str:
    email = raw.strip().lower()
    if not EMAIL.match(email):
        raise HTTPException(422, "Enter a valid email address.")
    return email


def _link(request: Request, route: str, token: str) -> str:
    return f"{request.app.state.settings.public_url}/app#/{route}?token={token}"


def reset_link(request: Request, user: User) -> str:
    s = request.app.state.settings
    token = security.sign_token("reset", {"uid": user.id, "pw": security.fingerprint(user.password_hash)}, s.secret_key, RESET_HOURS * 3600)
    return _link(request, "reset", token)


@router.post("/register")
def register(body: RegisterBody, request: Request) -> dict:
    """A retailer signs up: this creates the user, a new tenant (its own products, assets, settings and API keys)."""
    rate_limit(request, "login", client_ip(request))
    email = _email(body.email)
    if (problem := security.password_problem(body.password, email)):
        raise HTTPException(422, problem)
    if not body.accept_terms:
        raise HTTPException(422, "Please accept the terms and the privacy policy to create an account.")
    sells = [c for c in dict.fromkeys(body.sells) if categories.is_valid(c)]
    with database(request).system() as s:
        if s.scalar(select(User.id).where(User.email == email)):
            raise HTTPException(409, "An account with this email already exists. Sign in instead.")
        user = User(email=email, name=body.name.strip(), password_hash=security.hash_password(body.password),
                    password_changed_at=services.utcnow(), last_login_at=services.utcnow())
        s.add(user)
        s.flush()
        tenant, _public, _secret = services.create_tenant(s, body.company, owner=user)
        tenant.sells = ",".join(sells)
        tenant.billing_email = email
        if request.app.state.settings.require_store_approval:
            tenant.status, tenant.status_changed_at = "pending", services.utcnow()      # 3.2.1: waits for a platform admin
        audit(s, request, "account.registered", tenant_id=tenant.id, user_id=user.id, detail={"sells": sells, "status": tenant.status})
        token = issue_dash_token(request, user.id, tenant.id, 0)
        ctx = DashCtx(user.id, user.email, user.name, False, tenant.id, tenant.public_id, tenant.name, "owner")
        out = {"token": token, **_me(ctx, user, tenant)}
    return out


@router.post("/login")
def login(body: LoginBody, request: Request) -> dict:
    rate_limit(request, "login", client_ip(request))
    email = body.email.strip().lower()
    rate_limit(request, "account", email)
    now = services.utcnow()
    with database(request).system() as s:
        user = s.scalar(select(User).where(User.email == email))
        if user is not None and user.locked_until and user.locked_until > now:
            minutes = max(1, int((user.locked_until - now).total_seconds() // 60) + 1)
            raise HTTPException(429, f"Too many wrong passwords. Try again in {minutes} minute{'s' if minutes > 1 else ''}, "
                                     "or reset your password.")
        ok = security.verify_password(body.password, user.password_hash) if user else security.verify_password(body.password, "x$x")
        if not user or not ok:
            if user is not None:
                user.failed_logins = (user.failed_logins or 0) + 1
                if user.failed_logins >= MAX_FAILED:
                    user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
                    user.failed_logins = 0
                    audit(s, request, "account.locked", user_id=user.id)
            s.commit()
            raise HTTPException(401, "Email or password is not correct.")
        row = s.execute(select(TenantMember, Tenant).join(Tenant, Tenant.id == TenantMember.tenant_id)
                        .where(TenantMember.user_id == user.id).order_by(TenantMember.id)).first()
        if user.is_platform_admin and not row:
            # 3.2.1: a platform admin without a store gets the admin console's own session
            user.failed_logins, user.locked_until, user.last_login_at = 0, None, now
            audit(s, request, "account.signed_in", user_id=user.id, detail={"platform": True})
            ctx = DashCtx(user.id, user.email, user.name, True, 0, "", "", "platform", False, True)
            return {"token": issue_platform_token(request, user.id, user.token_version), **_me(ctx, user)}
        if not row:
            raise HTTPException(403, "This account is not linked to a store. Ask your TryOn administrator.")
        member, tenant = row
        if tenant.status in ("suspended", "rejected") and not user.is_platform_admin:
            raise HTTPException(403, store_blocked_message(tenant))
        user.failed_logins, user.locked_until, user.last_login_at = 0, None, now
        audit(s, request, "account.signed_in", tenant_id=tenant.id, user_id=user.id)
        token = issue_dash_token(request, user.id, tenant.id, user.token_version)
        ctx = DashCtx(user.id, user.email, user.name, user.is_platform_admin, tenant.id, tenant.public_id, tenant.name, member.role)
        return {"token": token, **_me(ctx, user, tenant)}


@router.get("/me")
def me(request: Request, ctx: DashCtx = Depends(any_ctx)) -> dict:
    with database(request).system() as s:
        out = _me(ctx, s.get(User, ctx.user_id), None if ctx.platform else s.get(Tenant, ctx.tenant_id))
        out["announcement"] = None if ctx.platform else current_announcement(s)
        return out


def current_announcement(s) -> dict | None:
    """3.2: the platform admin's message to every merchant (the newest active one that has not ended)."""
    from sqlalchemy import or_

    from tryon.saas.models import Announcement
    now = datetime.now(timezone.utc)
    a = s.scalar(select(Announcement).where(Announcement.active.is_(True), or_(Announcement.ends_at.is_(None), Announcement.ends_at > now))
                 .order_by(Announcement.id.desc()).limit(1))
    return None if a is None else {"id": a.id, "message": a.message, "level": a.level}


@router.post("/logout-all")
def logout_all(request: Request, ctx: DashCtx = Depends(any_ctx)) -> dict:
    """End every dashboard session of this user, on every device (this one included)."""
    with database(request).system() as s:
        user = s.get(User, ctx.user_id)
        user.token_version = (user.token_version or 0) + 1
        audit(s, request, "account.signed_out_everywhere", tenant_id=ctx.tenant_id or None, user_id=ctx.user_id)
    return {"ok": True}


@router.post("/password")
def change_password(body: PasswordChange, request: Request, ctx: DashCtx = Depends(any_ctx)) -> dict:
    """Change the password. Every other session ends; the caller gets a fresh token."""
    rate_limit(request, "account", ctx.email)
    with database(request).system() as s:
        user = s.get(User, ctx.user_id)
        if not security.verify_password(body.current_password, user.password_hash):
            raise HTTPException(403, "Your current password is not correct.")
        if (problem := security.password_problem(body.new_password, user.email)):
            raise HTTPException(422, problem)
        user.password_hash = security.hash_password(body.new_password)
        user.password_changed_at = services.utcnow()
        user.token_version = (user.token_version or 0) + 1
        audit(s, request, "account.password_changed", tenant_id=ctx.tenant_id or None, user_id=user.id)
        token = issue_platform_token(request, user.id, user.token_version) if ctx.platform else \
            issue_dash_token(request, user.id, ctx.tenant_id, user.token_version)
        return {"ok": True, "token": token}


@router.post("/reset")
def reset(body: ResetBody, request: Request) -> dict:
    rate_limit(request, "login", client_ip(request))
    claims = security.read_token(body.token, "reset", request.app.state.settings.secret_key)
    if not claims:
        raise HTTPException(400, "This reset link has expired or is not valid. Ask your TryOn administrator for a new one.")
    with database(request).system() as s:
        user = s.get(User, claims["uid"])
        if user is None or claims.get("pw") != security.fingerprint(user.password_hash):
            raise HTTPException(400, "This reset link has already been used. Ask your TryOn administrator for a new one.")
        if (problem := security.password_problem(body.new_password, user.email)):
            raise HTTPException(422, problem)
        user.password_hash = security.hash_password(body.new_password)
        user.password_changed_at = services.utcnow()
        user.token_version = (user.token_version or 0) + 1
        user.failed_logins, user.locked_until = 0, None
        audit(s, request, "account.password_reset", user_id=user.id)
    return {"ok": True, "message": "Your password has been changed. Sign in with the new one."}
