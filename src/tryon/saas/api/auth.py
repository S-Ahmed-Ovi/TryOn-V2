"""Merchant accounts: sign-up, sign-in (with lock-out), sign-out everywhere, password change and reset, email verification."""
from __future__ import annotations

import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from tryon.platform import categories
from tryon.saas import security, services
from tryon.saas.deps import (
    DashCtx,
    audit,
    client_ip,
    dash_ctx,
    database,
    issue_dash_token,
    rate_limit,
)
from tryon.saas.models import Tenant, TenantMember, User

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_FAILED = 5                       # wrong passwords in a row before the account is locked for a while
LOCK_MINUTES = 15
RESET_HOURS = 1
VERIFY_DAYS = 3
GENERIC_RESET = "If an account exists for that email, we have sent a link to reset the password. It is valid for one hour."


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
           "tenant": {"id": ctx.tenant_id, "public_id": ctx.tenant_public_id, "name": ctx.tenant_name, "role": ctx.role}}
    if user is not None:
        out["user"]["email_verified"] = user.email_verified_at is not None
    if tenant is not None:
        out["tenant"]["sells"] = [c for c in (tenant.sells or "").split(",") if c]
        out["tenant"]["ai_enabled"] = bool(tenant.ai_enabled)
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


def send_verification(request: Request, user: User) -> None:
    s = request.app.state.settings
    token = security.sign_token("verify", {"uid": user.id, "em": security.fingerprint(user.email)}, s.secret_key, VERIFY_DAYS * 86400)
    request.app.state.mailer.send(user.email, f"Confirm your email for {s.site_name}",
                                  f"Hello{(' ' + user.name) if user.name else ''},\n\nConfirm your email address for {s.site_name}:\n"
                                  f"{_link(request, 'verify', token)}\n\nThe link is valid for {VERIFY_DAYS} days.\n")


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
        audit(s, request, "account.registered", tenant_id=tenant.id, user_id=user.id, detail={"sells": sells})
        token = issue_dash_token(request, user.id, tenant.id, 0)
        ctx = DashCtx(user.id, user.email, user.name, False, tenant.id, tenant.public_id, tenant.name, "owner")
        out = {"token": token, **_me(ctx, user, tenant)}
        send_verification(request, user)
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
        if not row:
            raise HTTPException(403, "This account is not linked to a retailer.")
        member, tenant = row
        if tenant.status != "active" and not user.is_platform_admin:
            raise HTTPException(403, "This account is suspended. Contact TryOn support.")
        user.failed_logins, user.locked_until, user.last_login_at = 0, None, now
        audit(s, request, "account.signed_in", tenant_id=tenant.id, user_id=user.id)
        token = issue_dash_token(request, user.id, tenant.id, user.token_version)
        ctx = DashCtx(user.id, user.email, user.name, user.is_platform_admin, tenant.id, tenant.public_id, tenant.name, member.role)
        return {"token": token, **_me(ctx, user, tenant)}


@router.get("/me")
def me(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with database(request).system() as s:
        return _me(ctx, s.get(User, ctx.user_id), s.get(Tenant, ctx.tenant_id))


@router.post("/logout-all")
def logout_all(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """End every dashboard session of this user, on every device (this one included)."""
    with database(request).system() as s:
        user = s.get(User, ctx.user_id)
        user.token_version = (user.token_version or 0) + 1
        audit(s, request, "account.signed_out_everywhere", tenant_id=ctx.tenant_id, user_id=ctx.user_id)
    return {"ok": True}


@router.post("/password")
def change_password(body: PasswordChange, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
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
        audit(s, request, "account.password_changed", tenant_id=ctx.tenant_id, user_id=user.id)
        return {"ok": True, "token": issue_dash_token(request, user.id, ctx.tenant_id, user.token_version)}


@router.post("/forgot")
def forgot(body: EmailBody, request: Request) -> dict:
    """Send a reset link. The answer is the same whether or not the account exists."""
    rate_limit(request, "login", client_ip(request))
    email = body.email.strip().lower()
    rate_limit(request, "email", email)
    with database(request).system() as s:
        user = s.scalar(select(User).where(User.email == email))
        if user is not None:
            link = reset_link(request, user)
            name = request.app.state.settings.site_name
            request.app.state.mailer.send(user.email, f"Reset your {name} password",
                                          f"Someone (hopefully you) asked to reset the password of your {name} account.\n\n"
                                          f"Choose a new password here:\n{link}\n\nThe link is valid for {RESET_HOURS} hour and works "
                                          "once. If you didn't ask for this, you can ignore this email.\n")
            audit(s, request, "account.reset_requested", user_id=user.id)
    return {"ok": True, "message": GENERIC_RESET, "email_enabled": request.app.state.mailer.enabled}


@router.post("/reset")
def reset(body: ResetBody, request: Request) -> dict:
    rate_limit(request, "login", client_ip(request))
    claims = security.read_token(body.token, "reset", request.app.state.settings.secret_key)
    if not claims:
        raise HTTPException(400, "This reset link has expired or is not valid. Ask for a new one.")
    with database(request).system() as s:
        user = s.get(User, claims["uid"])
        if user is None or claims.get("pw") != security.fingerprint(user.password_hash):
            raise HTTPException(400, "This reset link has already been used. Ask for a new one.")
        if (problem := security.password_problem(body.new_password, user.email)):
            raise HTTPException(422, problem)
        user.password_hash = security.hash_password(body.new_password)
        user.password_changed_at = services.utcnow()
        user.token_version = (user.token_version or 0) + 1
        user.failed_logins, user.locked_until = 0, None
        if user.email_verified_at is None:
            user.email_verified_at = services.utcnow()            # the link arrived in their inbox
        audit(s, request, "account.password_reset", user_id=user.id)
    return {"ok": True, "message": "Your password has been changed. Sign in with the new one."}


@router.post("/verify")
def verify(body: TokenBody, request: Request) -> dict:
    claims = security.read_token(body.token, "verify", request.app.state.settings.secret_key)
    if not claims:
        raise HTTPException(400, "This confirmation link has expired or is not valid.")
    with database(request).system() as s:
        user = s.get(User, claims["uid"])
        if user is None or claims.get("em") != security.fingerprint(user.email):
            raise HTTPException(400, "This confirmation link is not valid any more.")
        if user.email_verified_at is None:
            user.email_verified_at = services.utcnow()
            audit(s, request, "account.email_verified", user_id=user.id)
    return {"ok": True, "message": "Thank you, your email address is confirmed."}


@router.post("/verify/resend")
def resend_verification(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    rate_limit(request, "email", ctx.email)
    with database(request).system() as s:
        user = s.get(User, ctx.user_id)
        if user.email_verified_at is not None:
            return {"ok": True, "message": "Your email address is already confirmed."}
        send_verification(request, user)
    return {"ok": True, "message": f"We sent a new confirmation link to {ctx.email}.", "email_enabled": request.app.state.mailer.enabled}
