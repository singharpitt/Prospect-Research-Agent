"""Housekeeping jobs: lease reaping, queue purging, refresh scheduling."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.jobq import enqueue, purge_finished, reap_expired_leases
from app.logging_setup import get_logger
from app.models.base import OrgStatus
from app.models.ops import Job
from app.models.organization import Organization
from app.workers.registry import handler

log = get_logger(__name__)

# How many organizations to re-enqueue per sweep. Bounded so a large backlog
# is worked through steadily instead of flooding the queue in one burst.
REFRESH_BATCH = 200


@handler("maintenance.reap")
def reap(session: Session, job: Job) -> dict[str, Any]:
    reclaimed = reap_expired_leases(session)
    purged = purge_finished(session, timedelta(days=7))
    return {"leases_reclaimed": reclaimed, "jobs_purged": purged}


@handler("maintenance.backup")
def run_backup(session: Session, job: Job) -> dict[str, Any]:
    """Take a backup and, periodically, prove it restores.

    Restore verification is not run on every backup because it costs a full
    restore, but it is run often enough that a silently broken backup is caught
    in days rather than at the moment it is needed.
    """
    from app.ops.backup import (
        create_database_backup,
        create_evidence_backup,
        prune_old_backups,
        restore_and_verify,
    )

    result: dict[str, Any] = {}

    database = create_database_backup(session)
    result["database"] = {"bytes": database.byte_size, "seconds": round(database.duration_seconds, 1)}

    if job.payload.get("include_evidence", True):
        evidence = create_evidence_backup(session)
        result["evidence"] = {"bytes": evidence.byte_size}

    if job.payload.get("verify_restore", True):
        ok, message = restore_and_verify(session, database.record_id)
        result["restore_verified"] = ok
        result["restore_detail"] = message
        if not ok:
            # A backup that does not restore is not a backup, so this fails the
            # job loudly rather than reporting success.
            raise RuntimeError(f"restore verification failed: {message}")

    result["pruned"] = prune_old_backups(session)
    return result


@handler("maintenance.schedule_refresh")
def schedule_refresh(session: Session, job: Job) -> dict[str, Any]:
    """Re-enqueue organizations whose refresh window has elapsed (EDR-011).

    Ordered by priority so the best prospects are refreshed first when the
    backlog exceeds one batch.
    """
    now = datetime.now(timezone.utc)
    due = session.execute(
        select(Organization)
        .where(
            Organization.status.in_(
                [OrgStatus.QUALIFIED, OrgStatus.ACTIVE, OrgStatus.DORMANT]
            ),
            Organization.refresh_due_at.isnot(None),
            Organization.refresh_due_at <= now,
        )
        .order_by(Organization.priority_score.desc())
        .limit(REFRESH_BATCH)
    ).scalars().all()

    scheduled = 0
    for organization in due:
        enqueued = enqueue(
            session,
            "org.score_icp",
            {"organization_id": str(organization.id)},
            priority=organization.priority_score,
            dedup_key=f"org.score_icp:{organization.id}",
        )
        # Move the window forward regardless of whether the enqueue deduplicated,
        # otherwise an organization with an outstanding job is re-selected on
        # every sweep and starves the rest of the backlog.
        organization.refresh_due_at = now + timedelta(
            days=organization.refresh_interval_days
        )
        if enqueued is not None:
            scheduled += 1

    if scheduled:
        log.info("maintenance.refresh_scheduled", count=scheduled, due=len(due))
    return {"due": len(due), "scheduled": scheduled}


@handler("maintenance.source_intake")
def source_intake(session: Session, job: Job) -> dict[str, Any]:
    """Keep organization intake flowing (D-092).

    The acquisition audit measured ``source.discover`` running three times in
    7.25 days, all on one day, while `dba_directory` held 557 unprocessed
    records behind a ``limit: 50``. Discovery was being driven by hand.

    This sweep enqueues discovery for every enabled source that has a backlog,
    and refuses to do so while request amplification is above the safe line --
    scaling intake into an amplifying crawler multiplies network load rather
    than coverage, which is exactly what the audit forbade.
    """
    from app.models.evidence import Source
    from app.ops.amplification import measure, take_snapshot

    report = measure(session)
    if not report.is_safe:
        measured = (
            report.per_distinct_url if report.window_is_unknown
            else report.recent_amplification
        )
        # `recent_amplification` is float('inf') when the window spent requests
        # and gained no new URL -- the worst case, not an error. PostgreSQL's
        # JSON type rejects the token "Infinity", so an unguarded inf here
        # killed the job as a DataError and the whole intake sweep stopped for
        # months. The infinity is reported as a flag, not a number, so the
        # finding survives the round-trip (D-092 follow-up).
        measured_finite = math.isfinite(measured)
        amplification = round(measured, 2) if measured_finite else None
        log.warning(
            "intake.blocked_by_amplification",
            amplification=amplification,
            amplification_infinite=not measured_finite,
            window_requests=report.window_requests,
            window_urls=report.window_urls,
        )
        # Snapshot even when blocked, so the next sweep judges the window that
        # just elapsed rather than re-reading the same stale delta forever.
        take_snapshot(session)
        return {
            "skipped": "amplification above safe limit",
            "amplification": amplification,
            "amplification_infinite": not measured_finite,
        }

    sources = session.execute(
        select(Source).where(Source.enabled.is_(True))
    ).scalars().all()

    enqueued = 0
    for source in sources:
        config = source.config or {}
        # A paginated source is one that walks a directory. A hand-fed domain
        # list has nothing to page through and re-running it would re-confirm
        # the same companies forever, so it is never swept.
        if not config.get("directory_url"):
            continue

        cursor = config.get("cursor")
        total = config.get("backlog_total")
        # A source that has never run has neither key. Requiring both meant
        # automation could not start any source it did not already inherit --
        # every new directory needed a manual first run, which is exactly the
        # hand-driven discovery this sweep exists to eliminate. An unknown
        # cursor means "start at the beginning", not "skip forever".
        if cursor is not None and total is not None and int(cursor) >= int(total):
            continue
        cursor = 0 if cursor is None else int(cursor)

        # Two things the dedup_key cannot do on its own.
        #
        # First, the partial unique index covers status='pending' only, so a
        # discover job that outlives the 2h sweep interval is 'running' and no
        # longer suppresses anything -- a second sweep would enqueue a
        # concurrent twin that walks the same window and re-fetches every
        # member. That is the audit's root cause #1 reappearing one layer up.
        #
        # Second, `enqueue` uses ON CONFLICT DO UPDATE, which returns the
        # *existing* row's id rather than None, so its return value cannot tell
        # a fresh insert from a deduplicated one.
        #
        # An explicit check for an outstanding job answers both.
        outstanding = session.execute(
            select(Job.id).where(
                Job.job_type == "source.discover",
                Job.payload["source_id"].astext == str(source.id),
                Job.status.in_(("pending", "running")),
            ).limit(1)
        ).scalar_one_or_none()
        if outstanding is not None:
            log.debug(
                "intake.discover_already_outstanding",
                source=source.key, job_id=str(outstanding),
            )
            continue

        enqueue(
            session, "source.discover", {"source_id": str(source.id)},
            priority=30.0,
            dedup_key=f"source.discover:{source.key}:{cursor}",
        )
        enqueued += 1

    # Close the window only once the sweep has decided. Everything the next
    # sweep measures is the work this one authorised.
    take_snapshot(session)
    return {"sources_considered": len(sources), "enqueued": enqueued}
