"""Fetcher behaviour under adversarial and failure conditions.

Outbound traffic is mocked with respx; DNS is patched so validation runs
against controlled addresses. What is *not* mocked is the policy code itself --
these tests exercise the real SSRF guard, the real politeness table and the
real redirect loop.
"""

from __future__ import annotations

import socket
from unittest.mock import patch

import httpx
import pytest
import respx
from sqlalchemy import select

from app.acquisition.http import FetchError, fetch
from app.models.ops import HostHealth

pytestmark = pytest.mark.integration


def _addrinfo(ip: str, port: int = 443):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    sockaddr = (ip, port, 0, 0) if ":" in ip else (ip, port)
    return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr)]


def route(hostname: str, path: str, method: str = "GET"):
    """Register a respx route for a logical hostname.

    The fetcher pins connections to a validated IP and carries the real
    hostname in the Host header, so the request URL respx sees contains the
    IP. Matching on Host + path therefore describes the request as the fetcher
    actually issues it -- and incidentally asserts that pinning is in effect.
    """
    return respx.route(method=method, headers={"Host": hostname}, path=path)



_REAL_GETADDRINFO = socket.getaddrinfo


class _DnsMap:
    """Resolve controlled hostnames to controlled addresses.

    Unmapped names fall through to the real resolver -- the patch is global,
    and the test database is reached by the hostname "db", so swallowing every
    unmapped lookup would break the fixtures rather than the code under test.
    """

    def __init__(self, mapping: dict[str, str]):
        self.mapping = mapping

    def __call__(self, host, port, *args, **kwargs):
        if host in self.mapping:
            return _addrinfo(self.mapping[host], port or 443)
        return _REAL_GETADDRINFO(host, port, *args, **kwargs)


@pytest.fixture
def public_dns():
    """Every test host resolves to a public address unless overridden."""
    mapping = {
        "example.com": "93.184.216.34",
        "good.example": "93.184.216.34",
        "evil.example": "93.184.216.34",
        "slow.example": "93.184.216.34",
    }
    with patch("socket.getaddrinfo", _DnsMap(mapping)):
        yield mapping


class TestRedirectSafety:
    @respx.mock
    def test_redirect_to_loopback_is_blocked(self, db, public_dns):
        """A public URL that redirects inward is the canonical SSRF bypass."""
        route("evil.example", "/start").mock(
            return_value=httpx.Response(302, headers={"location": "http://127.0.0.1/admin"})
        )

        with pytest.raises(FetchError) as exc:
            fetch(db, "https://evil.example/start", check_robots=False)

        assert exc.value.permanent is True
        assert "SSRF" in str(exc.value)

    @respx.mock
    def test_redirect_to_cloud_metadata_is_blocked(self, db, public_dns):
        route("evil.example", "/start").mock(
            return_value=httpx.Response(
                302, headers={"location": "http://169.254.169.254/latest/meta-data/"}
            )
        )
        with pytest.raises(FetchError, match="SSRF"):
            fetch(db, "https://evil.example/start", check_robots=False)

    @respx.mock
    def test_redirect_to_a_hostname_that_resolves_inward_is_blocked(self, db):
        """Blocking only IP literals would miss the DNS-based variant."""
        mapping = {"good.example": "93.184.216.34", "inside.example": "10.0.0.5"}
        route("good.example", "/start").mock(
            return_value=httpx.Response(302, headers={"location": "https://inside.example/x"})
        )
        with patch("socket.getaddrinfo", _DnsMap(mapping)):
            with pytest.raises(FetchError, match="SSRF"):
                fetch(db, "https://good.example/start", check_robots=False)

    @respx.mock
    def test_normal_redirect_is_followed_and_recorded(self, db, public_dns):
        route("good.example", "/old").mock(
            return_value=httpx.Response(301, headers={"location": "https://good.example/new"})
        )
        route("good.example", "/new").mock(
            return_value=httpx.Response(200, text="landed")
        )

        result = fetch(db, "https://good.example/old", check_robots=False)

        assert result.ok
        assert result.text == "landed"
        assert result.final_url == "https://good.example/new"
        assert result.redirect_chain == ["https://good.example/old"]

    @respx.mock
    def test_redirect_loop_terminates(self, db, public_dns):
        """A cycle is named as a cycle, and costs one hop rather than all of them.

        Spending the full redirect allowance re-requesting a URL that already
        answered is wasted politeness budget against a host that has done
        nothing wrong, and "exceeded 3 redirects" points the operator at the
        site when the cause is usually local — the bug that prompted this was
        our own canonicaliser stripping a slash the server kept restoring.
        """
        loop = route("good.example", "/loop").mock(
            return_value=httpx.Response(302, headers={"location": "https://good.example/loop"})
        )
        with pytest.raises(FetchError, match="redirect cycle"):
            fetch(db, "https://good.example/loop", max_redirects=3, check_robots=False)
        assert loop.call_count == 1

    @respx.mock
    def test_longer_cycle_is_detected_not_just_self_reference(self, db, public_dns):
        route("good.example", "/a").mock(
            return_value=httpx.Response(302, headers={"location": "https://good.example/b"})
        )
        route("good.example", "/b").mock(
            return_value=httpx.Response(302, headers={"location": "https://good.example/a"})
        )
        with pytest.raises(FetchError, match="redirect cycle"):
            fetch(db, "https://good.example/a", max_redirects=10, check_robots=False)

    @respx.mock
    def test_trailing_slash_redirect_converges(self, db, public_dns):
        """The live shape this fix came from: /company 308s to /company/.

        Before the canonicaliser stopped rewriting the path this never
        terminated, and scandit.com was unreachable in its entirety.
        """
        route("good.example", "/company").mock(
            return_value=httpx.Response(308, headers={"location": "https://good.example/company/"})
        )
        route("good.example", "/company/").mock(
            return_value=httpx.Response(200, text="the team")
        )

        result = fetch(db, "https://good.example/company", check_robots=False)

        assert result.ok
        assert result.text == "the team"
        assert result.final_url == "https://good.example/company/"


