"""Retailer sign-up and sign-in."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from tryon.saas import security, services
from tryon.saas.deps import DashCtx, dash_ctx, database, issue_dash_token
from tryon.saas.models import Tenant, TenantMember, User

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterBody(BaseModel):
    company: str = Field(min_length=2, max_length=160, description="The retailer's name; becomes the tenant")
    name: str = Field("", max_length=160)
    email: str = Field(max_length=255)
    password: str = Field(min_length=8, max_length=200)


class LoginBody(BaseModel):
    email: str
    password: str


def _me(ctx: DashCtx) -> dict:
    return {"user": {"email": ctx.email, "name": ctx.name, "is_platform_admin": ctx.is_admin},
            "tenant": {"id": ctx.tenant_id, "public_id": ctx.tenant_public_id, "name": ctx.tenant_name, "role": ctx.role}}


@router.post("/register")
def register(body: RegisterBody, request: Request) -> dict:
    """A retailer signs up: this creates the user, a new tenant (its own products, assets, settings and API keys)."""
    email = body.email.strip().lower()
    if not EMAIL.match(email):
        raise HTTPException(422, "Enter a valid email address.")
    with database(request).system() as s:
        if s.scalar(select(User.id).where(User.email == email)):
            raise HTTPException(409, "An account with this email already exists. Sign in instead.")
        user = User(email=email, name=body.name.strip(), password_hash=security.hash_password(body.password))
        s.add(user)
        s.flush()
        tenant, _public, _secret = services.create_tenant(s, body.company, owner=user)
        token = issue_dash_token(request, user.id, tenant.id)
        ctx = DashCtx(user.id, user.email, user.name, False, tenant.id, tenant.public_id, tenant.name, "owner")
    return {"token": token, **_me(ctx)}


@router.post("/login")
def login(body: LoginBody, request: Request) -> dict:
    email = body.email.strip().lower()
    with database(request).system() as s:
        user = s.scalar(select(User).where(User.email == email))
        ok = security.verify_password(body.password, user.password_hash) if user else security.verify_password(body.password, "x$x")
        if not user or not ok:
            raise HTTPException(401, "Email or password is not correct.")
        row = s.execute(select(TenantMember, Tenant).join(Tenant, Tenant.id == TenantMember.tenant_id)
                        .where(TenantMember.user_id == user.id).order_by(TenantMember.id)).first()
        if not row:
            raise HTTPException(403, "This account is not linked to a retailer.")
        member, tenant = row
        if tenant.status != "active" and not user.is_platform_admin:
            raise HTTPException(403, "This account is suspended. Contact TryOn support.")
        token = issue_dash_token(request, user.id, tenant.id)
        ctx = DashCtx(user.id, user.email, user.name, user.is_platform_admin, tenant.id, tenant.public_id, tenant.name, member.role)
    return {"token": token, **_me(ctx)}


@router.get("/me")
def me(ctx: DashCtx = Depends(dash_ctx)) -> dict:
    return _me(ctx)
