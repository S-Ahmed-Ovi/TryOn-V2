"""TryOn database tables (SQLAlchemy). The SQL that creates them lives in src/tryon/saas/sql/0001_initial.sql and
0002_multicategory.sql, 0003_production.sql and 0004_scale.sql (applied by Alembic); keep them in step. Every tenant-owned table has tenant_id (and PostgreSQL row-level security, see the migration)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


_now = func.now()


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    name: Mapped[str] = mapped_column(String(160), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    token_version: Mapped[int] = mapped_column(Integer, default=0)            # +1 = every dashboard login of this user ends
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    public_id: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    sells: Mapped[str] = mapped_column(String(80), default="")                # comma list of category keys chosen at sign-up
    ai_enabled: Mapped[bool] = mapped_column(Boolean, default=False)          # AI recommendations (opt-in, billed)
    ai_explanations: Mapped[bool] = mapped_column(Boolean, default=True)      # AI-written "why it suits you" lines
    ai_monthly_cap: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ai_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ai_enabled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    billing_email: Mapped[str] = mapped_column(String(255), default="")
    status_reason: Mapped[str] = mapped_column(String(255), default="")      # 0004: why the store is suspended (admins only)
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TenantMember(Base):
    __tablename__ = "tenant_members"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(20), default="owner")


class ApiKey(Base):
    __tablename__ = "api_keys"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(80), default="Default")
    public_key: Mapped[str] = mapped_column(String(80), unique=True)
    secret_prefix: Mapped[str] = mapped_column(String(16), default="")
    secret_hash: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ConnectedStore(Base):
    __tablename__ = "connected_stores"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), unique=True)
    store_name: Mapped[str] = mapped_column(String(160))
    store_url: Mapped[str] = mapped_column(String(500))
    integration_type: Mapped[str] = mapped_column(String(40), default="custom_api")
    catalog_path: Mapped[str] = mapped_column(String(300), default="/api/integration/products")
    sync_token: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    sdk_last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)


class AllowedDomain(Base):
    __tablename__ = "allowed_domains"
    __table_args__ = (UniqueConstraint("tenant_id", "domain"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    domain: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)


class Product(Base):
    """A product as synchronised from the retailer. The retailer owns name/price/images; TryOn owns `published`,
    `frame_shape` overrides and the 3D asset, which a synchronisation never touches."""
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("tenant_id", "external_product_id"), UniqueConstraint("tenant_id", "sku"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    external_product_id: Mapped[str] = mapped_column(String(120))
    sku: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="USD")
    image_url: Mapped[str] = mapped_column(String(1000), default="")
    category: Mapped[str] = mapped_column(String(80), default="")
    frame_shape: Mapped[str] = mapped_column(String(40), default="")
    status: Mapped[str] = mapped_column(String(20), default="active")      # the retailer's view: active | inactive
    published: Mapped[bool] = mapped_column(Boolean, default=True)           # TryOn's view: offered in the widget
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    category_key: Mapped[str] = mapped_column(ForeignKey("categories.key"), default="sunglasses")   # what TryOn renders it as
    source: Mapped[str] = mapped_column(String(20), default="sync")          # sync (retailer feed) | manual (dashboard) | api
    product_url: Mapped[str] = mapped_column(String(1000), default="")
    attributes: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    tryon_mode: Mapped[str] = mapped_column(String(10), default="auto")       # 0005: auto (3D first) | model | image


class Category(Base):
    """Platform-owned reference data (tryon.platform.categories holds the behaviour; this row makes it a real FK)."""
    __tablename__ = "categories"
    key: Mapped[str] = mapped_column(String(20), primary_key=True)
    label: Mapped[str] = mapped_column(String(80))
    tracker: Mapped[str] = mapped_column(String(10))
    adapter: Mapped[str] = mapped_column(String(40))
    quality: Mapped[str] = mapped_column(String(20), default="tracked")
    sort: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class ProductImage(Base):
    __tablename__ = "product_images"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(String(1000))
    alt: Mapped[str] = mapped_column(String(255), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)


class TrackingConfig(Base):
    """How the product's model(s) are placed on the tracked face/body (tryon.platform.tracking, schema tryon.tracking/1)."""
    __tablename__ = "tracking_configs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), unique=True)
    category_key: Mapped[str] = mapped_column(ForeignKey("categories.key"))
    config: Mapped[dict[str, Any]] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)