class TestResponseLimits:
    @respx.mock
    def test_oversized_body_is_truncated_not_buffered(self, db, public_dns):
        """A hostile host must not be able to exhaust the worker's memory."""
        route("good.example", "/big").mock(
            return_value=httpx.Response(200, content=b"x" * (2 * 1024 * 1024))
        )

        result = fetch(db, "https://good.example/big", max_bytes=64 * 1024, check_robots=False)

        assert result.truncated is True
        assert len(result.content) == 64 * 1024

    @respx.mock
    def test_undecodable_bytes_do_not_raise(self, db, public_dns):
        """Extraction runs on hostile input; a decode error must degrade, not fail."""
        route("good.example", "/binary").mock(
            return_value=httpx.Response(
                200, content=b"\xff\xfe\x00garbage", headers={"content-type": "text/html"}
            )
        )
        result = fetch(db, "https://good.example/binary", check_robots=False)
        assert isinstance(result.text, str)


class TestBlockHandling:
    @respx.mock
    def test_429_cools_the_host_down_and_slows_it_permanently(self, db, public_dns):
        """Retrying through a 429 is how an IP earns a permanent ban."""
        route("good.example", "/x").mock(return_value=httpx.Response(429))

        with pytest.raises(FetchError) as exc:
            fetch(db, "https://good.example/x", check_robots=False)

        assert exc.value.permanent is True, "a 429 must not be retried by the queue"
        assert exc.value.status == 429

        host = db.execute(
            select(HostHealth).where(HostHealth.hostname == "good.example")
        ).scalar_one()
        assert host.consecutive_blocks == 1
        assert host.cooldown_until is not None

        from app.config import get_settings

        assert host.min_interval_ms > get_settings().crawl_per_host_min_interval_ms, (
            "politeness interval must increase after a block"
        )

    @respx.mock
    def test_403_is_treated_as_a_block(self, db, public_dns):
        route("good.example", "/x").mock(return_value=httpx.Response(403))
        with pytest.raises(FetchError):
            fetch(db, "https://good.example/x", check_robots=False)

        host = db.execute(
            select(HostHealth).where(HostHealth.hostname == "good.example")
        ).scalar_one()
        assert host.total_blocks == 1

    @respx.mock
    def test_repeated_blocks_eventually_ban_the_host(self, db, public_dns):
        from app.acquisition import politeness

        route("good.example", "/x").mock(return_value=httpx.Response(429))

        for _ in range(politeness.BLOCKS_BEFORE_BAN):
            with pytest.raises(FetchError):
                fetch(db, "https://good.example/x", check_robots=False)
            # Clear the cooldown so the next attempt reaches the host.
            db.execute(
                HostHealth.__table__.update().values(cooldown_until=None, last_request_at=None)
            )
            db.commit()

        host = db.execute(
            select(HostHealth).where(HostHealth.hostname == "good.example")
        ).scalar_one()
        assert host.is_banned is True

        # A banned host must be refused before any request is made.
        with pytest.raises(FetchError, match="unavailable"):
            fetch(db, "https://good.example/other", check_robots=False)

    @respx.mock
    def test_transient_5xx_is_retryable(self, db, public_dns):
        """A 503 is the host struggling, not refusing -- the queue may retry."""
        route("good.example", "/x").mock(return_value=httpx.Response(503))
        with pytest.raises(FetchError) as exc:
            fetch(db, "https://good.example/x", check_robots=False)
        assert exc.value.permanent is False


