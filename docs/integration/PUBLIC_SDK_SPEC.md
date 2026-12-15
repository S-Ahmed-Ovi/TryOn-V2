# TryOn JavaScript SDK 2.x — public specification (current release 2.1.0)

This is the contract between a store's web pages and TryOn. A store integrates the SDK and passes it product IDs. It
never touches the camera, tracking, rendering, 3D models or TryOn's internal APIs, so it doesn't need to know that
MediaPipe or a software renderer exist. Everything in this document is stable for all 2.x releases (see `VERSIONING.md`).

Machine-readable companions: `schemas/tryon-sdk.d.ts` (TypeScript), `schemas/widget-events.schema.json` (events).

---

## 1. Install

```html
<script src="https://TRYON-HOST/sdk/v2/tryon.js" data-public-key="pk_live_or_test_..." defer></script>
```

| Attribute | Required | Meaning |
|---|---|---|
| `data-public-key` | yes | The merchant's **public** key (`pk_...`) from *Dashboard → Website integration*. `data-key` is accepted as an alias. |
| `data-auto-bind` | no | `"false"` disables the automatic button handling (section 3). Default `true`. |
| `data-base-url` | no | TryOn's address if the script is served from somewhere else (a CDN). Default: the origin the script was loaded from. |

* `TRYON-HOST` is the TryOn server, for example `http://localhost:8000` in development. `/widget.js` is a short alias
  for `/sdk/v2/tryon.js`. `/sdk/<exact-version>/tryon.js` pins one release (see `VERSIONING.md`).
* The page's origin (scheme + host + port, for example `http://localhost:5173`) must be on the merchant's **allowed domains**.
  Otherwise every call fails with `origin_not_allowed`.
* **Never put a secret key (`sk_...`) in a page.** The SDK refuses keys that don't start with `pk_`.
* With `defer`/`async`, use `TryOn.ready` (or the `tryon:ready` event) before calling the API. Calls made earlier are
  queued until the SDK is ready. `TryOn.open()` waits on its own.

Programmatic set-up (single-page apps, a script injected later):

```html
<script src="https://TRYON-HOST/sdk/v2/tryon.js" defer></script>
<script>
  addEventListener("load", () => TryOn.init({ publicKey: "pk_...", autoBind: true }));
</script>
```

`init()` runs only once. A second call returns the same `ready` promise.

## 2. Product IDs

A **product ID** is the merchant's identifier of a product in TryOn: the value shown as *Product ID (SKU)* in the
dashboard, or the `product_id` used with the integration API. It matches `^[A-Za-z0-9._-]{1,80}$` and is unique within one
merchant account. Two merchants may use the same ID; each one only ever sees its own product. The store passes the ID.
TryOn resolves the product's category and picks the renderer.

## 3. Buttons without JavaScript

```html
<button data-tryon-product-id="CAP-001">Try it on</button>
```

When the SDK is ready, it finds every element with `data-tryon-product-id`. It also accepts `data-tryon-sku` from SDK 1.x.
It asks TryOn which of those products can be tried on, then sets on each element:

| Attribute set by the SDK | Values |
|---|---|
| `data-tryon-state` | `ready` · `unavailable` · `error` (TryOn could not be asked: wrong key, origin, network) |
| `data-tryon-category` | `sunglasses` · `headwear` · `earrings` · `clothing` (when the product exists) |
| `disabled` / `aria-disabled` | on `<button>`s whose state is `unavailable` |
| `title` | the reason, when unavailable and the element has no title |

Optional attributes that the store can add:

* `data-tryon-label="auto"`: if the element is empty, the SDK fills it with the merchant's button text (*Dashboard → Widget*).
* `data-tryon-hide-unavailable`: the element is hidden (`display:none`) while its state is `unavailable`.

The SDK adds one stylesheet (`#tryon-sdk2-style`) that dims unavailable buttons. Clicking an element whose state is
`ready` (or not yet known) opens the try-on. Elements added later (client-side rendering) are picked up automatically
through a `MutationObserver`.

## 4. JavaScript API — `window.TryOn`

