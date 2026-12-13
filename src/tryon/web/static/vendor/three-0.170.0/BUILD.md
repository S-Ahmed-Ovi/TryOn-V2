# three.js 0.170.0, landing-page viewer build (vendored, one ES module)

`three-viewer.mjs` is three.js r170 cut down to what the landing page's 3D viewer uses (WebGLRenderer, scene, camera,
lights, PMREM + RoomEnvironment, GLTFLoader, OrbitControls), bundled and minified by esbuild. No other library, no CDN.
Loaded only by `static/saas/landing-viewer.js`, with `import()`, when the demo section comes within 300 px of the screen
and the browser has WebGL. Size: 582 KB, **147 KB gzipped** (budget 180 KB).

How it was built (on a developer machine, never on the server):

```bash
mkdir build3d && cd build3d && npm init -y
npm install three@0.170.0 esbuild@0.24.0
# viewer-entry.js = viewer-entry.js.txt next to this file (the exact list of exports)
npx esbuild viewer-entry.js --bundle --format=esm --minify --target=es2020 --legal-comments=eof --outfile=three-viewer.mjs
sha256sum three-viewer.mjs
```

SHA-256 of the file in this folder: `46d253f5f62d4b057962e0592029d00ed6bc159f716b7ad9ce00cd1884b2b46a`. License: MIT (`LICENSE`).
To update: build into a NEW folder `three-<version>` and change the path in `static/saas/landing-viewer.js`.
