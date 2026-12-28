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

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from app.api.session import COOKIE_NAME, issue_session, session_is_valid
from app.config import Settings, get_settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    password: str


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
        return {"login_enabled": False, "authenticated": True}
    cookie = request.cookies.get(COOKIE_NAME)
    ok = session_is_valid(
        settings.session_signing_key, cookie, max_age=settings.session_max_age
    )
    return {"login_enabled": True, "authenticated": ok}


@router.post("/login")
def login(
    body: LoginIn, response: Response, settings: Settings = Depends(get_settings)
) -> dict:
    if not settings.login_enabled:
        raise HTTPException(400, "login is not enabled on this instance")
    # Constant-time comparison so a timing side channel cannot recover the
    # password character by character.
    if not secrets.compare_digest(body.password, settings.operator_password):
        raise HTTPException(401, "incorrect password")
    _set_cookie(response, settings)
    return {"authenticated": True}


@router.post("/logout")
def logout(response: Response) -> dict:
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"authenticated": False}
