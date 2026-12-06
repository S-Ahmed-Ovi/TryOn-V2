"""Retailer dashboard API: Website integration: keys, allowed domains, the snippet. The tenant always comes from the signed-in user's token (dash_ctx)."""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from tryon.saas import catalog, services
from tryon.saas.api.dashboard._common import (  # noqa: F401
    _store,
    _store_json,
    _tenant_scope,
    now,
    router,
)
from tryon.saas.api.dashboard.products import _caps, _product_rows
from tryon.saas.deps import DashCtx, audit, dash_ctx, database, owner_ctx
from tryon.saas.domains import normalize_domain, origin_allowed
from tryon.saas.models import (
    AllowedDomain,
    ApiKey,
    WidgetSettings,
)


# ═══ integration: keys, domains, snippet ══════════════════════════════════
@router.get("/integration")
def integration(request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    settings = request.app.state.settings
    caps = _caps(request)
    with _tenant_scope(request, ctx) as s:
        key = s.scalar(select(ApiKey).where(ApiKey.tenant_id == ctx.tenant_id, ApiKey.status == "active").order_by(ApiKey.id))
        w = s.scalar(select(WidgetSettings).where(WidgetSettings.tenant_id == ctx.tenant_id))
        domains = s.scalars(select(AllowedDomain).where(AllowedDomain.tenant_id == ctx.tenant_id).order_by(AllowedDomain.id)).all()
        rows = _product_rows(s, ctx.tenant_id, caps)
        st = _store(s, ctx.tenant_id)
        sample = next((r["sku"] for r in rows if r["tryon"]["available"]), rows[0]["sku"] if rows else None)
        base = settings.public_url
        script = f'<script\n  src="{base}/sdk/loader.js"\n  data-key="{key.public_key}"\n  async>\n</script>'
        button = f'<button data-tryon-sku="{sample or "YOUR-SKU"}">\n  {w.button_text}\n</button>'
        script_v2 = f'<script src="{base}/sdk/v2/tryon.js"\n        data-public-key="{key.public_key}" defer></script>'
        button_v2 = f'<button data-tryon-product-id="{sample or "YOUR-PRODUCT-ID"}">{w.button_text}</button>'
        js_v2 = ("TryOn.ready.then(function () {\n"
                 f'  TryOn.open({{ productId: "{sample or "YOUR-PRODUCT-ID"}" }});\n'
                 "});\n"
                 'TryOn.on("error", function (e) { console.warn(e.code, e.message); });')
        sid = sample or "YOUR-PRODUCT-ID"
        track_v2 = ("// On your add-to-cart button:\n"
                    f'TryOn.track("add_to_cart", {{ productId: "{sid}" }});\n\n'
                    "// On your order confirmation page:\n"
                    f'TryOn.track("purchase", {{ productIds: ["{sid}"], orderId: "1001", value: 2500, currency: "BDT" }});')
        return {"public_key": key.public_key, "secret_prefix": key.secret_prefix, "rotated_at": services.iso(key.rotated_at),
                "last_used_at": services.iso(key.last_used_at), "base_url": base,
                "script_snippet": script, "button_snippet": button,                      # SDK 1.x (kept)
                "sdk_v2": {"script": script_v2, "button": button_v2, "javascript": js_v2, "tracking": track_v2, "version_url": f"{base}/sdk/versions.json",
                           "docs_url": f"{base}/docs/integration/PUBLIC_SDK_SPEC.md"},
                "sample_sku": sample, "sdk_last_seen_at": services.iso(st.sdk_last_seen_at) if st else None,
                "domains": [{"id": d.id, "domain": d.domain, "status": d.status} for d in domains],
                "product_mapping": [{"id": r["id"], "product_id": r["sku"], "name": r["name"], "category": r["category"],
                                     "available": r["tryon"]["available"], "reason": r["tryon"]["reason"], "message": r["tryon"]["message"]}
                                    for r in rows],
                "capabilities": {"face": caps.face, "pose": caps.pose}}


class CheckBody(BaseModel):
    origin: str = Field("", max_length=300)
    product_ids: list[str] = Field(default_factory=list, max_length=50)


@router.post("/integration/check")
def integration_check(body: CheckBody, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    """Connection test: would a page on `origin` be allowed, which product IDs would open, has the script been seen."""
    caps = _caps(request)
    with _tenant_scope(request, ctx) as s:
        domains = [d.domain for d in s.scalars(select(AllowedDomain).where(AllowedDomain.tenant_id == ctx.tenant_id, AllowedDomain.status == "active"))]
        st = _store(s, ctx.tenant_id)
        res = catalog.resolve(s, ctx.tenant_id, body.product_ids, caps) if body.product_ids else {}
    origin = body.origin.strip().rstrip("/")
    checks = [{"key": "domains", "ok": bool(domains), "message": "At least one allowed domain" if domains else "Add your website's domain below."}]
    if origin:
        ok = origin_allowed(origin, domains)
        checks.append({"key": "origin", "ok": ok, "message": f"{origin} {'is' if ok else 'is NOT'} allowed to open the try-on."})
    seen = st.sdk_last_seen_at if st else None
    checks.append({"key": "script", "ok": bool(seen), "message": f"SDK last seen {services.iso(seen)}" if seen else
                   "The SDK has not called TryOn yet. Load a page with the script on an allowed domain."})
    checks.append({"key": "face", "ok": caps.face, "message": "Face tracking ready" if caps.face else "Face model not loaded on the server."})
    checks.append({"key": "pose", "ok": caps.pose, "message": "Body tracking ready" if caps.pose else
                   "Body tracking (clothing) not installed: run scripts/fetch_models.py."})
    return {"checks": checks, "products": res}


@router.post("/integration/rotate-secret")
def rotate_secret(request: Request, ctx: DashCtx = Depends(owner_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        secret = services.rotate_secret(s, ctx.tenant_id)
    with database(request).system() as s:
        audit(s, request, "keys.secret_rotated", tenant_id=ctx.tenant_id, user_id=ctx.user_id)
    return {"secret_key": secret}


class DomainBody(BaseModel):
    domain: str = Field(min_length=1, max_length=255)


@router.post("/domains")
def add_domain(body: DomainBody, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    try:
        domain = normalize_domain(body.domain)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with _tenant_scope(request, ctx) as s:
        if s.scalar(select(AllowedDomain.id).where(AllowedDomain.tenant_id == ctx.tenant_id, AllowedDomain.domain == domain)):
            raise HTTPException(409, "That domain is already allowed.")
        d = AllowedDomain(tenant_id=ctx.tenant_id, domain=domain, status="active")
        s.add(d)
        s.flush()
        return {"id": d.id, "domain": d.domain, "status": d.status}


@router.delete("/domains/{domain_id}")
def remove_domain(domain_id: int, request: Request, ctx: DashCtx = Depends(dash_ctx)) -> dict:
    with _tenant_scope(request, ctx) as s:
        d = s.scalar(select(AllowedDomain).where(AllowedDomain.id == domain_id, AllowedDomain.tenant_id == ctx.tenant_id))
        if d is None:
            raise HTTPException(404, "Domain not found.")
        s.delete(d)
        return {"deleted": domain_id}