| Member | Returns | Description |
|---|---|---|
| `TryOn.version` | `string` | e.g. `"2.0.0"`. |
| `TryOn.protocol` | `number` | Widget message protocol, `2`. |
| `TryOn.ready` | `Promise<{version, categories}>` | Resolves when the key and origin are accepted and the merchant's settings are loaded. Rejects with a `TryOnError` (`invalid_key`, `origin_not_allowed`, `network_error`, …). `categories` lists each category and whether this server can track it now. |
| `TryOn.init({publicKey, baseUrl?, autoBind?})` | `Promise` (= `ready`) | Set-up without data attributes. |
| `TryOn.open({productId})` or `TryOn.open("ID")` | `Promise<{productId, sessionId, category}>` | Opens the modal and the try-on for that product. Resolves when the widget is ready. Rejects with a `TryOnError` (codes in section 6). An error is also shown inside the modal and emitted as `error`. Opening while open replaces the current try-on. |
| `TryOn.close()` | `void` | Closes the modal (no-op when closed). Focus returns to the element that opened it. |
| `TryOn.switchProduct(productId)` | `Promise<{productId, category}>` | Switches the open try-on to another product of the same merchant **that the widget offers**: same category by default, see *Widget → Behaviour*. Rejects `not_open`, `invalid_product_id`, `product_unavailable` or `timeout`. |
| `TryOn.isAvailable(id)` / `TryOn.isAvailable([ids])` | `Promise<Availability>` / `Promise<Record<id, Availability>>` | `{available, category?, name?, reason?, message?}`. Up to 200 IDs per call. |
| `TryOn.on(event, handler)` / `TryOn.off(event, handler)` | `TryOn` | Subscribe/unsubscribe (section 5). |
| `TryOn.isOpen()` | `boolean` | |
| `TryOn.refresh()` | `Promise` | Forget cached availability and re-check the buttons on the page. |
| `TryOn.track(type, data)` (2.1) | `Promise<{ok, recorded}>` | Conversion analytics. `type`: `"add_to_cart"` or `"purchase"`. `data`: `{productId}` or `{productIds: [...]}`, plus for purchases `orderId`, `value`, `currency`. A product counts as "tried on first" when this browser opened a try-on for it in the last 7 days. Rejects `invalid_event` or `invalid_product_id`. |
| `TryOn.destroy()` | `void` | Closes the modal, removes all listeners, the observer and the stylesheet, and deletes `window.TryOn`. To start again, load the script again. |

