"""Continuous organization intake, and the guard that stops it (D-091, D-092).

The acquisition audit measured `source.discover` running three times in 7.25
days while 557 already-discovered records sat behind `limit: 50`. Intake is now
swept automatically -- but must refuse to run while request amplification is
above the safe line, because scaling intake into an amplifying crawler
multiplies network load rather than coverage.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models.base import SourceKind
from app.models.evidence import Source
from app.models.ops import Job, HostHealth
from app.workers.handlers.maintenance import source_intake

pytestmark = pytest.mark.integration


def _source(db, key: str, config: dict) -> Source:
    source = Source(
        key=key, name=key, kind=SourceKind.WEB_CRAWL, adapter="association_directory",
        enabled=True, trust_score=0.75, config=config,
    )
    db.add(source)
    db.flush()
    return source


def _job(db) -> Job:
    job = Job(job_type="maintenance.source_intake", payload={}, status="running")
    db.add(job)
    db.flush()
    return job


def _healthy_corpus(db) -> None:
    """A host with requests but low amplification keeps the guard open."""
    db.add(HostHealth(hostname="example.com", total_requests=1))
    db.flush()


class TestIntakeSweep:
    def test_a_source_with_backlog_is_enqueued(self, db):
        _healthy_corpus(db)
        _source(db, "dba_directory", {
            "directory_url": "https://example.org/members/",
            "limit": 50, "cursor": 50, "backlog_total": 607,
        })

        result = source_intake(db, _job(db))

        assert result["enqueued"] == 1
        pending = db.execute(
            select(Job).where(Job.job_type == "source.discover")
        ).scalars().all()
        assert len(pending) == 1

    def test_an_exhausted_backlog_is_not_re_enqueued(self, db):
        _healthy_corpus(db)
        _source(db, "done_directory", {
            "directory_url": "https://example.org/members/",
            "cursor": 607, "backlog_total": 607,
        })

        assert source_intake(db, _job(db))["enqueued"] == 0

    def test_a_hand_fed_list_is_never_swept(self, db):
        """A domain list has nothing to page through."""
        _healthy_corpus(db)
        _source(db, "operator_list", {"domains": ["a.com", "b.com"]})

        assert source_intake(db, _job(db))["enqueued"] == 0

    def test_a_disabled_source_is_not_swept(self, db):
        _healthy_corpus(db)
        source = _source(db, "off_directory", {
            "directory_url": "https://example.org/members/",
            "cursor": 0, "backlog_total": 100,
        })
        source.enabled = False
        db.flush()

        assert source_intake(db, _job(db))["enqueued"] == 0


class TestAmplificationGuard:
    def test_intake_is_blocked_while_amplification_is_unsafe(self, db):
        """The measured 42.8x state must stop intake, not scale it."""
        from app.core.evidence_store import store_synthetic_document

        _source(db, "dba_directory", {
            "directory_url": "https://example.org/members/",
            "limit": 50, "cursor": 50, "backlog_total": 607,
        })
        # One stored URL against many requests is exactly the audited shape.
        store_synthetic_document(
            db, url="https://example.com/", content=b"<html></html>",
            content_type="text/html",
        )
        db.add(HostHealth(hostname="example.com", total_requests=10_000))
        db.flush()

        result = source_intake(db, _job(db))

        assert "skipped" in result
        assert result["amplification"] > 5.0
        assert db.execute(
            select(Job).where(Job.job_type == "source.discover")
        ).scalars().all() == []


class TestGuardMeasuresRealRequests:
    """The guard's first implementation could not detect amplification at all.

    It divided rows in `raw_documents` by distinct URLs in the same table. That
    table deduplicates on (url, content), so re-fetching one URL fifty times
    creates ONE row -- the ratio was pinned near 1.0 by construction. It read
    "safe" at a real 23x and "safe" at a simulated 10,000x (D-094).
    """

    def test_a_window_that_spends_requests_without_new_urls_is_unsafe(self, db):
        from app.core.evidence_store import store_synthetic_document
        from app.ops.amplification import measure, take_snapshot

        store_synthetic_document(
            db, url="https://example.com/", content=b"<html></html>",
            content_type="text/html",
        )
        host = HostHealth(hostname="example.com", total_requests=10)
        db.add(host)
        db.flush()

        take_snapshot(db)
        db.flush()

        # The audited pathology: many requests, no new coverage.
        host.total_requests = 5_000
        db.flush()

        report = measure(db)
        assert report.window_is_unknown is False
        assert report.window_requests == 4_990
        assert report.window_urls == 0
        assert report.is_safe is False, "requests without coverage must not read as safe"

    def test_a_window_with_proportional_coverage_is_safe(self, db):
        from app.core.evidence_store import store_synthetic_document
        from app.ops.amplification import measure, take_snapshot

        db.add(HostHealth(hostname="example.com", total_requests=0))
        db.flush()
        take_snapshot(db)
        db.flush()

        for i in range(10):
            store_synthetic_document(
                db, url=f"https://example.com/p{i}", content=f"<html>{i}</html>".encode(),
                content_type="text/html",
            )
        db.execute(
            HostHealth.__table__.update().values(total_requests=20)
        )
        db.flush()

        report = measure(db)
        assert report.window_urls == 10
        assert report.recent_amplification == 2.0
        assert report.is_safe is True

    def test_deduplicated_rows_cannot_hide_repeated_fetching(self, db):
        """The exact defect: one URL fetched many times is one row."""
        from app.core.evidence_store import store_synthetic_document
        from app.ops.amplification import measure, take_snapshot

        db.add(HostHealth(hostname="example.com", total_requests=0))
        db.flush()
        take_snapshot(db)
        db.flush()

        # Same URL, same bytes, stored fifty times -> one row.
        for _ in range(50):
            store_synthetic_document(
                db, url="https://example.com/same", content=b"<html>same</html>",
                content_type="text/html",
            )
        db.execute(HostHealth.__table__.update().values(total_requests=50))
        db.flush()

        report = measure(db)
        assert report.window_urls == 1, "the table deduplicates, as designed"
        assert report.window_requests == 50
        assert report.recent_amplification == 50.0
        assert report.is_safe is False


class TestBootstrapping:
    """A source that has never run must still be swept (D-094).

    Requiring both `cursor` and `backlog_total` meant automation could only
    continue sources that had already been started by hand -- exactly the
    hand-driven discovery the sweep exists to replace.
    """

    def test_a_never_run_directory_is_swept(self, db):
        _healthy_corpus(db)
        _source(db, "new_directory", {
            "directory_url": "https://example.org/members/", "limit": 50,
        })

        assert source_intake(db, _job(db))["enqueued"] == 1

    def test_a_hand_fed_list_is_still_never_swept(self, db):
        _healthy_corpus(db)
        _source(db, "operator_list", {"domains": ["a.com"], "cursor": 0, "backlog_total": 9})

        assert source_intake(db, _job(db))["enqueued"] == 0


class TestNoOverlappingDiscovery:
    """A discover job that outlives the sweep interval must not be duplicated.

    The dedup index covers `status='pending'` only. A `source.discover` running
    longer than the 2h sweep is `running`, not `pending`, so its key no longer
    suppresses anything and a second sweep enqueues a concurrent twin. Both walk
    the same window and re-fetch every member — audit root cause #1 in a new
    place (L-37).
    """

    def _directory(self, db):
        _healthy_corpus(db)
        return _source(db, "dba_directory", {
            "directory_url": "https://example.org/members/",
            "limit": 50, "cursor": 50, "backlog_total": 607,
        })

    def test_a_running_discover_blocks_a_second_sweep(self, db):
        self._directory(db)
        source_intake(db, _job(db))
        db.flush()

        running = db.execute(
            select(Job).where(Job.job_type == "source.discover")
        ).scalar_one()
        running.status = "running"
        running.locked_by = "worker-1"
        db.flush()

        result = source_intake(db, _job(db))

        assert result["enqueued"] == 0, "a running discover was duplicated"
        assert len(db.execute(
            select(Job).where(Job.job_type == "source.discover")
        ).scalars().all()) == 1

    def test_a_pending_discover_still_blocks_a_second_sweep(self, db):
        self._directory(db)
        source_intake(db, _job(db))
        db.flush()

        assert source_intake(db, _job(db))["enqueued"] == 0

    def test_a_finished_discover_does_not_block_the_next_sweep(self, db):
        """Completion must not wedge the source forever."""
        self._directory(db)
        source_intake(db, _job(db))
        db.flush()

        done = db.execute(
            select(Job).where(Job.job_type == "source.discover")
        ).scalar_one()
        done.status = "succeeded"
        db.flush()

        assert source_intake(db, _job(db))["enqueued"] == 1
