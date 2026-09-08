"""Request amplification: the operational guard for acquisition scaling.

The audit measured 42.8 actual HTTP requests per distinct URL (D-091). Scaling
intake before that is understood multiplies network load rather than coverage,
so amplification is reported alongside every ramp and the guard fails a scale-up
rather than letting it proceed silently.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.evidence import RawDocument
from app.models.ops import HostHealth, SystemMetric

# Above this, scaling stops. Not a target -- a stop line. The measured value
# before any fix was 42.8; a healthy crawl re-reads a page a handful of times
# across stages at most.
MAX_SAFE_AMPLIFICATION = 5.0

# The guard judges *recent* behaviour, not lifetime history.
#
# host_health counters are cumulative and cannot be worked off: the 18,398
# requests spent before the fix stay in them forever. A lifetime ratio therefore
# reports 23x while the crawler is actually running at 4x, and would refuse to
# ever let intake run again -- the guard would silently disable the very thing
# it exists to protect.
#
# Measuring the window is harder than it looks, and the first attempt was wrong
# in the dangerous direction. Counting rows in `raw_documents` cannot work:
# `store_fetch_result` deduplicates on (url, content), so re-fetching one URL
# fifty times creates ONE row. Rows-per-URL is therefore pinned near 1.0 by
# construction -- it reported "safe" at a real 23x, and reported "safe" in a
# test that simulated a 10,000x crawler. It was also blind to the largest waste
# category by definition: 298 hosts spent 5,260 requests and stored no document
# at all, contributing to neither numerator nor denominator.
#
# The only honest numerator is host_health.total_requests, which counts real
# network calls. Those counters have no per-request timestamp, so a delta needs
# a snapshot: SNAPSHOT_KEY records (requests, urls) periodically and the guard
# divides the change in requests by the change in distinct URLs since then.
RECENT_WINDOW = timedelta(hours=24)
SNAPSHOT_KEY = "amplification_snapshot"


@dataclass
class Amplification:
    distinct_urls: int
    recorded_fetches: int
    http_requests: int
    cache_hits: int
    #: Requests made since the last snapshot (host_health delta).
    window_requests: int = 0
    #: Distinct URLs gained since the last snapshot.
    window_urls: int = 0
    #: True when no snapshot exists yet, so no delta can be computed.
    window_is_unknown: bool = True

    @property
    def per_distinct_url(self) -> float:
        return self.http_requests / self.distinct_urls if self.distinct_urls else 0.0

    @property
    def per_recorded_fetch(self) -> float:
        return self.http_requests / self.recorded_fetches if self.recorded_fetches else 0.0

    @property
    def reuse_rate(self) -> float:
        """Share of would-be requests served from stored copies."""
        attempted = self.http_requests + self.cache_hits
        return self.cache_hits / attempted if attempted else 0.0

    @property
    def recent_amplification(self) -> float:
        """Real HTTP requests per newly discovered URL since the last snapshot.

        Requests without new coverage is the failure mode itself, so a window
        that spent requests and gained no URL is infinitely amplifying, not
        safe.
        """
        if self.window_requests <= 0:
            return 0.0
        if not self.window_urls:
            return float("inf")
        return self.window_requests / self.window_urls

    @property
    def is_safe(self) -> bool:
        """Judged on recent behaviour. See RECENT_WINDOW for why.

        Fails closed when no snapshot exists *and* the lifetime ratio is
        already above the limit: with no delta to judge, the only evidence
        available is the history, and guessing "safe" is how a broken crawler
        gets scaled.
        """
        if self.window_is_unknown:
            return self.per_distinct_url <= MAX_SAFE_AMPLIFICATION
        return self.recent_amplification <= MAX_SAFE_AMPLIFICATION

    def as_dict(self) -> dict[str, float | int | bool]:
        return {
            "distinct_urls": self.distinct_urls,
            "recorded_fetches": self.recorded_fetches,
            "http_requests": self.http_requests,
            "cache_hits": self.cache_hits,
            "amplification_per_distinct_url": round(self.per_distinct_url, 2),
            "amplification_per_recorded_fetch": round(self.per_recorded_fetch, 2),
            "window_requests": self.window_requests,
            "window_urls": self.window_urls,
            "window_is_unknown": self.window_is_unknown,
            "recent_amplification": (
                None if self.window_is_unknown
                else round(self.recent_amplification, 2)
            ),
            "reuse_rate_pct": round(self.reuse_rate * 100, 1),
            "max_safe": MAX_SAFE_AMPLIFICATION,
            "is_safe": self.is_safe,
        }


def measure(session: Session, *, window: timedelta = RECENT_WINDOW) -> Amplification:
    """Current amplification, judged against the most recent snapshot."""
    # int() on every scalar: SUM over a BigInteger returns Decimal in
    # PostgreSQL, which is not JSON-serialisable and would break --json.
    urls = int(session.execute(
        select(func.count(func.distinct(RawDocument.url)))
    ).scalar_one() or 0)
    fetches = int(session.execute(
        select(func.count()).select_from(RawDocument)
    ).scalar_one() or 0)
    requests = int(session.execute(
        select(func.coalesce(func.sum(HostHealth.total_requests), 0))
    ).scalar_one() or 0)
    hits = int(session.execute(
        select(func.coalesce(func.sum(HostHealth.total_cache_hits), 0))
    ).scalar_one() or 0)

    report = Amplification(
        distinct_urls=urls, recorded_fetches=fetches,
        http_requests=requests, cache_hits=hits,
    )

    snapshot = _latest_snapshot(session, not_before=datetime.now(timezone.utc) - window)
    if snapshot is not None:
        prior_requests, prior_urls = snapshot
        report.window_requests = max(0, requests - prior_requests)
        report.window_urls = max(0, urls - prior_urls)
        report.window_is_unknown = False

    return report


def _latest_snapshot(
    session: Session, *, not_before: datetime
) -> tuple[int, int] | None:
    """The most recent snapshot inside the window, as (requests, urls)."""
    row = session.execute(
        select(SystemMetric)
        .where(
            SystemMetric.metric_key == SNAPSHOT_KEY,
            SystemMetric.recorded_at >= not_before,
        )
        .order_by(SystemMetric.recorded_at.asc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return None
    dimensions = row.dimensions or {}
    try:
        return int(row.metric_value), int(dimensions.get("distinct_urls", 0))
    except (TypeError, ValueError):
        return None


def take_snapshot(session: Session) -> Amplification:
    """Record the current counters so the next window has a baseline.

    Called by the intake sweep. Without it the guard has no delta to judge and
    falls back to the lifetime ratio, which the pre-fix history pins above the
    limit forever.
    """
    report = measure(session)
    session.add(
        SystemMetric(
            metric_key=SNAPSHOT_KEY,
            metric_value=float(report.http_requests),
            dimensions={
                "distinct_urls": report.distinct_urls,
                "recorded_fetches": report.recorded_fetches,
                "cache_hits": report.cache_hits,
            },
        )
    )
    return report


def worst_hosts(session: Session, limit: int = 10) -> list[tuple[str, int, int, float]]:
    """Hosts with the most requests per stored document."""
    stored = (
        select(RawDocument.hostname, func.count().label("docs"))
        .group_by(RawDocument.hostname)
        .subquery()
    )
    rows = session.execute(
        select(
            HostHealth.hostname,
            HostHealth.total_requests,
            func.coalesce(stored.c.docs, 0),
        )
        .outerjoin(stored, stored.c.hostname == HostHealth.hostname)
        .where(HostHealth.total_requests > 0)
        .order_by(HostHealth.total_requests.desc())
        .limit(limit)
    ).all()
    return [
        (host, reqs, docs, round(reqs / docs, 1) if docs else float("inf"))
        for host, reqs, docs in rows
    ]


@dataclass
class IntakeRate:
    """New organizations entering the pipeline, per day and per source.

    The original failure was a starved queue that looked healthy: discovery ran
    three times in 7.25 days while 557 already-discovered records sat unused.
    Nothing measured intake, so nothing could notice (D-092). These are the two
    numbers that would have shown it.
    """

    per_day: list[tuple[str, int]]
    per_source: list[tuple[str, int, int, int]]
    days_active: int
    total: int

    @property
    def mean_per_day(self) -> float:
        return self.total / self.days_active if self.days_active else 0.0

    def as_dict(self) -> dict:
        return {
            "total_organizations": self.total,
            "days_active": self.days_active,
            "mean_per_day": round(self.mean_per_day, 2),
            "per_day": [{"day": d, "organizations": n} for d, n in self.per_day],
            "per_source": [
                {"source": s, "organizations": o, "buyers": b, "accepted": a}
                for s, o, b, a in self.per_source
            ],
        }


def intake_rate(session: Session, *, days: int = 14) -> IntakeRate:
    """Organizations created per day, and per source with their yield."""
    from app.models.organization import Organization
    from app.models.prospect import Prospect

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    day = func.date(Organization.created_at)
    per_day = [
        (str(d), int(n))
        for d, n in session.execute(
            select(day, func.count())
            .where(Organization.created_at >= cutoff)
            .group_by(day).order_by(day)
        ).all()
    ]

    # Attributed through prospects, which is where origin_source_key lives. An
    # organization with no prospect yet has no source attribution, so the counts
    # here are of *productive* organizations rather than of every row.
    per_source = [
        (str(k or "unattributed"), int(o), int(b), int(a))
        for k, o, b, a in session.execute(
            select(
                Prospect.origin_source_key,
                func.count(func.distinct(Prospect.organization_id)),
                func.count(),
                func.count().filter(Prospect.status == "accepted"),
            ).group_by(Prospect.origin_source_key)
        ).all()
    ]
    per_source.sort(key=lambda row: -row[3])

    total = int(session.execute(
        select(func.count()).select_from(Organization)
        .where(Organization.created_at >= cutoff)
    ).scalar_one() or 0)

    return IntakeRate(
        per_day=per_day, per_source=per_source,
        days_active=len(per_day), total=total,
    )
