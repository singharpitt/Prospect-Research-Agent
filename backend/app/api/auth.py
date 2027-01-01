"""Login for the single operator.

A password is exchanged for a signed session cookie; thereafter the browser is
authenticated by the cookie and the UI no longer has to hold the API token.
When no OPERATOR_PASSWORD is configured there is no login to perform, and these
endpoints say so -- the token remains the only credential, which is the current
behaviour and fine behind a private network.

These routes are intentionally *not* behind ``require_token``: logging in is
how a browser gets a credential, so requiring one first would be circular.
"""

from __future__ import annotations

import secrets
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.api.session import COOKIE_NAME, issue_session, session_is_valid
from app.config import Settings, get_settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str = Field("", max_length=320)
    password: str = Field(max_length=1000)


#: Wrong logins allowed from one address before it has to wait.
MAX_FAILURES = 5
WAIT_SECONDS = 15 * 60
_failures: dict[str, list[float]] = {}
_lock = threading.Lock()


def _recent_failures(client: str, now: float) -> list[float]:
    for key in [k for k, v in _failures.items() if v[-1] <= now - WAIT_SECONDS]:
        del _failures[key]
    return _failures.get(client, [])


def _set_cookie(response: Response, settings: Settings) -> None:
    value = issue_session(settings.session_signing_key)
    response.set_cookie(
        COOKIE_NAME,
        value,
        max_age=settings.session_max_age,
        httponly=True,
        samesite="lax",
        secure=settings.session_cookie_secure,
        path="/",
    )


@router.get("/me")
def whoami(request: Request, settings: Settings = Depends(get_settings)) -> dict:
    if not settings.login_enabled:
        # No login configured: the browser is "authenticated" as far as the UI
        # is concerned, because the proxy supplies the token.
        return {"login_enabled": False, "authenticated": True, "email_required": False}
    cookie = request.cookies.get(COOKIE_NAME)
    ok = session_is_valid(
        settings.session_signing_key, cookie, max_age=settings.session_max_age
    )
    return {
        "login_enabled": True, "authenticated": ok,
        "email_required": bool(settings.operator_email.strip()),
    }


@router.post("/login")
def login(
    body: LoginIn, request: Request, response: Response, settings: Settings = Depends(get_settings)
) -> dict:
    if not settings.login_enabled:
        raise HTTPException(400, "login is not enabled on this instance")
    client = request.client.host if request.client else "unknown"
    now = time.time()
    with _lock:
        if len(_recent_failures(client, now)) >= MAX_FAILURES:
            raise HTTPException(429, "Too many wrong tries. Wait 15 minutes, then try again.")
    # Constant-time comparison so a timing side channel cannot recover the
    # password character by character. Both parts are always compared, and the
    # answer never says which one was wrong.
    wanted = settings.operator_email.strip().lower()
    email_ok = not wanted or secrets.compare_digest(
        body.email.strip().lower().encode(), wanted.encode())
    password_ok = secrets.compare_digest(
        body.password.encode(), settings.operator_password.encode())
    if not (email_ok and password_ok):
        with _lock:
            _failures.setdefault(client, []).append(now)
        raise HTTPException(401, "incorrect email or password" if wanted else "incorrect password")
    with _lock:
        _failures.pop(client, None)
    _set_cookie(response, settings)
    return {"authenticated": True}


@router.post("/logout")
def logout(response: Response) -> dict:
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"authenticated": False}
