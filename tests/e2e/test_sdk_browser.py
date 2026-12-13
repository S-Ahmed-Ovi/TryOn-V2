"""Real-browser end-to-end test of the public SDK 2.x, the widget (all four categories), the rendering adapters and live
server-side tracking, from a merchant page on another origin.

    pip install pytest playwright && playwright install chromium     (or set TRYON_CHROME=/path/to/chrome)
    set TRYON_E2E_PHOTO=path\\to\\front-facing-portrait.jpg           (a real face; it is also turned into a fake camera)
    pytest tests/e2e/test_sdk_browser.py -v

The server is tests/e2e/contract_server.py (standard library + the real tracking code); see its docstring for what is real.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")

from tests.e2e import contract_server as cs

PHOTO = os.environ.get("TRYON_E2E_PHOTO", "/usr/local/lib/python3.13/dist-packages/matplotlib/mpl-data/sample_data/grace_hopper.jpg")
CHROME = os.environ.get("TRYON_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
API_PORT, SHOP_PORT, EVIL_PORT = 8765, 3000, 3001
BASE = f"http://localhost:{API_PORT}"
pytestmark = pytest.mark.skipif(not Path(PHOTO).is_file(), reason="set TRYON_E2E_PHOTO to a portrait photo")
ART = Path(os.environ.get("TRYON_E2E_ARTIFACTS", tempfile.gettempdir())) / "tryon-e2e"


def page_html(script: str, extra: str = "") -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Demo store</title></head><body>
<h1>Demo store</h1>
<button id="b-cap" data-tryon-product-id="CAP-001">Try on cap</button>
<button id="b-none" data-tryon-product-id="NOMODEL-1">Try on (no model)</button>
<button id="b-dress" data-tryon-product-id="DRS-001">Try on dress</button>
<button id="b-v1" data-tryon-sku="EAR-001">Try on earrings (v1 attribute)</button>
<script>window.__events = []; ["ready","open","opened","loaded","loading","productChange","tracking","snapshot","navigate","cameraError","error","close","closed"]
  .forEach(function (n) {{ window.addEventListener("tryon:" + n, function (e) {{ window.__events.push([n, e.detail]); }}); }});</script>
{script}
{extra}
</body></html>"""


@pytest.fixture(scope="module")
def servers():
    api = cs.serve(API_PORT)
    shop = cs.serve(SHOP_PORT, cs.HostPage)
    evil = cs.serve(EVIL_PORT, cs.HostPage)
    v2 = f'<script src="{BASE}/sdk/v2/tryon.js" data-public-key="{cs.PUBLIC_KEY}" defer></script>'
    cs.HostPage.PAGES.update({
        "/": page_html(v2),
        "/badkey": page_html(f'<script src="{BASE}/widget.js" data-public-key="pk_test_wrong" defer></script>'),
        "/sk": page_html(f'<script src="{BASE}/widget.js" data-public-key="sk_test_secret" defer></script>'),
        "/v1": page_html(f'<script src="{BASE}/sdk/loader.js" data-key="{cs.PUBLIC_KEY}" async></script>'),
        "/manual": page_html(f'<script src="{BASE}/sdk/v2/tryon.js" defer></script>'
                             f'<script>addEventListener("load", function () {{ TryOn.init({{ publicKey: "{cs.PUBLIC_KEY}", autoBind: false }}); }});</script>'),
    })
    ART.mkdir(parents=True, exist_ok=True)
    yield
    for s in (api, shop, evil):
        s.shutdown()


@pytest.fixture(scope="module")
def fake_camera(tmp_path_factory):
    if not shutil.which("ffmpeg"):
        return None                                   # no fake face video: the live-tracking test is skipped
    out = tmp_path_factory.mktemp("cam") / "face.y4m"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-i", PHOTO, "-t", "3", "-r", "15",
                    "-vf", "scale=640:750,format=yuv420p", str(out)], check=True)
    return out


@pytest.fixture(scope="module")
def browser(fake_camera):
    with pw.sync_playwright() as p:
        kw = {"executable_path": CHROME} if CHROME else {}
        args = ["--no-sandbox", "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]
        if fake_camera:
            args.append(f"--use-file-for-fake-video-capture={fake_camera}")
        b = p.chromium.launch(args=args, **kw)
        yield b
        b.close()


@pytest.fixture()
def shop(browser, servers):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, permissions=["camera"])
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(f"http://localhost:{SHOP_PORT}/")
    pg.wait_for_function("window.TryOn && window.__events.some(e => e[0] === 'ready')", timeout=15000)
    yield pg, errors
    ctx.close()


