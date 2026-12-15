"""Simulated shoppers against a running TryOn (no heavy dependencies: asyncio + httpx + websockets, which TryOn already
installs). Each virtual shopper loops through what the SDK and widget do: config, resolve, open a session, bootstrap,
download the 3D model, send a batch of events. Separately, N live cameras stream a portrait to the tracking WebSocket at
15 frames/s. Prints p50/p95/p99 and errors per step.

    python tools/loadtest/shoppers.py --api http://127.0.0.1:8000 --keys keys.txt --origin http://localhost:3000 \
        --shoppers 50 --live 4 --seconds 60 --photo portrait.jpg [--ws ws://127.0.0.1:8001]

keys.txt: one line per store: <public key> <product id>[,<product id>...]   (tools/loadtest/seed_stores.py writes it)
Never point it at production without warning your merchants: it opens real (anonymous) try-on sessions.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import time
from collections import defaultdict
from pathlib import Path

import httpx

LAT: dict[str, list[float]] = defaultdict(list)
ERR: dict[str, int] = defaultdict(int)
STATUS: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))


async def timed(name: str, coro):
    t0 = time.perf_counter()
    try:
        r = await coro
    except Exception:  # noqa: BLE001 - connection errors count as errors
        ERR[name] += 1
        LAT[name].append((time.perf_counter() - t0) * 1000)
        return None
    LAT[name].append((time.perf_counter() - t0) * 1000)
    STATUS[name][r.status_code] += 1
    if r.status_code >= 500 or r.status_code in (0,):
        ERR[name] += 1
    return r


async def arrivals(client, stores, origin, stop, rate, single_events):
    """Open loop: new shoppers arrive at `rate` per second on average (Poisson), each does one try-on, however slow the
    server is - the way real traffic behaves (a closed loop slows down with the server and hides queueing)."""
    running = set()
    while time.monotonic() < stop:
        task = asyncio.create_task(shopper(client, stores, origin, 0, 0, single_events, once=True))
        running.add(task)
        task.add_done_callback(running.discard)
        await asyncio.sleep(random.expovariate(rate))
    await asyncio.gather(*running, return_exceptions=True)


async def shopper(client: httpx.AsyncClient, stores, origin: str, stop: float, think: float, single_events: bool = False,
                  once: bool = False):
    while once or time.monotonic() < stop:
        key, products = random.choice(stores)
        pid = random.choice(products)
        # every simulated shopper comes from its own address (honoured only with TRYON_TRUST_PROXY=true: TEST servers only),
        # as real shoppers do; otherwise the per-visitor limits would throttle the load generator instead of TryOn
        ip = f"10.{random.randint(0, 255)}.{random.randint(0, 255)}.{random.randint(1, 254)}"
        h = {"Origin": origin, "X-TryOn-Key": key, "X-Forwarded-For": ip}
        await timed("sdk config", client.get("/api/v1/public/config", headers=h))
        await timed("sdk resolve", client.post("/api/v1/public/products/resolve", headers=h, json={"product_ids": products}))
        r = await timed("sdk open session", client.post("/api/v1/public/sessions", headers=h, json={"product_id": pid, "sdk_version": "2.1.0"}))
        if r is None or r.status_code != 200:
            if once:
                return
            await asyncio.sleep(think)
            continue
        tok = r.json()["token"]
        wh = {"Authorization": f"Bearer {tok}", "X-Forwarded-For": ip}
        b = await timed("widget bootstrap", client.get("/api/v1/widget/bootstrap", headers=wh))
        if b is not None and b.status_code == 200:
            url = b.json()["products"][0]["model_url"]
            await timed("model download", client.get(url, headers={"X-Forwarded-For": ip}))
        ev = [{"type": t, "sku": pid} for t in ("mode_photo", "product_switched", "product_switched", "snapshot_saved", "widget_closed")]
        if single_events:                                  # TryOn 3.0: one request per event
            for e in ev:
                await timed("widget event (single)", client.post("/api/v1/widget/event", headers=wh, json=e))
        else:
            await timed("widget events batch", client.post("/api/v1/widget/events", headers={"X-Forwarded-For": ip}, json={"s": tok, "events": ev}))
        if once:
            return
        await asyncio.sleep(think)


async def live_camera(api: str, ws_base: str, store, origin: str, frame: bytes, stop: float):
    import websockets
    key, products = store
    async with httpx.AsyncClient(base_url=api, timeout=30) as c:
        r = await c.post("/api/v1/public/sessions", headers={"Origin": origin, "X-TryOn-Key": key, "X-Forwarded-For": "10.99.0.1"},
                         json={"product_id": products[0]})
        tok = r.json()["token"]
    seq = 0
    async with websockets.connect(f"{ws_base}/api/v1/widget/track?s={tok}&wait=1", max_size=4_000_000) as ws:
        while True:
            msg = json.loads(await ws.recv())
            if msg.get("ready") or msg.get("error"):
                break
        if msg.get("error"):
            ERR["live frame"] += 1
            return
        while time.monotonic() < stop:
            t0 = time.perf_counter()
            seq += 1
            await ws.send(seq.to_bytes(4, "big") + frame)
            await ws.recv()
            LAT["live frame"].append((time.perf_counter() - t0) * 1000)
            await asyncio.sleep(max(0, 1 / 15 - (time.perf_counter() - t0)))


def pct(v, q):
    v = sorted(v)
    return v[min(len(v) - 1, int(q * len(v)))] if v else float("nan")


async def main_async(a) -> dict:
    stores = []
    for line in Path(a.keys).read_text().splitlines():
        if line.strip():
            k, p = line.split()
            stores.append((k, p.split(",")))
    frame = b""
    if a.live:
        import cv2
        img = cv2.imread(a.photo)
        h, w = img.shape[:2]
        ok, jpg = cv2.imencode(".jpg", cv2.resize(img, (320, round(320 * h / w))), [cv2.IMWRITE_JPEG_QUALITY, 72])
        frame = jpg.tobytes()
    stop = time.monotonic() + a.seconds
    limits = httpx.Limits(max_connections=a.shoppers + 10, max_keepalive_connections=a.shoppers + 10)
    async with httpx.AsyncClient(base_url=a.api, timeout=30, limits=limits) as client:
        if a.rate:
            tasks = [asyncio.create_task(arrivals(client, stores, a.origin, stop, a.rate, a.single_events))]
        else:
            tasks = [asyncio.create_task(shopper(client, stores, a.origin, stop, a.think, a.single_events)) for _ in range(a.shoppers)]
        tasks += [asyncio.create_task(live_camera(a.api, a.ws or a.api.replace("http", "ws"), stores[i % len(stores)], a.origin, frame, stop))
                  for i in range(a.live)]
        t0 = time.monotonic()
        await asyncio.gather(*tasks, return_exceptions=True)
        took = time.monotonic() - t0
    api_all = [x for k, v in LAT.items() if k != "live frame" for x in v]
    report = {"seconds": round(took, 1), "shoppers": a.shoppers, "rate": a.rate, "live_cameras": a.live, "steps": {}}
    for k in sorted(LAT):
        v = LAT[k]
        report["steps"][k] = {"n": len(v), "per_s": round(len(v) / took, 1), "p50": round(pct(v, .5), 1), "p95": round(pct(v, .95), 1),
                              "p99": round(pct(v, .99), 1), "errors": ERR[k], "status": dict(STATUS[k])}
    report["api_total"] = {"n": len(api_all), "per_s": round(len(api_all) / took, 1), "p50": round(pct(api_all, .5), 1),
                           "p95": round(pct(api_all, .95), 1), "p99": round(pct(api_all, .99), 1),
                           "errors_5xx": sum(v for k, v in ERR.items() if k != "live frame")}
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--api", required=True)
    ap.add_argument("--ws", default="")
    ap.add_argument("--keys", required=True)
    ap.add_argument("--origin", default="http://localhost:3000")
    ap.add_argument("--shoppers", type=int, default=50)
    ap.add_argument("--live", type=int, default=4)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--think", type=float, default=0.0, help="pause between a shopper's try-ons (0 = back to back)")
    ap.add_argument("--photo", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--rate", type=float, default=0.0, help="open loop: new shoppers per second (e.g. 4.6 = the capacity model's peak)")
    ap.add_argument("--single-events", action="store_true", help="3.0 style: one request per event (to measure 3.0)")
    a = ap.parse_args()
    rep = asyncio.run(main_async(a))
    w = max(len(k) for k in rep["steps"])
    load = f"{a.rate} new shoppers/s (open loop)" if a.rate else f"{rep['shoppers']} shoppers back to back"
    print(f"{rep['seconds']} s, {load}, {rep['live_cameras']} live cameras")
    print(f"{'step'.ljust(w)}       n   per_s    p50    p95    p99  errors")
    for k, s in rep["steps"].items():
        print(f"{k.ljust(w)}  {s['n']:6d}  {s['per_s']:6.1f}  {s['p50']:5.0f}  {s['p95']:5.0f}  {s['p99']:5.0f}  {s['errors']:6d}")
    t = rep["api_total"]
    print(f"{'ALL API'.ljust(w)}  {t['n']:6d}  {t['per_s']:6.1f}  {t['p50']:5.0f}  {t['p95']:5.0f}  {t['p99']:5.0f}  {t['errors_5xx']:6d}")
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