class TestRobots:
    @respx.mock
    def test_disallowed_path_is_not_fetched(self, db, public_dns):
        route("good.example", "/robots.txt").mock(
            return_value=httpx.Response(200, text="User-agent: *\nDisallow: /private")
        )
        page = route("good.example", "/private/data")

        with pytest.raises(FetchError, match="robots.txt"):
            fetch(db, "https://good.example/private/data", check_robots=True)

        assert not page.called, "the disallowed URL must never be requested"

    @respx.mock
    def test_allowed_path_is_fetched(self, db, public_dns):
        route("good.example", "/robots.txt").mock(
            return_value=httpx.Response(200, text="User-agent: *\nDisallow: /private")
        )
        route("good.example", "/public").mock(
            return_value=httpx.Response(200, text="ok")
        )
        assert fetch(db, "https://good.example/public", check_robots=True).text == "ok"

    @respx.mock
    def test_crawl_delay_is_adopted_when_slower_than_our_floor(self, db, public_dns):
        route("good.example", "/robots.txt").mock(
            return_value=httpx.Response(200, text="User-agent: *\nCrawl-delay: 10")
        )
        route("good.example", "/x").mock(return_value=httpx.Response(200, text="ok"))

        fetch(db, "https://good.example/x", check_robots=True)

        host = db.execute(
            select(HostHealth).where(HostHealth.hostname == "good.example")
        ).scalar_one()
        assert host.min_interval_ms == 10_000

    @respx.mock
    def test_missing_robots_is_permissive(self, db, public_dns):
        """404 on robots.txt conventionally means no restrictions."""
        route("good.example", "/robots.txt").mock(return_value=httpx.Response(404))
        route("good.example", "/x").mock(return_value=httpx.Response(200, text="ok"))
        assert fetch(db, "https://good.example/x", check_robots=True).ok


class TestPoliteness:
    @respx.mock
    def test_first_request_creates_a_host_health_row(self, db, public_dns):
        route("good.example", "/x").mock(return_value=httpx.Response(200, text="ok"))
        fetch(db, "https://good.example/x", check_robots=False)

        host = db.execute(
            select(HostHealth).where(HostHealth.hostname == "good.example")
        ).scalar_one()
        assert host.total_requests >= 1
        assert host.consecutive_failures == 0
        assert host.avg_latency_ms is not None

    @respx.mock
    def test_transport_failure_is_counted(self, db, public_dns):
        route("good.example", "/x").mock(side_effect=httpx.ConnectError("refused"))
        with pytest.raises(FetchError, match="transport error"):
            fetch(db, "https://good.example/x", check_robots=False)

        host = db.execute(
            select(HostHealth).where(HostHealth.hostname == "good.example")
        ).scalar_one()
        assert host.consecutive_failures == 1

    @respx.mock
    def test_timeout_is_retryable(self, db, public_dns):
        route("slow.example", "/x").mock(side_effect=httpx.ReadTimeout("too slow"))
        with pytest.raises(FetchError) as exc:
            fetch(db, "https://slow.example/x", check_robots=False)
        assert exc.value.permanent is False


