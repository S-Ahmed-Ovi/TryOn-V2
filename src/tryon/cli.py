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
    print(f"  info  email: {'SMTP ' + s.smtp_host if s.smtp_host else 'not configured (reset links come from the admin page)'}")
    if s.database_url:
        try:
            from tryon.saas.db import Database, DatabaseError
            info = Database(s.database_url).check()
            line(True, f"database {info['database']} ({info['server']}); row-level security {'on' if info['row_level_security'] else 'off'}")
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


def _maintenance(_args) -> int:
    """Daily housekeeping: delete analytics older than TRYON_DATA_RETENTION_DAYS, clean temporary upload files."""
    import time

    from tryon.saas import ai_service
    s, db = _db()
    with db.system() as session:
        n = ai_service.purge_old_events(session, s.data_retention_days)
    tmp = Path(s.storage_dir) / "tmp"
    removed = 0
    if tmp.is_dir():
        for f in tmp.iterdir():
            if f.is_file() and time.time() - f.stat().st_mtime > 3600:
                f.unlink(missing_ok=True)
                removed += 1
    print(f"Deleted {n} analytics rows older than {s.data_retention_days} days and {removed} stale temporary file(s).")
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
    sub.add_parser("maintenance", help="delete old analytics and stale temporary files (run daily)").set_defaults(fn=_maintenance)
    argv = list(argv if argv is not None else sys.argv[1:])
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help", "--version")):
        argv.insert(0, "run")                      # `tryon --port 9000` means `tryon run --port 9000`
    args = p.parse_args(argv)
    sys.exit(args.fn(args))
