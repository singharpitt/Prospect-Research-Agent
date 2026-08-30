"""Organization and prospect endpoints -- the UI's main data source."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, asc, desc, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import Page, pagination, require_token
from app.api.schemas import (
    EvidenceListResponse,
    EvidenceOut,
    MergeReviewOut,
    OrganizationDetail,
    OrganizationListResponse,
    OrganizationSummary,
)
from app.db import get_db
from app.models.base import BuyerTier, DomainStatus, OrgStatus
from app.models.evidence import Evidence, Signal, Source, Technology
from app.models.ops import MergeDecision
from app.models.organization import (
    Domain,
    Location,
    Organization,
    OrganizationIdentifier,
    OrganizationName,
)
from app.models.person import Person

router = APIRouter(prefix="/api", tags=["organizations"], dependencies=[Depends(require_token)])

SORTABLE = {
    "icp_score": Organization.icp_score,
    "priority_score": Organization.priority_score,
    "name": Organization.canonical_name,
    "last_seen_at": Organization.last_seen_at,
    "first_seen_at": Organization.first_seen_at,
    "employee_count": Organization.employee_count,
    "refresh_due_at": Organization.refresh_due_at,
}


def _icp_tier(score: float | None) -> str | None:
    if score is None:
        return None
    if score >= 75:
        return "a"
    if score >= 50:
        return "b"
    if score >= 30:
        return "c"
    return "d"


def _live(stmt: Select) -> Select:
    """Exclude merged records.

    Applied centrally rather than left to each caller: a merged organization is
    retained for provenance, and leaking it into a list would show the operator
    a duplicate the system has already resolved.
    """
    return stmt.where(Organization.status != OrgStatus.MERGED)


def _apply_filters(
    stmt: Select,
    *,
    q: str | None,
    status: list[str] | None,
    country: list[str] | None,
    min_icp: float | None,
    max_icp: float | None,
    has_domain: bool | None,
    has_buyers: bool | None,
) -> Select:
    if q:
        # ILIKE with an escaped pattern; the value is always a bound parameter,
        # never interpolated into SQL.
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Organization.canonical_name.ilike(pattern),
                Organization.normalized_name.ilike(pattern),
                Organization.primary_domain.ilike(pattern),
            )
        )
    if status:
        stmt = stmt.where(Organization.status.in_(status))
    if country:
        stmt = stmt.where(Organization.country_code.in_([c.upper() for c in country]))
    if min_icp is not None:
        stmt = stmt.where(Organization.icp_score >= min_icp)
    if max_icp is not None:
        stmt = stmt.where(Organization.icp_score <= max_icp)
    if has_domain is True:
        stmt = stmt.where(Organization.primary_domain.isnot(None))
    elif has_domain is False:
        stmt = stmt.where(Organization.primary_domain.is_(None))
    if has_buyers is not None:
        buyer_exists = (
            select(Person.id)
            .where(
                Person.organization_id == Organization.id,
                Person.buyer_tier != BuyerTier.NON_BUYER,
            )
            .exists()
        )
        stmt = stmt.where(buyer_exists if has_buyers else ~buyer_exists)
    return stmt


@router.get("/organizations", response_model=OrganizationListResponse)
def list_organizations(
    db: Session = Depends(get_db),
    page: Page = Depends(pagination),
    q: str | None = Query(None, max_length=200, description="Search name or domain"),
    status: list[str] | None = Query(None),
    country: list[str] | None = Query(None),
    min_icp: float | None = Query(None, ge=0, le=100),
    max_icp: float | None = Query(None, ge=0, le=100),
    has_domain: bool | None = Query(None),
    has_buyers: bool | None = Query(None),
    sort: str = Query("priority_score"),
    order: Literal["asc", "desc"] = Query("desc"),
) -> OrganizationListResponse:
    if sort not in SORTABLE:
        raise HTTPException(400, f"sort must be one of: {', '.join(sorted(SORTABLE))}")

    filters = dict(
        q=q, status=status, country=country, min_icp=min_icp, max_icp=max_icp,
        has_domain=has_domain, has_buyers=has_buyers,
    )

    count_stmt = _apply_filters(_live(select(func.count(Organization.id))), **filters)
    total = db.execute(count_stmt).scalar_one()

    column = SORTABLE[sort]
    direction = desc if order == "desc" else asc
    stmt = (
        _apply_filters(_live(select(Organization)), **filters)
        # nulls last in both directions, so unscored records never crowd out
        # the ones the operator asked to see first.
        .order_by(direction(column).nullslast(), Organization.id)
        .limit(page.limit)
        .offset(page.offset)
    )
    organizations = db.execute(stmt).scalars().all()
    return OrganizationListResponse(
        total=total, limit=page.limit, offset=page.offset,
        items=[_summary(db, org) for org in organizations],
    )


def _summary(db: Session, org: Organization) -> OrganizationSummary:
    buyer_count = db.execute(
        select(func.count(Person.id)).where(
            Person.organization_id == org.id, Person.buyer_tier != BuyerTier.NON_BUYER
        )
    ).scalar_one()
    evidence_count = db.execute(
        select(func.count(Evidence.id)).where(Evidence.organization_id == org.id)
    ).scalar_one()
    signal = db.execute(
        select(Signal)
        .where(Signal.organization_id == org.id)
        .order_by(Signal.strength.desc(), Signal.observed_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    return OrganizationSummary(
        id=org.id,
        canonical_name=org.canonical_name,
        primary_domain=org.primary_domain,
        country_code=org.country_code,
        industry=org.industry,
        employee_count=org.employee_count,
        status=str(org.status),
        icp_score=org.icp_score,
        icp_tier=_icp_tier(org.icp_score),
        priority_score=org.priority_score,
        buyer_count=buyer_count,
        evidence_count=evidence_count,
        top_signal=signal.value_text if signal else None,
        phone=org.phone,
        contact_email=org.contact_email,
        first_seen_at=org.first_seen_at,
        last_seen_at=org.last_seen_at,
        refresh_due_at=org.refresh_due_at,
    )


@router.get("/organizations/{organization_id}", response_model=OrganizationDetail)
def get_organization(
    organization_id: uuid.UUID, db: Session = Depends(get_db)
) -> OrganizationDetail:
    org = db.execute(
        select(Organization)
        .where(Organization.id == organization_id)
        .options(
            selectinload(Organization.domains),
            selectinload(Organization.names),
            selectinload(Organization.identifiers),
            selectinload(Organization.locations),
        )
    ).scalar_one_or_none()
    if org is None:
        raise HTTPException(404, "organization not found")

    people = db.execute(
        select(Person)
        .where(Person.organization_id == org.id)
        .options(selectinload(Person.emails))
        .order_by(Person.seniority_rank.asc(), Person.confidence.desc())
    ).scalars().all()

    signals = db.execute(
        select(Signal)
        .where(Signal.organization_id == org.id)
        .order_by(Signal.observed_at.desc())
    ).scalars().all()

    technologies = db.execute(
        select(Technology).where(Technology.organization_id == org.id)
    ).scalars().all()

    # The resolved view: for each attribute, the value currently believed and
    # what supports it. This is what makes the detail page answer "why?".
    current = db.execute(
        select(Evidence, Source.key, Source.trust_score)
        .outerjoin(Source, Evidence.source_id == Source.id)
        .where(Evidence.organization_id == org.id, Evidence.is_current.is_(True))
    ).all()
    resolved = {
        evidence.attribute: {
            "value": evidence.value_text,
            "value_json": evidence.value_json,
            "confidence": evidence.confidence,
            "verification_state": str(evidence.verification_state),
            "source": source_key,
            "source_trust": source_trust,
            "observed_at": evidence.observed_at,
            "evidence_id": str(evidence.id),
        }
        for evidence, source_key, source_trust in current
    }

    base = _summary(db, org)
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)

    def _active(signal: Signal) -> bool:
        decays = signal.decays_at
        if decays is None:
            return True
        if decays.tzinfo is None:
            decays = decays.replace(tzinfo=timezone.utc)
        return decays > now

    return OrganizationDetail(
        **base.model_dump(),
        description=org.description,
        legal_form=org.legal_form,
        founded_year=org.founded_year,
        icp_profile_key=org.icp_profile_key,
        icp_reasons=org.icp_reasons,
        icp_evaluated_at=org.icp_evaluated_at,
        phone_country=org.phone_country,
        headquarters_address=org.headquarters_address,
        identity_confidence=org.identity_confidence,
        refresh_interval_days=org.refresh_interval_days,
        dormancy_level=org.dormancy_level,
        merged_into_id=org.merged_into_id,
        names=[
            {
                "name": n.name, "name_type": n.name_type, "is_primary": n.is_primary,
                "last_seen_at": n.last_seen_at,
            }
            for n in org.names
        ],
        domains=list(org.domains),
        identifiers=[
            {"scheme": i.scheme, "value": i.value, "country_code": i.country_code,
             "confidence": i.confidence}
            for i in org.identifiers
        ],
        locations=[
            {"location_type": loc.location_type, "city": loc.city, "region": loc.region,
             "country_code": loc.country_code, "address_raw": loc.address_raw}
            for loc in org.locations
        ],
        signals=[
            {
                "id": s.id, "signal_type": s.signal_type, "value_text": s.value_text,
                "value_json": s.value_json, "strength": s.strength,
                "observed_at": s.observed_at, "decays_at": s.decays_at,
                "is_active": _active(s),
            }
            for s in signals
        ],
        people=list(people),
        technologies=[
            {"technology": t.technology, "category": t.category,
             "detection_method": t.detection_method, "confidence": t.confidence}
            for t in technologies
        ],
        resolved_attributes=resolved,
    )


@router.get("/organizations/{organization_id}/evidence", response_model=EvidenceListResponse)
def get_evidence(
    organization_id: uuid.UUID,
    db: Session = Depends(get_db),
    page: Page = Depends(pagination),
    attribute: str | None = Query(None, max_length=128),
    current_only: bool = Query(False),
) -> EvidenceListResponse:
    """The full provenance trail. Append-only, so history is visible here."""
    if db.get(Organization, organization_id) is None:
        raise HTTPException(404, "organization not found")

    conditions = [Evidence.organization_id == organization_id]
    if attribute:
        conditions.append(Evidence.attribute == attribute)
    if current_only:
        conditions.append(Evidence.is_current.is_(True))

    total = db.execute(
        select(func.count(Evidence.id)).where(*conditions)
    ).scalar_one()

    rows = db.execute(
        select(Evidence, Source.key, Source.trust_score)
        .outerjoin(Source, Evidence.source_id == Source.id)
        .where(*conditions)
        .order_by(Evidence.observed_at.desc(), Evidence.id)
        .limit(page.limit)
        .offset(page.offset)
    ).all()

    return EvidenceListResponse(
        total=total, limit=page.limit, offset=page.offset,
        items=[
            EvidenceOut(
                id=e.id, attribute=e.attribute, subject_type=e.subject_type,
                value_text=e.value_text, value_json=e.value_json,
                source_key=source_key, source_trust=source_trust,
                source_url=e.source_url, collector=e.collector,
                collector_version=e.collector_version,
                extraction_locator=e.extraction_locator,
                context_snippet=e.context_snippet, confidence=e.confidence,
                verification_state=str(e.verification_state),
                is_current=e.is_current, observation_count=e.observation_count,
                observed_at=e.observed_at, last_seen_at=e.last_seen_at,
                has_raw_document=e.raw_document_id is not None,
            )
            for e, source_key, source_trust in rows
        ],
    )


@router.get("/merge-reviews", response_model=list[MergeReviewOut], tags=["data quality"])
def list_merge_reviews(
    db: Session = Depends(get_db), limit: int = Query(100, ge=1, le=500)
) -> list[MergeReviewOut]:
    """Pairs entity resolution declined to decide alone."""
    rows = db.execute(
        select(MergeDecision)
        .where(MergeDecision.decision == "needs_review")
        .order_by(MergeDecision.score.desc())
        .limit(limit)
    ).scalars().all()

    names: dict[uuid.UUID, str] = {}
    ids = {r.survivor_id for r in rows} | {r.candidate_id for r in rows}
    if ids:
        names = dict(
            db.execute(
                select(Organization.id, Organization.canonical_name).where(
                    Organization.id.in_(ids)
                )
            ).all()
        )

    return [
        MergeReviewOut(
            id=r.id, survivor_id=r.survivor_id, candidate_id=r.candidate_id,
            survivor_name=names.get(r.survivor_id),
            candidate_name=names.get(r.candidate_id),
            decision=r.decision, score=r.score, rules_matched=r.rules_matched,
            notes=r.notes, decided_at=r.decided_at,
        )
        for r in rows
    ]
