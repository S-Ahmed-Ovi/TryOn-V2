"""Command line:  tryon run | doctor | analyze <photo> | models3d demo-categories | invoices <YYYY-MM> | maintenance"""
from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

from tryon import __version__


def _run(args) -> int:
    import threading

    import uvicorn

    from tryon.api.app import create_app
    from tryon.config import ConfigError, load_settings

    s = load_settings()
    host, port = args.host or s.host, args.port or s.port
    url = f"http://{'localhost' if host in ('0.0.0.0', '127.0.0.1') else host}:{port}"
    try:
        app = create_app(s)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    print(f"Starting {s.site_name} at {url}   (Ctrl+C to stop)")
    if not args.no_browser and not s.production:
        threading.Timer(2.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning", proxy_headers=s.trust_proxy,
                forwarded_allow_ips="*" if s.trust_proxy else None)
    return 0


def _doctor_31(s, db, line) -> None:
    """TryOn 3.1 / 3.2 checks: migrations 0004-0005, administrators, storage, rollups, browser tracking files, the tracking process."""
    import urllib.request

    from sqlalchemy import text

    from tryon.config import WEB_DIR
    with db.system() as session:
        have = {r[0] for r in session.execute(text("select table_name from information_schema.tables where table_schema = 'public'"))}
        line({"store_limits", "live_usage", "daily_rollups"} <= have, "migration 0004 (TryOn 3.1 tables)", "Run: alembic upgrade head")
        line({"plans", "announcements", "contact_requests"} <= have, "migration 0005 (TryOn 3.2: image try-on, plans)",
             "Run: alembic upgrade head   (Windows: setup.bat does it)")
        if "users" in have:
            admins = session.execute(text("select count(*) from users where is_platform_admin")).scalar() or 0
            line(admins > 0, f"platform administrators: {admins}", "Make one: create_admin.bat EMAIL PASSWORD (server: scripts/create_admin.py)")
            if admins:
                print("  info  forgot a password? reset_password.bat EMAIL  (server: bash deploy/reset_password.sh EMAIL)")
    try:
        probe = Path(s.storage_dir) / ".write-test"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        line(True, f"storage folder is writable ({s.storage_dir})")
    except OSError as exc:
        line(False, f"storage folder {s.storage_dir} is not writable ({exc.strerror})", "Give the TryOn user write access to it")
        if "daily_rollups" in have:
            last = session.execute(text("select max(day) from daily_rollups")).scalar()
            print(f"  info  analytics rollups up to {last or 'nothing yet'} (time zone {s.report_timezone}); "
                  "run `python -m tryon rollups` once after upgrading, then `python -m tryon maintenance` daily")
    vendor = WEB_DIR / "static" / "vendor" / "mediapipe-tasks-vision-1.3.0" / "wasm" / "vision_wasm_internal.wasm"
    line(vendor.is_file(), "browser tracking files (MediaPipe for the browser)", "Restore src/tryon/web/static/vendor/ from the release")
    print(f"  info  live tracking: browser tracking default {s.browser_tracking}; server: up to {s.max_live_sessions} cameras per "
          f"process, at most {s.live_store_share_pct}% per store, shoppers wait up to {s.live_wait_seconds}s")
    if s.tracking_url:
        try:
            with urllib.request.urlopen(f"{s.tracking_url}/healthz", timeout=2) as r:
                line(r.status == 200, f"tracking process at {s.tracking_url}")
        except Exception as exc:  # noqa: BLE001
            line(False, f"tracking process at {s.tracking_url}: {type(exc).__name__}",
                 "Start it (docs/DEPLOYMENT.md, 'tryon-tracking' service) or unset TRYON_TRACKING_URL")
    else:
        print("  info  TRYON_TRACKING_URL not set: live tracking runs inside the main process (fine for small servers)")


