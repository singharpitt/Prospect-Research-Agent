"""``org.score_icp`` -- score an organization and move it through its lifecycle.

Scoring is also where the priority for all downstream work is set (EDR-007).
An organization that scores well gets its buyers discovered sooner; one that
fails a gate stops consuming budget entirely.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.icp import get_profile, score_organization
from app.jobq import enqueue
from app.logging_setup import get_logger
from app.models.base import OrgStatus
from app.models.ops import Job
from app.models.organization import Organization
from app.workers.registry import handler

log = get_logger(__name__)

# How often to revisit an organization, by ICP tier (EDR-011). Refreshing
# everything at one cadence wastes most of the crawl budget on records that
# will not change.
REFRESH_DAYS_BY_TIER = {"a": 14, "b": 30, "c": 60, "d": 120, "rejected": 365}


@handler("org.score_icp")
def score_icp(session: Session, job: Job) -> dict[str, Any]:
    organization_id = job.payload.get("organization_id")
    if not organization_id:
        raise ValueError("org.score_icp requires an organization_id")

    organization = session.get(Organization, uuid.UUID(str(organization_id)))
    if organization is None:
        return {"skipped": "organization no longer exists"}
    if organization.status == OrgStatus.MERGED:
        return {"skipped": "organization was merged"}

    profile = get_profile(job.payload.get("profile_key") or "global_default")
    result = score_organization(session, organization, profile)
    now = datetime.now(timezone.utc)

    organization.icp_score = result.score
    organization.icp_profile_key = result.profile_key
    organization.icp_evaluated_at = now
    organization.icp_reasons = result.reasons

    if not result.passed:
        organization.status = OrgStatus.REJECTED
        organization.priority_score = 0.0
    elif organization.status in (OrgStatus.DISCOVERED, OrgStatus.ENRICHING, OrgStatus.REJECTED):
        # Qualified means "passed ICP and has a resolvable domain". Becoming
        # ACTIVE additionally requires at least one buyer, which is a later
        # stage's job to grant.
        organization.status = OrgStatus.QUALIFIED
        organization.priority_score = _priority(result.score, organization)

    if result.passed and organization.status in (OrgStatus.QUALIFIED, OrgStatus.ACTIVE):
        # Buyer discovery is the next stage and inherits this organization's
        # priority, so the best-fitting companies get their decision makers
        # found first (EDR-007).
        enqueue(
            session,
            "buyer.discover",
            {"organization_id": str(organization.id)},
            priority=organization.priority_score,
            dedup_key=f"buyer.discover:{organization.id}",
        )

    refresh_days = REFRESH_DAYS_BY_TIER.get(result.tier, 60)
    organization.refresh_interval_days = refresh_days
    organization.refresh_due_at = now + timedelta(days=refresh_days)

    log.info(
        "icp.scored",
        organization_id=str(organization.id),
        name=organization.canonical_name,
        score=result.score, tier=result.tier, passed=result.passed,
        status=str(organization.status),
    )
    return {
        "score": result.score,
        "tier": result.tier,
        "passed": result.passed,
        "status": str(organization.status),
    }


def _priority(icp_score: float, organization: Organization) -> float:
    """Work priority for downstream jobs.

    ICP fit dominates, with a bonus for records that are still incomplete --
    an organization we know little about has more to gain from enrichment than
    one already fully described.
    """
    completeness_gap = 0.0 if organization.primary_domain else 10.0
    freshness_bonus = 5.0 if organization.last_enriched_at is None else 0.0
    return round(icp_score + completeness_gap + freshness_bonus, 2)
