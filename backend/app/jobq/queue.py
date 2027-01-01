"""The job queue, implemented on PostgreSQL (D-004).

Why a table and not a broker: a handler must be able to write evidence *and*
enqueue the follow-up work it implies in **one transaction**. With an external
broker that is a distributed-transaction problem requiring an outbox table --
which is strictly more machinery than simply using the table as the queue.
Everything here therefore participates in the caller's transaction.

Guarantees
----------
* **At-least-once delivery.** A worker that dies mid-job leaves an expired
  lease, which the reaper returns to ``pending``. Handlers must be idempotent;
  the pipeline is designed so they are.
* **Exclusive claim.** ``FOR UPDATE SKIP LOCKED`` means two workers never
  receive the same job, without either blocking on the other.
* **Priority, not FIFO** (EDR-007). Ordering is ``priority DESC, run_after``.
* **Idempotent enqueue.** A ``dedup_key`` that is already pending or running
  makes the enqueue a no-op rather than a duplicate crawl.
"""

from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.logging_setup import get_logger
from app.models.base import JobStatus
from app.models.ops import Job

log = get_logger(__name__)

# Retry backoff. Deliberately generous: most failures here are a remote host
# rate-limiting us, and retrying hard is precisely how an IP gets banned
# (spec §16).
BACKOFF_BASE_SECONDS = 30
BACKOFF_MAX_SECONDS = 6 * 60 * 60
DEFAULT_LEASE_SECONDS = 600


def _now() -> datetime:
    return datetime.now(timezone.utc)


def backoff_delay(attempts: int) -> timedelta:
    """Exponential backoff with full jitter.

    Jitter matters more than usual here: without it, a batch of jobs that all
    failed against one rate-limited host would retry in lockstep and trip the
    same limit again.
    """
    capped = min(BACKOFF_BASE_SECONDS * (2 ** max(0, attempts - 1)), BACKOFF_MAX_SECONDS)
    return timedelta(seconds=random.uniform(capped / 2, capped))


def enqueue(
    session: Session,
    job_type: str,
    payload: dict[str, Any] | None = None,
    *,
    priority: float = 0.0,
    run_after: datetime | None = None,
    dedup_key: str | None = None,
    max_attempts: int = 5,
    target_host: str | None = None,
) -> uuid.UUID | None:
    """Enqueue a job in the caller's transaction.

    Returns the new job id, or ``None`` when ``dedup_key`` matched an
    outstanding job and the enqueue was therefore a no-op.
    """
    values = {
        "job_type": job_type,
        "payload": payload or {},
        "priority": priority,
        "status": JobStatus.PENDING.value,
        "run_after": run_after or _now(),
        "max_attempts": max_attempts,
        "dedup_key": dedup_key,
        "target_host": target_host,
    }

    if dedup_key is None:
        job = Job(**values)
        session.add(job)
        session.flush()
        return job.id

    # Matches the partial unique index uq_jobs_dedup_outstanding. The index
    # predicate must be repeated here for PostgreSQL to infer the right index.
    insert = pg_insert(Job).values(**values)
    stmt = (
        insert
        # Not DO NOTHING. The queue claims in descending priority, and a
        # duplicate request is often the *more* urgent one: three stages
        # enqueue an organization's evaluation at different priorities, and
        # whichever arrived first pinned the row — so a high-ICP company could
        # sit behind low-value work because buyer discovery happened to insert
        # it a second earlier. The row keeps the best priority anyone asked for,
        # and an earlier run_after so an urgent duplicate is not made to wait.
        .on_conflict_do_update(
            index_elements=[Job.dedup_key],
            # Must match uq_jobs_dedup_outstanding exactly — PostgreSQL refuses
            # an ON CONFLICT whose predicate names no index, which is how the
            # two are kept from drifting apart. Pending only: a running job has
            # already read its inputs, so a later request is new work.
            index_where=text("dedup_key IS NOT NULL AND status = 'pending'"),
            set_={
                "priority": func.greatest(Job.priority, insert.excluded.priority),
                "run_after": func.least(Job.run_after, insert.excluded.run_after),
            },
        )
        .returning(Job.id)
    )
    result = session.execute(stmt).scalar_one_or_none()
    if result is None:  # pragma: no cover - DO UPDATE always returns a row
        log.debug("job.enqueue.deduplicated", job_type=job_type, dedup_key=dedup_key)
    return result


