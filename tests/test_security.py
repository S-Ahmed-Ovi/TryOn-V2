"""Passwords, one-time links, token versions, log masking (standard library only)."""
from tryon.logs import mask
from tryon.saas import security


def test_password_rules():
    assert security.password_problem("short") is not None
    assert security.password_problem("password123") is not None
    assert security.password_problem("aaaaaaaaaaaa") is not None
    assert security.password_problem("me@shop.test", "me@shop.test") is not None
    assert security.password_problem("correct horse battery") is None


def test_reset_token_stops_working_after_the_password_changes():
    secret = "s" * 40
    old_hash = security.hash_password("first password here")
    token = security.sign_token("reset", {"uid": 1, "pw": security.fingerprint(old_hash)}, secret, 3600)
    claims = security.read_token(token, "reset", secret)
    assert claims and claims["pw"] == security.fingerprint(old_hash)
    new_hash = security.hash_password("second password here")
    assert claims["pw"] != security.fingerprint(new_hash)
    assert security.read_token(token, "dash", secret) is None              # a reset link is not a login
    assert security.read_token(token, "reset", "another secret" * 3) is None


def test_dashboard_token_carries_the_version():
    t = security.sign_token("dash", {"uid": 1, "tid": 2, "v": 3}, "k" * 40, 60)
    assert security.read_token(t, "dash", "k" * 40)["v"] == 3


def test_logs_never_show_secrets():
    line = mask("auth Bearer abcdefghijklmnopqrstuvwxyz key sk_live_ABCDEF1234567890XYZ done")
    assert "abcdefghijklmnop" not in line and "1234567890XYZ" not in line and "done" in line
