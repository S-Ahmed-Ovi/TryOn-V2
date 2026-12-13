"""AI recommendations for a tenant: settings, metering, monthly cap, and the recommendation itself.

A merchant switches AI recommendations on in Settings (owner only, consent recorded with time and user). From then on every
recommendation request a shopper's widget makes is counted in ai_usage for the month and billed (tryon.billing.pricing).
When the monthly cap is reached, recommendations pause until next month (try-on itself keeps working).
"""
from __future__ import annotations

import calendar
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from tryon.ai import providers
from tryon.billing import pricing
from tryon.recommend import engine
from tryon.saas.models import AiUsage, Event, Product, Tenant, TryOnSession


class AiUnavailable(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


def cap_for(tenant: Tenant, settings) -> int:
    return tenant.ai_monthly_cap if tenant.ai_monthly_cap is not None else settings.ai_default_monthly_cap


def usage(s: Session, tenant_id: int, period: str | None = None) -> dict:
    row = s.scalar(select(AiUsage).where(AiUsage.tenant_id == tenant_id, AiUsage.period == (period or pricing.period_of())))
    if row is None:
        return {"period": period or pricing.period_of(), "recommend": 0, "ai_calls": 0, "tokens_in": 0, "tokens_out": 0}
    return {"period": row.period, "recommend": row.requests, "ai_calls": row.ai_calls, "tokens_in": int(row.tokens_in),
            "tokens_out": int(row.tokens_out)}


def history(s: Session, tenant_id: int, months: int = 12) -> list[dict]:
    rows = s.scalars(select(AiUsage).where(AiUsage.tenant_id == tenant_id).order_by(AiUsage.period.desc()).limit(months))
    return [{"period": r.period, "recommend": r.requests, "ai_calls": r.ai_calls} for r in rows]


def meter(s: Session, tenant_id: int, *, requests: int = 1, ai_calls: int = 0, tokens_in: int = 0, tokens_out: int = 0) -> None:
    """Add to this month's counters (one row per tenant per month; concurrent requests are safe)."""
    stmt = insert(AiUsage).values(tenant_id=tenant_id, period=pricing.period_of(), requests=requests, ai_calls=ai_calls,
                                  tokens_in=tokens_in, tokens_out=tokens_out)
    s.execute(stmt.on_conflict_do_update(index_elements=["tenant_id", "period"], set_={
        "requests": AiUsage.requests + stmt.excluded.requests, "ai_calls": AiUsage.ai_calls + stmt.excluded.ai_calls,
        "tokens_in": AiUsage.tokens_in + stmt.excluded.tokens_in, "tokens_out": AiUsage.tokens_out + stmt.excluded.tokens_out,
        "updated_at": func.now()}))


def summary(s: Session, tenant: Tenant, settings) -> dict:
    """What the Settings and Billing pages show about AI recommendations."""
    now = pricing.period_of()
    used = usage(s, tenant.id, now)
    today = datetime.now(timezone.utc)
    days = calendar.monthrange(today.year, today.month)[1]
    est = pricing.estimate(used["recommend"], today.day, days, free=settings.ai_free_per_month, price_per_1000=settings.ai_price_per_1000)
    cap = cap_for(tenant, settings)
    return {
        "enabled": bool(tenant.ai_enabled), "explanations": bool(tenant.ai_explanations),
        "enabled_at": tenant.ai_enabled_at.isoformat() if tenant.ai_enabled_at else None,
        "monthly_cap": cap, "cap_is_default": tenant.ai_monthly_cap is None, "cap_reached": used["recommend"] >= cap,
        "usage": used, "estimate": est, "history": history(s, tenant.id),
        "pricing": {"currency": settings.billing_currency, "price_per_1000": settings.ai_price_per_1000,
                    "free_per_month": settings.ai_free_per_month},
        "provider": {"key": settings.ai_provider, "label": providers.LABELS.get(settings.ai_provider, settings.ai_provider),
                     "writes_explanations": providers.available(settings)},
    }


# ── the recommendation ──────────────────────────────────────────────────────
def _items(s: Session, tenant_id: int, skus: list[str]) -> list[engine.Item]:
    if not skus:
        return []
    since = func.now() - timedelta(days=30)
    pop = dict(s.execute(select(TryOnSession.sku, func.count()).where(TryOnSession.tenant_id == tenant_id, TryOnSession.started_at >= since)
                         .group_by(TryOnSession.sku)).all())
    rows = s.scalars(select(Product).where(Product.tenant_id == tenant_id, Product.sku.in_(skus)))
    # the merchant's own category text (e.g. "Geometric", "Bucket hats") helps recognise the style too
    return [engine.Item(p.sku, p.name, p.category_key, dict(p.attributes or {}), f"{p.category or ''} {p.description or ''}", p.frame_shape or "",
                        int(pop.get(p.sku, 0))) for p in rows]


ALSO_TRIED_SESSIONS = 2000            # look at most at this product's newest sessions (bounded work at any data size)


def also_tried(s: Session, tenant_id: int, sku: str, days: int = 90) -> dict[str, int]:
    """SKU -> number of sessions (last `days`) in which it was tried together with `sku`.

    3.1: starts from the sessions opened for `sku` (index tryon_sessions (tenant_id, sku, started_at), newest
    ALSO_TRIED_SESSIONS) and reads their events through (tenant_id, session_id). 3.0 scanned every event of the store
    (no index on events.sku): ~0.9 s at 10 million events. Cached per store and product for 10 minutes."""
    from tryon.saas import caches

    def load() -> dict[str, int]:
        since = func.now() - timedelta(days=int(days))
        seed = (select(TryOnSession.session_id).where(TryOnSession.tenant_id == tenant_id, TryOnSession.sku == sku,
                                                      TryOnSession.started_at >= since)
                .order_by(TryOnSession.started_at.desc()).limit(ALSO_TRIED_SESSIONS).subquery())
        rows = s.execute(select(Event.sku, func.count(func.distinct(Event.session_id)))
                         .where(Event.tenant_id == tenant_id, Event.session_id.in_(select(seed.c.session_id)),
                                Event.sku != sku, Event.sku != "")
                         .group_by(Event.sku).order_by(func.count(func.distinct(Event.session_id)).desc()).limit(50)).all()
        return {k: int(v) for k, v in rows}
    return caches.ALSO_TRIED.get((tenant_id, sku, days), load)


def check_allowed(s: Session, tenant: Tenant, settings) -> None:
    if not tenant.ai_enabled:
        raise AiUnavailable("disabled", "AI recommendations are not switched on for this store.")
    if usage(s, tenant.id)["recommend"] >= cap_for(tenant, settings):
        raise AiUnavailable("cap_reached", "Recommendations are paused for this month.")


def rank(s: Session, tenant: Tenant, settings, rules, *, current_sku: str, product_skus: list[str], face: dict | None,
         body: dict | None, category: str | None = None, limit: int = 6) -> dict:
    """Step 1 (needs the database): check the store may use AI, rank its products. Returns what `explain_and_finish` needs."""
    check_allowed(s, tenant, settings)
    profile = None
    if face and (face.get("shape") or face.get("probabilities")):
        try:
            profile = engine.make_profile(face.get("shape"), face.get("probabilities"), face.get("measurements"), bool(face.get("overridden")))
        except ValueError:
            profile = None
    bodyp = engine.body_profile(body) if body else None
    items = _items(s, tenant.id, product_skus)
    if category:
        items = [i for i in items if i.category == category]
    picks = engine.recommend(rules, items, face=profile, body=bodyp, also_tried=also_tried(s, tenant.id, current_sku),
                             exclude={current_sku}, limit=limit)
    return {"picks": [p.as_dict() for p in picks], "shopper": engine.describe_shopper(profile, bodyp, rules),
            "names": {i.sku: {"name": i.name} for i in items}, "explain": bool(tenant.ai_explanations)}


def explain(settings, ranked: dict, language: str = "en", ai_call=None):
    """Step 2 (NO database connection held): ask the AI provider for the reasons. Network call, up to TRYON_AI_TIMEOUT."""
    out = ranked["picks"]
    if not (ranked["explain"] and out):
        return None
    ai = providers.explain(settings, ranked["shopper"], out, ranked["names"], language, call=ai_call)
    if ai is not None:
        for p in out:
            if p["sku"] in ai.lines:
                p["reason"], p["ai_written"] = ai.lines[p["sku"]], True
    return ai


def finish(s: Session, tenant_id: int, ranked: dict, ai) -> dict:
    """Step 3 (database again): count the call for billing."""
    meter(s, tenant_id, requests=1, ai_calls=1 if ai else 0, tokens_in=ai.tokens_in if ai else 0, tokens_out=ai.tokens_out if ai else 0)
    return {"picks": ranked["picks"], "shopper": ranked["shopper"], "ai_written": ai is not None}


def recommend(s: Session, tenant: Tenant, settings, rules, *, current_sku: str, product_skus: list[str], face: dict | None,
              body: dict | None, category: str | None = None, language: str = "en", limit: int = 6, ai_call=None) -> dict:
    """Rank the tenant's try-on-ready products for this shopper and (optionally) have the AI write the reasons.
    `face`: {"shape", "probabilities", "measurements"} from the photo/live analysis; `body`: the pose result. No images.
    One-session convenience form (CLI and tests). The widget uses rank / explain / finish so that no database connection
    is held while the AI provider answers."""
    ranked = rank(s, tenant, settings, rules, current_sku=current_sku, product_skus=product_skus, face=face, body=body,
                  category=category, limit=limit)
    return finish(s, tenant.id, ranked, explain(settings, ranked, language, ai_call))


def purge_old_events(s: Session, days: int) -> int:
    """Analytics retention: delete events and sessions older than `days` (run by `tryon maintenance`)."""
    cutoff = func.now() - timedelta(days=int(days))
    n = s.execute(Event.__table__.delete().where(Event.created_at < cutoff)).rowcount or 0
    n += s.execute(TryOnSession.__table__.delete().where(TryOnSession.last_event_at < cutoff)).rowcount or 0
    return n