class TestTransientFailuresAreCounted:
    """A 503 is a failed fetch and must be accounted as one.

    The success was recorded before the transient check could raise, so a 503
    zeroed consecutive_failures, consecutive_blocks and any cooldown. A host in
    a bad deploy answering 503 to everything could never reach the failure
    threshold, and the first 503 after a cooldown expired wiped the counter
    that had produced it.
    """

    @staticmethod
    def _health(reader, hostname="good.example"):
        """Read politeness state through an *independent* session.

        Reading it back through the same session proves nothing: the fixture
        uses expire_on_commit=False and fetch() mutates the very instance in
        that session's identity map, so the assertion reads memory and passes
        even if nothing was ever committed. Verified — removing the commit from
        `_record_failure` left all of these green. The property being asserted
        is durability ("politeness state must survive even when the surrounding
        job later fails and rolls back", http.py), so it has to be read from
        the database by someone else.
        """
        from sqlalchemy import select

        from app.models.ops import HostHealth

        reader.rollback()  # start a fresh snapshot rather than reusing one
        return reader.execute(
            select(HostHealth).where(HostHealth.hostname == hostname)
        ).scalar_one_or_none()

    @respx.mock
    def test_a_503_does_not_reset_the_failure_counter(self, db, second_db, public_dns):
        route("good.example", "/a").mock(return_value=httpx.Response(200, text="ok"))
        route("good.example", "/b").mock(return_value=httpx.Response(503))

        fetch(db, "https://good.example/a", check_robots=False)
        db.rollback()  # the surrounding job fails; politeness must survive
        assert self._health(second_db).consecutive_failures == 0

        for _ in range(2):
            with pytest.raises(FetchError):
                fetch(db, "https://good.example/b", check_robots=False)
        db.rollback()  # the surrounding job fails; politeness must survive

        health = self._health(second_db)
        assert health.consecutive_failures == 2, "a 503 must count as a failure"

    @respx.mock
    def test_recovery_resets_the_counter(self, db, second_db, public_dns):
        """success -> 503 -> 503 -> success: state clears only on real success."""
        route("good.example", "/ok").mock(return_value=httpx.Response(200, text="ok"))
        route("good.example", "/bad").mock(return_value=httpx.Response(503))

        fetch(db, "https://good.example/ok", check_robots=False)
        for _ in range(2):
            with pytest.raises(FetchError):
                fetch(db, "https://good.example/bad", check_robots=False)
        db.rollback()  # the surrounding job fails; politeness must survive
        assert self._health(second_db).consecutive_failures == 2

        fetch(db, "https://good.example/ok", check_robots=False)
        db.rollback()  # the surrounding job fails; politeness must survive
        assert self._health(second_db).consecutive_failures == 0

    @respx.mock
    @pytest.mark.parametrize("status", [500, 502, 503, 504])
    def test_every_transient_status_is_treated_alike(self, db, second_db, public_dns, status):
        route("good.example", f"/s{status}").mock(return_value=httpx.Response(status))
        with pytest.raises(FetchError) as excinfo:
            fetch(db, f"https://good.example/s{status}", check_robots=False)
        db.rollback()  # the surrounding job fails; politeness must survive

        # Transient, so retryable — not marked permanent like a 403.
        assert excinfo.value.permanent is False
        assert self._health(second_db).consecutive_failures >= 1

    @respx.mock
    def test_a_200_is_still_a_success(self, db, second_db, public_dns):
        route("good.example", "/fine").mock(return_value=httpx.Response(200, text="fine"))
        result = fetch(db, "https://good.example/fine", check_robots=False)
        db.rollback()  # the surrounding job fails; politeness must survive
        assert result.ok
        assert self._health(second_db).consecutive_failures == 0