def _doctor(_args) -> int:
    import json

    from tryon.config import FACE_MODEL_PATH, WEB_DIR, load_settings

    s = load_settings()
    ok = True

    def line(good: bool, text: str, fix: str = "") -> None:
        nonlocal ok
        ok &= good
        print(("  ok    " if good else "  FAIL  ") + text + (f"\n        -> {fix}" if not good and fix else ""))

    print(f"TryOn {__version__}   project folder: {s.home}   mode: {s.env}")
    line(sys.version_info >= (3, 10), f"Python {sys.version.split()[0]}", "Use Python 3.10 - 3.12")
    line(FACE_MODEL_PATH.is_file(), "face model file", "Restore src/tryon/assets/models/face_landmarker.task")
    line((WEB_DIR / "static" / "js" / "soft3d" / "engine.js").is_file(), "3D renderer (CPU, no GPU or WebGL needed)", "Reinstall the project")
    try:
        from tryon.vision.landmarks import FaceLandmarker
        FaceLandmarker().close()
        line(True, "face model loads")
    except Exception as exc:  # noqa: BLE001
        line(False, f"face model failed to load: {exc}", "Reinstall: pip install -e .")
    demo = Path(s.demo_dir) / "manifest.json"
    if demo.is_file():
        models = json.loads(demo.read_text(encoding="utf-8")).get("models", [])
        present = [m for m in models if (Path(s.demo_dir) / m["file"]).is_file()]
        cats = sorted({m["category"] for m in present})
        line(len(present) == len(models) and len(cats) == 4, f"demo models: {len(present)} of {len(models)} files, categories: {', '.join(cats)}",
             "Restore data/demo_models/ (tryon models3d demo-categories rebuilds the hats, earrings and garments)")
    else:
        line(False, "demo models", "Restore data/demo_models/")
    from tryon.vision.body import find_model
    pose = Path(s.pose_model) if s.pose_model else find_model()
    if pose is not None and pose.is_file():
        try:
            from tryon.vision.body import PoseDetector
            PoseDetector(pose).close()
            print(f"  ok    body model loads ({pose.name}): clothing try-on available")
        except Exception as exc:  # noqa: BLE001
            line(False, f"body model failed to load: {exc}", "Run: python scripts/fetch_models.py full")
    else:
        print("  info  body model not installed: clothing try-on is reported unavailable (run: python scripts/fetch_models.py full)")
    problems = s.problems()
    if s.production:
        for p in problems:
            line(False, "production setting", p)
        if not problems:
            line(True, "production settings")
    elif problems:
        print("  info  before going to production (TRYON_ENV=production), fix:\n        - " + "\n        - ".join(problems))
    from tryon.ai import providers
    from tryon.billing import payments
    print(f"  info  AI provider: {providers.LABELS.get(s.ai_provider, s.ai_provider)}"
          + (f" (model {providers.model_for(s)})" if s.ai_provider != "none" else ""))
    print("  info  payment gateways: " + ", ".join(f"{g['label']} {'ready' if g['configured'] else 'not set up'}" for g in payments.status(s)))
    approval = "wait for a platform admin's approval" if s.require_store_approval else "work straight away"
    print(f"  info  new stores: {approval} (TRYON_REQUIRE_STORE_APPROVAL); TryOn sends no email")
    if s.database_url:
        try:
            from tryon.saas.db import Database, DatabaseError
            dbx = Database(s.database_url)
            info = dbx.check()
            line(True, f"database {info['database']} ({info['server']}); row-level security {'on' if info['row_level_security'] else 'off'}")
            _doctor_31(s, dbx, line)
        except DatabaseError as exc:
            line(False, "database: " + str(exc).splitlines()[0], "\n        ".join(str(exc).splitlines()[1:]).strip())
        except Exception as exc:  # noqa: BLE001
            line(False, f"database: {exc}", "Install the packages again: pip install -e .")
    else:
        print("  info  TRYON_DATABASE_URL is not set: the retailer dashboard, widget and SDK are off (set it in .env)")
    return 0 if ok else 1


def _analyze(args) -> int:
    import cv2

    from tryon.recommend.rules import load_rules
    from tryon.vision.face_shape import FaceShapeDetector

    img = cv2.imread(args.photo)
    if img is None:
        print(f"Cannot read {args.photo}", file=sys.stderr)
        return 1
    det = FaceShapeDetector()
    a = det.analyze(img)
    det.close()
    for i in a.issues:
        print(f"[{i.level}] {i.message}")
    if a.status == "reject":
        return 1
    rules = load_rules()
    print(f"Face shape: {a.shape} (confidence {a.confidence:.0%}){'  - please confirm' if a.needs_confirmation else ''}")
    best = sorted(rules.face_shapes[a.shape]["frames"].items(), key=lambda kv: -kv[1])[:4]
    print("Frame styles that suit it: " + ", ".join(rules.frame_shapes[f]["label"] for f, _ in best))
    return 0


def _models3d(args) -> int:
    from tryon.config import load_settings
    from tryon.models3d.demo_categories import generate
    generate(load_settings().demo_dir)
    return 0


def _db():
    from tryon.config import load_settings
    from tryon.saas.db import Database
    s = load_settings()
    if not s.database_url:
        print("TRYON_DATABASE_URL is not set.", file=sys.stderr)
        sys.exit(1)
    return s, Database(s.database_url)


