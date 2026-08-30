"""Housekeeping jobs: lease reaping, queue purging, refresh scheduling."""

from __future__ import annotations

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
