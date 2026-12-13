# MediaPipe Tasks Vision 1.3.0 (vendored, unmodified)

Used by `static/js/browser_tracker.js` for live-camera tracking in the shopper's browser (TryOn 3.1). Loaded only on the
widget page, only when the shopper starts the live camera and the store has browser tracking switched on.

| File | Source in the npm package `@mediapipe/tasks-vision@1.3.0` | SHA-256 |
|---|---|---|
| `vision_bundle.mjs` | `vision_bundle.mjs` (the prebuilt ES module) | `3fafd86d571630b39ca04db9b4c86e78b08cee5aade8896f67e6adc806c058f6` |
| `wasm/vision_wasm_internal.js` | `wasm/vision_wasm_internal.js` (the WebAssembly loader the module injects as a script from our origin) | `63ccda62678e13d5070d638e067406717c299a6e72936979d7c6efc4ae9c272d` |
| `wasm/vision_wasm_internal.wasm` | `wasm/vision_wasm_internal.wasm` (the compiled runtime) | `c17c385bfc0000852dacf350f92c19a0e4bc353c2e17d96a866259bc9f68fe8e` |
| `LICENSE` | `LICENSE` (Apache-2.0) | |

Package tarball `mediapipe-tasks-vision-1.3.0.tgz` SHA-256 `3cd0ef3e0e24d772580eb79c021c971d6efa0f8406bd72ae0c5b46acc9209e7a`.

How it was obtained (no build step, nothing changed):

```bash
npm pack @mediapipe/tasks-vision@1.3.0
tar xzf mediapipe-tasks-vision-1.3.0.tgz
cp package/vision_bundle.mjs package/LICENSE  src/tryon/web/static/vendor/mediapipe-tasks-vision-1.3.0/
cp package/wasm/vision_wasm_internal.js package/wasm/vision_wasm_internal.wasm  src/tryon/web/static/vendor/mediapipe-tasks-vision-1.3.0/wasm/
sha256sum ...   # compare with the table above
```

Why three files and not one: the ES module is the library; it loads its WebAssembly runtime (the `.wasm` and its small
loader script) at run time from the folder it is given. All three are served from our own origin under `/static/vendor/`
(cached for a year: the folder name carries the version). The ES-module variant of the loader (`*_module_internal.*`) is
NOT used: on a page's main thread the library inserts the loader as a classic script, which only the variant above supports.

CSP: compiling WebAssembly needs `'wasm-unsafe-eval'` in `script-src`. It is added on `/widget` only (src/tryon/api/app.py,
`_csp`). It allows WebAssembly compilation and nothing else (no `eval()`, no inline scripts). Every other page keeps
`script-src 'self'` (+ the landing hash) and cannot compile WebAssembly (checked by tests/test_scale.py).

`vision_bundle.mjs` ends with a `sourceMappingURL` comment; the map is not shipped, so a browser's developer tools may log
one 404 for it. That is harmless and only happens with the developer tools open.

To update: repeat with the new version into a NEW folder (`mediapipe-tasks-vision-<version>`), change the two paths in
`src/tryon/saas/api/widget.py` (`_tracking_info`), run `pytest tests/e2e/test_browser_tracking_e2e.py`, then delete the
old folder.
