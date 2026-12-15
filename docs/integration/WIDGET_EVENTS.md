# Widget events

Stores consume events through the SDK: `TryOn.on(name, fn)` or `window.addEventListener("tryon:" + name, …)`. The list
and payloads are in `PUBLIC_SDK_SPEC.md` § 5 and `schemas/widget-events.schema.json`. This document also describes the
`postMessage` protocol between the SDK and the TryOn iframe. Stores don't use it directly; it's documented so the
behaviour is predictable and testable.

## 1. Event sequence of a typical session

```
ready                                   SDK initialised (page load)
open        {productId}                 shopper clicked / TryOn.open()
loading     {stage: "session"}          POST /api/v1/public/sessions
loading     {stage: "widget"}           iframe loading
loaded      {productId, sessionId, category}      widget ready  (open() resolves)
productChange {productId, category}     confirms the product (and on every switch)
loading     {stage: "analyzing"}        a photo is being tracked            ┐ photo route
loading     {stage: "camera"}           the live camera is starting         ┐ live route
tracking    {state: "starting"|"tracking"|"no_face"|"unusable"|"error"}   ┘ (repeats when the state changes)
cameraError {code: "camera_denied"|"camera_unavailable", message}       (instead of tracking, if the camera fails)
snapshot    {productId}                 picture saved on the shopper's device
navigate    {productId}                 "View product" clicked in the try-on
error       {code, message}             any failure
close       {productId, sessionId}      modal closed
```

## 2. postMessage protocol (SDK ↔ iframe)

All messages are plain objects. Each side checks:
* `event.origin`: the SDK accepts only TryOn's origin; the widget accepts only the origin bound into its session token;
* `event.source`: the SDK accepts only its own iframe; the widget accepts only its parent;
* the namespace (`ns`), version (`v`) and that `type` is a string. Unknown types are ignored, which keeps the protocol
  forward compatible.

### Widget → SDK (`ns: "tryon-widget"`)

| `type` | Fields | Sent with protocol |
|---|---|---|
| `ready` | `productId`, `category` | always sent first, with `v: 1` (so SDK 1.x understands it) |
| `close` | — | 1, 2 |
| `error` | `code`, `message` | 1, 2 |
| `navigate` | `sku` (= productId) | 1, 2 |
| `product_changed` | `productId`, `category` | 2 |
| `loading` | `stage` | 2 |
| `tracking` | `state` | 2 |
| `camera_error` | `code`, `message` | 2 |
| `snapshot` | `productId` | 2 |
| `view` | `view` (`intake`, `analyzing`, `photo`, `result`, `live`, `error`) | 2 (the SDK ignores it today) |

### SDK → widget (`ns: "tryon-sdk"`)

| `type` | Fields | Effect |
|---|---|---|
| `init` | `v: 2`, `host`, `sdkVersion` | The widget switches to protocol 2 and sends `product_changed`. (`init` with `v: 1` from SDK 1.x keeps protocol 1.) |
| `switch_product` | `productId` | Switches if the widget offers that product, else answers `error {code: "product_unavailable"}`. |
| `close` | — | Stops the camera (the SDK removes the iframe). |

## 3. Server-side events (analytics)

The widget also records events on the TryOn server for the merchant's analytics. These are the types stored, as seen in
the dashboard: `widget_opened`, `photo_analyzed`, `analysis_failed`, `live_started`, `live_stopped`, `mode_photo`,
`mode_live`, `product_switched`, `snapshot_saved`, `camera_error`, `camera_denied`, `render_error`, `widget_closed`,
`recommendation_shown`, `recommendation_clicked`. Since 3.1 the widget sends them in batches (every ~4 s, and with
`sendBeacon` when the window closes), so a dashboard may show a session's last events a few seconds later. When the camera
is tracked in the shopper's browser, `live_started` carries `browser:<face|pose>` and `live_stopped` the seconds used
(for plan usage); nothing else changes. Each session row
also records category, coarse device class (phone/tablet/computer), operating system, browser family, SDK version and
which modes were used. No photos, frames or personal data are stored.