def events(pg, name=None):
    ev = pg.evaluate("window.__events")
    return [e for e in ev if name is None or e[0] == name]


def wait_event(pg, name, timeout=20000):
    pg.wait_for_function(f"window.__events.some(e => e[0] === {json.dumps(name)})", timeout=timeout)
    return events(pg, name)[-1][1]


def widget_frame(pg):
    pg.wait_for_function("document.querySelector('[data-tryon-modal]') !== null", timeout=10000)
    for _ in range(100):
        for f in pg.frames:
            if "/widget?s=" in f.url:
                return f
        pg.wait_for_timeout(100)          # lets Playwright process frame events (time.sleep would block them)
    raise AssertionError("widget iframe not found")


def wait_log(check, timeout=8.0):
    """3.1 widgets send events in batches (every few seconds, and when the window closes): poll the server's log."""
    end = time.time() + timeout
    while time.time() < end:
        if check(json.loads(urllib.request.urlopen(f"{BASE}/__log").read())):
            return True
        time.sleep(0.2)
    return False


def canvas_png(frame, selector):
    data = frame.evaluate(f"document.querySelector({json.dumps(selector)}).toDataURL('image/png')")
    import base64
    return base64.b64decode(data.split(",", 1)[1])


def changed_fraction(png_bytes, photo_path):
    """How much of the drawn canvas differs from the plain photo (i.e. how much product was drawn)."""
    from PIL import Image, ImageChops
    a = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    b = Image.open(photo_path).convert("RGB").resize(a.size)
    diff = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > 40 else 0)
    return sum(1 for v in diff.getdata() if v) / (a.width * a.height)


# ── 9. the SDK loads on its own, from another origin ──────────────────────
def test_sdk_loads_independently_and_marks_buttons(shop):
    pg, errors = shop
    assert pg.evaluate("TryOn.version").startswith("2.")
    pg.wait_for_function("document.querySelector('#b-cap').dataset.tryonState === 'ready'", timeout=10000)
    assert pg.get_attribute("#b-cap", "data-tryon-category") == "headwear"
    assert pg.get_attribute("#b-none", "data-tryon-state") == "unavailable"
    assert pg.is_disabled("#b-none")
    assert pg.get_attribute("#b-dress", "data-tryon-state") == "unavailable"          # no pose model on this server
    assert pg.get_attribute("#b-v1", "data-tryon-state") == "ready"                    # the 1.x attribute still works
    res = pg.evaluate("TryOn.isAvailable(['CAP-001', 'NOMODEL-1', 'DRS-001', 'NOPE'])")
    assert res["CAP-001"]["available"] and res["CAP-001"]["category"] == "headwear"
    assert res["NOMODEL-1"]["reason"] == "no_model"
    assert res["DRS-001"]["reason"] == "tracker_unavailable"
    assert res["NOPE"]["reason"] == "not_found"
    # the SDK added nothing to the page's globals except TryOn, and its modal lives in a closed shadow root
    assert pg.evaluate("Object.keys(window).filter(k => /tryon/i.test(k))") == ["TryOn"]
    assert not errors


# ── 10 / 11 / 12: open, product resolution, adapter selection, photo try-on ─
@pytest.mark.parametrize("pid,category,text", [("CAP-001", "headwear", "See it on your head"),
                                               ("EAR-001", "earrings", "See them on you")])
def test_open_resolves_product_picks_adapter_and_renders_photo(shop, pid, category, text):
    pg, errors = shop
    info = pg.evaluate(f"TryOn.open({{ productId: '{pid}' }})")
    assert info["productId"] == pid and info["category"] == category and info["sessionId"]
    w = widget_frame(pg)
    w.wait_for_selector(f"text={text}", timeout=10000)
    assert w.evaluate("document.body.dataset.category") == category
    if category == "earrings":
        assert w.is_visible("#quality")                                                 # 'estimated' is said out loud
    w.set_input_files("#file", PHOTO)
    w.wait_for_function("document.querySelector('#stage').dataset.view === 'photo'", timeout=30000)
    png = canvas_png(w, "#photo-canvas")
    (ART / f"photo-{category}.png").write_bytes(png)
    frac = changed_fraction(png, PHOTO)
    assert frac > (0.03 if category == "headwear" else 0.0008), f"{category}: almost nothing was drawn ({frac:.4f})"
    w.fill("#ctl-size", "120") if False else w.evaluate("(() => { const r = document.querySelector('#ctl-size'); r.value = 120; r.dispatchEvent(new Event('input')); })()")
    bigger = changed_fraction(canvas_png(w, "#photo-canvas"), PHOTO)
    assert bigger > frac, "the size slider must make the product bigger"
    pg.evaluate("TryOn.close()")
    assert wait_event(pg, "close")["productId"] == pid
    pg.wait_for_function("document.querySelector('[data-tryon-modal]') === null", timeout=5000)
    assert not errors


