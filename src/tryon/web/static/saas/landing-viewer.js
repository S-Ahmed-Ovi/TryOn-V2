// Landing page, demo mode A: a real 3D viewer (WebGL, three.js) for every demo product.
// Loaded with import() only when the demo section is near and WebGL exists. Renders on demand (only while something moves),
// stops when off screen or when the tab is hidden, caps the pixel ratio at 2, frees GPU memory when the product changes,
// and works with the keyboard (arrows turn, + / - zoom, 0 resets).
const THREE_URL = "/static/vendor/three-0.170.0/three-viewer.mjs";

export function webglAvailable() {
  try {
    const c = document.createElement("canvas");
    return !!(window.WebGLRenderingContext && (c.getContext("webgl2") || c.getContext("webgl")));
  } catch { return false; }
}

export async function createViewer(host, { onProgress = () => {}, onError = () => {} } = {}) {
  const T = await import(THREE_URL);
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const canvas = document.createElement("canvas");
  canvas.className = "viewer-canvas";
  canvas.tabIndex = 0;
  canvas.setAttribute("role", "img");
  canvas.setAttribute("aria-label", "3D product. Drag or use the arrow keys to turn it, + and - to zoom, 0 to reset.");
  host.prepend(canvas);

  const renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = T.SRGBColorSpace;
  renderer.toneMapping = T.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  const scene = new T.Scene();
  const pmrem = new T.PMREMGenerator(renderer);
  const envRT = pmrem.fromScene(new T.RoomEnvironment(), 0.04);
  scene.environment = envRT.texture;
  pmrem.dispose();
  scene.add(new T.HemisphereLight(0xffffff, 0xc9d2c6, 0.6));
  const key = new T.DirectionalLight(0xffffff, 1.4);
  key.position.set(0.6, 1, 0.8);
  scene.add(key);
  const camera = new T.PerspectiveCamera(32, 1, 0.001, 100);
  const controls = new T.OrbitControls(camera, canvas);
  controls.enableDamping = true;                      // inertia
  controls.dampingFactor = 0.08;
  controls.screenSpacePanning = true;
  controls.autoRotate = !reduce;                      // slow turn until the first touch
  controls.autoRotateSpeed = 1.2;
  const loader = new T.GLTFLoader();
  let current = null, home = null, visible = false, raf = 0, interacted = false, loadSeq = 0;

  function size() {
    const w = host.clientWidth || 600, h = host.clientHeight || 450;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    request();
  }
  function frame() {
    raf = 0;
    if (!visible) return;
    const moving = controls.update();                 // true while damping or auto-rotating
    renderer.render(scene, camera);
    if (moving || controls.autoRotate) request();
  }
  function request() { if (!raf && visible) raf = requestAnimationFrame(frame); }
  controls.addEventListener("change", request);
  const stopAuto = () => { if (!interacted) { interacted = true; controls.autoRotate = false; } };
  controls.addEventListener("start", stopAuto);

  function dispose(obj) {
    obj.traverse((o) => {
      if (o.geometry) o.geometry.dispose();
      const mats = o.material ? (Array.isArray(o.material) ? o.material : [o.material]) : [];
      for (const m of mats) {
        for (const v of Object.values(m)) if (v && v.isTexture) v.dispose();
        m.dispose();
      }
    });
  }

  async function show(url) {
    const my = ++loadSeq;
    onProgress(0);
    let gltf;
    try {
      gltf = await new Promise((res, rej) => loader.load(url, res, (e) => { if (e.total) onProgress(e.loaded / e.total); }, rej));
    } catch (err) { if (my === loadSeq) onError(err); return; }
    if (my !== loadSeq) { dispose(gltf.scene); return; }
    if (current) { scene.remove(current); dispose(current); }
    current = new T.Group();
    current.add(gltf.scene);
    const box = new T.Box3().setFromObject(gltf.scene);
    const c = box.getCenter(new T.Vector3()), s = box.getSize(new T.Vector3());
    gltf.scene.position.sub(c);                       // centre the product
    scene.add(current);
    const radius = s.length() / 2;                    // bounding sphere, so it fits at any angle
    const vfov = T.MathUtils.degToRad(camera.fov);
    const hfov = 2 * Math.atan(Math.tan(vfov / 2) * camera.aspect);
    const dist = radius / Math.sin(Math.min(vfov, hfov) / 2) * 1.02;
    camera.near = dist / 100; camera.far = dist * 100; camera.updateProjectionMatrix();
    home = { pos: new T.Vector3(dist * 0.55, dist * 0.22, dist * 0.8) };
    controls.minDistance = dist * 0.35; controls.maxDistance = dist * 3;
    reset();
    onProgress(1);
  }

  function reset() {
    if (!home) return;
    camera.position.copy(home.pos);
    controls.target.set(0, 0, 0);
    controls.update();
    request();
  }

  // keyboard: arrows turn the camera around the product, + / - zoom, 0 or Home resets
  canvas.addEventListener("keydown", (e) => {
    const off = camera.position.clone().sub(controls.target);
    const sph = { r: off.length(), theta: Math.atan2(off.x, off.z), phi: Math.acos(Math.max(-1, Math.min(1, off.y / off.length()))) };
    const step = Math.PI / 12;
    if (e.key === "ArrowLeft") sph.theta -= step; else if (e.key === "ArrowRight") sph.theta += step;
    else if (e.key === "ArrowUp") sph.phi = Math.max(0.15, sph.phi - step); else if (e.key === "ArrowDown") sph.phi = Math.min(Math.PI - 0.15, sph.phi + step);
    else if (e.key === "+" || e.key === "=") sph.r = Math.max(controls.minDistance, sph.r * 0.85);
    else if (e.key === "-") sph.r = Math.min(controls.maxDistance, sph.r / 0.85);
    else if (e.key === "0" || e.key === "Home") { stopAuto(); reset(); e.preventDefault(); return; }
    else return;
    e.preventDefault();
    stopAuto();
    camera.position.set(Math.sin(sph.phi) * Math.sin(sph.theta) * sph.r, Math.cos(sph.phi) * sph.r, Math.sin(sph.phi) * Math.cos(sph.theta) * sph.r).add(controls.target);
    controls.update();
    request();
  });

  // only render while on screen and while the tab is visible
  const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting && document.visibilityState === "visible"; if (visible) request(); }, { threshold: 0.01 });
  io.observe(host);
  document.addEventListener("visibilitychange", () => { visible = document.visibilityState === "visible" && host.getBoundingClientRect().bottom > 0; if (visible) request(); });
  new ResizeObserver(size).observe(host);
  visible = true;
  size();

  return {
    show, reset, canvas,
    setEnabled(on) { controls.enabled = on; canvas.style.touchAction = on ? "none" : "pan-y"; },
    destroy() {
      loadSeq++; io.disconnect(); cancelAnimationFrame(raf);
      if (current) dispose(current);
      envRT.dispose(); controls.dispose(); renderer.dispose(); canvas.remove();
    },
  };
}
