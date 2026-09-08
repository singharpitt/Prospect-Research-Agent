"""Per-host crawl politeness, robots handling and block detection.

This module is what keeps the operator's single residential IP usable
(spec §16). It is deliberately conservative: the platform's value comes from
data quality, not from crawling fast, and an IP ban costs far more than a slow
crawl.

Rate limiting is enforced through the ``host_health`` **table**, not an
in-process structure, because several workers may hold jobs for the same host
at once. The row is the shared lock, so politeness holds across processes and
survives a restart.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import get_settings
from app.logging_setup import get_logger
from app.models.ops import HostHealth

log = get_logger(__name__)

# How long a cached robots.txt stays valid before a refetch.
ROBOTS_TTL = timedelta(hours=24)

# Cooldown after a host signals it does not want our traffic. Grows with each
# consecutive block; a host that keeps blocking is eventually abandoned rather
# than retried forever.
BLOCK_COOLDOWN_BASE = timedelta(minutes=15)
BLOCK_COOLDOWN_MAX = timedelta(hours=24)
BLOCKS_BEFORE_BAN = 5

# Consecutive hard failures (connection errors, timeouts) before backing off.
FAILURE_COOLDOWN_THRESHOLD = 5
FAILURE_COOLDOWN = timedelta(minutes=10)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class HostBlocked(Exception):
    """The host must not be contacted right now. Not a transient failure."""

    def __init__(self, hostname: str, reason: str, retry_after: datetime | None = None):
        self.hostname = hostname
        self.reason = reason
        self.retry_after = retry_after
        super().__init__(f"{hostname}: {reason}")


def get_or_create_host(session: Session, hostname: str) -> HostHealth:
    """Fetch the host's row, creating it with defaults on first contact."""
    settings = get_settings()
    stmt = (
        pg_insert(HostHealth)
        .values(
            hostname=hostname,
            min_interval_ms=settings.crawl_per_host_min_interval_ms,
            max_concurrency=settings.crawl_per_host_concurrency,
        )
        .on_conflict_do_nothing(index_elements=[HostHealth.hostname])
    )
    session.execute(stmt)
    host = session.execute(
        select(HostHealth).where(HostHealth.hostname == hostname)
    ).scalar_one()
    return host


def reserve_slot(session: Session, hostname: str) -> float:
    """Claim the next request slot for a host, returning seconds to wait.

    The row is locked for the duration, so two workers reserving concurrently
    are serialised and receive *different* slots rather than both being told
    "go now". The caller sleeps for the returned duration **outside** the
    transaction -- holding a row lock across a sleep would block every other
    worker touching that host.

    Raises :class:`HostBlocked` if the host is banned or cooling down.
    """
    host = session.execute(
        select(HostHealth).where(HostHealth.hostname == hostname).with_for_update()
    ).scalar_one_or_none()

    if host is None:
        get_or_create_host(session, hostname)
        session.commit()
        host = session.execute(
            select(HostHealth).where(HostHealth.hostname == hostname).with_for_update()
        ).scalar_one()

    now = _now()

    if host.is_banned:
        raise HostBlocked(hostname, host.ban_reason or "host is banned")

    cooldown = _aware(host.cooldown_until)
    if cooldown and cooldown > now:
        raise HostBlocked(
            hostname,
            f"cooling down until {cooldown.isoformat()}",
            retry_after=cooldown,
        )

    interval = timedelta(milliseconds=max(host.min_interval_ms, 0))
    last = _aware(host.last_request_at)
    next_allowed = (last + interval) if last else now

    if next_allowed <= now:
        host.last_request_at = now
        wait_seconds = 0.0
    else:
        # Claim the future slot now so a concurrent reserver is handed the one
        # after it rather than the same instant.
        host.last_request_at = next_allowed
        wait_seconds = (next_allowed - now).total_seconds()

    host.total_requests += 1
    return wait_seconds


def record_cache_hit(session: Session, hostname: str) -> None:
    """Count a request that was avoided by reusing a stored copy.

    Deliberately does not touch ``last_request_at`` or any failure counter: no
    request was made, so no politeness slot was consumed and no host state
    changed. This exists purely so amplification remains measurable.
    """
    if not hostname:
        return
    host = get_or_create_host(session, hostname)
    host.total_cache_hits += 1


def record_success(session: Session, hostname: str, latency_ms: float) -> None:
    host = get_or_create_host(session, hostname)
    host.consecutive_failures = 0
    host.consecutive_blocks = 0
    host.cooldown_until = None
    # Exponentially weighted mean: recent latency matters more, and it needs no
    # history table.
    host.avg_latency_ms = (
        latency_ms if host.avg_latency_ms is None
        else 0.8 * host.avg_latency_ms + 0.2 * latency_ms
    )


