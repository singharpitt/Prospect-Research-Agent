"""Outbound acquisition: the safe fetcher, SSRF policy and crawl politeness."""

from app.acquisition.http import FetchError, FetchResult, fetch, fetch_json  # noqa: F401
from app.acquisition.politeness import HostBlocked  # noqa: F401
from app.acquisition.ssrf import SSRFBlocked, assert_safe_url  # noqa: F401

__all__ = [
    "fetch", "fetch_json", "FetchResult", "FetchError",
    "SSRFBlocked", "assert_safe_url", "HostBlocked",
]
