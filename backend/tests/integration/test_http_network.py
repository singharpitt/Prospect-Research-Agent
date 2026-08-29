"""Real-network tests for the fetcher.

Marked ``network`` and skipped by default. They exist because the IP-pinning
approach -- connect to a validated address while presenting the real hostname
for SNI and certificate verification -- either works against real TLS servers
or it does not, and no mock can answer that question.

Run explicitly:  pytest -m network
"""

from __future__ import annotations

import pytest

from app.acquisition.http import FetchError, fetch
from app.models.ops import HostHealth

pytestmark = [pytest.mark.integration, pytest.mark.network]


def test_https_fetch_with_pinned_ip_passes_tls_verification(db):
    """The load-bearing test: pinning must not break certificate validation."""
    result = fetch(db, "https://example.com/", check_robots=False)

    assert result.ok, f"expected 2xx, got {result.status_code}"
    assert result.hostname == "example.com"
    assert "example" in result.text.lower()
    assert result.elapsed_ms > 0


def test_http_fetch_works(db):
    result = fetch(db, "http://example.com/", check_robots=False)
    assert result.status_code in (200, 301, 302)


def test_robots_is_fetched_and_cached(db):
    from sqlalchemy import select

    fetch(db, "https://example.com/", check_robots=True)

    host = db.execute(
        select(HostHealth).where(HostHealth.hostname == "example.com")
    ).scalar_one()
    assert host.robots_fetched_at is not None
    assert host.total_requests >= 1


def test_politeness_delay_is_actually_applied(db, monkeypatch):
    """Two requests to one host must be separated by the configured interval."""
    import time

    from app.config import get_settings
    from app.models.ops import HostHealth as _HostHealth

    # Assert against a realistic production interval, not the shortened one the
    # rest of the suite runs with.
    settings = get_settings()
    monkeypatch.setattr(settings, "crawl_per_host_min_interval_ms", 1500, raising=False)
    db.execute(_HostHealth.__table__.delete())
    db.commit()

    fetch(db, "https://example.com/", check_robots=False)
    started = time.monotonic()
    fetch(db, "https://example.com/", check_robots=False)
    elapsed_ms = (time.monotonic() - started) * 1000

    from app.config import get_settings

    expected = get_settings().crawl_per_host_min_interval_ms
    assert elapsed_ms >= expected * 0.8, (
        f"second request came after {elapsed_ms:.0f}ms, "
        f"expected at least ~{expected}ms of politeness delay"
    )


def test_json_fetch(db):
    """A real structured-API shape, of the kind the ATS adapters consume."""
    data = fetch_json_helper(db)
    assert isinstance(data, (dict, list))


def fetch_json_helper(db):
    from app.acquisition.http import fetch_json

    return fetch_json(db, "https://api.github.com/repos/python/cpython", check_robots=False)


def test_ssrf_block_is_permanent_and_makes_no_request(db):
    with pytest.raises(FetchError) as exc:
        fetch(db, "http://169.254.169.254/latest/meta-data/", check_robots=False)
    assert exc.value.permanent is True
    assert "SSRF" in str(exc.value)