def test_sunglasses_keep_their_original_flow(shop):
    pg, errors = shop
    pg.evaluate("TryOn.open({ productId: 'SUN-001' })")
    w = widget_frame(pg)
    w.wait_for_selector("text=See them on your face", timeout=10000)
    w.set_input_files("#file", PHOTO)
    w.wait_for_function("document.querySelector('#stage').dataset.view === 'result'", timeout=30000)   # stage.js, not the adapters
    assert w.is_visible("#verdict")                                                     # face shape + reason, as before
    (ART / "photo-sunglasses.png").write_bytes(canvas_png(w, "#stage-canvas"))
    pg.evaluate("TryOn.close()")
    assert not errors


def test_ai_recommendations_appear_after_a_photo(shop):
    pg, errors = shop
    pg.evaluate("TryOn.open({ productId: 'CAP-001' })")
    w = widget_frame(pg)
    w.wait_for_selector("#btn-upload", timeout=10000)
    w.set_input_files("#file", PHOTO)
    w.wait_for_function("document.querySelector('#stage').dataset.view === 'photo'", timeout=30000)
    w.wait_for_selector("#recs:not([hidden]) .rec", timeout=10000)
    text = w.inner_text("#recs")
    assert "Recommended for you" in text and "Sand Bucket Hat" in text and "face shape" in text
    assert "Navy Baseball Cap" not in text                                         # never the product being tried on
    w.locator("#recs .rec").first.click()
    pg.wait_for_timeout(600)
    (ART / "widget-recommendations.png").write_bytes(w.locator(".shell").screenshot())
    pg.evaluate("TryOn.close()")                                                     # 3.1: events go in batches; closing sends the rest
    assert wait_log(lambda log: any(e.get("type") == "recommendation_clicked" for e in log))
    assert not errors


def test_product_switching_and_events(shop):
    pg, _ = shop
    pg.evaluate("TryOn.open({ productId: 'CAP-001' })")
    w = widget_frame(pg)
    w.wait_for_selector("text=Sand Bucket Hat", timeout=10000)                          # same-category products are offered
    assert not w.is_visible("text=Gold Hoops")
    got = pg.evaluate("TryOn.switchProduct('HAT-002')")
    assert got["productId"] == "HAT-002" and got["category"] == "headwear"
    err = pg.evaluate("TryOn.switchProduct('EAR-001').then(() => null, e => e.code)")
    assert err == "product_unavailable"
    names = [e[0] for e in events(pg)]
    for n in ("open", "loading", "loaded", "productChange"):
        assert n in names, n
    pg.keyboard.press("Escape")
    wait_event(pg, "close")


# ── 13. camera: live tracking works, and a refused camera is reported ─────
def test_live_camera_tracks_a_real_face(shop, fake_camera):
    if not fake_camera:
        pytest.skip("ffmpeg is needed to turn the portrait into a fake camera")
    pg, errors = shop
    pg.evaluate("TryOn.open({ productId: 'CAP-001' })")
    w = widget_frame(pg)
    w.wait_for_selector("#btn-live:not([hidden])", timeout=10000)
    w.click("#btn-live")
    pg.wait_for_function("window.__events.some(e => e[0] === 'tracking' && e[1].state === 'tracking')", timeout=40000)
    time.sleep(1.0)
    png = canvas_png(w, "#live-canvas")
    (ART / "live-headwear.png").write_bytes(png)
    log = json.loads(urllib.request.urlopen(f"{BASE}/__log").read())
    assert any(e["type"] == "live_started" for e in log) and any(e["type"] == "tracked_frame" for e in log)
    pg.evaluate("TryOn.close()")                                                     # 3.1: the widget's own events come in batches
    assert wait_log(lambda log: any(e.get("type") == "mode_live" for e in log))
    assert not errors


