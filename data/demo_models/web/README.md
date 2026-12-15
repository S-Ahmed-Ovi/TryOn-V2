# Lighter copies of the demo models, for the landing page's 3D viewer only

Made from the files one folder up with glTF-Transform 4.1.1; the originals are unchanged and remain what TryOn's try-on
engine uses.

```bash
npx gltf-transform weld     ../CAP-DEMO-01.glb  w.glb
npx gltf-transform simplify w.glb s.glb --ratio 0.38 --error 0.0005    # CAP-DEMO-01, TOP-DEMO-02: 0.38; DRS, SUN-01, SUN-02: 0.5; others: no simplify
npx gltf-transform quantize s.glb CAP-DEMO-01.glb                      # KHR_mesh_quantization
```

They use `KHR_mesh_quantization`, which three.js reads natively but TryOn's own glTF reader (static/js/soft3d/glb.js) does
not; so never use these copies for try-on, only in the viewer. Every file is under 400 KB (the largest, the cap, 327 KB).
