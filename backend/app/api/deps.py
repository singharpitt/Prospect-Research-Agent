"""Shared API dependencies: authentication and pagination."""

from __future__ import annotations

import secrets
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings

# auto_error=False so a missing header produces our own 401 with a useful
# message rather than FastAPI's generic 403.
_bearer = HTTPBearer(auto_error=False)


def require_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    settings: Settings = Depends(get_settings),
) -> str:
    """Require the operator bearer token.

    Applied to every route that reads prospect data or changes state. Read
    endpoints are protected too: the whole point of this database is the
    contact data in it.
    """
    # A valid login session is an accepted credential in its own right, so the
    # browser does not have to hold the API token once the operator has logged
    # in. Checked first because it is the common path for a UI request.
    if settings.login_enabled:
        from app.api.session import COOKIE_NAME, session_is_valid

        cookie = request.cookies.get(COOKIE_NAME)
        if session_is_valid(
            settings.session_signing_key, cookie, max_age=settings.session_max_age
        ):
            return "operator"

    if not settings.api_token:
        if settings.allow_unauthenticated:
            # An explicit, greppable opt-in. Nothing else grants access.
            return "unauthenticated"
        # Fail closed in every environment. An empty token is misconfiguration
        # — most likely a rotation that was left half-finished — and treating
        # it as consent would serve the entire contact database to anything
        # that can reach the port.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="API_TOKEN is not configured and ALLOW_UNAUTHENTICATED is not set",
        )

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing credential: log in or present the bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Constant-time comparison: a timing side channel on a static token is a
    # real, if slow, way to recover it.
    if not secrets.compare_digest(credentials.credentials, settings.api_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return "operator"


@dataclass
class Page:
    limit: int
    offset: int


def pagination(
    limit: int = Query(50, ge=1, le=500, description="Rows per page"),
    offset: int = Query(0, ge=0, le=1_000_000, description="Rows to skip"),
) -> Page:
    """Bounded pagination.

    The upper bounds are enforced by FastAPI rather than trusted from the
    client: an unbounded limit is a trivial way to make the database do
    unbounded work.
    """
    return Page(limit=limit, offset=offset)
