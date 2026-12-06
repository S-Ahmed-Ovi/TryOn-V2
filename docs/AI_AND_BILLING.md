# AI recommendations and billing

## What the merchant gets

After a shopper tries a product on (photo or camera), the widget shows **"Recommended for you"**: up to four of the
merchant's other try-on-ready products of the same kind (face products together, clothing together), with a match
percentage and a one-sentence reason. Clicking one switches the try-on to it. The merchant sees how often recommendations
were shown and clicked under Analytics.

It is **off by default**. The account owner switches it on in **AI & billing** after ticking that they accept the price
(the price, time and user are recorded in the security log). They can set a monthly cap and switch it off at any time.

## How the ranking works (`src/tryon/recommend/engine.py`)

| Category | Based on | Product style comes from |
|---|---|---|
| Sunglasses | face shape (probability-weighted) × frame shape (`resources/rules.json`), frame depth vs face length when sizes are known | `frame_shape` or attributes `frame_shape`/`shape`/`style`, else the name |
| Caps & hats | face shape × hat style (baseball, fedora, bucket, beanie, wide-brim, beret, boater) | attribute `style`/`type`, else name/description keywords |
| Earrings | face shape × earring style (stud, hoop, huggie, drop, teardrop, chandelier) | same |
| Clothing | shoulder-to-hip proportion from the pose model's world landmarks × garment style (A-line, wrap, fit-and-flare, …) | attribute `style`/`fit`/`neckline`/`silhouette`, else keywords |
| All | + small boost for products other shoppers tried in the same session ("also tried"), + popularity | |

Products whose style can't be recognised get a neutral score. Tip for merchants: set an attribute `style` on products
(for example `"style": "bucket"`) for the best results. Nothing in the ranking calls an outside service.

## AI-written reasons (`src/tryon/ai/providers.py`)

The platform operator picks one provider for the server: `TRYON_AI_PROVIDER=claude | openai | gemini` with
`TRYON_AI_API_KEY` (and optionally `TRYON_AI_MODEL`). The provider only rewrites the rule-based reason into one friendly
sentence per product. It receives the face-shape or proportion **label** and the product names, styles and rule reasons.
It never receives a photo, a camera frame, an IP address or anything that identifies the shopper. If the provider fails or
is not set (`none`), shoppers see the rule-based reasons and nothing breaks. The admin page has a *Test* button.

## Pricing and invoices

* Every recommendation request while the feature is on counts, whether or not the AI wrote the text.
* `charge = max(0, requests − TRYON_AI_FREE_PER_MONTH) / 1000 × TRYON_AI_PRICE_PER_1000`, in `TRYON_BILLING_CURRENCY`.
* At the merchant's cap (default `TRYON_AI_DEFAULT_MONTHLY_CAP`), recommendations pause until the next month.
* After a month ends: `python -m tryon invoices` (or the admin page button) makes one invoice per merchant that owes
  something. Running it again changes nothing. Invoices are due in 14 days.

## Getting paid

| Method | Set-up | How it works |
|---|---|---|
| Manual (default) | nothing | Merchants pay by transfer; an admin clicks *Mark paid* and notes the reference |
| bKash | `TRYON_BKASH_APP_KEY`, `_APP_SECRET`, `_USERNAME`, `_PASSWORD`, `_BASE_URL` (sandbox first) | Tokenized checkout; on return TryOn executes the payment with bKash before marking the invoice paid |
| SSLCommerz | `TRYON_SSLCOMMERZ_STORE_ID`, `_STORE_PASSWORD`, `_SANDBOX` | Hosted payment page; on return TryOn validates `val_id` with SSLCommerz |
| Stripe | `TRYON_STRIPE_SECRET_KEY` | Checkout session; on return TryOn reads the session's payment status |

A gateway appears as a *Pay with …* button only when its credentials are set. The return address carries a signed payment
id, and the gateway itself is always asked whether the payment succeeded: nothing in the return URL alone marks an
invoice paid. Test each gateway with its sandbox before switching to live keys.

## Tables (migration 0003)

`ai_usage` (per merchant per month: requests, AI calls, tokens), `invoices`, `payments`, `audit_log`, plus the tenant
columns `ai_enabled`, `ai_explanations`, `ai_monthly_cap`, `ai_enabled_at`, `ai_enabled_by`, `billing_email`, `sells`.