`Availability.reason` values are `not_found` (no such product in this account), `inactive`, `unpublished` (try-on
switched off for it), `no_model` (no 3D model yet) and `tracker_unavailable` (the server can't track this category right now;
for example, the body model for clothing isn't installed).

## 5. Events

Subscribe with `TryOn.on(name, fn)`. Every event is also dispatched on `window` as `CustomEvent("tryon:" + name, {detail})`.
That's handy for analytics tags. Handlers that throw don't break the SDK.

| Event | `detail` | When |
|---|---|---|
| `ready` | `{version}` | SDK initialised (key + origin accepted). |
| `open` | `{productId}` | The modal opened (before the session exists). |
| `loading` | `{productId, stage}` | Progress: `session` → `widget` → (later, inside the try-on) `analyzing`, `camera`. |
| `loaded` | `{productId, sessionId, category}` | The try-on is ready for the shopper. `open()` resolves with the same object. |
| `productChange` | `{productId, category}` | The shopper (or `switchProduct`) changed product inside the try-on. Also sent once after `loaded`. |
| `tracking` | `{state}` | Live camera state: `starting`, `tracking`, `no_face` (or no body), `unusable`, `error`. Not sent for photos. |
| `snapshot` | `{productId}` | The shopper saved a picture. The picture stays on the shopper's device. |
| `navigate` | `{productId}` | The shopper clicked *View product* inside the try-on. The store decides what to do: navigate to its own product page. |
| `cameraError` | `{code, message}` | `camera_denied` (permission refused) or `camera_unavailable` (no camera, in use, insecure page). The photo route stays available. |
| `error` | `{code, message, productId?}` | Any failure (section 6). |
| `close` | `{productId, sessionId?}` | The modal closed (button, Escape, backdrop, `TryOn.close()`). |

The exact JSON shapes are in `schemas/widget-events.schema.json`. The widget↔SDK `postMessage` protocol behind these
events is internal; it is described in `WIDGET_EVENTS.md` for completeness.

## 6. Errors

Promise rejections are `Error` objects with `name === "TryOnError"`, a stable `code` and a human-readable `message`.
The message is safe to show to shoppers. HTTP failures also carry `status`.

| `code` | Meaning / what to do |
|---|---|
| `invalid_key` | The public key is unknown, disabled, or not a `pk_` key. Copy it from the dashboard. |
| `origin_not_allowed` | The page's origin isn't an allowed domain. Add `host[:port]` under *Website integration → Allowed domains*. |
| `rate_limited` | Too many calls from this browser. Retry later; the `Retry-After` response header says when. |
| `not_initialized` | No key was given (no `data-public-key` and no `init()`). |
| `invalid_product_id` | The ID doesn't match `^[A-Za-z0-9._-]{1,80}$`. |
| `not_found` / `inactive` / `unpublished` / `no_model` / `tracker_unavailable` | The product can't be tried on right now (see `isAvailable`). |
| `product_unavailable` | `switchProduct` to a product that the open widget doesn't offer. |
| `analysis_failed` | The shopper's photo couldn't be used. The widget explains why and lets them retry. |
| `network_error` | TryOn couldn't be reached. |
| `timeout` | The widget didn't start within 25 s, or the switch wasn't confirmed within 8 s. |
| `closed` | `open()` was still loading when the modal was closed. |
| `not_open` | `switchProduct` without an open try-on. |
| `server_error` / `request_failed` / `widget_error` | An unexpected failure. The message has details. |

## 7. What the SDK does on the page (and what it doesn't)

* It adds one global (`window.TryOn`), one `<style>` element, and — while open — one element `[data-tryon-modal]` at
  the end of `<body>`. The modal's markup and CSS live in a **closed shadow root**, so the page's CSS can't break it and
  its CSS can't leak out. It sets `overflow:hidden` on `<html>` while open and restores the previous value afterwards.
* The try-on runs in an `<iframe>` served by TryOn with `allow="camera; fullscreen"` and `referrerpolicy="no-referrer"`.
  The iframe page may only be framed by the origin the session was opened for (`Content-Security-Policy: frame-ancestors`).
* Messages are exchanged with `postMessage`, pinned to TryOn's origin in one direction and the page's origin in the
  other. Both sides check origin, source window, namespace and version.
* Network calls go to TryOn only, with the public key in the `X-TryOn-Key` header and without cookies
  (`credentials: "omit"`).
* Nothing is stored in the page's cookies. Since 2.1 the SDK keeps, in `localStorage` under `tryon.tried`, the product IDs
  tried on in the last 7 days and their try-on session IDs (at most 50, no personal data), so `TryOn.track()` can attribute
  a later add-to-cart or purchase. If storage is blocked, attribution is simply skipped. Photos and camera frames go from
  the iframe to TryOn for tracking and are not stored by TryOn.
* Keyboard: `Escape` closes the try-on. Focus moves into the iframe when it's ready and returns to the opener when it closes.

## 8. Camera and mobile

* The live camera needs a **secure context**: `https://` pages, or `http://localhost`/`http://127.0.0.1` during
  development. On an insecure page the widget offers the photo route only, and `cameraError` reports `camera_unavailable`
  if the shopper tries the camera.
* The store page doesn't need any camera permission itself. The browser asks the shopper on behalf of the TryOn iframe
  (`allow="camera"`).
* On screens narrower than 640 px the modal is full-screen (configurable: *Widget → Window → Full screen on phones*).
* Photos are resized to at most 1280 px in the browser before upload. Live frames are 320 px JPEGs at up to ~15 per
  second. Tracking runs on the TryOn server (no GPU needed on the phone); 3D drawing runs on the phone's CPU.

## 9. Minimal integrations

**Buttons only**

```html
<script src="http://localhost:8000/sdk/v2/tryon.js" data-public-key="pk_test_xxx" defer></script>
<button data-tryon-product-id="CAP-001" data-tryon-hide-unavailable>Try it on</button>
```

**Your own UI**

```html
<script src="http://localhost:8000/sdk/v2/tryon.js" data-public-key="pk_test_xxx" data-auto-bind="false" defer></script>
<script>
  addEventListener("DOMContentLoaded", async () => {
    await TryOn.ready;
    const a = await TryOn.isAvailable("DRS-001");
    const btn = document.querySelector("#try");
    btn.hidden = !a.available;
    btn.onclick = () => TryOn.open({ productId: "DRS-001" }).catch((e) => console.warn(e.code, e.message));
    TryOn.on("navigate", ({ productId }) => location.assign(`/products/${productId}`));
    TryOn.on("cameraError", ({ code }) => analytics.track("tryon_camera_error", { code }));
  });
</script>
```

**React** (no package needed)

```jsx
useEffect(() => {
  const s = document.createElement("script");
  s.src = "http://localhost:8000/sdk/v2/tryon.js"; s.dataset.publicKey = "pk_test_xxx"; s.defer = true;
  document.body.appendChild(s);
  return () => window.TryOn && window.TryOn.destroy();
}, []);
// <button onClick={() => window.TryOn.open({ productId: product.id })}>Try on</button>
```

A complete working page is in `INTEGRATION_EXAMPLE.html`.

## 10. Compatibility with SDK 1.x

`/sdk/loader.js` (1.x: `data-key`, `data-tryon-sku`, `TryOn.open(sku)`, `tryon:opened|closed|navigate` events) keeps
working, including for the new categories. Don't load 1.x and 2.x on the same page; the second one detects the first and
does nothing. To migrate, replace the script tag. `data-tryon-sku` buttons keep working with 2.x.
