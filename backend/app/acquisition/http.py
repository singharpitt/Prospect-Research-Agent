"""The safe HTTP fetcher -- the only sanctioned way to make an outbound request.

Everything the platform fetches goes through :func:`fetch`. Nothing else in the
codebase constructs an HTTP client, because every guarantee below depends on
being unbypassable:

* **SSRF validation** on the initial URL *and* on every redirect hop.
* **IP pinning**: the connection is made to a validated address, not by
  re-resolving the hostname after the check.
* **Per-host politeness** enforced through the shared ``host_health`` table.
* **robots.txt** consulted and cached.
* **Hard response cap** -- the body is streamed and abandoned at the limit, so
  a malicious or misconfigured host cannot exhaust the worker's memory.
* **Block detection**: 403/429 puts the host into cooldown instead of
  triggering a retry storm.

The client is synchronous by deliberate choice (D-008): throughput here is
bounded by politeness delays, not by concurrency, and synchronous code keeps
the transaction and idempotency reasoning simple.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.acquisition import politeness
from app.acquisition.proxy import ProxyPool, pool_from_setting
from app.acquisition.ssrf import SSRFBlocked, assert_safe_url
from app.config import get_settings
from app.logging_setup import get_logger

log = get_logger(__name__)

# Statuses that mean "stop asking", not "try again harder".
BLOCK_STATUSES = frozenset({401, 403, 429})
# Statuses worth one more attempt later.
TRANSIENT_STATUSES = frozenset({408, 425, 500, 502, 503, 504, 522, 524})

DEFAULT_MAX_REDIRECTS = 5

# How recently a stored copy of a URL must have been fetched for a caller to be
# handed it instead of a new request. Measured cause of the 42.8x amplification
# (D-091): the same page was re-fetched by successive stages, and by repeat runs
# of the same job minutes apart, because nothing consulted what was already on
# disk. A page that was fetched within this window cannot have changed in a way
# that matters to extraction, and asking again is pure cost to us and to the host.
FRESH_FETCH_TTL = timedelta(hours=6)


class FetchError(Exception):
    """A fetch failed. ``permanent`` decides whether the job may retry.

    ``retry_after`` says *when*, for the case that is neither "try again now"
    nor "never": a host in cooldown will answer perfectly well once the
    cooldown expires, and a job that gives up in the meantime is lost for a
    reason that fixes itself.
    """

    def __init__(
        self,
        message: str,
        *,
        permanent: bool = False,
        status: int | None = None,
        retry_after: "datetime | None" = None,
    ):
        self.permanent = permanent
        self.status = status
        self.retry_after = retry_after
        super().__init__(message)


@dataclass
class FetchResult:
    url: str
    final_url: str
    status_code: int
    content: bytes
    headers: dict[str, str]
    content_type: str | None
    elapsed_ms: float
    redirect_chain: list[str] = field(default_factory=list)
    truncated: bool = False
    hostname: str = ""

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300

    @property
    def text(self) -> str:
        """Decoded body. Never raises -- undecodable bytes are replaced.

        Extraction runs on hostile input; a UnicodeDecodeError here would turn
        a bad page into a failed job instead of a low-quality one.
        """
        charset = "utf-8"
        if self.content_type and "charset=" in self.content_type:
            charset = self.content_type.split("charset=", 1)[1].split(";")[0].strip() or "utf-8"
        try:
            return self.content.decode(charset, errors="replace")
        except LookupError:
            return self.content.decode("utf-8", errors="replace")


#: Built once from settings. None means "not yet built"; the pool itself may be
#: empty (falsy), which is the default.
_PROXY_POOL: "ProxyPool | None" = None


def _proxy_for_request() -> str | None:
    """The next proxy URL when the pool is enabled and non-empty, else None."""
    global _PROXY_POOL
    settings = get_settings()
    if not settings.http_proxy_enabled:
        return None
    if _PROXY_POOL is None:
        _PROXY_POOL = pool_from_setting(settings.http_proxies)
    return _PROXY_POOL.next()


def _build_client(timeout: float) -> httpx.Client:
    settings = get_settings()
    return httpx.Client(
        # Off by default. When enabled, egress is spread over the pool; the
        # per-hop SSRF re-validation in _request_once still runs regardless.
        proxy=_proxy_for_request(),
        timeout=httpx.Timeout(timeout, connect=min(10.0, timeout)),
        # Redirects are handled manually so each hop is re-validated.
        follow_redirects=False,
        http2=True,
        limits=httpx.Limits(
            max_connections=settings.crawl_global_concurrency,
            max_keepalive_connections=settings.crawl_global_concurrency,
            keepalive_expiry=30.0,
        ),
        headers={
            "User-Agent": settings.crawl_user_agent,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            # Accept-Encoding is deliberately NOT set here. httpx advertises
            # exactly the encodings it has decoders installed for; overriding
            # it to include br made servers return brotli that httpx could not
            # decode, handing the extractor compressed bytes as if they were
            # HTML.
        },
        # Never trust ambient proxy configuration for a security-sensitive
        # fetcher; it would silently defeat IP pinning.
        trust_env=False,
    )


def _stream_capped(response: httpx.Response, max_bytes: int) -> tuple[bytes, bool]:
    """Read a response body up to ``max_bytes``, reporting truncation."""
    chunks: list[bytes] = []
    total = 0
    truncated = False
    for chunk in response.iter_bytes():
        chunks.append(chunk)
        total += len(chunk)
        if total >= max_bytes:
            truncated = True
            break
    body = b"".join(chunks)[:max_bytes]
    return body, truncated


def _request_once(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    max_bytes: int,
    extra_headers: dict[str, str] | None = None,
) -> tuple[httpx.Response, bytes, bool, str]:
    """One validated, IP-pinned request. No redirect following.

    Returns ``(response, body, truncated, hostname)``.
    """
    target = assert_safe_url(url)

    # Connect to the validated address while presenting the real hostname for
    # SNI, certificate verification and the Host header. Re-resolving the name
    # here instead would reopen the rebinding window the check just closed.
    pinned = httpx.URL(target.url).copy_with(host=target.ip, port=target.port)
    headers = {"Host": target.hostname}
    if extra_headers:
        headers.update(extra_headers)

    with client.stream(
        method,
        pinned,
        headers=headers,
        extensions={"sni_hostname": target.hostname},
    ) as response:
        body, truncated = _stream_capped(response, max_bytes)

    return response, body, truncated, target.hostname


def fetch(
    session: Session,
    url: str,
    *,
    method: str = "GET",
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    max_bytes: int | None = None,
    timeout: float | None = None,
    check_robots: bool = True,
    extra_headers: dict[str, str] | None = None,
    max_age: "timedelta | None" = FRESH_FETCH_TTL,
) -> FetchResult:
    """Fetch a URL safely and politely.

    Raises :class:`FetchError` on failure. ``FetchError.permanent`` tells the
    caller whether a retry could ever help -- retrying a 403 or an SSRF
    rejection only wastes budget and antagonises the host.

    ``max_age`` serves a recently stored copy instead of making a request. Pass
    ``None`` to force the network -- domain verification does, because it is
    asking whether the host answers *now*, not what it said earlier.
    """
    settings = get_settings()
    max_bytes = max_bytes or settings.crawl_max_response_bytes
    timeout = timeout or settings.crawl_timeout_seconds

    if max_age is not None:
        cached = _recent_document(session, url, max_age, max_bytes)
        if cached is not None:
            log.debug("fetch.cache_hit", url=url, age_ttl_hours=max_age.total_seconds() / 3600)
            _record_cache_hit(session, cached.hostname or "")
            return cached

    try:
        target = assert_safe_url(url)
    except SSRFBlocked as exc:
        raise FetchError(f"blocked by SSRF policy: {exc.reason}", permanent=True) from exc

    if check_robots:
        _ensure_robots(session, target.hostname, timeout=timeout, max_bytes=max_bytes)
        allowed, reason = politeness.robots_allows(session, target.url)
        if not allowed:
            raise FetchError(f"robots.txt disallows this URL: {reason}", permanent=True)

    current_url = target.url
    redirect_chain: list[str] = []
    started = time.monotonic()

    with _build_client(timeout) as client:
        for hop in range(max_redirects + 1):
            hostname = httpx.URL(current_url).host

            # Politeness is reserved per hop, because a redirect can cross
            # hosts and the new host has its own budget.
            wait = _reserve(session, hostname)
            if wait > 0:
                time.sleep(wait)

            hop_started = time.monotonic()
            try:
                response, body, truncated, hostname = _request_once(
                    client, method, current_url,
                    max_bytes=max_bytes, extra_headers=extra_headers,
                )
            except SSRFBlocked as exc:
                # A public URL that redirects inward is a real attack shape,
                # so this is logged loudly rather than treated as a dull error.
                log.warning(
                    "fetch.redirect_blocked",
                    url=current_url, reason=exc.reason, hop=hop,
                )
                _record_failure(session, hostname, f"ssrf: {exc.reason}")
                raise FetchError(
                    f"redirect blocked by SSRF policy: {exc.reason}", permanent=True
                ) from exc
            except httpx.TimeoutException as exc:
                _record_failure(session, hostname, "timeout")
                raise FetchError(f"timeout after {timeout}s: {exc}") from exc
            except httpx.HTTPError as exc:
                _record_failure(session, hostname, type(exc).__name__)
                raise FetchError(f"transport error: {type(exc).__name__}: {exc}") from exc

            latency_ms = (time.monotonic() - hop_started) * 1000

            if response.status_code in BLOCK_STATUSES:
                _record_block(session, hostname, response.status_code)
                raise FetchError(
                    f"host refused the request (HTTP {response.status_code})",
                    permanent=True,
                    status=response.status_code,
                )

            # A 5xx is a failed fetch, and recording it as a success here
            # zeroed consecutive_failures, consecutive_blocks and any cooldown
            # before the transient check below could raise. A host in a bad
            # deploy answering 503 to everything could therefore never reach
            # the failure threshold, so the crawler kept hammering it — and the
            # first 503 after a cooldown expired wiped the very counter that
            # had produced the cooldown.
            if response.status_code in TRANSIENT_STATUSES:
                _record_failure(session, hostname, f"http_{response.status_code}")
                raise FetchError(
                    f"transient upstream error (HTTP {response.status_code})",
                    status=response.status_code,
                )

            _record_success(session, hostname, latency_ms)

            if response.is_redirect:
                if hop >= max_redirects:
                    # Falling through here would return the 3xx itself as if it
                    # were the fetched document, handing the extractor a
                    # redirect stub and recording it as a successful fetch.
                    raise FetchError(
                        f"exceeded {max_redirects} redirects", permanent=True
                    )
                location = response.headers.get("location")
                if not location:
                    raise FetchError("redirect response without a Location header")
                next_url = str(httpx.URL(current_url).join(location))
                if next_url in redirect_chain or next_url == current_url:
                    # A cycle will never resolve, so spending the remaining
                    # hops on it wastes this host's politeness budget and looks
                    # like hammering. Naming the cycle also beats reporting
                    # "exceeded N redirects", which reads as the site's fault
                    # when it is usually ours: the loop that exposed this came
                    # from our own canonicaliser stripping a trailing slash the
                    # server kept restoring.
                    raise FetchError(
                        f"redirect cycle: {current_url} -> {next_url}",
                        permanent=True,
                    )
                redirect_chain.append(current_url)
                current_url = next_url
                continue

            return FetchResult(
                url=target.url,
                final_url=current_url,
                status_code=response.status_code,
                content=body,
                headers={k.lower(): v for k, v in response.headers.items()},
                content_type=response.headers.get("content-type"),
                elapsed_ms=(time.monotonic() - started) * 1000,
                redirect_chain=redirect_chain,
                truncated=truncated,
                hostname=hostname,
            )

    # Unreachable: the loop either returns, raises, or continues, and the
    # redirect-exhaustion case is handled inside it.
    raise AssertionError("fetch loop exited without a result")  # pragma: no cover


def _recent_document(session: Session, url: str, ttl: timedelta, max_bytes: int):
    """Return a recently stored copy of ``url``, or None.

    Imported lazily: ``evidence_store`` imports this module for ``FetchResult``,
    so a module-level import would be circular.
    """
    from app.core.evidence_store import read_document, sha256_hex
    from app.core.normalize import canonical_url
    from app.models.evidence import RawDocument
    from sqlalchemy import or_, select

    canonical = canonical_url(url) or url
    cutoff = datetime.now(timezone.utc) - ttl

    # Documents are keyed by *final* URL, so a request for a redirecting apex
    # (dropbox.com -> www.dropbox.com) is stored under the www name and would
    # miss on the requested URL alone. That miss is precisely the measured
    # www/apex duplication: 95 apex hosts spent 3,442 requests and stored zero
    # documents of their own. Matching the request URL as well as the canonical
    # one is what lets the second stage reuse the first stage's redirect.
    document = session.execute(
        select(RawDocument)
        .where(
            or_(
                RawDocument.url_sha256 == sha256_hex(canonical),
                RawDocument.url == url,
            ),
            RawDocument.fetched_at >= cutoff,
            # Only a success may be served from cache. Replaying a 404 or a
            # block would make a transient failure permanent, and the caller
            # could never discover that the page had come back.
            RawDocument.http_status >= 200,
            RawDocument.http_status < 300,
        )
        .order_by(RawDocument.fetched_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    if document is None:
        return None

    # A document truncated at a smaller cap than this caller asked for is not a
    # substitute for it. Domain verification stores at 512KB; buyer and contact
    # extraction ask for 1MB, and a team page's tail is exactly where the people
    # are. Serving the short copy silently degrades extraction rather than
    # failing, so the truncated ones are a cache miss for a larger request.
    if (document.response_meta or {}).get("truncated") and document.byte_size < max_bytes:
        return None

    try:
        content = read_document(document)
    except (OSError, ValueError) as exc:
        # The row survives without its blob after an evidence purge. That is a
        # cache miss, not an error -- fall through to the network.
        log.info("fetch.cache_blob_missing", url=canonical, error=str(exc)[:200])
        return None

    meta = document.response_meta or {}
    return FetchResult(
        url=document.url,
        final_url=meta.get("final_url") or document.url,
        status_code=document.http_status,
        content=content,
        headers=meta.get("headers") or {},
        content_type=document.content_type,
        elapsed_ms=0.0,
        redirect_chain=list(meta.get("redirect_chain") or []),
        truncated=bool(meta.get("truncated")),
        hostname=document.hostname or "",
    )


def _ensure_robots(session: Session, hostname: str, *, timeout: float, max_bytes: int) -> None:
    """Fetch and cache robots.txt if it is missing or stale.

    Failures are recorded rather than raised: an unreachable robots.txt
    conventionally means "no restrictions", and refusing to crawl the whole
    host because one file 404s would be wrong.
    """
    if not politeness.robots_needs_refresh(session, hostname):
        return

    robots_url = f"https://{hostname}/robots.txt"
    try:
        wait = _reserve(session, hostname)
        if wait > 0:
            time.sleep(wait)
        with _build_client(min(timeout, 10.0)) as client:
            response, body, _, _ = _request_once(
                client, "GET", robots_url, max_bytes=min(max_bytes, 512 * 1024)
            )
        if response.status_code == 200:
            politeness.store_robots(session, hostname, body.decode("utf-8", errors="replace"))
        else:
            # 404 means no restrictions; store an empty file so it is not
            # refetched on every request.
            politeness.store_robots(session, hostname, "")
        session.commit()
    except politeness.HostBlocked:
        raise
    except Exception as exc:  # noqa: BLE001 - robots must never break a fetch
        log.info("robots.fetch_failed", hostname=hostname, error=str(exc)[:200])
        politeness.store_robots(session, hostname, None, failed=True)
        session.commit()


# --- host_health updates -------------------------------------------------
# Each runs in its own committed transaction. Politeness state must survive
# even when the surrounding job later fails and rolls back -- otherwise a
# failing job would erase the record of the requests it already made.


def _reserve(session: Session, hostname: str) -> float:
    try:
        wait = politeness.reserve_slot(session, hostname)
        session.commit()
        return wait
    except politeness.HostBlocked as exc:
        session.rollback()
        # A cooldown is temporary and says exactly when it ends, so the job
        # waits rather than dying. Treating it as permanent turned a host's
        # ten-minute outage into the permanent loss of every queued job for
        # that host — and counting 5xx as failures, which is correct, is what
        # made a transient outage able to reach the cooldown threshold at all.
        # Only a ban, which has no expiry, is permanent.
        raise FetchError(
            f"host unavailable: {exc.reason}",
            permanent=exc.retry_after is None,
            retry_after=exc.retry_after,
        ) from exc
    except Exception:
        session.rollback()
        raise


def _record_cache_hit(session: Session, hostname: str) -> None:
    """Count an avoided request. Never commits.

    A cache hit happens inside the caller's transaction and makes no network
    call, so unlike the politeness recorders this must not commit -- doing so
    would publish half of the caller's work. A lost counter on rollback is
    acceptable; a partially committed job is not.
    """
    try:
        politeness.record_cache_hit(session, hostname)
    except Exception:  # pragma: no cover - a metric must never break a fetch
        log.info("fetch.cache_hit_uncounted", hostname=hostname)


def _record_success(session: Session, hostname: str, latency_ms: float) -> None:
    politeness.record_success(session, hostname, latency_ms)
    session.commit()


def _record_failure(session: Session, hostname: str, reason: str) -> None:
    try:
        politeness.record_failure(session, hostname, reason)
        session.commit()
    except Exception:  # pragma: no cover - never mask the original error
        session.rollback()


def _record_block(session: Session, hostname: str, status: int) -> None:
    try:
        politeness.record_block(session, hostname, status)
        session.commit()
    except Exception:  # pragma: no cover
        session.rollback()


def fetch_json(session: Session, url: str, **kwargs: Any) -> Any:
    """Fetch and parse JSON. Used by the structured API sources."""
    import json

    result = fetch(session, url, **kwargs)
    if not result.ok:
        raise FetchError(f"unexpected status {result.status_code}", status=result.status_code)
    if result.truncated:
        raise FetchError("JSON response exceeded the size cap", permanent=True)
    try:
        return json.loads(result.text)
    except (json.JSONDecodeError, ValueError) as exc:
        raise FetchError(f"response was not valid JSON: {exc}", permanent=True) from exc


def fetch_result_timestamp() -> datetime:
    return datetime.now(timezone.utc)
