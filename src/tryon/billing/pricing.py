"""What a merchant owes for AI recommendations. Pure functions (no database), so the rules are easy to test and to change.

    billable  = max(0, AI recommendation requests in the month - free allowance)
    charge    = billable / 1000 x price per 1,000              (rounded to 2 decimals)

Try-on itself is not billed here: billing only applies to merchants who switched AI recommendations on.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal


def period_of(when: datetime | None = None) -> str:
    """The billing month, e.g. '2026-12' (UTC)."""
    return (when or datetime.now(timezone.utc)).strftime("%Y-%m")


def previous_period(period: str) -> str:
    y, m = (int(x) for x in period.split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def ai_charge(requests: int, *, free: int, price_per_1000: float) -> dict:
    billable = max(0, int(requests) - max(0, int(free)))
    amount = money(Decimal(billable) * Decimal(str(price_per_1000)) / Decimal(1000))
    return {"requests": int(requests), "free": int(free), "billable": billable, "price_per_1000": float(price_per_1000), "amount": amount}


def invoice_lines(period: str, usage: dict, *, free: int, price_per_1000: float) -> tuple[list[dict], Decimal]:
    """usage: {"recommend": requests, "ai_calls": ..., "tokens_in": ..., "tokens_out": ...} for the month."""
    c = ai_charge(usage.get("recommend", 0), free=free, price_per_1000=price_per_1000)
    lines = []
    if c["requests"]:
        lines.append({"description": f"AI recommendations, {period}: {c['requests']:,} requests, {c['free']:,} included free",
                      "quantity": c["billable"], "unit": "requests", "unit_price_per_1000": c["price_per_1000"], "amount": str(c["amount"])})
    return lines, c["amount"]


def estimate(requests_so_far: int, day_of_month: int, days_in_month: int, *, free: int, price_per_1000: float) -> dict:
    """This month so far, and a straight-line projection to the month's end (shown on the dashboard)."""
    now = ai_charge(requests_so_far, free=free, price_per_1000=price_per_1000)
    projected_requests = round(requests_so_far * days_in_month / max(1, day_of_month))
    proj = ai_charge(projected_requests, free=free, price_per_1000=price_per_1000)
    return {"so_far": {**now, "amount": str(now["amount"])}, "projected": {**proj, "amount": str(proj["amount"])}}


def invoice_number(tenant_public_id: str, period: str) -> str:
    return f"INV-{period.replace('-', '')}-{tenant_public_id.removeprefix('tnt_').upper()}"