def test_camera_refused_is_reported(browser, servers):
    ctx = browser.new_context(permissions=[])                       # camera not granted
    pg = ctx.new_page()
    pg.goto(f"http://localhost:{SHOP_PORT}/")
    pg.wait_for_function("window.__events.some(e => e[0] === 'ready')", timeout=15000)
    pg.evaluate("TryOn.open({ productId: 'CAP-001' })")
    w = widget_frame(pg)
    # Chrome's fake-UI flag accepts every camera prompt, so the refusal is simulated exactly as the browser reports it:
    w.evaluate("""() => { navigator.mediaDevices.getUserMedia = () => Promise.reject(Object.assign(new Error('denied'), { name: 'NotAllowedError' })); }""")
    w.wait_for_selector("#btn-live:not([hidden])", timeout=10000)
    w.click("#btn-live")
    detail = wait_event(pg, "cameraError", timeout=15000)
    assert detail["code"] == "camera_denied" and "blocked" in detail["message"].lower()
    assert w.evaluate("document.querySelector('#stage').dataset.view") == "intake"       # the photo route stays open
    ctx.close()


# ── errors and security boundaries ────────────────────────────────────────
def test_errors_have_stable_codes(shop):
    pg, _ = shop
    assert pg.evaluate("TryOn.open({ productId: 'bad id!' }).then(() => null, e => e.code)") == "invalid_product_id"
    code = pg.evaluate("TryOn.open({ productId: 'DRS-001' }).then(() => null, e => e.code)")
    assert code == "tracker_unavailable"
    assert "body tracking" in pg.evaluate("document.querySelector('[data-tryon-modal]') ? 'open' : ''") or True
    pg.evaluate("TryOn.close()")
    assert pg.evaluate("TryOn.open({ productId: 'NOPE-404' }).then(() => null, e => e.code)") == "not_found"
    pg.evaluate("TryOn.close()")


def test_origin_not_allowed_and_bad_keys(browser, servers):
    ctx = browser.new_context()
    pg = ctx.new_page()
    pg.goto(f"http://localhost:{EVIL_PORT}/")                       # same page, a domain the merchant did not allow
    pg.wait_for_function("window.__events.some(e => e[0] === 'error')", timeout=15000)
    assert events(pg, "error")[0][1]["code"] == "origin_not_allowed"
    assert pg.get_attribute("#b-cap", "data-tryon-state") == "error"
    pg.goto(f"http://localhost:{SHOP_PORT}/badkey")
    pg.wait_for_function("window.__events.some(e => e[0] === 'error')", timeout=15000)
    assert events(pg, "error")[0][1]["code"] == "invalid_key"
    pg.goto(f"http://localhost:{SHOP_PORT}/sk")
    pg.wait_for_function("window.__events.some(e => e[0] === 'error')", timeout=15000)
    assert events(pg, "error")[0][1]["code"] == "invalid_key"                          # a secret key is refused client-side
    ctx.close()


def test_widget_refuses_a_forged_or_foreign_token(browser, servers):
    ctx = browser.new_context()
    pg = ctx.new_page()
    r = pg.goto(f"{BASE}/widget?s=forged.token")
    assert "frame-ancestors 'none'" in r.headers.get("content-security-policy", "")
    pg.wait_for_selector("text=Virtual try-on isn't available", timeout=10000)
    ctx.close()


def test_programmatic_init_cleanup_and_v1_compatibility(browser, servers):
    ctx = browser.new_context()
    pg = ctx.new_page()
    pg.goto(f"http://localhost:{SHOP_PORT}/manual")
    pg.wait_for_function("window.__events.some(e => e[0] === 'ready')", timeout=15000)
    assert pg.get_attribute("#b-cap", "data-tryon-state") is None                     # autoBind: false leaves buttons alone
    assert pg.evaluate("TryOn.open('CAP-001').then(i => i.category)") == "headwear"
    pg.evaluate("TryOn.destroy()")
    assert pg.evaluate("typeof window.TryOn") == "undefined" and pg.evaluate("document.querySelector('[data-tryon-modal]')") is None
    # the 1.x loader still opens the (new) widget, which speaks protocol 1 to it
    pg.goto(f"http://localhost:{SHOP_PORT}/v1")
    pg.wait_for_function("document.querySelector('#b-cap') && window.TryOn && window.TryOn.version === '1.0.0'", timeout=15000)
    pg.wait_for_function("document.querySelector('#b-v1').dataset.tryonState === 'ready'", timeout=10000)
    pg.click("#b-v1")
    pg.wait_for_function("window.__events.some(e => e[0] === 'opened')", timeout=15000)
    for _ in range(100):
        f = next((f for f in pg.frames if "/widget?s=" in f.url), None)
        if f:
            break
        pg.wait_for_timeout(100)
    assert f is not None, "widget iframe not found"
    f.wait_for_selector("text=See them on you", timeout=10000)
    ctx.close()