def claim(
    session: Session,
    worker_id: str,
    *,
    job_types: list[str] | None = None,
    limit: int = 1,
    lease_seconds: int = DEFAULT_LEASE_SECONDS,
) -> list[Job]:
    """Atomically claim up to ``limit`` runnable jobs.

    The inner SELECT locks candidate rows with ``SKIP LOCKED`` so concurrent
    workers step over each other's rows instead of serialising; the outer
    UPDATE flips them to ``running`` and stamps a lease in the same statement,
    so there is no window in which a job is claimed but unmarked.
    """
    now = _now()

    inner = (
        select(Job.id)
        .where(
            Job.status == JobStatus.PENDING,
            Job.run_after <= now,
        )
        .order_by(Job.priority.desc(), Job.run_after.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    if job_types:
        inner = inner.where(Job.job_type.in_(job_types))

    stmt = (
        update(Job)
        .where(Job.id.in_(inner.scalar_subquery()))
        .values(
            status=JobStatus.RUNNING.value,
            locked_by=worker_id,
            locked_at=now,
            lease_expires_at=now + timedelta(seconds=lease_seconds),
            started_at=now,
            attempts=Job.attempts + 1,
        )
        .returning(Job)
        # The UPDATE ... FROM (SELECT ... FOR UPDATE) pattern needs this so
        # SQLAlchemy does not try to synchronise the ORM session first.
        .execution_options(synchronize_session=False)
    )
    jobs = list(session.execute(stmt).scalars().all())
    if jobs:
        log.debug("job.claimed", worker_id=worker_id, count=len(jobs))
    return jobs


def complete(
    session: Session,
    job_id: uuid.UUID,
    result: dict[str, Any] | None = None,
    *,
    worker_id: str | None = None,
) -> None:
    """Mark a job succeeded, if this worker still owns it.

    The ownership check is not defensive noise. A lease can expire while a job
    is still running — the heartbeat stops at shutdown while an in-flight job
    runs to completion — and the reaper then hands the job to a second worker.
    Without this, the first worker's late call would mark a job succeeded that
    another worker is still running, or flip it back to pending underneath it.
    """
    stmt = update(Job).where(Job.id == job_id)
    if worker_id is not None:
        stmt = stmt.where(Job.locked_by == worker_id, Job.status == JobStatus.RUNNING.value)
    session.execute(
        stmt
        .values(
            status=JobStatus.SUCCEEDED.value,
            finished_at=_now(),
            result=result,
            last_error=None,
            locked_by=None,
            lease_expires_at=None,
        )
        # "fetch" (not False) so an already-loaded Job in the caller's session
        # reflects the new status instead of silently serving a stale row.
        .execution_options(synchronize_session="fetch")
    )


def fail(
    session: Session,
    job_id: uuid.UUID,
    error: str,
    *,
    retry: bool = True,
    retry_after: timedelta | None = None,
    worker_id: str | None = None,
) -> str:
    """Record a failure and decide the job's fate.

    Returns the resulting status. A job is only retried while attempts remain;
    past that it becomes ``dead`` and stays in the table for inspection rather
    than disappearing.
    """
    job = session.get(Job, job_id)
    if job is None:  # pragma: no cover - defensive
        return "missing"
    if worker_id is not None and job.locked_by != worker_id:
        # Another worker holds the lease now. Reporting this failure would
        # reset a job that is currently running elsewhere, and would burn one
        # of its attempts for a run it did not make.
        return "reassigned"

    # Truncate: a stack trace from a parser failing on a hostile page can be
    # enormous, and the queue table is on the hot path.
    error_text = (error or "")[:4000]
    exhausted = job.attempts >= job.max_attempts

    if not retry or exhausted:
        job.status = JobStatus.DEAD
        job.finished_at = _now()
        job.last_error = error_text
        job.locked_by = None
        job.lease_expires_at = None
        log.warning(
            "job.dead",
            job_id=str(job_id), job_type=job.job_type,
            attempts=job.attempts, error=error_text[:200],
        )
        return JobStatus.DEAD.value

    delay = retry_after if retry_after is not None else backoff_delay(job.attempts)
    job.status = JobStatus.PENDING
    job.run_after = _now() + delay
    job.last_error = error_text
    job.locked_by = None
    job.locked_at = None
    job.lease_expires_at = None
    job.started_at = None
    log.info(
        "job.retry_scheduled",
        job_id=str(job_id), job_type=job.job_type,
        attempt=job.attempts, delay_seconds=round(delay.total_seconds()),
    )
    return JobStatus.PENDING.value


def reap_expired_leases(session: Session, *, limit: int = 100) -> int:
    """Return jobs from crashed workers to the queue.

    A worker that is SIGKILLed or whose container is OOM-killed leaves a job
    stuck in ``running`` forever. This is the mechanism that makes the queue
    survive that, and it is why handlers must be idempotent.
    """
    now = _now()
    ids = list(
        session.execute(
            select(Job.id)
            .where(
                Job.status == JobStatus.RUNNING,
                Job.lease_expires_at.isnot(None),
                Job.lease_expires_at < now,
            )
            .order_by(Job.lease_expires_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).scalars().all()
    )
    if not ids:
        return 0

    # A job that kills its worker never reaches ``fail()``, where attempts are
    # checked. Without the same limit here it would kill a worker forever (D-101).
    spent = session.execute(
        update(Job)
        .where(Job.id.in_(ids), Job.attempts >= Job.max_attempts)
        .values(
            status=JobStatus.DEAD.value,
            locked_by=None,
            locked_at=None,
            lease_expires_at=None,
            finished_at=now,
            last_error="lease expired on the last attempt; this job may be killing its worker",
        )
        .returning(Job.id)
        .execution_options(synchronize_session="fetch")
    ).scalars().all()
    for job_id in spent:
        log.warning("job.dead", job_id=str(job_id), error="lease expired on the last attempt")
    ids = [job_id for job_id in ids if job_id not in set(spent)]

    # Reclaimed jobs go to the back of their priority class rather than
    # retrying instantly -- a job that killed one worker may kill the next.
    # One statement per job, each in its own savepoint.
    #
    # A single bulk UPDATE was correct until two jobs shared a `dedup_key`:
    # `uq_jobs_dedup_outstanding` covers `pending` only (D-046), so reclaiming
    # both at once violates it, the whole transaction rolls back, and **no** job
    # is freed. Observed live -- the reaper crash-looped for over an hour on two
    # stuck `contact.acquire` jobs while every other expired lease went
    # unreclaimed behind them. The mechanism that exists to make the queue
    # survive a dead worker was itself unable to make progress.
    #
    # A duplicate is not an error worth failing on: the other job carrying that
    # key is already back in the queue and will do the work. This one is
    # finished rather than retried, so the queue stops holding a slot for it.
    reaped = 0
    for job_id in ids:
        savepoint = session.begin_nested()
        try:
            session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(
                    status=JobStatus.PENDING.value,
                    locked_by=None,
                    locked_at=None,
                    lease_expires_at=None,
                    started_at=None,
                    run_after=now + timedelta(seconds=BACKOFF_BASE_SECONDS),
                    last_error="lease expired; worker presumed dead",
                )
                .execution_options(synchronize_session="fetch")
            )
            savepoint.commit()
            reaped += 1
        except IntegrityError:
            savepoint.rollback()
            session.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(
                    status=JobStatus.DEAD.value,
                    locked_by=None,
                    locked_at=None,
                    lease_expires_at=None,
                    finished_at=now,
                    last_error=(
                        "lease expired; another outstanding job already holds "
                        "this dedup key, so the work is queued elsewhere"
                    ),
                )
                .execution_options(synchronize_session="fetch")
            )
            log.warning("job.lease_reap_deduplicated", job_id=str(job_id))

    log.warning("job.leases_reaped", count=reaped, examined=len(ids))
    return reaped


def cancel_pending(session: Session, job_type: str) -> int:
    """Cancel every pending job of one type. Used by the operator UI."""
    result = session.execute(
        update(Job)
        .where(Job.job_type == job_type, Job.status == JobStatus.PENDING)
        .values(status=JobStatus.CANCELLED.value, finished_at=_now())
        .execution_options(synchronize_session="fetch")
    )
    return result.rowcount or 0


def queue_stats(session: Session) -> list[dict[str, Any]]:
    """Per-type queue depth and health, for the dashboard and metrics."""
    now = _now()
    rows = session.execute(
        select(
            Job.job_type,
            Job.status,
            func.count().label("count"),
            func.min(Job.run_after).label("oldest_run_after"),
        ).group_by(Job.job_type, Job.status)
    ).all()

    stats: dict[str, dict[str, Any]] = {}
    for job_type, status, count, oldest in rows:
        entry = stats.setdefault(
            job_type,
            {"job_type": job_type, "pending": 0, "running": 0, "succeeded": 0,
             "failed": 0, "dead": 0, "cancelled": 0, "oldest_pending_age_seconds": None},
        )
        entry[str(status)] = count
        if str(status) == JobStatus.PENDING.value and oldest is not None:
            if oldest.tzinfo is None:
                oldest = oldest.replace(tzinfo=timezone.utc)
            entry["oldest_pending_age_seconds"] = max(0, int((now - oldest).total_seconds()))

    return sorted(stats.values(), key=lambda s: s["job_type"])


def purge_finished(session: Session, older_than: timedelta = timedelta(days=7)) -> int:
    """Delete succeeded jobs past their useful life.

    Only ``succeeded`` rows are removed. ``dead`` and ``cancelled`` rows are
    kept: they are the record of what went wrong, and the queue table is not
    where storage pressure will come from.
    """
    cutoff = _now() - older_than
    result = session.execute(
        text(
            "DELETE FROM jobs WHERE status = 'succeeded' AND finished_at < :cutoff"
        ),
        {"cutoff": cutoff},
    )
    return result.rowcount or 0