class TestRecentFetchReuse:
    """The fix for the 42.8x request amplification (D-091).

    Measured cause: successive stages, and repeat runs of the same job minutes
    apart, re-fetched pages that were already on disk. These tests assert that
    a stored copy is reused -- and, just as importantly, that it is *not*
    reused where reuse would be wrong.
    """

    @respx.mock
    def test_second_fetch_of_same_url_makes_no_request(self, db, public_dns):
        from app.core.evidence_store import store_fetch_result

        route_mock = route("example.com", "/team").mock(
            return_value=httpx.Response(200, html="<html>team</html>")
        )

        first = fetch(db, "https://example.com/team", check_robots=False)
        store_fetch_result(db, first)
        db.commit()

        before = db.execute(
            select(HostHealth.total_requests).where(HostHealth.hostname == "example.com")
        ).scalar_one()

        second = fetch(db, "https://example.com/team", check_robots=False)

        after = db.execute(
            select(HostHealth.total_requests).where(HostHealth.hostname == "example.com")
        ).scalar_one()

        assert second.content == first.content
        assert after == before, "a cached fetch must not consume a politeness slot"
        assert route_mock.call_count == 1, "the second fetch went to the network"

    @respx.mock
    def test_cache_hit_is_counted(self, db, public_dns):
        """Amplification must stay measurable, not merely be fixed once."""
        from app.core.evidence_store import store_fetch_result

        route("example.com", "/about").mock(
            return_value=httpx.Response(200, html="<html>about</html>")
        )

        stored = fetch(db, "https://example.com/about", check_robots=False)
        store_fetch_result(db, stored)
        db.commit()

        fetch(db, "https://example.com/about", check_robots=False)
        db.flush()

        hits = db.execute(
            select(HostHealth.total_cache_hits).where(HostHealth.hostname == "example.com")
        ).scalar_one()
        assert hits == 1

    @respx.mock
    def test_max_age_none_forces_the_network(self, db, public_dns):
        """Domain verification asks whether the host answers *now*."""
        from app.core.evidence_store import store_fetch_result

        route_mock = route("example.com", "/").mock(
            return_value=httpx.Response(200, html="<html>home</html>")
        )

        first = fetch(db, "https://example.com/", check_robots=False)
        store_fetch_result(db, first)
        db.commit()

        fetch(db, "https://example.com/", check_robots=False, max_age=None)

        assert route_mock.call_count == 2, "max_age=None must bypass the cache"

    @respx.mock
    def test_stale_document_is_refetched(self, db, public_dns):
        """Reuse is bounded by age, so freshness is preserved."""
        from datetime import datetime, timedelta, timezone

        from app.core.evidence_store import store_fetch_result
        from app.models.evidence import RawDocument

        route_mock = route("example.com", "/news").mock(
            return_value=httpx.Response(200, html="<html>news</html>")
        )

        first = fetch(db, "https://example.com/news", check_robots=False)
        document = store_fetch_result(db, first)
        document.fetched_at = datetime.now(timezone.utc) - timedelta(days=3)
        db.commit()

        fetch(db, "https://example.com/news", check_robots=False)

        assert route_mock.call_count == 2, "a stale copy must not be served"

    @respx.mock
    def test_error_responses_are_never_served_from_cache(self, db, public_dns):
        """Replaying a 404 would make a transient failure permanent."""
        from app.core.evidence_store import store_fetch_result

        route("example.com", "/gone").mock(return_value=httpx.Response(404, html="nope"))

        missing = fetch(db, "https://example.com/gone", check_robots=False)
        store_fetch_result(db, missing)
        db.commit()

        # Re-mocking the same route keeps respx's existing call counter, so the
        # status is the assertion that matters: a replayed 404 could not become
        # a 200.
        route("example.com", "/gone").mock(
            return_value=httpx.Response(200, html="<html>back</html>")
        )
        again = fetch(db, "https://example.com/gone", check_robots=False)

        assert again.status_code == 200, "a stored 404 was replayed instead of refetched"
        assert b"back" in again.content

    @respx.mock
    def test_a_different_url_on_the_same_host_is_not_confused(self, db, public_dns):
        """The cache keys on the URL, not the host."""
        from app.core.evidence_store import store_fetch_result

        route("example.com", "/one").mock(return_value=httpx.Response(200, html="one"))
        route("example.com", "/two").mock(return_value=httpx.Response(200, html="two"))

        first = fetch(db, "https://example.com/one", check_robots=False)
        store_fetch_result(db, first)
        db.commit()

        second = fetch(db, "https://example.com/two", check_robots=False)
        assert b"two" in second.content

    @respx.mock
    def test_redirecting_apex_is_reused(self, db, public_dns):
        """The measured www/apex duplication (D-091).

        A document is stored under its *final* URL, so a request for the
        redirecting apex would miss a cache keyed only on the canonical URL --
        and re-pay for the redirect every time. 95 apex hosts spent 3,442
        requests and stored no document of their own this way.
        """
        from app.core.evidence_store import store_fetch_result

        public_dns["www.example.com"] = "93.184.216.34"

        apex = route("example.com", "/").mock(
            return_value=httpx.Response(301, headers={"location": "https://www.example.com/"})
        )
        www = route("www.example.com", "/").mock(
            return_value=httpx.Response(200, html="<html>home</html>")
        )

        first = fetch(db, "https://example.com/", check_robots=False)
        store_fetch_result(db, first)
        db.commit()

        assert apex.call_count == 1 and www.call_count == 1

        second = fetch(db, "https://example.com/", check_robots=False)

        assert second.content == first.content
        assert apex.call_count == 1, "the redirect hop was paid for twice"
        assert www.call_count == 1, "the redirect target was fetched twice"
