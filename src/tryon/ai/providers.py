"""AI-written "why this suits you" lines, from Claude, OpenAI or Gemini (or none).

The platform operator chooses ONE provider for the whole server (TRYON_AI_PROVIDER + TRYON_AI_API_KEY); merchants only switch
AI recommendations on or off. Only text is sent: the shopper's face shape or body-proportion label and the product names,
styles and rule-based reasons. Never a photo, a camera frame, an IP address or anything that identifies the shopper.

Standard library only (urllib), so no SDK has to be installed. Any failure (no key, timeout, bad answer) returns None and
the widget shows the rule-based reasons instead: the AI text is a nicer wording, never a dependency.
"""
from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

log = logging.getLogger("tryon.ai")

DEFAULT_MODELS = {                       # override with TRYON_AI_MODEL; check the provider's current model list
    "claude": "claude-haiku-5-5",
    "openai": "gpt-4.1-mini",
    "gemini": "gemini-2.5-flash",
}
LABELS = {"none": "None (rule-based reasons only)", "claude": "Claude (Anthropic)", "openai": "OpenAI", "gemini": "Gemini (Google)"}
MAX_PRODUCTS = 8
MAX_LINE = 160

SYSTEM = (
    "You are a friendly, concise stylist on an online store. For each product, write ONE sentence (at most 22 words) telling "
    "the shopper why it suits them, based only on the facts given. Be positive and specific about the style. Never comment on "
    "weight, body size, age, skin, ethnicity or attractiveness, never promise fit or size, and never mention AI. "
    'Answer with JSON only: {"lines": {"<sku>": "<sentence>", ...}}'
)


@dataclass(frozen=True)
class AiResult:
    lines: dict[str, str]
    provider: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0


class AiError(RuntimeError):
    pass


def available(settings) -> bool:
    return settings.ai_provider in DEFAULT_MODELS and bool(settings.ai_api_key)


def model_for(settings) -> str:
    return settings.ai_model or DEFAULT_MODELS.get(settings.ai_provider, "")


def build_prompt(shopper: dict, picks: list[dict], products: dict[str, dict], language: str = "en") -> str:
    facts = []
    for p in picks[:MAX_PRODUCTS]:
        prod = products.get(p["sku"], {})
        facts.append({"sku": p["sku"], "name": str(prod.get("name", ""))[:120], "category": p.get("category", ""),
                      "style": p.get("style", ""), "match_percent": p.get("percent"), "reasons": p.get("reasons", [])[:2]})
    about = {}
    if shopper.get("face_shape"):
        about["face_shape"] = shopper["face_shape"]["label"]
    if shopper.get("body"):
        about["proportions"] = shopper["body"]["label"]
    lang = {"en": "English", "bn": "Bengali"}.get(language, "English")
    return json.dumps({"write_in": lang, "shopper": about, "products": facts}, ensure_ascii=False)


def parse_lines(text: str, skus: set[str]) -> dict[str, str]:
    """The model's JSON answer -> {sku: line}, keeping only known SKUs and short, plain sentences."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise AiError("no JSON in the answer")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        raise AiError(f"invalid JSON: {exc}") from exc
    lines = data.get("lines", data) if isinstance(data, dict) else {}
    out = {}
    for sku, line in (lines.items() if isinstance(lines, dict) else []):
        if sku in skus and isinstance(line, str):
            clean = re.sub(r"[<>]", "", " ".join(line.split()))[:MAX_LINE].strip()
            if clean:
                out[sku] = clean
    return out


def _post(url: str, headers: dict, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 - fixed https endpoints
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:300].decode("utf-8", "replace")
        raise AiError(f"HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise AiError(str(exc)) from exc


def _call(settings, prompt: str) -> tuple[str, int, int]:
    provider, key, model, timeout = settings.ai_provider, settings.ai_api_key, model_for(settings), settings.ai_timeout
    if provider == "claude":
        d = _post("https://api.anthropic.com/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"},
                  {"model": model, "max_tokens": 700, "system": SYSTEM, "messages": [{"role": "user", "content": prompt}]}, timeout)
        text = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
        u = d.get("usage", {})
        return text, int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0))
    if provider == "openai":
        d = _post("https://api.openai.com/v1/chat/completions", {"Authorization": f"Bearer {key}"},
                  {"model": model, "max_completion_tokens": 700, "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}, timeout)
        text = (d.get("choices") or [{}])[0].get("message", {}).get("content", "")
        u = d.get("usage", {})
        return text, int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0))
    if provider == "gemini":
        d = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", {"x-goog-api-key": key},
                  {"systemInstruction": {"parts": [{"text": SYSTEM}]}, "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                   "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 700}}, timeout)
        parts = ((d.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        u = d.get("usageMetadata", {})
        return "".join(p.get("text", "") for p in parts), int(u.get("promptTokenCount", 0)), int(u.get("candidatesTokenCount", 0))
    raise AiError(f"unknown provider {provider!r}")


def explain(settings, shopper: dict, picks: list[dict], products: dict[str, dict], language: str = "en", call=None) -> AiResult | None:
    """AI lines for the picks, or None (provider off, or any failure). `call` replaces the HTTP call in tests."""
    if not picks or not available(settings):
        return None
    prompt = build_prompt(shopper, picks, products, language)
    try:
        text, tin, tout = (call or _call)(settings, prompt)
        lines = parse_lines(text, {p["sku"] for p in picks[:MAX_PRODUCTS]})
    except AiError as exc:
        log.warning("AI explanation failed (%s): %s", settings.ai_provider, exc)
        return None
    except Exception as exc:  # noqa: BLE001 - never let the optional AI text break a try-on
        log.exception("AI explanation failed unexpectedly", exc_info=exc)
        return None
    return AiResult(lines, settings.ai_provider, model_for(settings), tin, tout) if lines else None


def test_connection(settings) -> dict:
    """For the platform admin: one tiny request to confirm the key and model work."""
    if settings.ai_provider == "none":
        return {"ok": True, "provider": "none", "message": "No AI provider is configured: recommendations use rule-based reasons."}
    if not settings.ai_api_key:
        return {"ok": False, "provider": settings.ai_provider, "message": "TRYON_AI_API_KEY is empty."}
    picks = [{"sku": "TEST-1", "category": "sunglasses", "style": "round", "percent": 90, "reasons": ["Curves soften a square jaw."]}]
    try:
        text, _tin, _tout = _call(settings, build_prompt({"face_shape": {"label": "Square"}}, picks, {"TEST-1": {"name": "Round sunglasses"}}))
        parse_lines(text, {"TEST-1"})
    except AiError as exc:
        return {"ok": False, "provider": settings.ai_provider, "model": model_for(settings), "message": str(exc)[:300]}
    return {"ok": True, "provider": settings.ai_provider, "model": model_for(settings), "message": "The AI provider answered correctly."}
