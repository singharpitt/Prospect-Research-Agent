"""The amplification guard (D-091).

Scaling acquisition before amplification is understood multiplies network load
rather than coverage, so the guard must fail a scale-up rather than let it
proceed silently.
"""

from __future__ import annotations

import pytest


from app.ops.amplification import MAX_SAFE_AMPLIFICATION, Amplification



def _amp(urls, fetches, requests, hits=0, window_urls=None, window_requests=None):
    """A report with an explicit window, or with none (no snapshot yet)."""
    known = window_urls is not None or window_requests is not None
    return Amplification(
        distinct_urls=urls, recorded_fetches=fetches,
        http_requests=requests, cache_hits=hits,
        window_urls=window_urls or 0,
        window_requests=window_requests or 0,
        window_is_unknown=not known,
    )


class TestAmplificationMath:
    def test_the_audited_lifetime_ratios_are_reported(self):
        """The audit's headline figures must still be visible."""
        report = _amp(430, 1698, 18398, window_urls=430, window_requests=1698)
        assert round(report.per_distinct_url, 1) == 42.8
        assert round(report.per_recorded_fetch, 1) == 10.8

    def test_a_re_crawling_window_is_unsafe(self):
        """The audited behaviour: buyer.discover ran up to 12x per company.

        Re-running a completed job re-fetches its pages, so fetches climb while
        distinct URLs do not. That is what the guard must catch.
        """
        report = _amp(1000, 1000, 0, window_urls=50, window_requests=600)
        assert report.recent_amplification == 12.0
        assert report.is_safe is False

    def test_with_no_snapshot_the_guard_fails_closed_on_history(self):
        """No delta to judge means the only evidence is the history."""
        assert _amp(430, 1698, 18398).window_is_unknown is True
        assert _amp(430, 1698, 18398).is_safe is False
        assert _amp(1000, 1000, 1000).is_safe is True

    def test_lifetime_history_cannot_permanently_block_intake(self):
        """The guard judges recent behaviour, not history.

        host_health counters are cumulative and can never be worked off. Judging
        on the lifetime ratio would report 23x forever while the crawler ran at
        1x, and would silently disable the intake the guard exists to protect.
        """
        report = _amp(865, 2135, 20188, hits=135, window_urls=437, window_requests=437)
        assert report.per_distinct_url > MAX_SAFE_AMPLIFICATION
        assert report.recent_amplification == 1.0
        assert report.is_safe is True, "historical requests must not block intake forever"

    def test_fetching_without_discovering_anything_is_unsafe(self):
        """Requests that produce no new coverage is the failure mode itself."""
        report = _amp(100, 500, 500, window_urls=0, window_requests=300)
        assert report.is_safe is False

    def test_a_quiet_window_is_safe(self):
        assert _amp(100, 100, 100, window_urls=0, window_requests=0).is_safe is True

    def test_a_healthy_crawl_is_safe(self):
        report = _amp(1000, 1200, 1400, window_urls=1000, window_requests=1200)
        assert report.per_distinct_url == 1.4
        assert report.is_safe is True

    def test_the_boundary_is_inclusive(self):
        limit = int(MAX_SAFE_AMPLIFICATION)
        assert _amp(100, 0, 0, window_urls=100,
                    window_requests=100 * limit).is_safe is True
        assert _amp(100, 0, 0, window_urls=100,
                    window_requests=100 * limit + 1).is_safe is False

    def test_reuse_rate_counts_avoided_requests(self):
        report = _amp(100, 100, 100, hits=300, window_urls=100, window_requests=100)
        assert report.reuse_rate == 0.75

    def test_empty_database_does_not_divide_by_zero(self):
        report = _amp(0, 0, 0, window_urls=0, window_requests=0)
        assert report.per_distinct_url == 0.0
        assert report.per_recorded_fetch == 0.0
        assert report.reuse_rate == 0.0
        assert report.is_safe is True

    def test_requests_without_any_stored_document_are_unsafe(self):
        """182 hosts spent 4,788 requests and stored nothing."""
        assert _amp(1, 4788, 4788, window_urls=1, window_requests=4788).is_safe is False

    def test_as_dict_reports_every_required_number(self):
        d = _amp(430, 1698, 18398, hits=12, window_urls=1, window_requests=1).as_dict()
        for key in (
            "distinct_urls", "recorded_fetches", "http_requests", "cache_hits",
            "amplification_per_distinct_url", "reuse_rate_pct", "is_safe",
            "window_urls", "window_requests", "recent_amplification",
        ):
            assert key in d


class TestIntakeRate:
    """The two numbers that would have shown the starved queue (D-092)."""

    @staticmethod
    def _rate(per_day, per_source=(), total=None):
        from app.ops.amplification import IntakeRate

        return IntakeRate(
            per_day=list(per_day), per_source=list(per_source),
            days_active=len(per_day),
            total=sum(n for _, n in per_day) if total is None else total,
        )

    def test_the_starved_pattern_is_visible(self):
        """3 runs in 7 days: a low mean over very few active days."""
        report = self._rate([("2026-08-29", 13), ("2026-08-30", 30), ("2026-09-05", 100)])
        assert report.days_active == 3
        assert round(report.mean_per_day, 1) == 47.7

    def test_no_intake_does_not_divide_by_zero(self):
        assert self._rate([]).mean_per_day == 0.0

    def test_per_source_yield_is_reported(self):
        report = self._rate(
            [("2026-09-07", 249)],
            [("dba_directory", 98, 213, 18), ("greenhouse", 7, 30, 0)],
        )
        d = report.as_dict()
        assert d["per_source"][0]["source"] == "dba_directory"
        assert d["per_source"][0]["accepted"] == 18
        assert d["mean_per_day"] == 249.0