def _invoices(args) -> int:
    """Make the invoices for a month that has ended (safe to run again: existing invoices are kept)."""
    from tryon.billing import pricing
    from tryon.saas import billing_service
    s, db = _db()
    period = args.period or pricing.previous_period(pricing.period_of())
    with db.system() as session:
        try:
            out = billing_service.generate_all(session, period, s)
        except billing_service.BillingError as exc:
            print(exc.message, file=sys.stderr)
            return 1
    print(f"{period}: {len(out['invoices'])} invoice(s) {', '.join(out['invoices'])}; {out['nothing_owed']} store(s) owe nothing.")
    return 0


def _maintenance(args) -> int:
    """Daily housekeeping: analytics rollups, raw-event retention (only after the days are rolled up), stale temporary files."""
    import time

    from tryon.saas import rollups
    s, db = _db()
    print(f"Analytics: report time zone {s.report_timezone}; raw events kept {s.raw_event_days} days, rollups {s.rollup_days} days.")
    out = rollups.maintain(db, s, purge=not getattr(args, "no_purge", False))
    tmp = Path(s.storage_dir) / "tmp"
    removed = 0
    if tmp.is_dir():
        for f in tmp.iterdir():
            if f.is_file() and time.time() - f.stat().st_mtime > 3600:
                f.unlink(missing_ok=True)
                removed += 1
    print(f"{out['stores']} store(s): {out['days_built']} day(s) rolled up; deleted {out['events_deleted']} raw event(s) and "
          f"{out['sessions_deleted']} session(s) older than {s.raw_event_days} days, {out['rollups_deleted']} rollup row(s) older than "
          f"{s.rollup_days} days, {removed} stale temporary file(s).")
    if out["skipped_purge"]:
        print("Raw events were kept for: " + ", ".join(out["skipped_purge"]) + " (run again; see the lines above).")
    return 0


def _rollups(args) -> int:
    """Build (or rebuild) the analytics rollups without deleting anything. Run once after upgrading to 3.1."""
    from datetime import timedelta

    from sqlalchemy import select

    from tryon.saas import rollups
    from tryon.saas.models import Tenant
    s, db = _db()
    t = rollups.today(s.report_timezone)
    with db.system() as session:
        tenants = session.execute(select(Tenant.id, Tenant.name)).all()
    for tid, name in tenants:
        with db.tenant(tid) as session:
            if args.rebuild:
                n = rollups.save(session, tid, t - timedelta(days=args.days), t - timedelta(days=1), s.report_timezone)
                print(f"{name}: rebuilt the last {args.days} day(s) ({n} rows)")
            else:
                n = rollups.ensure(session, tid, t - timedelta(days=args.days), t - timedelta(days=1), s.report_timezone, limit=None)
                print(f"{name}: built {n} missing day(s)")
    return 0


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="tryon", description="TryOn: multi-category virtual try-on platform.")
    p.add_argument("--version", action="version", version=f"tryon {__version__}")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("run", help="start the server (default)")
    r.add_argument("--host"), r.add_argument("--port", type=int)
    r.add_argument("--no-browser", action="store_true", help="do not open the browser")
    r.set_defaults(fn=_run)
    m = sub.add_parser("models3d", help="(re)generate the procedural demo models")
    msub = m.add_subparsers(dest="action", required=True)
    msub.add_parser("demo-categories", help="(re)generate the demo hats, earrings and garments in data/demo_models/ (the demo sunglasses are kept)")
    m.set_defaults(fn=_models3d)
    sub.add_parser("doctor", help="check the installation and the configuration").set_defaults(fn=_doctor)
    a = sub.add_parser("analyze", help="face shape of a photo, from the terminal")
    a.add_argument("photo")
    a.set_defaults(fn=_analyze)
    i = sub.add_parser("invoices", help="make the AI-recommendation invoices for a month that has ended")
    i.add_argument("period", nargs="?", help="YYYY-MM (default: last month)")
    i.set_defaults(fn=_invoices)
    mt = sub.add_parser("maintenance", help="analytics rollups, delete old raw analytics and stale temporary files (run daily)")
    mt.add_argument("--no-purge", action="store_true", help="build rollups but delete nothing")
    mt.set_defaults(fn=_maintenance)
    ru = sub.add_parser("rollups", help="build the analytics rollups (run once after upgrading to 3.1)")
    ru.add_argument("--days", type=int, default=400, help="how many past days (default 400)")
    ru.add_argument("--rebuild", action="store_true", help="recompute days that already have rollups")
    ru.set_defaults(fn=_rollups)
    argv = list(argv if argv is not None else sys.argv[1:])
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help", "--version")):
        argv.insert(0, "run")                      # `tryon --port 9000` means `tryon run --port 9000`
    args = p.parse_args(argv)
    sys.exit(args.fn(args))
