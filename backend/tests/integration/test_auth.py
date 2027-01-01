"""The single-operator login flow, end to end through the app."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration

PASSWORD = "correct horse battery staple"


EMAIL = "owner@example.com"


@pytest.fixture(autouse=True)
def _no_earlier_failures():
    from app.api import auth

    auth._failures.clear()


def _app(db, *, login_enabled: bool, email: str = ""):
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.db import get_db
    from app.config import get_settings
    from app.main import create_app

    settings = Settings(
        api_token="test-token",
        operator_password=(PASSWORD if login_enabled else ""),
        session_secret="session-signing-secret",
        operator_email=email,
    )
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


class TestLoginEnabled:
    def test_me_is_unauthenticated_before_login(self, db):
        client = _app(db, login_enabled=True)
        body = client.get("/api/auth/me").json()
        assert body == {"login_enabled": True, "authenticated": False, "email_required": False}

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
        assert body == {"login_enabled": False, "authenticated": True, "email_required": False}

    def test_login_is_refused_when_not_configured(self, db):
        client = _app(db, login_enabled=False)
        assert client.post("/api/auth/login", json={"password": "x"}).status_code == 400

    def test_token_still_works_when_login_is_disabled(self, db):
        client = _app(db, login_enabled=False)
        ok = client.get("/api/suppressions", headers={"Authorization": "Bearer test-token"})
        assert ok.status_code == 200
        assert client.get("/api/suppressions").status_code == 401


class TestEmailLogin:
    def test_both_must_match_and_the_answer_does_not_say_which(self, db):
        client = _app(db, login_enabled=True, email=EMAIL)
        assert client.get("/api/auth/me").json()["email_required"] is True
        answers = [
            client.post("/api/auth/login", json=body) for body in (
                {"email": "other@example.com", "password": PASSWORD},
                {"email": EMAIL, "password": "nope"}, {"password": PASSWORD})
        ]
        assert {(a.status_code, a.json()["detail"]) for a in answers} == {
            (401, "incorrect email or password")}
        assert client.post("/api/auth/login", json={
            "email": " Owner@Example.com ", "password": PASSWORD}).status_code == 200

    def test_five_wrong_tries_close_the_door_even_to_the_right_password(self, db, monkeypatch):
        from app.api import auth

        client = _app(db, login_enabled=True)
        for _ in range(5):
            assert client.post("/api/auth/login", json={"password": "nope"}).status_code == 401
        assert client.post("/api/auth/login", json={"password": PASSWORD}).status_code == 429
        later = auth.time.time() + auth.WAIT_SECONDS + 1
        monkeypatch.setattr(auth.time, "time", lambda: later)
        assert client.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200


def test_a_new_password_ends_old_sessions():
    from app.config import Settings

    def key(**over):
        return Settings(session_secret="s" * 40, **{"operator_password": "a", "operator_email": EMAIL, **over}).session_signing_key

    assert key() == key() and len({key(), key(operator_password="b"), key(operator_email="x@example.com")}) == 3


def test_production_refuses_a_weak_login():
    from app.config import Settings

    good = {"app_env": "production", "api_token": "t", "postgres_password": "p", "operator_email": EMAIL,
            "operator_password": "a-long-password-1", "session_secret": "s" * 40,
            "session_cookie_secure": True, "allow_unauthenticated": False}
    Settings(**good).require_secrets()
    for weak in ({"operator_email": ""}, {"operator_password": "short"}, {"session_secret": ""},
                 {"session_cookie_secure": False}, {"allow_unauthenticated": True}):
        with pytest.raises(RuntimeError):
            Settings(**{**good, **weak}).require_secrets()
