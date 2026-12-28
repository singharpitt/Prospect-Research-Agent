"""Security: authentication is enforced and session cookies are unforgeable."""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.security, pytest.mark.integration]


def _app(db):
    from fastapi.testclient import TestClient

    from app.db import get_db
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def _token():
    from app.config import get_settings

    return get_settings().api_token


def test_protected_endpoint_rejects_missing_credentials(db):
    client = _app(db)
    if not _token():
        pytest.skip("auth disabled in this environment (no API token set)")
    r = client.get("/api/stats")
    assert r.status_code == 401


def test_protected_endpoint_rejects_a_wrong_token(db):
    client = _app(db)
    if not _token():
        pytest.skip("auth disabled in this environment")
    r = client.get("/api/stats", headers={"Authorization": "Bearer not-the-token"})
    assert r.status_code == 401


def test_a_valid_session_cookie_is_accepted_when_login_is_enabled(db, monkeypatch):
    # A session cookie is an accepted credential only when a login is
    # configured (operator_password set). Enable it for this test so the
    # cookie path is actually exercised.
    from app.api import deps, session
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(type(settings), "login_enabled", property(lambda self: True))

    client = _app(db)
    key = settings.session_signing_key
    client.cookies.set(session.COOKIE_NAME, session.issue_session(key))
    r = client.get("/api/stats")
    assert r.status_code == 200
    assert deps  # imported to document where enforcement lives


def test_a_tampered_session_cookie_is_rejected(db, monkeypatch):
    from app.api import session
    from app.config import get_settings

    settings = get_settings()
    # Even with login enabled, a forged signature must not authenticate.
    monkeypatch.setattr(type(settings), "login_enabled", property(lambda self: True))

    client = _app(db)
    good = session.issue_session(settings.session_signing_key)
    issued, _sig = good.split(".", 1)
    forged = f"{issued}.deadbeefdeadbeefdeadbeefdeadbeef"
    client.cookies.set(session.COOKIE_NAME, forged)

    r = client.get("/api/stats")
    # With no valid bearer token presented, the forged cookie leaves the
    # request unauthorised.
    if not _token():
        pytest.skip("auth disabled; nothing to fall through to")
    assert r.status_code == 401
