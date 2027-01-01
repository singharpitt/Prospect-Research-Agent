"""Queue behaviour under the conditions that actually occur in production:
concurrent workers, crashed workers, duplicate enqueues and exhausted retries.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.jobq import queue as q
from app.models.base import JobStatus
from app.models.ops import Job

pytestmark = pytest.mark.integration


def _pending_count(session) -> int:
    return session.execute(
        select(Job).where(Job.status == JobStatus.PENDING)
    ).scalars().all().__len__()


class TestEnqueue:
    def test_enqueue_returns_id_and_persists(self, db, worker_id):
        job_id = q.enqueue(db, "test.job", {"n": 1})
        db.commit()
        assert job_id is not None
        job = db.get(Job, job_id)
        assert job.job_type == "test.job"
        assert job.payload == {"n": 1}
        assert job.status == JobStatus.PENDING
        assert job.attempts == 0

    def test_dedup_key_suppresses_a_duplicate_while_outstanding(self, db):
        first = q.enqueue(db, "site.fetch", {"url": "https://a.com"}, dedup_key="fetch:a.com")
        db.commit()
        second = q.enqueue(db, "site.fetch", {"url": "https://a.com"}, dedup_key="fetch:a.com")
        db.commit()

        assert first is not None
        # The invariant is one row, not a None return. A duplicate now returns
        # the id of the row it merged into, which is more useful to a caller
        # than None and lets the queued job take the better priority.
        assert second == first, "a duplicate must reuse the queued job"
        assert db.execute(select(Job)).scalars().all().__len__() == 1, (
            "a duplicate enqueue must not create a second crawl"
        )

    def test_dedup_key_is_reusable_once_the_job_finishes(self, db, worker_id):
        """Otherwise a URL could only ever be fetched once, defeating refresh."""
        first = q.enqueue(db, "site.fetch", {}, dedup_key="fetch:a.com")
        db.commit()
        claimed = q.claim(db, worker_id)
        q.complete(db, claimed[0].id)
        db.commit()

        second = q.enqueue(db, "site.fetch", {}, dedup_key="fetch:a.com")
        db.commit()
        assert second is not None and second != first

    def test_without_dedup_key_duplicates_are_allowed(self, db):
        a = q.enqueue(db, "test.job", {})
        b = q.enqueue(db, "test.job", {})
        db.commit()
        assert a != b


class TestClaim:
    def test_claim_marks_running_and_increments_attempts(self, db, worker_id):
        q.enqueue(db, "test.job", {})
        db.commit()

        jobs = q.claim(db, worker_id)
        db.commit()

        assert len(jobs) == 1
        job = db.get(Job, jobs[0].id)
        assert job.status == JobStatus.RUNNING
        assert job.locked_by == worker_id
        assert job.attempts == 1
        assert job.lease_expires_at is not None

    def test_higher_priority_runs_first(self, db, worker_id):
        q.enqueue(db, "test.job", {"tag": "low"}, priority=1.0)
        q.enqueue(db, "test.job", {"tag": "high"}, priority=99.0)
        db.commit()

        jobs = q.claim(db, worker_id, limit=1)
        db.commit()
        assert jobs[0].payload["tag"] == "high", "queue must be priority-ordered, not FIFO"

    def test_future_run_after_is_not_claimable(self, db, worker_id):
        from datetime import datetime, timezone

        q.enqueue(
            db, "test.job", {},
            run_after=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        db.commit()
        assert q.claim(db, worker_id) == []

    def test_job_type_filter(self, db, worker_id):
        q.enqueue(db, "type.a", {})
        q.enqueue(db, "type.b", {})
        db.commit()

        jobs = q.claim(db, worker_id, job_types=["type.b"], limit=10)
        db.commit()
        assert len(jobs) == 1 and jobs[0].job_type == "type.b"

    def test_two_workers_never_claim_the_same_job(self, db, second_db, worker_id):
        """The core SKIP LOCKED guarantee. A double claim means a double crawl."""
        for i in range(6):
            q.enqueue(db, "test.job", {"i": i})
        db.commit()

        a = q.claim(db, "worker-a", limit=3)
        b = q.claim(second_db, "worker-b", limit=3)
        db.commit()
        second_db.commit()

        ids_a = {j.id for j in a}
        ids_b = {j.id for j in b}
        assert len(ids_a) == 3 and len(ids_b) == 3
        assert ids_a.isdisjoint(ids_b), "a job was handed to two workers"

    def test_claim_on_empty_queue_returns_empty(self, db, worker_id):
        assert q.claim(db, worker_id) == []


class TestFailureAndRetry:
    def test_failure_schedules_a_backoff_retry(self, db, worker_id):
        q.enqueue(db, "test.job", {}, max_attempts=3)
        db.commit()
        job = q.claim(db, worker_id)[0]
        db.commit()

        status = q.fail(db, job.id, "connection reset")
        db.commit()

        assert status == JobStatus.PENDING.value
        reloaded = db.get(Job, job.id)
        assert reloaded.status == JobStatus.PENDING
        assert reloaded.last_error == "connection reset"
        assert reloaded.locked_by is None
        # Backoff must actually delay the retry, or a failing host gets hammered.
        from datetime import datetime, timezone
        assert reloaded.run_after > datetime.now(timezone.utc)

    def test_job_dies_after_max_attempts_and_is_retained(self, db, worker_id):
        q.enqueue(db, "test.job", {}, max_attempts=2)
        db.commit()

        for _ in range(2):
            claimed = q.claim(db, worker_id)
            db.commit()
            if not claimed:
                # Backoff pushed run_after into the future; force it back.
                db.execute(
                    Job.__table__.update().values(
                        run_after=Job.__table__.c.created_at
                    )
                )
                db.commit()
                claimed = q.claim(db, worker_id)
                db.commit()
            status = q.fail(db, claimed[0].id, "boom")
            db.commit()

        assert status == JobStatus.DEAD.value
        dead = db.execute(select(Job).where(Job.status == JobStatus.DEAD)).scalars().all()
        assert len(dead) == 1, "dead jobs must be retained for inspection, not deleted"
        assert dead[0].last_error == "boom"

    def test_retry_false_kills_immediately(self, db, worker_id):
        """Permanent errors (404, blocked host) must not burn retry budget."""
        q.enqueue(db, "test.job", {}, max_attempts=5)
        db.commit()
        job = q.claim(db, worker_id)[0]
        db.commit()

        status = q.fail(db, job.id, "404 not found", retry=False)
        db.commit()
        assert status == JobStatus.DEAD.value

    def test_long_error_is_truncated(self, db, worker_id):
        q.enqueue(db, "test.job", {})
        db.commit()
        job = q.claim(db, worker_id)[0]
        db.commit()

        q.fail(db, job.id, "x" * 50_000)
        db.commit()
        assert len(db.get(Job, job.id).last_error) == 4000

    def test_backoff_grows_and_is_capped(self):
        early = [q.backoff_delay(1).total_seconds() for _ in range(50)]
        late = [q.backoff_delay(10).total_seconds() for _ in range(50)]
        assert max(early) < min(late), "backoff must increase with attempts"
        assert max(late) <= q.BACKOFF_MAX_SECONDS
        # Jitter must actually vary, or retries synchronise and re-trip limits.
        assert len(set(round(x) for x in late)) > 1


class TestLeaseReaping:
    def test_expired_lease_returns_the_job_to_the_queue(self, db, worker_id):
        """Simulates an OOM-killed worker: the job must not be stuck forever."""
        from datetime import datetime, timezone

        q.enqueue(db, "test.job", {})
        db.commit()
        job = q.claim(db, worker_id)[0]
        db.commit()

        db.execute(
            Job.__table__.update()
            .where(Job.__table__.c.id == job.id)
            .values(lease_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
        )
        db.commit()

        assert q.reap_expired_leases(db) == 1
        db.commit()

        reclaimed = db.get(Job, job.id)
        assert reclaimed.status == JobStatus.PENDING
        assert reclaimed.locked_by is None
        assert "lease expired" in reclaimed.last_error

    def test_a_job_that_keeps_killing_its_worker_is_given_up(self, db, worker_id):
        from datetime import datetime, timezone

        q.enqueue(db, "test.job", {}, max_attempts=2)
        db.commit()
        for returned in (1, 0):
            job = q.claim(db, worker_id)[0]
            db.execute(
                Job.__table__.update().where(Job.__table__.c.id == job.id)
                .values(lease_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
            )
            db.commit()
            assert q.reap_expired_leases(db) == returned
            db.execute(
                Job.__table__.update().where(Job.__table__.c.status == "pending")
                .values(run_after=datetime.now(timezone.utc) - timedelta(minutes=1))
            )
            db.commit()
        db.expire_all()
        assert db.get(Job, job.id).status == JobStatus.DEAD
        assert q.claim(db, worker_id) == []

    def test_live_lease_is_not_reaped(self, db, worker_id):
        q.enqueue(db, "test.job", {})
        db.commit()
        q.claim(db, worker_id)
        db.commit()
        assert q.reap_expired_leases(db) == 0


class TestOperations:
    def test_queue_stats_reports_depth_per_type(self, db, worker_id):
        q.enqueue(db, "type.a", {})
        q.enqueue(db, "type.a", {})
        q.enqueue(db, "type.b", {})
        db.commit()
        q.claim(db, worker_id, job_types=["type.b"])
        db.commit()

        stats = {s["job_type"]: s for s in q.queue_stats(db)}
        assert stats["type.a"]["pending"] == 2
        assert stats["type.b"]["running"] == 1
        assert stats["type.a"]["oldest_pending_age_seconds"] is not None

    def test_cancel_pending(self, db):
        q.enqueue(db, "type.a", {})
        q.enqueue(db, "type.a", {})
        q.enqueue(db, "type.b", {})
        db.commit()

        assert q.cancel_pending(db, "type.a") == 2
        db.commit()
        assert _pending_count(db) == 1

    def test_purge_keeps_dead_jobs(self, db, worker_id):
        """Dead jobs are the record of what went wrong; purging them loses it."""
        from datetime import datetime, timezone

        q.enqueue(db, "ok.job", {})
        q.enqueue(db, "bad.job", {}, max_attempts=1)
        db.commit()

        for job in q.claim(db, worker_id, limit=2):
            if job.job_type == "ok.job":
                q.complete(db, job.id)
            else:
                q.fail(db, job.id, "boom")
        db.commit()

        old = datetime.now(timezone.utc) - timedelta(days=30)
        db.execute(Job.__table__.update().values(finished_at=old))
        db.commit()

        assert q.purge_finished(db, timedelta(days=7)) == 1
        db.commit()
        remaining = db.execute(select(Job)).scalars().all()
        assert len(remaining) == 1 and remaining[0].status == JobStatus.DEAD


class TestDeduplicationSemantics:
    """Dedup means "already queued and not started", not "already exists".

    Collapsing three prospect.evaluate keys into one canonical key made the
    distinction load-bearing: the index had covered running jobs too, so a
    follow-up enqueued while an evaluation was mid-flight was silently dropped
    — and that evaluation had already read its inputs, so contacts found a
    moment later were never acted on.
    """

    def test_a_duplicate_while_pending_is_suppressed(self, db):
        first = q.enqueue(db, "demo.work", {}, dedup_key="k:1")
        second = q.enqueue(db, "demo.work", {}, dedup_key="k:1")
        db.commit()

        assert first is not None
        assert second == first, "a second request must reuse the queued row"
        assert db.execute(
            select(func.count(Job.id)).where(Job.job_type == "demo.work")
        ).scalar_one() == 1

    def test_a_follow_up_while_running_is_allowed(self, db):
        q.enqueue(db, "demo.work", {}, dedup_key="k:1")
        db.commit()
        claimed = q.claim(db, worker_id="w1", job_types=["demo.work"], limit=1)
        db.commit()
        assert len(claimed) == 1

        q.enqueue(db, "demo.work", {}, dedup_key="k:1")
        db.commit()

        pending = db.execute(
            select(func.count(Job.id)).where(
                Job.job_type == "demo.work", Job.status == "pending"
            )
        ).scalar_one()
        assert pending == 1, (
            "a request arriving after the work started must not be dropped — "
            "the running job cannot have seen what prompted it"
        )

    def test_a_duplicate_raises_the_priority_rather_than_being_dropped(self, db):
        """The queue claims in priority order, and the duplicate is often the
        more urgent request. Whichever producer inserted first used to pin it."""
        q.enqueue(db, "demo.work", {}, priority=10.0, dedup_key="k:1")
        q.enqueue(db, "demo.work", {}, priority=90.0, dedup_key="k:1")
        db.commit()

        job = db.execute(select(Job).where(Job.job_type == "demo.work")).scalars().one()
        assert job.priority == 90.0

    def test_a_lower_priority_duplicate_does_not_demote(self, db):
        q.enqueue(db, "demo.work", {}, priority=90.0, dedup_key="k:1")
        q.enqueue(db, "demo.work", {}, priority=10.0, dedup_key="k:1")
        db.commit()

        job = db.execute(select(Job).where(Job.job_type == "demo.work")).scalars().one()
        assert job.priority == 90.0


class TestReapingSurvivesADuplicateDedupKey:
    """The reaper must free what it can, not fail whole.

    Two jobs sharing a `dedup_key` can both be stuck `running` -- a re-queue
    while the first was still in flight. `uq_jobs_dedup_outstanding` covers
    `pending` only (D-046), so reclaiming both in one statement violates it.
    Observed live: a single bulk UPDATE rolled the whole transaction back, the
    reaper crash-looped for over an hour, and every other expired lease stayed
    stuck behind it. The mechanism that exists to survive a dead worker could
    not make progress.
    """

    def _stuck(self, db, dedup_key, worker_id):
        from datetime import timedelta

        from app.jobq.queue import _now, enqueue
        from app.models.ops import Job, JobStatus

        job_id = enqueue(db, "contact.acquire", {"n": worker_id}, dedup_key=dedup_key)
        db.commit()
        job = db.get(Job, job_id)
        job.status = JobStatus.RUNNING.value
        job.locked_by = worker_id
        job.lease_expires_at = _now() - timedelta(minutes=5)
        db.commit()
        return job_id

    def test_a_duplicate_key_does_not_block_the_reaper(self, db):
        from app.jobq.queue import reap_expired_leases
        from app.models.ops import Job, JobStatus

        first = self._stuck(db, "contact.acquire:same", "w1")
        # The index only constrains `pending`, so a second row with the same key
        # can legitimately exist while both are `running`.
        second = db.get(Job, first)
        duplicate = Job(
            job_type="contact.acquire",
            payload={"n": "w2"},
            dedup_key="contact.acquire:same",
            status=JobStatus.RUNNING.value,
            locked_by="w2",
            lease_expires_at=second.lease_expires_at,
            priority=50.0,
        )
        db.add(duplicate)
        db.commit()

        reaped = reap_expired_leases(db)
        db.commit()

        assert reaped >= 1, "at least one job must return to the queue"
        states = sorted(
            str(j.status)
            for j in db.query(Job).filter(Job.dedup_key == "contact.acquire:same")
        )
        # One back in the queue; the other retired rather than left `running`
        # forever, because the work it represents is already queued.
        assert "pending" in states
        assert "running" not in states

    def test_an_ordinary_expired_lease_is_still_reclaimed(self, db):
        from app.jobq.queue import reap_expired_leases
        from app.models.ops import Job, JobStatus

        job_id = self._stuck(db, "contact.acquire:solo", "w1")
        assert reap_expired_leases(db) == 1
        db.commit()
        assert str(db.get(Job, job_id).status) == str(JobStatus.PENDING)
