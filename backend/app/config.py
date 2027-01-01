"""Application settings, loaded from the environment.

Every setting has a safe default except secrets, which must be supplied
explicitly so that a misconfigured deployment fails loudly rather than
silently running with a well-known credential.
"""

from __future__ import annotations

import hashlib
import hmac
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- Environment ---
    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "json"

    # --- Database ---
    postgres_user: str = "pra"
    postgres_password: str = ""
    postgres_db: str = "pra"
    postgres_host: str = "db"
    postgres_port: int = 5432
    db_pool_size: int = 5
    db_max_overflow: int = 5

    # --- API ---
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_token: str = ""
    #: Serve the API without any credential. Must be set deliberately — an
    #: empty API_TOKEN alone is treated as misconfiguration, not as consent,
    #: because a blanked token during a rotation would otherwise expose the
    #: whole contact database to anything that can reach the port.
    allow_unauthenticated: bool = False
    cors_origins: str = "http://localhost:5173"

    # --- Operator login (single user) ---
    #: When set, the UI gets a password login that issues a signed session
    #: cookie; the API then accepts either that cookie or the bearer token.
    #: Empty means no login screen (the token is the only credential), which is
    #: the current behaviour and fine behind a private network.
    operator_password: str = ""
    #: Asked for beside the password when set.
    operator_email: str = ""
    #: Signs the session cookie. Falls back to the API token so a deployment
    #: that sets only OPERATOR_PASSWORD still gets a per-instance signing key.
    session_secret: str = ""
    #: Session lifetime in seconds (default 7 days).
    session_max_age: int = 7 * 24 * 3600
    #: Send the session cookie only over HTTPS. Leave false for local http.
    session_cookie_secure: bool = False

    # --- Acquisition / crawl safety ---
    crawl_user_agent: str = (
        "ProspectResearchAgent/0.1 "
        "(+https://github.com/singharpitt/Prospect-Research-Agent)"
    )
    crawl_global_concurrency: int = 8
    crawl_per_host_concurrency: int = 1
    crawl_per_host_min_interval_ms: int = 1500
    crawl_timeout_seconds: float = 20.0
    crawl_max_response_bytes: int = 5 * 1024 * 1024
    crawl_respect_robots: bool = True

    # --- Evidence storage ---
    evidence_dir: str = "/data/evidence"
    evidence_compress: bool = True

    # --- Workers ---
    worker_concurrency: int = 4
    worker_poll_interval_ms: int = 1000

    # --- Optional free provider keys (never required) ---
    companies_house_api_key: str = ""

    # --- Brief discovery: web search --------------------------------------
    # The search backend is pluggable and defaults to none, so the ₹0 default
    # costs nothing and simply discovers nothing until a backend is configured.
    # Set search_provider ("tavily" or "brave") and search_api_key to use a
    # free-plan key.
    search_provider: str = ""
    search_api_key: str = ""
    # Cost charged to a brief's budget per search query. Left at 0 so a key on
    # a free tier is treated as free; raise it to make the budget cap bite.
    search_cost_per_query: float = 0.0
    search_max_results: int = 20
    #: Searches allowed per calendar month. Tavily's free plan is 1,000.
    search_monthly_limit: int = 1000

    # --- AI email drafts ---
    #: "groq" or empty. The templates work without it.
    ai_provider: str = ""
    ai_api_key: str = ""
    #: Tried in order: each has its own free daily allowance.
    ai_models: str = "openai/gpt-oss-120b,openai/gpt-oss-20b"
    # Hard ceiling on queries one brief run may issue, independent of budget,
    # so a misconfigured brief cannot fan out without bound.
    search_max_queries_per_run: int = 40
    # Opt-in: when true (and a search backend is configured), the pipeline will
    # try to find a buyer's LinkedIn *profile URL* via web search when the
    # company site did not yield one. Off by default so nothing changes and no
    # search spend happens unless the operator asks for it. LinkedIn itself is
    # never fetched — only the URL is read from search results.
    linkedin_search_enabled: bool = False

    # --- Optional outbound proxy pool (load-spreading, off by default) -----
    # See app/acquisition/proxy.py for the security trade-off. Comma-separated
    # proxy URLs, used round-robin, only when http_proxy_enabled is true.
    http_proxy_enabled: bool = False
    http_proxies: str = ""

    @field_validator("log_level")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.upper()

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def login_enabled(self) -> bool:
        return bool(self.operator_password)

    @property
    def session_signing_key(self) -> str:
        """The secret used to sign session cookies.

        Prefers SESSION_SECRET; falls back to the API token so a deployment
        that sets only OPERATOR_PASSWORD still signs with a per-instance key
        rather than a constant.
        """
        key = self.session_secret or self.api_token
        if not key:
            return ""
        # Changing the email or password signs out every browser.
        login = f"{self.operator_email.strip().lower()}\n{self.operator_password}"
        return hmac.new(key.encode(), login.encode(), hashlib.sha256).hexdigest()

    def require_secrets(self) -> None:
        """Fail fast if a secret was left at its empty default.

        The API token is checked in *every* environment, not only production:
        the development default is what a local deployment actually runs, and
        an unauthenticated API serving real contact data is a breach regardless
        of what the environment is called. Opting out requires
        ALLOW_UNAUTHENTICATED, which is explicit and greppable.
        """
        missing: list[str] = []
        if not self.api_token and not self.allow_unauthenticated:
            missing.append("API_TOKEN (or set ALLOW_UNAUTHENTICATED=true)")
        if self.app_env == "production" and not self.postgres_password:
            missing.append("POSTGRES_PASSWORD")
        if self.app_env == "production":
            # This address can be reached by anybody, so the login must hold.
            if not self.operator_email.strip():
                missing.append("OPERATOR_EMAIL")
            if len(self.operator_password) < 14:
                missing.append("OPERATOR_PASSWORD of 14 characters or more")
            if len(self.session_secret) < 32:
                missing.append("SESSION_SECRET of 32 characters or more")
            if not self.session_cookie_secure:
                missing.append("SESSION_COOKIE_SECURE=true")
            if self.allow_unauthenticated:
                missing.append("ALLOW_UNAUTHENTICATED=false")
        if missing:
            raise RuntimeError(f"Refusing to start without: {', '.join(missing)}")


@lru_cache
def get_settings() -> Settings:
    return Settings()
