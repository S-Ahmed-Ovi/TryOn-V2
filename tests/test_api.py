"""The HTTP layer without a database: health, readiness, security headers, limits, pages, the live-tracking loop."""
import pytest

from tests.conftest import make_settings


def test_health_reports_capabilities(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["face_model"] is True and h["live_camera"] is True and h["database"] is False
    assert client.get("/healthz").json() == {"status": "ok"}


def test_readyz_is_503_without_a_database(client):
    r = client.get("/readyz")
    assert r.status_code == 503 and "database not configured" in r.json()["problems"]


def test_security_headers_and_request_id(client):
    r = client.get("/")
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    assert len(r.headers["x-request-id"]) >= 8
    assert client.get("/api/health", headers={"X-Request-ID": "abc12345-req"}).headers["x-request-id"] == "abc12345-req"
    assert client.get("/api/health").headers["cache-control"] == "no-store"


def test_landing_page_has_no_frame_catalogue_left(client):
    html = client.get("/").text
    assert "24" not in html.split("proof")[1][:400] and "/studio" not in html and "/models3d/" not in html


def test_studio_is_retired(client):
    r = client.get("/studio", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/"


def test_demo_models_of_all_four_categories_are_served(client):
    m = client.get("/demo-models/manifest.json").json()
    assert {x["category"] for x in m["models"]} == {"sunglasses", "headwear", "earrings", "clothing"}
    assert client.get("/demo-models/SUN-DEMO-01.glb").status_code == 200


def test_public_cors_preflight_reflects_the_origin(client):
    r = client.options("/api/v1/public/config", headers={"Origin": "https://shop.example", "Access-Control-Request-Method": "GET"})
    assert r.status_code == 204 and r.headers["access-control-allow-origin"] == "https://shop.example"
    assert "Origin" in r.headers["vary"] and "access-control-allow-credentials" not in r.headers


def test_oversized_json_is_refused_before_reading(client):
    r = client.post("/api/v1/auth/login", content=b"{}", headers={"Content-Type": "application/json", "Content-Length": str(50 * 1024 * 1024)})
    assert r.status_code == 413


def test_legal_pages_are_filled_from_settings(rules):
    TestClient = pytest.importorskip("fastapi.testclient").TestClient
    from tryon.api.app import create_app
    app = create_app(make_settings(operator_name="Acme Ltd", contact_email="hello@acme.test", contact_address="Dhaka"),
                     detector=None, rules=rules, tracker_factory=None)
    with TestClient(app) as c:
        for page in ("/privacy", "/terms"):
            html = c.get(page).text
            assert "Acme Ltd" in html and "hello@acme.test" in html and "{{" not in html


def test_production_refuses_unsafe_settings():
    from tryon.config import ConfigError, check_production
    with pytest.raises(ConfigError) as e:
        check_production(make_settings(env="production", secret_key="dev-only-change-me"))
    assert "TRYON_SECRET_KEY" in str(e.value) and "TRYON_DATABASE_URL" in str(e.value)
    check_production(make_settings(env="production", secret_key="x" * 48, database_url="postgresql+psycopg://u:p@h/db",
                                   public_url="https://tryon.example", operator_name="Acme", contact_email="a@b.c"))


def test_api_docs_are_off_in_production(rules):
    pytest.importorskip("fastapi")
    from tryon.api.app import create_app
    prod = make_settings(env="production", secret_key="x" * 48, database_url="postgresql+psycopg://u:p@h/db", public_url="https://tryon.example",
                         operator_name="Acme", contact_email="a@b.c")
    app = create_app(prod, detector=None, rules=rules, tracker_factory=None)      # not started: no database needed
    assert app.docs_url is None and app.openapi_url is None
    assert create_app(make_settings(), detector=None, rules=rules, tracker_factory=None).docs_url == "/api/docs"


def _frame(width=320, height=240, seq=7):
    import cv2
    import numpy as np
    ok, jpg = cv2.imencode(".jpg", np.full((height, width, 3), 120, np.uint8))
    assert ok
    return seq.to_bytes(4, "big") + jpg.tobytes()


def test_live_track_answers_every_frame_with_a_pose(client):
    with client.websocket_connect("/test/track") as ws:
        assert ws.receive_json() == {"ready": True, "fov_y": 63.0, "tracker": "face"}
        for seq in (1, 2, 3):
            ws.send_bytes(_frame(seq=seq))
            reply = ws.receive_json()
            assert reply["seq"] == seq and reply["ok"] and len(reply["pose"]["matrix"]) == 16 and reply["ms"] >= 0
    assert client.app.state.live_sessions == 0                               # the slot is given back


def test_live_track_rejects_garbage_frames_without_dying(client):
    with client.websocket_connect("/test/track") as ws:
        ws.receive_json()
        ws.send_bytes(b"\x00\x00\x00\x01not a jpeg at all")
        assert ws.receive_json()["reason"] == "bad_frame"
        ws.send_bytes(_frame(seq=2))
        assert ws.receive_json()["ok"]


def test_live_track_has_a_limit_on_simultaneous_cameras(client):
    state = client.app.state
    state.settings = state.settings.__class__(**{**state.settings.__dict__, "max_live_sessions": 1})
    with client.websocket_connect("/test/track") as first:
        first.receive_json()
        with client.websocket_connect("/test/track") as second:
            msg = second.receive_json()
            assert msg["error"] == "busy"
            closing = second.receive()
            assert closing["type"] == "websocket.close" and closing["code"] == 1013


def test_live_track_is_reported_unavailable_without_a_face_model(client):
    client.app.state.tracker_factory = None
    with client.websocket_connect("/test/track") as ws:
        assert ws.receive_json()["error"] == "unavailable"
