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
