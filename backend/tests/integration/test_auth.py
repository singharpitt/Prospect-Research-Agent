"""The single-operator login flow, end to end through the app."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration

PASSWORD = "correct horse battery staple"


def _app(db, *, login_enabled: bool):
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.db import get_db
    from app.config import get_settings
    from app.main import create_app

    settings = Settings(
        api_token="test-token",
        operator_password=(PASSWORD if login_enabled else ""),
        session_secret="session-signing-secret",
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


class TestLoginEnabled:
    def test_me_is_unauthenticated_before_login(self, db):
        client = _app(db, login_enabled=True)
        body = client.get("/api/auth/me").json()
        assert body == {"login_enabled": True, "authenticated": False}

    def test_wrong_password_is_rejected(self, db):
        client = _app(db, login_enabled=True)
        assert client.post("/api/auth/login", json={"password": "nope"}).status_code == 401

    def test_login_then_cookie_authenticates_without_a_token(self, db):
        client = _app(db, login_enabled=True)
        r = client.post("/api/auth/login", json={"password": PASSWORD})
        assert r.status_code == 200

        # /me now sees the session.
        assert client.get("/api/auth/me").json()["authenticated"] is True

        # A protected endpoint accepts the cookie with no Authorization header.
        # TestClient carries the cookie set above.
        assert client.get("/api/suppressions").status_code == 200

    def test_logout_clears_the_session(self, db):
        client = _app(db, login_enabled=True)
        client.post("/api/auth/login", json={"password": PASSWORD})
        client.post("/api/auth/logout")
        assert client.get("/api/auth/me").json()["authenticated"] is False
        # Without the cookie and without a token, the API refuses.
        assert client.get("/api/suppressions").status_code == 401


class TestLoginDisabled:
    def test_me_reports_disabled_and_open(self, db):
        client = _app(db, login_enabled=False)
        body = client.get("/api/auth/me").json()
        assert body == {"login_enabled": False, "authenticated": True}

    def test_login_is_refused_when_not_configured(self, db):
        client = _app(db, login_enabled=False)
        assert client.post("/api/auth/login", json={"password": "x"}).status_code == 400

    def test_token_still_works_when_login_is_disabled(self, db):
        client = _app(db, login_enabled=False)
        ok = client.get("/api/suppressions", headers={"Authorization": "Bearer test-token"})
        assert ok.status_code == 200
        assert client.get("/api/suppressions").status_code == 401
