"""FastAPI application.

The API is read-mostly: the pipeline writes, the operator reads and issues a
small number of control actions. Every data route requires the operator bearer
token — this database is contact data, and an unauthenticated read is the
whole breach.
"""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import (
    auth,
    auto_search,
    briefs,
    icp,
    organizations,
    outreach,
    prospects,
    reviews,
    suppressions,
    system,
)
from app.config import get_settings
from app.logging_setup import configure_logging, get_logger

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    settings = get_settings()
    settings.require_secrets()
    log.info(
        "api.starting",
        env=settings.app_env,
        cors_origins=settings.cors_origin_list,
        auth_enabled=bool(settings.api_token),
    )
    # Seed the default ICP profile (so the editor has a base to show) and warm
    # the profile cache from the database. Wrapped because a not-yet-migrated
    # database must not stop the API from starting: scoring falls back to the
    # bundled default profile regardless.
    try:
        from app.core.icp import ensure_default_profile_row, refresh_profiles_from_db
        from app.db import session_scope

        with session_scope() as session:
            ensure_default_profile_row(session)
        with session_scope() as session:
            refresh_profiles_from_db(session)
    except Exception as exc:  # noqa: BLE001
        log.warning("icp.startup_refresh_skipped", error=str(exc)[:300])
    yield
    log.info("api.stopping")


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title="Prospect Research Agent",
        description=(
            "A B2B prospect knowledge base. Every value it serves is backed by "
            "evidence with a recorded source, collector and observation time."
        ),
        version="0.1.0",
        lifespan=lifespan,
        # Interactive docs are useful to the operator and expose no data on
        # their own; the endpoints they describe still require the token.
        # On a public address they would only help a stranger.
        docs_url=None if settings.app_env == "production" else "/docs",
        openapi_url=None if settings.app_env == "production" else "/openapi.json",
        redoc_url=None,
    )

    app.add_middleware(
        CORSMiddleware,
        # An explicit origin list, never "*". With credentials in play a
        # wildcard would let any site in a browser read the operator's data.
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        """Bind a request id to every log line produced while handling it."""
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.monotonic()
        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.unbind_contextvars("request_id")
        duration_ms = round((time.monotonic() - started) * 1000, 2)
        response.headers["x-request-id"] = request_id
        # Health checks fire constantly; logging them buries everything else.
        if not request.url.path.startswith("/health"):
            log.info(
                "http.request",
                method=request.method, path=request.url.path,
                status=response.status_code, duration_ms=duration_ms,
                request_id=request_id,
            )
        return response

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        """Log the detail, return none of it.

        An unhandled exception's message can carry a SQL fragment, a file path
        or a connection string; the client gets a request id to quote instead.
        """
        request_id = request.headers.get("x-request-id", "unknown")
        log.error(
            "http.unhandled_exception",
            path=request.url.path, error=type(exc).__name__,
            detail=str(exc)[:1000], request_id=request_id, exc_info=True,
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "internal server error", "request_id": request_id},
        )

    app.include_router(system.health_router)
    app.include_router(system.router)
    app.include_router(prospects.router)
    app.include_router(organizations.router)
    app.include_router(suppressions.router)
    app.include_router(reviews.router)
    app.include_router(briefs.router)
    app.include_router(outreach.router)
    app.include_router(auto_search.router)
    app.include_router(icp.router)
    app.include_router(auth.router)

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {
            "service": "prospect-research-agent",
            "version": "0.1.0",
            "docs": "/docs",
            "health": "/health/ready",
        }

    return app


app = create_app()
