// The interface every category adapter implements, and the pieces they share.
//
//   const a = createAdapter("headwear", { loadModel });          // engine.js
//   await a.load({ main: url }, trackingConfig);                 // models + configuration
//   a.setAdjust({ size, lift, shift });                          // the shopper's sliders (optional)
//   const frame = a.render(tracking, width, height, { mirrored, ss, exposure, now });
//        -> { status: "ok" | "no_target" | "unusable", layers: [{ x, y, w, h, data }], erase: [capsules], message? }
//   a.reset(); a.dispose();
//
// `tracking` is exactly what the server's tracker sends for one frame (face: { pose: {...} }, body: { body: {...} }).
// Adapters never touch the DOM, the camera or the network, so the same code runs in the widget, in the dashboard
// preview and in Node tests. Camera access, transport and drawing to a canvas live in live.js / compose.js.

export class AdapterError extends Error {}

export class BaseAdapter {
  static id = "base";
  static tracker = "face";

  constructor({ loadModel } = {}) {
    if (!loadModel) throw new AdapterError("An adapter needs a loadModel(url) function.");
    this.loadModel = loadModel;
    this.config = null;
    this.adjust = { size: 1, lift: 0, shift: 0 };
    this.sources = {};
    this.ready = false;
  }

  get id() { return this.constructor.id; }
  get tracker() { return this.constructor.tracker; }

  /** assets: { slot: url }. config: the product's tracking configuration (tryon.tracking/1). */
  async load(assets, config) {
    if (!config || config.category !== this.id && !(this.id === "sunglasses" && !config.category)) {
      throw new AdapterError(`This configuration is for '${config && config.category}', not '${this.id}'.`);
    }
    const entries = Object.entries(assets || {}).filter(([, url]) => !!url);
    if (!entries.length) throw new AdapterError("This product has no 3D model.");
    const loaded = await Promise.all(entries.map(async ([slot, url]) => [slot, await this.loadModel(url)]));
    this.sources = Object.fromEntries(loaded);
    this.setConfig(config);
    this.ready = true;
  }

  setConfig(config) { this.config = config; this.bake(); }
  bake() {}
  setAdjust(adjust) { this.adjust = { ...this.adjust, ...adjust }; }
  reset() {}
  dispose() { this.sources = {}; this.ready = false; }

  render() { throw new AdapterError("render() is not implemented"); }
}

export const nothing = (status, message) => ({ status, layers: [], erase: [], message });
