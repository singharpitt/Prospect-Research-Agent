"""Following a brief's run to its real end.

``brief.run`` only finds websites and hands them over; the reading happens in
ordinary jobs, hours of them for a long list. A run used to be marked finished
the moment it handed over, with no buyers yet found, and nothing ever went back
to count them. ``brief.track`` is that missing half: it recounts while work
remains and closes the run when none does.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core.brief_scope import brief_results, organization_ids
from app.jobq import enqueue
from app.models.base import JobStatus
from app.models.brief import Brief, BriefRun, BriefRunStatus, BriefStatus
from app.models.ops import Job
from app.models.person import Person

TRACK_INTERVAL = timedelta(seconds=15)
#: A job parked further out than this is waiting for a website that refused us.
#: The run should not look busy for hours on its account.
PATIENCE = timedelta(minutes=30)
#: The jobs that belong to the brief itself. If one of these dies there is no run.
_OWN_JOBS = ("brief.run", "source.discover")


def enqueue_tracking(session: Session, run_id: uuid.UUID) -> None:
    enqueue(
        session, "brief.track", {"brief_run_id": str(run_id)},
        priority=90.0,  # a few cheap queries; it must not queue behind the crawl
        run_after=datetime.now(timezone.utc) + TRACK_INTERVAL,
        dedup_key=f"brief.track:{run_id}",
    )


def is_running(session: Session, brief_id: uuid.UUID) -> bool:
    return session.scalar(select(BriefRun.id).where(
        BriefRun.brief_id == brief_id, BriefRun.status == BriefRunStatus.RUNNING
    ).limit(1)) is not None


def start_run(session: Session, brief: Brief, *, websites: list[str] | None = None) -> BriefRun:
    """Queue a run. ``websites`` limits it to some of the brief's own list."""
    run = BriefRun(
        brief_id=brief.id, status=BriefRunStatus.RUNNING.value,
        started_at=datetime.now(timezone.utc),
    )
    if brief.status == BriefStatus.DRAFT:
        brief.status = BriefStatus.ACTIVE
    session.add(run)
    session.flush()
    payload: dict = {"brief_run_id": str(run.id), "brief_id": str(brief.id)}
    if websites is not None:
        payload["websites"] = websites
    enqueue(session, "brief.run", payload, priority=70.0, dedup_key=f"brief.run:{run.id}")
    # Queued here rather than by brief.run, so a run whose first job dies is
    # still noticed and closed.
    enqueue_tracking(session, run.id)
    return run


def _belongs(brief: Brief, org_ids: list[uuid.UUID], session: Session):
    people = session.execute(
        select(Person.id).where(Person.organization_id.in_(org_ids))
    ).scalars()
    return or_(
        Job.payload["brief_id"].astext == str(brief.id),
        Job.payload["organization_id"].astext.in_([str(i) for i in org_ids]),
        Job.payload["person_id"].astext.in_([str(i) for i in people]),
    )


def cancel_waiting_jobs(session: Session, brief: Brief, run: BriefRun) -> int:
    """Drop this run's queued work. Jobs older than the run are not its own."""
    result = session.execute(
        update(Job)
        .where(
            Job.status == JobStatus.PENDING.value,
            Job.created_at >= run.created_at,
            or_(
                Job.payload["brief_run_id"].astext == str(run.id),
                _belongs(brief, organization_ids(session, brief.id), session),
            ),
        )
        .values(status=JobStatus.CANCELLED.value, finished_at=datetime.now(timezone.utc))
        .execution_options(synchronize_session=False)
    )
    return result.rowcount


def refresh_counters(session: Session, brief: Brief, run: BriefRun) -> int:
    """Recount what the run has produced; returns how many jobs are still due."""
    org_ids = organization_ids(session, brief.id)
    soon = datetime.now(timezone.utc) + PATIENCE
    jobs = session.execute(
        select(Job.status, Job.run_after, Job.payload).where(
            Job.status.in_([JobStatus.PENDING.value, JobStatus.RUNNING.value]),
            Job.job_type != "brief.track",
            _belongs(brief, org_ids, session),
        )
    ).all()
    due = [j for j in jobs if j.status == JobStatus.RUNNING or j.run_after <= soon]
    failed = session.execute(
        select(Job.id).where(
            Job.status == JobStatus.DEAD.value,
            Job.created_at >= run.created_at,
            _belongs(brief, org_ids, session),
        )
    ).scalars().all()

    unread = {j.payload.get("organization_id") for j in due} & {str(i) for i in org_ids}
    counters = dict(run.counters or {})
    counters.update(brief_results(session, brief).counts)
    counters.update(
        companies_total=max(len(org_ids), int(counters.get("domains_found") or 0)),
        companies_read=len(org_ids) - len(unread),
        jobs_waiting=len(due),
        jobs_postponed=len(jobs) - len(due),
        jobs_failed=len(failed),
    )
    run.counters = counters
    session.flush()
    return len(due)


def own_failure(session: Session, brief: Brief, run: BriefRun) -> str | None:
    """The error that stopped the run before any company could be read."""
    job = session.execute(
        select(Job).where(
            Job.status == JobStatus.DEAD.value,
            Job.job_type.in_(_OWN_JOBS),
            Job.created_at >= run.created_at,
            Job.payload["brief_id"].astext == str(brief.id),
        ).limit(1)
    ).scalar_one_or_none()
    return (job.last_error or "the job stopped without a reason") if job else None


def finish(run: BriefRun, status: BriefRunStatus, error: str | None = None) -> None:
    run.status = status
    run.finished_at = datetime.now(timezone.utc)
    run.last_error = error
