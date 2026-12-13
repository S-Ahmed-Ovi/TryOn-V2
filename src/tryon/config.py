"""All settings in one place. Values come from environment variables or a `.env` file in the project root."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = PACKAGE_DIR / "assets"
WEB_DIR = PACKAGE_DIR / "web"
RESOURCES_DIR = PACKAGE_DIR / "resources"
FACE_MODEL_PATH = ASSETS_DIR / "models" / "face_landmarker.task"


def _find_home() -> Path:
    """Project root: TRYON_HOME, else the source checkout, else the current folder."""
    if os.environ.get("TRYON_HOME"):
        return Path(os.environ["TRYON_HOME"]).expanduser().resolve()
    checkout = PACKAGE_DIR.parent.parent
    if (checkout / "data").is_dir():
        return checkout
    return Path.cwd()


def _load_dotenv(home: Path) -> None:
    """Tiny .env reader (KEY=VALUE per line). Real environment variables always win."""
    env_file = home / ".env"
    if not env_file.is_file():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def _path(home: Path, value: str) -> Path:
    p = Path(value).expanduser()
    return p if p.is_absolute() else home / p


@dataclass(frozen=True)
class Settings:
    home: Path
    data_dir: Path
    demo_dir: Path              # the platform's demo 3D models (one set per category) and their manifest.json
    host: str
    port: int
    site_name: str
    max_upload_bytes: int
    max_live_sessions: int = 4          # people using the live 3D camera at the same time (each one is a CPU-heavy video stream)
    # ── SaaS layer (multi-tenant platform) ──
    database_url: str = ""              # postgresql+psycopg://user:pass@localhost:5432/tryon_db  (empty: SaaS features are off)
    secret_key: str = "dev-only-change-me"          # signs dashboard and widget tokens
    storage_dir: Path = Path("storage")             # tenant 3D assets live here (local disk; swap LocalStorage for R2 later)
    public_url: str = "http://localhost:8000"       # how browsers reach this server (used in the integration snippet)
    widget_session_minutes: int = 20
    dashboard_session_hours: int = 12
    max_glb_mb: int = 25
    demo_library_automatch: bool = True             # sync links products to the bundled demo GLBs when the SKU matches
    trust_proxy: bool = False                       # read the client IP from X-Forwarded-For (only behind your own proxy)
    max_asset_upload_mb: int = 60                   # a .zip / .gltf upload before packing (the packed .glb is limited by max_glb_mb)
    pose_model: str = ""                            # path of a pose_landmarker_*.task; empty = look in assets/models
    # ── production ──
    env: str = "development"                        # development | production (production refuses unsafe settings)
    log_format: str = "text"                        # text | json
    # ── AI recommendations (a merchant opts in; the AI-written explanations are billed) ──
    ai_provider: str = "none"                       # none | claude | openai | gemini
    ai_api_key: str = ""
    ai_model: str = ""                              # empty: the provider's default (see tryon.ai.providers)
    ai_timeout: float = 12.0
    # ── billing ──
    billing_currency: str = "BDT"
    ai_price_per_1000: float = 300.0                # what a merchant pays per 1,000 AI recommendation requests
    ai_free_per_month: int = 500                    # included free each month
    ai_default_monthly_cap: int = 20000             # requests per month before AI pauses (a merchant can change it)
    payment_provider: str = "manual"                # manual | bkash | sslcommerz | stripe
    bkash_base_url: str = "https://tokenized.sandbox.bka.sh/v1.2.0-beta"
    bkash_app_key: str = ""
    bkash_app_secret: str = ""
    bkash_username: str = ""
    bkash_password: str = ""
    sslcommerz_store_id: str = ""
    sslcommerz_store_password: str = ""
    sslcommerz_sandbox: bool = True
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    # ── email (password reset, verification); empty host = links are shown to platform admins instead ──
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_tls: bool = True
    # ── legal pages ──
    operator_name: str = ""
    contact_email: str = ""
    contact_address: str = ""
    data_retention_days: int = 395                  # 3.0 setting; since 3.1 only used when TRYON_RAW_EVENT_DAYS is not set
    # ── 3.1: scale ──
    raw_event_days: int = 90                        # raw events / sessions kept this long (dashboards read the daily rollups)
    rollup_days: int = 730                          # daily rollups kept this long
    report_timezone: str = "UTC"                    # where a reporting "day" starts and ends (e.g. Asia/Dhaka)
    event_queue_max: int = 10000                    # events waiting for the background writer; when full the oldest are dropped
    live_store_share_pct: int = 50                  # no store may hold more than this share of the live-camera slots (min. 1)
    live_wait_seconds: int = 20                     # a shopper waits this long for a free live-camera slot before "busy"
    browser_tracking: str = "off"                   # off | on: track the live camera in the shopper's browser (per store override)
    db_pool_size: int = 15
    db_max_overflow: int = 10
    db_statement_timeout_ms: int = 5000             # a web request's SQL statement is cancelled after this (maintenance: none)
    threads: int = 40                               # worker threads for blocking work (database, photos, live frames)
    gzip: bool = True                               # compress JSON/text in the app (turn off when nginx compresses)
    x_accel: bool = False                           # nginx serves the 3D model files (X-Accel-Redirect to /_tryon_storage/)
    store_rps: int = 60                             # per-store request budget (SDK + widget), requests per second, burst 5x
    tracking_url: str = ""                          # the tracking process, for the admin console (e.g. http://127.0.0.1:8001)

    @property
    def production(self) -> bool:
        return self.env == "production"

    def problems(self) -> list[str]:
        """Settings that are unsafe for production. Empty when everything is fine."""
        out = []
        if self.secret_key in WEAK_SECRETS or len(self.secret_key) < 32:
            out.append("TRYON_SECRET_KEY is missing, an example value or shorter than 32 characters. "
                       "Generate one: python -c \"import secrets; print(secrets.token_urlsafe(48))\"")
        if not self.database_url:
            out.append("TRYON_DATABASE_URL is not set.")
        if not self.public_url.startswith("https://"):
            out.append("TRYON_PUBLIC_URL must be an https:// address (the camera only works over HTTPS).")
        if self.ai_provider not in AI_PROVIDERS:
            out.append(f"TRYON_AI_PROVIDER must be one of: {', '.join(AI_PROVIDERS)}.")
        elif self.ai_provider != "none" and not self.ai_api_key:
            out.append("TRYON_AI_PROVIDER is set but TRYON_AI_API_KEY is empty.")
        if self.payment_provider not in PAYMENT_PROVIDERS:
            out.append(f"TRYON_PAYMENT_PROVIDER must be one of: {', '.join(PAYMENT_PROVIDERS)}.")
        try:
            from tryon.saas.timezones import zone
            zone(self.report_timezone)
        except Exception:  # noqa: BLE001 - unknown zone name or no tz database
            out.append(f"TRYON_REPORT_TIMEZONE '{self.report_timezone}' is not a known time zone (e.g. UTC, Asia/Dhaka).")
        if not (self.operator_name and self.contact_email):
            out.append("TRYON_OPERATOR_NAME and TRYON_CONTACT_EMAIL are required (they appear in the privacy policy and terms).")
        return out


WEAK_SECRETS = {"", "dev-only-change-me", "change-me-to-a-long-random-string", "changeme", "secret"}
AI_PROVIDERS = ("none", "claude", "openai", "gemini")
PAYMENT_PROVIDERS = ("manual", "bkash", "sslcommerz", "stripe")


class ConfigError(RuntimeError):
    """Production start-up refused because of unsafe settings."""


def _bool(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def check_production(settings: "Settings") -> None:
    """Raise ConfigError listing every problem when TRYON_ENV=production and a setting is unsafe."""
    if settings.production:
        problems = settings.problems()
        if problems:
            raise ConfigError("TryOn will not start in production with these settings:\n  - " + "\n  - ".join(problems))


def load_settings() -> Settings:
    home = _find_home()
    _load_dotenv(home)
    data_dir = home / "data"
    return Settings(
        home=home,
        data_dir=data_dir,
        demo_dir=data_dir / "demo_models",
        host=os.environ.get("TRYON_HOST", "127.0.0.1"),
        port=int(os.environ.get("TRYON_PORT", "8000")),
        site_name=os.environ.get("TRYON_SITE_NAME", "TryOn"),
        max_upload_bytes=int(float(os.environ.get("TRYON_MAX_UPLOAD_MB", "12")) * 1024 * 1024),
        max_live_sessions=max(1, int(os.environ.get("TRYON_MAX_LIVE", "4"))),
        database_url=os.environ.get("TRYON_DATABASE_URL", "").strip(),
        secret_key=os.environ.get("TRYON_SECRET_KEY", "dev-only-change-me").strip(),
        storage_dir=_path(home, os.environ.get("TRYON_STORAGE_DIR", "storage")),
        public_url=os.environ.get("TRYON_PUBLIC_URL", "http://localhost:8000").rstrip("/"),
        widget_session_minutes=int(os.environ.get("TRYON_WIDGET_SESSION_MINUTES", "20")),
        dashboard_session_hours=int(os.environ.get("TRYON_DASHBOARD_SESSION_HOURS", "12")),
        max_glb_mb=int(os.environ.get("TRYON_MAX_GLB_MB", "25")),
        demo_library_automatch=os.environ.get("TRYON_DEMO_LIBRARY_AUTOMATCH", "true").lower() not in ("0", "false", "no"),
        trust_proxy=os.environ.get("TRYON_TRUST_PROXY", "false").lower() in ("1", "true", "yes"),
        max_asset_upload_mb=int(os.environ.get("TRYON_MAX_ASSET_UPLOAD_MB", "60")),
        pose_model=os.environ.get("TRYON_POSE_MODEL", "").strip(),
        env=os.environ.get("TRYON_ENV", "development").strip().lower(),
        log_format=os.environ.get("TRYON_LOG_FORMAT", "text").strip().lower(),
        ai_provider=os.environ.get("TRYON_AI_PROVIDER", "none").strip().lower() or "none",
        ai_api_key=os.environ.get("TRYON_AI_API_KEY", "").strip(),
        ai_model=os.environ.get("TRYON_AI_MODEL", "").strip(),
        ai_timeout=float(os.environ.get("TRYON_AI_TIMEOUT", "12")),
        billing_currency=os.environ.get("TRYON_BILLING_CURRENCY", "BDT").strip().upper(),
        ai_price_per_1000=float(os.environ.get("TRYON_AI_PRICE_PER_1000", "300")),
        ai_free_per_month=int(os.environ.get("TRYON_AI_FREE_PER_MONTH", "500")),
        ai_default_monthly_cap=int(os.environ.get("TRYON_AI_DEFAULT_MONTHLY_CAP", "20000")),
        payment_provider=os.environ.get("TRYON_PAYMENT_PROVIDER", "manual").strip().lower() or "manual",
        bkash_base_url=os.environ.get("TRYON_BKASH_BASE_URL", "https://tokenized.sandbox.bka.sh/v1.2.0-beta").rstrip("/"),
        bkash_app_key=os.environ.get("TRYON_BKASH_APP_KEY", ""),
        bkash_app_secret=os.environ.get("TRYON_BKASH_APP_SECRET", ""),
        bkash_username=os.environ.get("TRYON_BKASH_USERNAME", ""),
        bkash_password=os.environ.get("TRYON_BKASH_PASSWORD", ""),
        sslcommerz_store_id=os.environ.get("TRYON_SSLCOMMERZ_STORE_ID", ""),
        sslcommerz_store_password=os.environ.get("TRYON_SSLCOMMERZ_STORE_PASSWORD", ""),
        sslcommerz_sandbox=_bool("TRYON_SSLCOMMERZ_SANDBOX", "true"),
        stripe_secret_key=os.environ.get("TRYON_STRIPE_SECRET_KEY", ""),
        stripe_webhook_secret=os.environ.get("TRYON_STRIPE_WEBHOOK_SECRET", ""),
        smtp_host=os.environ.get("TRYON_SMTP_HOST", "").strip(),
        smtp_port=int(os.environ.get("TRYON_SMTP_PORT", "587")),
        smtp_user=os.environ.get("TRYON_SMTP_USER", ""),
        smtp_password=os.environ.get("TRYON_SMTP_PASSWORD", ""),
        smtp_from=os.environ.get("TRYON_SMTP_FROM", ""),
        smtp_tls=_bool("TRYON_SMTP_TLS", "true"),
        operator_name=os.environ.get("TRYON_OPERATOR_NAME", "").strip(),
        contact_email=os.environ.get("TRYON_CONTACT_EMAIL", "").strip(),
        contact_address=os.environ.get("TRYON_CONTACT_ADDRESS", "").strip(),
        data_retention_days=int(os.environ.get("TRYON_DATA_RETENTION_DAYS", "395")),
        raw_event_days=max(7, int(os.environ.get("TRYON_RAW_EVENT_DAYS") or os.environ.get("TRYON_DATA_RETENTION_DAYS") or "90")),
        rollup_days=max(31, int(os.environ.get("TRYON_ROLLUP_DAYS", "730"))),
        report_timezone=os.environ.get("TRYON_REPORT_TIMEZONE", "UTC").strip() or "UTC",
        event_queue_max=max(100, int(os.environ.get("TRYON_EVENT_QUEUE", "10000"))),
        live_store_share_pct=min(100, max(1, int(os.environ.get("TRYON_LIVE_STORE_SHARE", "50")))),
        live_wait_seconds=min(120, max(0, int(os.environ.get("TRYON_LIVE_WAIT_SECONDS", "20")))),
        browser_tracking="on" if _bool("TRYON_BROWSER_TRACKING", "false") else "off",
        db_pool_size=max(1, int(os.environ.get("TRYON_DB_POOL", "15"))),
        db_max_overflow=max(0, int(os.environ.get("TRYON_DB_OVERFLOW", "10"))),
        db_statement_timeout_ms=max(0, int(os.environ.get("TRYON_DB_STATEMENT_TIMEOUT_MS", "5000"))),
        threads=max(4, int(os.environ.get("TRYON_THREADS", "40"))),
        gzip=_bool("TRYON_GZIP", "true"),
        x_accel=_bool("TRYON_X_ACCEL", "false"),
        store_rps=max(1, int(os.environ.get("TRYON_STORE_RPS", "60"))),
        tracking_url=os.environ.get("TRYON_TRACKING_URL", "").strip().rstrip("/"),
    )
