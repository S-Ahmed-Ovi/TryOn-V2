"""Admin console API, TryOn 3.2 additions (platform administrators only; every change is in the security log):

    POST   /console/stores                      create a store with its owner (a temporary password is shown once)
    POST   /console/users/{id}/set-password      set a new password for anyone (random when none is given; shown once)
    POST   /console/stores/{id}/apply-plan       copy a plan's limits to a store
    GET    /console/plan-catalog                 the plans (also what the landing page shows)
    POST   /console/plan-catalog                 create a plan
    PUT    /console/plan-catalog/{id}            change a plan
    DELETE /console/plan-catalog/{id}            delete a plan (stores keep the limits they have)
    GET    /console/announcements                the messages to merchants
    POST   /console/announcements                show a message to every merchant
    PUT    /console/announcements/{id}           change / switch off
    DELETE /console/announcements/{id}
    GET    /console/leads                        "Contact us" requests from the landing page
    PATCH  /console/leads/{id}                   mark contacted / closed, add a note
    GET    /console/setup                        what is set up on this server and what is missing (with the .env line)

Public (no sign-in):
    GET    /api/v1/site/plans                    the public plans for the landing page
    POST   /api/v1/site/contact                  a "Contact us" request (rate limited)
"""
from __future__ import annotations

import os
import re
import secrets
import string
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from tryon.saas import security, services
from tryon.saas.deps import DashCtx, admin_ctx, audit, client_ip, database, rate_limit
from tryon.saas.models import Announcement, ContactRequest, Plan, StoreLimits, Tenant, TenantMember, User

router = APIRouter(prefix="/api/v1/admin", tags=["admin console"])
public = APIRouter(prefix="/api/v1/site", tags=["landing page"])
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def temp_password() -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(15))
        if any(c.isdigit() for c in pw) and any(c.isupper() for c in pw) and any(c.islower() for c in pw):
            return f"{pw[:5]}-{pw[5:10]}-{pw[10:]}"


def _email(raw: str) -> str:
    e = raw.strip().lower()
    if not EMAIL.match(e):
        raise HTTPException(422, "Enter a valid email address.")
    return e


# ═══ stores and passwords ══════════════════════════════════════════════════
class NewStore(BaseModel):
    store_name: str = Field(min_length=2, max_length=120)
    email: str = Field(max_length=255)
    owner_name: str = Field("", max_length=120)
    plan_key: str = Field("", max_length=40)


