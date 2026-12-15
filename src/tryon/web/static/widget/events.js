// Widget events, batched (TryOn 3.1). One request every few seconds instead of one per event; when the window closes
// or the tab is hidden the rest goes with navigator.sendBeacon (it survives the page closing). The server answers
// at once and writes the events in the background. Analytics only: if a batch is lost nothing breaks.
export class EventBuffer {
  constructor({ url, token, every = 4000, max = 20, send = null } = {}) {
    this.url = url; this.token = token; this.every = every; this.max = max;
    this.queue = []; this.timer = null;
    this.send = send || ((body, beacon) => {
      const json = JSON.stringify(body);
      if (beacon && navigator.sendBeacon && navigator.sendBeacon(this.url, new Blob([json], { type: "application/json" }))) return Promise.resolve();
      return fetch(this.url, { method: "POST", keepalive: true, headers: { "Content-Type": "application/json" }, body: json }).catch(() => {});
    });
  }

  push(type, sku, detail) {
    this.queue.push({ type, sku: sku || "", ...(detail ? { detail: String(detail).slice(0, 200) } : {}) });
    if (this.queue.length >= this.max) this.flush();
    else if (!this.timer) this.timer = setTimeout(() => this.flush(), this.every);
  }

  /** Send what is queued (beacon: the page is going away). At most 50 per request (the server's limit). */
  flush(beacon = false) {
    clearTimeout(this.timer); this.timer = null;
    const sends = [];
    while (this.queue.length) {
      const events = this.queue.splice(0, 50);
      sends.push(this.send({ s: this.token, events }, beacon));
    }
    return Promise.all(sends);
  }
}