class TryOnSession(Base):
    __tablename__ = "tryon_sessions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    session_id: Mapped[str] = mapped_column(String(64), unique=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    sku: Mapped[str] = mapped_column(String(80), default="")
    category_key: Mapped[str] = mapped_column(String(20), default="")
    origin: Mapped[str] = mapped_column(String(255), default="")
    device: Mapped[str] = mapped_column(String(20), default="unknown")
    os: Mapped[str] = mapped_column(String(40), default="")
    browser: Mapped[str] = mapped_column(String(40), default="")
    sdk_version: Mapped[str] = mapped_column(String(20), default="")
    modes: Mapped[str] = mapped_column(String(40), default="")              # e.g. "photo,live"
    events_count: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    last_event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    added_to_cart: Mapped[bool] = mapped_column(Boolean, default=False)       # 0004: outcome flags for the Shoppers list
    purchased: Mapped[bool] = mapped_column(Boolean, default=False)
    live_tracking: Mapped[str] = mapped_column(String(10), default="")         # '' | server | browser


class ProductVariant(Base):
    __tablename__ = "product_variants"
    __table_args__ = (UniqueConstraint("tenant_id", "product_id", "external_variant_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    external_variant_id: Mapped[str] = mapped_column(String(120))
    color: Mapped[str] = mapped_column(String(80), default="")
    sku: Mapped[str] = mapped_column(String(80), default="")


class Asset(Base):
    __tablename__ = "assets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    asset_type: Mapped[str] = mapped_column(String(20), default="glb")
    name: Mapped[str] = mapped_column(String(255), default="")
    sku_hint: Mapped[str] = mapped_column(String(80), default="")           # used to match an unassigned model to a product on sync
    source: Mapped[str] = mapped_column(String(20), default="upload")      # upload | demo_library
    storage_path: Mapped[str] = mapped_column(String(500))
    file_url: Mapped[str] = mapped_column(String(500), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="ready")       # processing | ready | failed
    status_message: Mapped[str] = mapped_column(String(500), default="")
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    category_key: Mapped[str | None] = mapped_column(ForeignKey("categories.key"), nullable=True)
    slot: Mapped[str] = mapped_column(String(20), default="main")             # main | pair | left | right
    format: Mapped[str] = mapped_column(String(10), default="glb")            # what was uploaded: glb | gltf (stored as .glb)
    validation: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class WidgetSettings(Base):
    __tablename__ = "widget_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), unique=True)
    primary_color: Mapped[str] = mapped_column(String(9), default="#111111")
    secondary_color: Mapped[str] = mapped_column(String(9), default="#f4f1ec")
    logo_url: Mapped[str] = mapped_column(String(1000), default="")
    button_text: Mapped[str] = mapped_column(String(60), default="Try on virtually")
    language: Mapped[str] = mapped_column(String(10), default="en")
    settings_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)   # appearance: theme, radius, ...


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    session_id: Mapped[str] = mapped_column(String(64), default="")
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    sku: Mapped[str] = mapped_column(String(80), default="")
    event_type: Mapped[str] = mapped_column(String(40))
    origin: Mapped[str] = mapped_column(String(255), default="")
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    category_key: Mapped[str] = mapped_column(String(20), default="")
    device: Mapped[str] = mapped_column(String(20), default="")


class AiUsage(Base):
    __tablename__ = "ai_usage"
    __table_args__ = (UniqueConstraint("tenant_id", "period"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    period: Mapped[str] = mapped_column(String(7))
    requests: Mapped[int] = mapped_column(Integer, default=0)
    ai_calls: Mapped[int] = mapped_column(Integer, default=0)
    tokens_in: Mapped[int] = mapped_column(BigInteger, default=0)
    tokens_out: Mapped[int] = mapped_column(BigInteger, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (UniqueConstraint("tenant_id", "period"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    number: Mapped[str] = mapped_column(String(40), unique=True)
    period: Mapped[str] = mapped_column(String(7))
    currency: Mapped[str] = mapped_column(String(8), default="BDT")
    lines: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    status: Mapped[str] = mapped_column(String(20), default="open")             # open | paid | void
    provider: Mapped[str] = mapped_column(String(20), default="")
    provider_ref: Mapped[str] = mapped_column(String(160), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(20))
    provider_ref: Mapped[str] = mapped_column(String(160), default="")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    currency: Mapped[str] = mapped_column(String(8), default="BDT")
    status: Mapped[str] = mapped_column(String(20), default="started")          # started | paid | failed
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[str] = mapped_column(String(60))
    ip: Mapped[str] = mapped_column(String(64), default="")
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)


# ═══ 0004: scale ══════════════════════════════════════════════════════════
class StoreLimits(Base):
    """Per-store plan limits and switches. No row = the platform defaults from .env."""
    __tablename__ = "store_limits"
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    plan_name: Mapped[str] = mapped_column(String(40), default="")
    monthly_sessions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    monthly_live_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    live_share_pct: Mapped[int | None] = mapped_column(Integer, nullable=True)
    requests_per_second: Mapped[int | None] = mapped_column(Integer, nullable=True)
    browser_tracking: Mapped[str] = mapped_column(String(10), default="inherit")
    note: Mapped[str] = mapped_column(String(500), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class LiveUsage(Base):
    __tablename__ = "live_usage"
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    tracking: Mapped[str] = mapped_column(String(10), primary_key=True)
    seconds: Mapped[int] = mapped_column(BigInteger, default=0)
    sessions: Mapped[int] = mapped_column(Integer, default=0)


class DailyRollup(Base):
    __tablename__ = "daily_rollups"
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    dim: Mapped[str] = mapped_column(String(12), primary_key=True)
    key: Mapped[str] = mapped_column(String(80), primary_key=True, default="")
    sessions: Mapped[int] = mapped_column(Integer, default=0)
    live_sessions: Mapped[int] = mapped_column(Integer, default=0)
    photo_sessions: Mapped[int] = mapped_column(Integer, default=0)
    engaged_sessions: Mapped[int] = mapped_column(Integer, default=0)
    events_in_sessions: Mapped[int] = mapped_column(BigInteger, default=0)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0)
    duration_sessions: Mapped[int] = mapped_column(Integer, default=0)
    snapshots: Mapped[int] = mapped_column(Integer, default=0)
    product_switches: Mapped[int] = mapped_column(Integer, default=0)
    camera_errors: Mapped[int] = mapped_column(Integer, default=0)
    photos_analyzed: Mapped[int] = mapped_column(Integer, default=0)
    add_to_cart: Mapped[int] = mapped_column(Integer, default=0)
    purchases: Mapped[int] = mapped_column(Integer, default=0)
    add_to_cart_tried: Mapped[int] = mapped_column(Integer, default=0)
    purchases_tried: Mapped[int] = mapped_column(Integer, default=0)
    revenue_tried: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    recs_shown: Mapped[int] = mapped_column(Integer, default=0)
    recs_clicked: Mapped[int] = mapped_column(Integer, default=0)
    built_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)


# ═══ 0005 (3.2): platform data - plans, announcements, contact requests. No tenant_id: only the platform reads these. ═══
class Plan(Base):
    __tablename__ = "plans"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    tagline: Mapped[str] = mapped_column(String(200), default="")
    features: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    price_label: Mapped[str] = mapped_column(String(80), default="Contact us")
    monthly_sessions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    monthly_live_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    requests_per_second: Mapped[int | None] = mapped_column(Integer, nullable=True)
    browser_tracking: Mapped[str] = mapped_column(String(10), default="inherit")
    public: Mapped[bool] = mapped_column(Boolean, default=True)
    highlighted: Mapped[bool] = mapped_column(Boolean, default=False)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)


class Announcement(Base):
    __tablename__ = "announcements"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message: Mapped[str] = mapped_column(String(500))
    level: Mapped[str] = mapped_column(String(10), default="info")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)


class ContactRequest(Base):
    __tablename__ = "contact_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255))
    company: Mapped[str] = mapped_column(String(160), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    website: Mapped[str] = mapped_column(String(255), default="")
    plan_key: Mapped[str] = mapped_column(String(40), default="")
    message: Mapped[str] = mapped_column(String(2000), default="")
    status: Mapped[str] = mapped_column(String(10), default="new")
    note: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=_now)
