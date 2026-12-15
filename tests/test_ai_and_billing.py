"""AI providers (with the HTTP call replaced), pricing and invoices, payment gateway configuration. No network, no database."""
import json
from decimal import Decimal

from tests.conftest import make_settings
from tryon.ai import providers
from tryon.billing import payments, pricing


def test_no_provider_means_no_call():
    s = make_settings(ai_provider="none", ai_api_key="")
    assert providers.explain(s, {}, [{"sku": "A"}], {}, call=lambda *_: 1 / 0) is None


def test_explanations_are_parsed_and_filtered():
    s = make_settings(ai_provider="claude", ai_api_key="k")
    picks = [{"sku": "A", "category": "sunglasses", "style": "round", "percent": 90, "reasons": ["x"]},
             {"sku": "B", "category": "sunglasses", "style": "square", "percent": 80, "reasons": []}]
    seen = {}

    def fake(settings, prompt):
        seen["prompt"] = json.loads(prompt)
        return ('Sure! {"lines": {"A": "Round lenses soften <b>your</b> jaw.", "Z": "unknown sku", "B": 5}}', 120, 40)

    out = providers.explain(s, {"face_shape": {"label": "Square"}}, picks, {"A": {"name": "Round one"}, "B": {"name": "Square two"}}, call=fake)
    assert out.lines == {"A": "Round lenses soften byour/b jaw."} and out.tokens_in == 120 and out.provider == "claude"
    assert seen["prompt"]["shopper"] == {"face_shape": "Square"} and seen["prompt"]["products"][0]["name"] == "Round one"
    assert "photo" not in json.dumps(seen["prompt"]).lower()


def test_provider_failure_falls_back_quietly():
    s = make_settings(ai_provider="openai", ai_api_key="k")

    def boom(*_):
        raise providers.AiError("HTTP 500")

    assert providers.explain(s, {}, [{"sku": "A"}], {}, call=boom) is None
    assert providers.model_for(s) == providers.DEFAULT_MODELS["openai"]
    assert providers.model_for(make_settings(ai_provider="gemini", ai_model="my-model")) == "my-model"


def test_ai_charge_after_free_allowance():
    c = pricing.ai_charge(2_500, free=500, price_per_1000=300)
    assert c["billable"] == 2_000 and c["amount"] == Decimal("600.00")
    assert pricing.ai_charge(400, free=500, price_per_1000=300)["amount"] == Decimal("0.00")
    assert pricing.ai_charge(1_501, free=0, price_per_1000=1)["amount"] == Decimal("1.50")


def test_invoice_lines_and_numbers():
    lines, total = pricing.invoice_lines("2026-11", {"recommend": 1500}, free=500, price_per_1000=300)
    assert total == Decimal("300.00") and lines[0]["quantity"] == 1000 and "2026-11" in lines[0]["description"]
    assert pricing.invoice_lines("2026-11", {"recommend": 0}, free=500, price_per_1000=300) == ([], Decimal("0.00"))
    assert pricing.invoice_number("tnt_ab12cd34ef", "2026-11") == "INV-202611-AB12CD34EF"
    assert pricing.previous_period("2026-01") == "2025-12" and pricing.previous_period("2026-12") == "2026-11"


def test_estimate_projects_linearly():
    e = pricing.estimate(1000, 10, 30, free=0, price_per_1000=100)
    assert e["so_far"]["amount"] == "100.00" and e["projected"]["requests"] == 3000 and e["projected"]["amount"] == "300.00"


def test_gateways_are_off_until_configured():
    s = make_settings()
    assert payments.online_methods(s) == []
    assert [g["configured"] for g in payments.status(s)] == [True, False, False, False]
    s2 = make_settings(bkash_app_key="a", bkash_app_secret="b", bkash_username="c", bkash_password="d", stripe_secret_key="sk_test_x")
    assert [m["key"] for m in payments.online_methods(s2)] == ["bkash", "stripe"]


def test_starting_an_unconfigured_gateway_is_refused():
    import pytest
    with pytest.raises(payments.PaymentError):
        payments.start(make_settings(), "bkash", {"number": "INV-1", "amount": Decimal("10"), "currency": "BDT"}, "https://x/return")


def test_return_without_gateway_reference_is_not_paid():
    s = make_settings()
    assert payments.confirm(s, "bkash", {"status": "cancel", "paymentID": "p1"}).paid is False
    assert payments.confirm(s, "stripe", {"session_id": "not-a-session"}).paid is False
    assert payments.confirm(s, "sslcommerz", {"tran_id": "INV-1"}).paid is False
