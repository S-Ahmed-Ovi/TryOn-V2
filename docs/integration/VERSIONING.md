# Versioning

TryOn has four versioned contracts. Each one follows semantic versioning independently.

| Contract | Current | Where the version is visible |
|---|---|---|
| JavaScript SDK | **2.0.0** | `TryOn.version`; `/sdk/versions.json` |
| Public / integration HTTP API | **v1 paths, API version 2** | URL prefix `/api/v1/…`; `api_version: "2"` in public answers |
| Widget postMessage protocol | **2** (1 still spoken) | `TryOn.protocol`; `v` field of messages |
| Tracking configuration | **`tryon.tracking/1`** | `schema` field |

## SDK

* `/sdk/v2/tryon.js` (and `/widget.js`) always serve the **latest 2.x**. Within 2.x, members, events, error codes,
  attributes and options may be **added**, but nothing is removed or changes meaning. Write code that ignores unknown
  event fields and unknown error codes.
* `/sdk/<exact version>/tryon.js` serves one exact release, immutable (cached for a year). Use it if you want to
  upgrade on your own schedule. The server only serves the release it ships with: check `/sdk/versions.json`.
* A breaking change would ship as `/sdk/v3/tryon.js`. The previous major keeps being served for at least 12 months.
  SDK 1.x (`/sdk/loader.js`) is maintained in that sense.
* Release notes live at the top of `src/tryon/web/sdk/v2/tryon.js` and in this file.

## HTTP API

* Paths are under `/api/v1/`. New endpoints and new **optional** request fields or new response fields may be added at
  any time. Clients must ignore unknown response fields.
* Error `code` values are stable. New codes may be added. Messages are for people and may change.
* `reason` values of availability (`not_found`, `inactive`, `unpublished`, `no_model`, `tracker_unavailable`) are stable.
* A breaking change gets a new prefix (`/api/v2/`) with both served in parallel.

## Widget protocol

Version 2 is negotiated (the SDK sends `init` with `v: 2`). The widget always opens with a protocol-1 `ready`, so a 1.x SDK
keeps working with a newer widget.

## Tracking configuration

`tryon.tracking/1` may gain new **optional** options with defaults; the meaning of existing fields doesn't change.
A different meaning would be `tryon.tracking/2`. The server would migrate stored configurations and keep accepting
`/1` in the API.

## Categories

New categories may be added. Integrations must treat unknown `category` values as "can't try on here" and rely on
`available`.

## Changelog

* **SDK 2.0.0 / API version 2 / protocol 2 / tryon.tracking/1** — multi-category try-on (sunglasses, headwear,
  earrings, clothing); promise-based API with `ready`, `open`, `switchProduct`, `isAvailable`, `on/off`, `destroy`;
  `data-tryon-product-id`; closed-shadow-root modal; `/products/resolve`, `/config`, `/sessions`; integration API for
  products, models and placement; tracking configurations.
* **SDK 1.0.0** — sunglasses-only loader (`data-key`, `data-tryon-sku`), still served at `/sdk/loader.js`.