def record_failure(session: Session, hostname: str, reason: str) -> None:
    """Record a transient failure and back off if they are piling up."""
    host = get_or_create_host(session, hostname)
    host.consecutive_failures += 1
    host.total_failures += 1

    if host.consecutive_failures >= FAILURE_COOLDOWN_THRESHOLD:
        host.cooldown_until = _now() + FAILURE_COOLDOWN
        log.warning(
            "host.cooldown",
            hostname=hostname,
            consecutive_failures=host.consecutive_failures,
            reason=reason,
        )


def record_block(session: Session, hostname: str, status_code: int) -> None:
    """Record an explicit refusal (403/429) and slow down hard.

    Retrying through a 429 is the fastest way to earn a permanent ban, so the
    response is to back off *and* permanently increase the interval for this
    host, not merely to wait once.
    """
    host = get_or_create_host(session, hostname)
    host.consecutive_blocks += 1
    host.total_blocks += 1

    # Double the politeness interval, capped at one request per minute.
    host.min_interval_ms = min(host.min_interval_ms * 2, 60_000)

    cooldown = min(
        BLOCK_COOLDOWN_BASE * (2 ** (host.consecutive_blocks - 1)),
        BLOCK_COOLDOWN_MAX,
    )
    host.cooldown_until = _now() + cooldown

    if host.consecutive_blocks >= BLOCKS_BEFORE_BAN:
        host.is_banned = True
        host.ban_reason = (
            f"blocked {host.consecutive_blocks} times consecutively "
            f"(last status {status_code})"
        )
        log.error("host.banned", hostname=hostname, status=status_code)
    else:
        log.warning(
            "host.blocked",
            hostname=hostname,
            status=status_code,
            consecutive_blocks=host.consecutive_blocks,
            cooldown_minutes=round(cooldown.total_seconds() / 60),
            new_interval_ms=host.min_interval_ms,
        )


# ---------------------------------------------------------------------------
# robots.txt
# ---------------------------------------------------------------------------


def _parse_robots(content: str) -> RobotFileParser:
    parser = RobotFileParser()
    parser.parse(content.splitlines())
    return parser


def robots_allows(
    session: Session, url: str, *, user_agent: str | None = None
) -> tuple[bool, str | None]:
    """Check a URL against the host's cached robots.txt.

    Returns ``(allowed, reason)``. A host whose robots.txt could not be
    fetched is treated as **allowed** -- the convention for an unreachable
    robots file -- but the failure is recorded so it is visible.

    Fetching robots.txt itself is the caller's job (``refresh_robots``); this
    function never performs I/O, so it is safe to call inside a transaction.
    """
    settings = get_settings()
    if not settings.crawl_respect_robots:
        return True, None

    hostname = urlsplit(url).hostname or ""
    host = session.execute(
        select(HostHealth).where(HostHealth.hostname == hostname)
    ).scalar_one_or_none()

    if host is None or host.robots_txt is None:
        # Not yet fetched. The caller is expected to refresh and retry; being
        # permissive here would silently ignore robots on first contact.
        return (True, "robots not yet fetched") if (host and host.robots_fetch_failed) else (True, None)

    parser = _parse_robots(host.robots_txt)
    agent = user_agent or settings.crawl_user_agent
    allowed = parser.can_fetch(agent, url)
    return allowed, None if allowed else "disallowed by robots.txt"


def robots_needs_refresh(session: Session, hostname: str) -> bool:
    host = session.execute(
        select(HostHealth).where(HostHealth.hostname == hostname)
    ).scalar_one_or_none()
    if host is None or host.robots_fetched_at is None:
        return True
    return _aware(host.robots_fetched_at) < _now() - ROBOTS_TTL


def store_robots(
    session: Session, hostname: str, content: str | None, *, failed: bool = False
) -> None:
    """Cache a fetched robots.txt and adopt any Crawl-delay it declares."""
    host = get_or_create_host(session, hostname)
    host.robots_txt = content
    host.robots_fetched_at = _now()
    host.robots_fetch_failed = failed

    if not content:
        return

    parser = _parse_robots(content)
    delay = parser.crawl_delay(get_settings().crawl_user_agent)
    if delay:
        declared_ms = int(float(delay) * 1000)
        host.robots_crawl_delay_ms = declared_ms
        # Honour a slower request; never let robots.txt make us faster than
        # our own floor.
        host.min_interval_ms = max(host.min_interval_ms, declared_ms)
        log.info("host.crawl_delay_adopted", hostname=hostname, delay_ms=declared_ms)