@router.post("/console/stores", status_code=201)
def create_store(body: NewStore, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    email = _email(body.email)
    password = temp_password()
    with database(request).system() as s:
        if s.scalar(select(User.id).where(User.email == email)):
            raise HTTPException(409, "An account with this email already exists. Add the person to the store's team instead.")
        user = User(email=email, name=body.owner_name.strip()[:120], password_hash=security.hash_password(password))
        s.add(user)
        s.flush()
        tenant, public_key, _secret = services.create_tenant(s, body.store_name, owner=user)
        plan = None
        if body.plan_key:
            plan = s.scalar(select(Plan).where(Plan.key == body.plan_key))
            if plan is None:
                raise HTTPException(422, "That plan does not exist.")
            _apply_plan(s, tenant.id, plan, ctx.user_id)
        audit(s, request, "admin.store_created", tenant_id=tenant.id, user_id=ctx.user_id,
              detail={"store": tenant.name, "owner": email, "plan": plan.key if plan else ""})
        site = request.app.state.settings.public_url
        return {"store_id": tenant.id, "store": tenant.name, "public_key": public_key, "email": email, "temporary_password": password,
                "sign_in_url": f"{site}/app#/login",
                "message": "Give these to the store owner. The password is shown only now; they can change it under Settings."}


class SetPassword(BaseModel):
    password: str = Field("", max_length=200)


@router.post("/console/users/{user_id}/set-password")
def set_password(user_id: int, body: SetPassword, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        u = s.get(User, user_id)
        if u is None:
            raise HTTPException(404, "User not found.")
        password = body.password or temp_password()
        problem = security.password_problem(password, u.email)
        if problem:
            raise HTTPException(422, problem)
        u.password_hash = security.hash_password(password)
        u.token_version = (u.token_version or 0) + 1
        u.failed_logins, u.locked_until = 0, None
        audit(s, request, "admin.password_set", user_id=ctx.user_id, detail={"for": u.email, "random": not body.password})
        return {"email": u.email, "password": password, "signed_out": True,
                "message": "Shown only now. The person was signed out everywhere and can sign in with this password."}


# ═══ plans ═════════════════════════════════════════════════════════════════
class PlanBody(BaseModel):
    key: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=80)
    tagline: str = Field("", max_length=200)
    features: list[str] = Field(default_factory=list, max_length=12)
    price_label: str = Field("Contact us", max_length=80)
    monthly_sessions: int | None = Field(None, ge=0, le=100_000_000)
    monthly_live_minutes: int | None = Field(None, ge=0, le=100_000_000)
    requests_per_second: int | None = Field(None, ge=1, le=10_000)
    browser_tracking: str = Field("inherit", pattern="^(inherit|on|off)$")
    public: bool = True
    highlighted: bool = False
    sort: int = Field(0, ge=-1000, le=1000)
    active: bool = True


def plan_json(p: Plan, stores: int | None = None) -> dict:
    out = {"id": p.id, "key": p.key, "name": p.name, "tagline": p.tagline, "features": list(p.features or []), "price_label": p.price_label,
           "monthly_sessions": p.monthly_sessions, "monthly_live_minutes": p.monthly_live_minutes, "requests_per_second": p.requests_per_second,
           "browser_tracking": p.browser_tracking, "public": p.public, "highlighted": p.highlighted, "sort": p.sort, "active": p.active}
    if stores is not None:
        out["stores"] = stores
    return out


def _apply_plan(s, tenant_id: int, plan: Plan, by: int | None) -> None:
    r = s.get(StoreLimits, tenant_id)
    if r is None:
        r = StoreLimits(tenant_id=tenant_id)
        s.add(r)
    r.plan_name, r.monthly_sessions, r.monthly_live_minutes = plan.name[:40], plan.monthly_sessions, plan.monthly_live_minutes
    r.requests_per_second, r.browser_tracking = plan.requests_per_second, plan.browser_tracking
    r.updated_at, r.updated_by = services.utcnow(), by


@router.get("/console/plan-catalog")
def plan_catalog(request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        used = dict(s.execute(select(StoreLimits.plan_name, func.count()).group_by(StoreLimits.plan_name)).all())
        return {"items": [plan_json(p, used.get(p.name, 0)) for p in s.scalars(select(Plan).order_by(Plan.sort, Plan.id))]}


def _clean_features(raw: list[str]) -> list[str]:
    return [f.strip()[:120] for f in raw if f and f.strip()][:12]


@router.post("/console/plan-catalog", status_code=201)
def plan_create(body: PlanBody, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        if s.scalar(select(Plan.id).where(Plan.key == body.key)):
            raise HTTPException(409, "A plan with this key exists already.")
        p = Plan(**{**body.model_dump(), "features": _clean_features(body.features)})
        s.add(p)
        s.flush()
        audit(s, request, "admin.plan_created", user_id=ctx.user_id, detail={"plan": p.key})
        return plan_json(p, 0)


@router.put("/console/plan-catalog/{plan_id}")
def plan_update(plan_id: int, body: PlanBody, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        p = s.get(Plan, plan_id)
        if p is None:
            raise HTTPException(404, "Plan not found.")
        if body.key != p.key and s.scalar(select(Plan.id).where(Plan.key == body.key)):
            raise HTTPException(409, "A plan with this key exists already.")
        old_name = p.name
        for k, v in {**body.model_dump(), "features": _clean_features(body.features)}.items():
            setattr(p, k, v)
        p.updated_at = services.utcnow()
        renamed = 0
        if old_name != p.name:                       # stores on this plan keep their limits; their plan label follows the rename
            for r in s.scalars(select(StoreLimits).where(StoreLimits.plan_name == old_name)):
                r.plan_name = p.name[:40]
                renamed += 1
        audit(s, request, "admin.plan_changed", user_id=ctx.user_id, detail={"plan": p.key, "renamed_on_stores": renamed})
        return plan_json(p)


@router.delete("/console/plan-catalog/{plan_id}")
def plan_delete(plan_id: int, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        p = s.get(Plan, plan_id)
        if p is None:
            raise HTTPException(404, "Plan not found.")
        audit(s, request, "admin.plan_deleted", user_id=ctx.user_id, detail={"plan": p.key})
        s.delete(p)
        return {"deleted": plan_id}


class ApplyPlan(BaseModel):
    plan_key: str = Field(max_length=40)


@router.post("/console/stores/{store_id}/apply-plan")
def apply_plan(store_id: int, body: ApplyPlan, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        t = s.get(Tenant, store_id)
        if t is None:
            raise HTTPException(404, "Store not found.")
        p = s.scalar(select(Plan).where(Plan.key == body.plan_key))
        if p is None:
            raise HTTPException(404, "Plan not found.")
        _apply_plan(s, t.id, p, ctx.user_id)
        audit(s, request, "admin.plan_applied", tenant_id=t.id, user_id=ctx.user_id, detail={"plan": p.key})
        return {"store_id": t.id, "plan": plan_json(p)}


# ═══ announcements ═════════════════════════════════════════════════════════
class AnnouncementBody(BaseModel):
    message: str = Field(min_length=3, max_length=500)
    level: str = Field("info", pattern="^(info|warning)$")
    active: bool = True
    ends_at: datetime | None = None


def ann_json(a: Announcement) -> dict:
    now = datetime.now(timezone.utc)
    return {"id": a.id, "message": a.message, "level": a.level, "active": a.active, "ends_at": services.iso(a.ends_at),
            "created_at": services.iso(a.created_at), "showing": bool(a.active and (a.ends_at is None or a.ends_at > now))}


@router.get("/console/announcements")
def announcements(request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        return {"items": [ann_json(a) for a in s.scalars(select(Announcement).order_by(Announcement.id.desc()).limit(50))]}


@router.post("/console/announcements", status_code=201)
def announcement_create(body: AnnouncementBody, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        a = Announcement(message=body.message.strip(), level=body.level, active=body.active, ends_at=body.ends_at, created_by=ctx.user_id)
        s.add(a)
        s.flush()
        audit(s, request, "admin.announcement", user_id=ctx.user_id, detail={"id": a.id, "level": a.level})
        return ann_json(a)


@router.put("/console/announcements/{ann_id}")
def announcement_update(ann_id: int, body: AnnouncementBody, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        a = s.get(Announcement, ann_id)
        if a is None:
            raise HTTPException(404, "Message not found.")
        a.message, a.level, a.active, a.ends_at = body.message.strip(), body.level, body.active, body.ends_at
        audit(s, request, "admin.announcement_changed", user_id=ctx.user_id, detail={"id": a.id, "active": a.active})
        return ann_json(a)


@router.delete("/console/announcements/{ann_id}")
def announcement_delete(ann_id: int, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        a = s.get(Announcement, ann_id)
        if a is None:
            raise HTTPException(404, "Message not found.")
        s.delete(a)
        audit(s, request, "admin.announcement_deleted", user_id=ctx.user_id, detail={"id": ann_id})
        return {"deleted": ann_id}


# ═══ contact requests ══════════════════════════════════════════════════════
def lead_json(c: ContactRequest) -> dict:
    return {"id": c.id, "name": c.name, "email": c.email, "company": c.company, "phone": c.phone, "website": c.website,
            "plan_key": c.plan_key, "message": c.message, "status": c.status, "note": c.note,
            "created_at": services.iso(c.created_at), "updated_at": services.iso(c.updated_at)}


@router.get("/console/leads")
def leads(request: Request, status: str = "", page: int = 1, per: int = 50, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    per = max(5, min(per, 200))
    with database(request).system() as s:
        q = select(ContactRequest)
        if status in ("new", "contacted", "closed"):
            q = q.where(ContactRequest.status == status)
        total = s.scalar(select(func.count()).select_from(q.subquery())) or 0
        rows = s.scalars(q.order_by(ContactRequest.created_at.desc()).offset((max(1, page) - 1) * per).limit(per)).all()
        new = s.scalar(select(func.count()).select_from(ContactRequest).where(ContactRequest.status == "new")) or 0
        return {"items": [lead_json(c) for c in rows], "total": total, "new": new, "page": max(1, page), "per": per}


class LeadUpdate(BaseModel):
    status: str | None = Field(None, pattern="^(new|contacted|closed)$")
    note: str | None = Field(None, max_length=500)


@router.patch("/console/leads/{lead_id}")
def lead_update(lead_id: int, body: LeadUpdate, request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    with database(request).system() as s:
        c = s.get(ContactRequest, lead_id)
        if c is None:
            raise HTTPException(404, "Request not found.")
        if body.status is not None:
            c.status = body.status
        if body.note is not None:
            c.note = body.note.strip()
        c.updated_at = services.utcnow()
        audit(s, request, "admin.contact_request", user_id=ctx.user_id, detail={"id": c.id, "status": c.status})
        return lead_json(c)


# ═══ what is set up on this server ═════════════════════════════════════════
def _dir_size(path: Path, limit: int = 200_000) -> tuple[int, int, bool]:
    total, files, cut = 0, 0, False
    for root, _dirs, names in os.walk(path):
        for n in names:
            try:
                total += os.path.getsize(os.path.join(root, n))
            except OSError:
                continue
            files += 1
            if files >= limit:
                return total, files, True
    return total, files, cut


@router.get("/console/setup")
def setup_status(request: Request, ctx: DashCtx = Depends(admin_ctx)) -> dict:
    """Plain-language list: what works, what is missing, and the .env line that turns it on. Secrets are never shown."""
    st = request.app.state.settings
    from tryon.billing import payments
    items = []

    def item(area: str, ok: bool, text_: str, fix: str = "", optional: bool = False) -> None:
        items.append({"area": area, "ok": ok, "text": text_, "fix": "" if ok else fix, "optional": optional})

    item("Server", st.production, "Production mode" if st.production else "Development mode",
         "TRYON_ENV=production   (on the live server; also needs an https:// public address and contact details)", optional=not st.production)
    item("Server", st.public_url.startswith("https://"), f"Public address: {st.public_url}",
         "TRYON_PUBLIC_URL=https://your-domain   (the camera only works over HTTPS)")
    weak = (not st.secret_key) or st.secret_key.startswith("change-me") or len(st.secret_key) < 32
    item("Server", not weak, "Secret key is set" if not weak else "Secret key is weak or missing",
         "TRYON_SECRET_KEY=<a long random string>   (setup.bat makes one)")
    item("Accounts", True, "New stores wait for your approval" if st.require_store_approval else "New stores work straight away (no approval)")
    for g in payments.status(st):
        item("Payments", g["configured"], f"{g['label']}: {'ready' if g['configured'] else 'not set up'}",
             {"bkash": "TRYON_BKASH_APP_KEY / _APP_SECRET / _USERNAME / _PASSWORD", "sslcommerz": "TRYON_SSLCOMMERZ_STORE_ID / _STORE_PASSWORD",
              "stripe": "TRYON_STRIPE_SECRET_KEY / TRYON_STRIPE_WEBHOOK_SECRET"}.get(g.get("key", ""), "see docs/DEPLOYMENT.md"), optional=True)
    item("AI", st.ai_provider != "none", f"AI recommendations: {st.ai_provider}" if st.ai_provider != "none" else "AI recommendations are off",
         "TRYON_AI_PROVIDER=claude|openai|gemini  TRYON_AI_API_KEY=...", optional=True)
    from tryon.saas.deps import capabilities
    pose_ok = capabilities(request.app).pose
    item("Try-on", True, "Face tracking (sunglasses, caps, earrings)")
    item("Try-on", pose_ok, "Body tracking (clothing)" if pose_ok else "Body tracking is not installed: clothing try-on is unavailable",
         "Run: python scripts/fetch_models.py full   (then restart TryOn)")
    item("Try-on", bool(st.tracking_url), f"Separate live-camera process: {st.tracking_url}" if st.tracking_url else "Live camera runs inside the main process",
         "TRYON_TRACKING_URL=http://127.0.0.1:8001   (and the tryon-tracking service, docs/DEPLOYMENT.md)", optional=True)
    storage = Path(st.storage_dir)
    size, files, cut = _dir_size(storage) if storage.is_dir() else (0, 0, False)
    with database(request).system() as s:
        db_size = s.execute(text("select pg_database_size(current_database())")).scalar() or 0
        admins = s.scalar(select(func.count()).select_from(User).where(User.is_platform_admin.is_(True))) or 0
        stores = s.scalar(select(func.count()).select_from(Tenant)) or 0
        owners_missing = s.scalar(select(func.count()).select_from(Tenant).where(~Tenant.id.in_(select(TenantMember.tenant_id)))) or 0
    item("Accounts", admins > 0, f"{admins} platform administrator(s), {stores} store(s)", "Make one: scripts/create_admin.py")
    if owners_missing:
        item("Accounts", False, f"{owners_missing} store(s) have no team member", "Open the store and use 'Create a store' for a new owner, or delete it", optional=True)
    return {"items": items, "usage": {"database_bytes": int(db_size), "storage_bytes": size, "storage_files": files, "storage_counted_partly": cut,
                                      "storage_dir": str(storage)}}


# ═══ public: the landing page ══════════════════════════════════════════════
@public.get("/plans")
def public_plans(request: Request) -> dict:
    with database(request).system() as s:
        rows = s.scalars(select(Plan).where(Plan.public.is_(True), Plan.active.is_(True)).order_by(Plan.sort, Plan.id)).all()
        return {"items": [{k: v for k, v in plan_json(p).items() if k not in ("requests_per_second", "browser_tracking", "public", "active", "sort")}
                          for p in rows]}


class ContactBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(max_length=255)
    company: str = Field("", max_length=160)
    phone: str = Field("", max_length=40)
    website: str = Field("", max_length=255)
    plan_key: str = Field("", max_length=40)
    message: str = Field("", max_length=2000)
    url: str = Field("", max_length=200)          # a field people never see: filled in only by spam robots


@public.post("/contact", status_code=201)
def contact(body: ContactBody, request: Request) -> dict:
    rate_limit(request, "email", "contact:" + client_ip(request))
    email = _email(body.email)
    if body.url:                                    # robot: answer as if it worked, store nothing
        return {"ok": True}
    with database(request).system() as s:
        s.add(ContactRequest(name=body.name.strip(), email=email, company=body.company.strip(), phone=body.phone.strip(),
                             website=body.website.strip(), plan_key=body.plan_key.strip(), message=body.message.strip()))
    return {"ok": True, "message": "Thank you. We will get back to you within one working day."}
