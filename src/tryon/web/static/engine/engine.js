// TryOn rendering engine: picks the adapter for a product category. One registry, used by the widget, the dashboard
// preview and the tests. Adding a category = adding an adapter class here (and the category on the server).
import { ClothingAdapter } from "./adapters/clothing.js";
import { EarringsAdapter } from "./adapters/earrings.js";
import { HeadwearAdapter } from "./adapters/headwear.js";
import { SunglassesAdapter } from "./adapters/sunglasses.js";
import { AdapterError } from "./adapter.js";

export const ADAPTERS = {
  sunglasses: SunglassesAdapter,
  headwear: HeadwearAdapter,
  earrings: EarringsAdapter,
  clothing: ClothingAdapter,
};

export function adapterFor(id) {
  const A = ADAPTERS[id];
  if (!A) throw new AdapterError(`No renderer for '${id}'.`);
  return A;
}

export function createAdapter(id, opts) {
  return new (adapterFor(id))(opts);
}

export { AdapterError };
