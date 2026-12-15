# Merchant accounts, keys and security

## Accounts

Each merchant (tenant) is a fully separate account. Products, 3D models, placement configurations, widget settings,
analytics, keys and allowed domains belong to exactly one merchant. Every database query is filtered by the merchant.
When PostgreSQL row-level security is available (the default with the provided migrations), the database itself also
refuses rows of other merchants. No merchant is special-cased: demo stores such as WearCap and WearDress are ordinary
accounts.

Create an account:

* **Dashboard**: `http://TRYON-HOST/app` → *Create account* (company name, e-mail, password ≥ 8 characters).
* **Local development**: `python scripts/seed_merchant.py --name "WearCap" --email … --password … --domain localhost:5173 --demo-products headwear`
  does the same as the sign-up form. It also adds the allowed domain and, optionally, placeholder products with demo models.

## The two keys

| | Public key `pk_test_…` | Secret key `sk_test_…` |
|---|---|---|
| Where | In your web pages (`data-public-key`) | Only on your server (environment variable, secret store) |
| Can do | Check product availability, read widget appearance, open a try-on session, all only from **allowed domains** | Everything in the integration API: create/update/delete products, upload models, set placement, sync |
| Can't do | Read or change anything administrative | — |
| Stored by TryOn | as is | only a SHA-256 hash; the key is shown **once** |
| Rotation | — | *Website integration → API keys → Create new secret key* (the old one stops working immediately) |

The SDK refuses a key that doesn't start with `pk_`. A secret key found in a page should be rotated immediately.

## Allowed domains

The public key works only on pages whose `Origin` is on the merchant's list (*Website integration → Allowed domains*):

* `shop.example.com` matches `https://shop.example.com` and `http://shop.example.com` on the default ports.
* `localhost:5173` matches `http://localhost:5173` only (an explicit port must match exactly). Add `127.0.0.1:5173`
  separately if you also use that address.
* `*.example.com` matches every sub-domain of example.com, but not example.com itself.

The try-on iframe page may be framed only by the origin its session was opened for (`frame-ancestors`). All
`postMessage` traffic is pinned to that origin.

## Sessions

`POST /api/v1/public/sessions` returns an HMAC-signed token (secret `TRYON_SECRET_KEY`) holding the merchant, product,
session id and page origin, valid for `TRYON_WIDGET_SESSION_MINUTES` (default 20). The widget uses it for every call; it
can only read the 3D models of that merchant's published products, never another merchant's.

## Dashboard sign-in

E-mail + password (scrypt hashes), bearer token signed with `TRYON_SECRET_KEY`, valid `TRYON_DASHBOARD_SESSION_HOURS`
(default 12). Sign-in and sign-up are rate-limited per IP.

## Checklist for a store

1. Put **only** the public key in the page.
2. Add every origin the store runs on (development and production) as an allowed domain.
3. Keep the secret key in server configuration; never commit it.
4. Serve production pages over HTTPS. The live camera only works in a secure context.
5. Set a long random `TRYON_SECRET_KEY` on the TryOn server (`python -c "import secrets; print(secrets.token_urlsafe(48))"`).
