"""``buyer.discover`` -- find the decision makers at a qualified organization.

For an ICP capped at 200 employees the company's own site is the best free
buyer source available: small companies publish their founders and leadership,
and it costs one or two page fetches.

The handler is deliberately frugal. It fetches the homepage, ranks the links
that look like they list people, follows at most a couple, and stops as soon as
the size policy says it has enough. Collecting every name would cost more crawl
budget and add no buying authority (spec §24).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.acquisition.http import FetchError, fetch
from app.core import evidence as ev
from app.core.buyer import BuyerCandidate, policy_for_size, select_buyers
from app.core.evidence_store import store_fetch_result
from app.core.normalize import normalize_person_name, split_person_name
from app.extraction.people import (
    EXTRACTOR_VERSION,
    ExtractionStats,
    extract_people_with_stats,
    find_team_page_urls,
)
from app.jobq import enqueue
from app.logging_setup import get_logger
from app.models.base import BuyerTier, DomainStatus, OrgStatus
from app.models.evidence import Source
from app.models.ops import Job
from app.models.organization import Domain, Organization
from app.models.person import Person
from app.workers.registry import handler

log = get_logger(__name__)

# How many pages beyond the homepage to follow. Two covers "/about" plus
# "/team"; more is rarely additive and multiplies crawl cost across every
# organization in the database.
MAX_TEAM_PAGES = 2
MAX_PAGE_BYTES = 1024 * 1024


@handler("buyer.discover")
def discover_buyers(session: Session, job: Job) -> dict[str, Any]:
    organization_id = job.payload.get("organization_id")
    if not organization_id:
        raise ValueError("buyer.discover requires an organization_id")

    organization = session.get(Organization, uuid.UUID(str(organization_id)))
    if organization is None:
        return {"skipped": "organization no longer exists"}
    if organization.status in (OrgStatus.MERGED, OrgStatus.REJECTED):
        return {"skipped": f"organization is {organization.status}"}

    domain = session.execute(
        select(Domain)
        .where(
            Domain.organization_id == organization.id,
            Domain.status == DomainStatus.VERIFIED,
        )
        .order_by(Domain.is_primary.desc(), Domain.confidence.desc())
        .limit(1)
    ).scalar_one_or_none()

    if domain is None:
        return {"skipped": "no verified domain to crawl"}

    source = session.execute(
        select(Source).where(Source.key == "company_site")
    ).scalar_one_or_none()

    open_roles = _open_roles(session, organization)
    policy = policy_for_size(organization.employee_count, open_roles)

    candidates: list[BuyerCandidate] = []
    stats = ExtractionStats()
    pages_fetched = 0
    homepage_url = f"https://{domain.hostname}/"

    def absorb(html: str, url: str) -> None:
        found, page_stats = extract_people_with_stats(html, source_url=url)
        candidates.extend(found)
        stats.titles_seen += page_stats.titles_seen
        stats.non_buyer_titles += page_stats.non_buyer_titles

    homepage = _fetch_page(session, organization, source, homepage_url)
    if homepage is not None:
        pages_fetched += 1
        absorb(homepage.text, homepage.final_url)
        team_urls = find_team_page_urls(homepage.text, homepage.final_url)
    else:
        team_urls = []

    for url in team_urls[:MAX_TEAM_PAGES]:
        # Stop early once the policy is satisfied; the remaining pages would
        # only produce names the selector is going to discard anyway.
        if _senior_count(candidates) >= policy.sufficient_senior:
            break
        page = _fetch_page(session, organization, source, url)
        if page is None:
            continue
        pages_fetched += 1
        absorb(page.text, page.final_url)

    kept, rejected = select_buyers(candidates, policy)

    stored = 0
    for candidate in kept:
        if _persist(session, organization, source, candidate):
            stored += 1

    organization.last_enriched_at = datetime.now(timezone.utc)
    if stored > 0 and organization.status == OrgStatus.QUALIFIED:
        # ACTIVE means qualified *and* actionable: there is someone to contact.
        organization.status = OrgStatus.ACTIVE

    # Record the attempt itself, so "no buyers" is distinguishable from
    # "never looked" — which is the difference between a gap and a finding.
    ev.record(
        session,
        subject_type="organization",
        subject_id=organization.id,
        organization_id=organization.id,
        attribute="organization.buyer_discovery",
        # Records what was *observed*, not what the database did with it. The
        # first version stored the count of newly-inserted rows, which is a
        # delta: a second run inserted nothing, produced a different value, and
        # wrote a second evidence row — breaking replay idempotency. Evidence
        # describes the page, and the page yields the same buyers every time.
        value=f"{len(kept)} buyers identified",
        value_json={
            "pages_fetched": pages_fetched,
            "people_seen": stats.titles_seen,
            "filtered_as_non_buyers": stats.non_buyer_titles,
            "candidates_found": len(candidates),
            "buyers_identified": len(kept),
            "rejected": len(rejected) + stats.non_buyer_titles,
            "rejected_by_policy": len(rejected),
            "policy_band": policy.band,
            "policy_rationale": policy.rationale,
            "team_urls": team_urls[:MAX_TEAM_PAGES],
        },
        source_id=source.id if source else None,
        source_url=homepage_url,
        collector="buyer.discover",
        collector_version=EXTRACTOR_VERSION,
        confidence=ev.CONFIDENCE_STRUCTURED_FIELD,
    )

    if source is not None:
        source.buyers_found = (source.buyers_found or 0) + stored

    if stored > 0:
        enqueue(
            session,
            "email.infer",
            {"organization_id": str(organization.id)},
            priority=organization.priority_score,
            dedup_key=f"email.infer:{organization.id}",
        )

    log.info(
        "buyers.discovered",
        organization=organization.canonical_name,
        pages=pages_fetched, found=len(candidates),
        stored=stored, band=policy.band,
    )
    return {
        "pages_fetched": pages_fetched,
        "candidates": len(candidates),
        "stored": stored,
        "rejected": len(rejected),
        "policy": policy.band,
    }


def _open_roles(session: Session, organization: Organization) -> int | None:
    from app.models.evidence import Evidence

    value = session.execute(
        select(Evidence.value_text)
        .where(
            Evidence.organization_id == organization.id,
            Evidence.attribute == "organization.open_roles",
        )
        .order_by(Evidence.observed_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    try:
        return int(value) if value else None
    except (TypeError, ValueError):
        return None


def _senior_count(candidates: list[BuyerCandidate]) -> int:
    return sum(
        1
        for c in candidates
        if c.classification.tier in (BuyerTier.TIER_1, BuyerTier.TIER_2)
    )


def _fetch_page(
    session: Session,
    organization: Organization,
    source: Source | None,
    url: str,
):
    """Fetch one page, storing it as evidence. Failures are not fatal."""
    try:
        result = fetch(session, url, check_robots=True, max_bytes=MAX_PAGE_BYTES)
    except FetchError as exc:
        log.info("buyers.page_failed", url=url, error=str(exc)[:200])
        return None

    if not result.ok:
        return None

    store_fetch_result(
        session, result,
        source_id=source.id if source else None,
        organization_id=organization.id,
    )
    session.commit()
    return result


def _persist(
    session: Session,
    organization: Organization,
    source: Source | None,
    candidate: BuyerCandidate,
) -> bool:
    """Insert or refresh one buyer. Idempotent on (org, name, title)."""
    normalized_name = normalize_person_name(candidate.full_name)
    if not normalized_name:
        return False

    title_normalized = candidate.classification.normalized or None
    first, last = split_person_name(candidate.full_name)

    existing = session.execute(
        select(Person).where(
            Person.organization_id == organization.id,
            Person.normalized_name == normalized_name,
            Person.title_normalized == title_normalized,
        )
    ).scalar_one_or_none()

    now = datetime.now(timezone.utc)

    if existing is not None:
        existing.last_seen_at = now
        # Re-observing must not weaken what we already believed.
        existing.confidence = max(existing.confidence, candidate.confidence)
        if candidate.linkedin_url and not existing.linkedin_url:
            existing.linkedin_url = candidate.linkedin_url
        person = existing
        created = False
    else:
        person = Person(
            organization_id=organization.id,
            full_name=candidate.full_name[:255],
            normalized_name=normalized_name[:255],
            first_name=first[:128] if first else None,
            last_name=last[:128] if last else None,
            title_raw=(candidate.title or "")[:512] or None,
            title_normalized=title_normalized[:255] if title_normalized else None,
            buyer_tier=candidate.classification.tier,
            function=candidate.classification.function,
            seniority_rank=candidate.classification.seniority,
            confidence=candidate.confidence,
            linkedin_url=candidate.linkedin_url,
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(person)
        created = True

    session.flush()

    ev.record(
        session,
        subject_type="person",
        subject_id=person.id,
        organization_id=organization.id,
        attribute="person.title",
        value=candidate.title,
        value_json={
            "tier": str(candidate.classification.tier),
            "function": candidate.classification.function,
            "matched_rule": candidate.classification.matched_rule,
            "reason": candidate.classification.reason,
        },
        source_id=source.id if source else None,
        source_url=candidate.source_url,
        collector="people_extractor",
        collector_version=EXTRACTOR_VERSION,
        confidence=candidate.confidence,
        extraction_locator=candidate.locator,
        context_snippet=candidate.context,
    )
    return created
