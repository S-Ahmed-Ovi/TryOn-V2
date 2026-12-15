// TypeScript declarations for the TryOn JavaScript SDK 2.x (window.TryOn). Copy into your project if you use TypeScript.
// Contract: docs/integration/PUBLIC_SDK_SPEC.md. Stable for every 2.x release (members may be added, none removed).

export type TryOnCategory = "sunglasses" | "headwear" | "earrings" | "clothing";

export type TryOnErrorCode =
  | "invalid_key" | "origin_not_allowed" | "rate_limited" | "not_initialized" | "invalid_product_id"
  | "not_found" | "inactive" | "unpublished" | "no_model" | "tracker_unavailable" | "product_unavailable"
  | "analysis_failed" | "network_error" | "timeout" | "server_error" | "request_failed" | "widget_error"
  | "closed" | "not_open";

export interface TryOnError extends Error { name: "TryOnError"; code: TryOnErrorCode; status?: number; }

export interface Availability {
  available: boolean;
  category?: TryOnCategory;
  name?: string;
  reason?: "not_found" | "inactive" | "unpublished" | "no_model" | "tracker_unavailable";
  message?: string;
}

export interface OpenOptions { productId: string; opener?: HTMLElement; }
export interface OpenResult { productId: string; sessionId: string; category: TryOnCategory; }

export interface TryOnEventMap {
  ready: { version: string };
  open: { productId: string };
  loading: { productId: string; stage: "session" | "widget" | "analyzing" | "camera" | string };
  loaded: OpenResult;
  productChange: { productId: string; category: TryOnCategory };
  tracking: { state: "starting" | "tracking" | "no_face" | "unusable" | "error" | string };
  snapshot: { productId: string };
  navigate: { productId: string };
  cameraError: { code: "camera_denied" | "camera_unavailable"; message: string };
  error: { code: TryOnErrorCode; message: string; productId?: string };
  close: { productId: string; sessionId?: string };
}

export interface InitOptions { publicKey: string; baseUrl?: string; autoBind?: boolean; }

export interface TryOnSDK {
  readonly version: string;            // e.g. "2.0.0"
  readonly protocol: number;           // widget postMessage protocol (2)
  readonly ready: Promise<{ version: string; categories: Array<{ key: TryOnCategory; label: string; available: boolean; quality: string }> }>;
  init(options: InitOptions): Promise<unknown>;
  open(options: OpenOptions | string): Promise<OpenResult>;
  close(): void;
  switchProduct(productId: string): Promise<{ productId: string; category: TryOnCategory }>;
  isAvailable(productId: string): Promise<Availability>;
  isAvailable(productIds: string[]): Promise<Record<string, Availability>>;
  on<K extends keyof TryOnEventMap>(event: K, handler: (detail: TryOnEventMap[K]) => void): TryOnSDK;
  off<K extends keyof TryOnEventMap>(event: K, handler: (detail: TryOnEventMap[K]) => void): TryOnSDK;
  isOpen(): boolean;
  refresh(): Promise<Record<string, Availability>>;
  destroy(): void;
}

declare global {
  interface Window { TryOn: TryOnSDK; }
  interface WindowEventMap {
    "tryon:ready": CustomEvent<TryOnEventMap["ready"]>;
    "tryon:open": CustomEvent<TryOnEventMap["open"]>;
    "tryon:loading": CustomEvent<TryOnEventMap["loading"]>;
    "tryon:loaded": CustomEvent<TryOnEventMap["loaded"]>;
    "tryon:productChange": CustomEvent<TryOnEventMap["productChange"]>;
    "tryon:tracking": CustomEvent<TryOnEventMap["tracking"]>;
    "tryon:snapshot": CustomEvent<TryOnEventMap["snapshot"]>;
    "tryon:navigate": CustomEvent<TryOnEventMap["navigate"]>;
    "tryon:cameraError": CustomEvent<TryOnEventMap["cameraError"]>;
    "tryon:error": CustomEvent<TryOnEventMap["error"]>;
    "tryon:close": CustomEvent<TryOnEventMap["close"]>;
  }
}
