"""Prospect endpoints — the product's primary API surface.

One row per *person*, not per company. The organization appears as context on
the prospect, which is the correct direction: a company is an input, a person
is the output.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, asc, desc, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import Page, pagination, require_token
from app.api.schemas import (
    ContactQueueItem,
    ContactQueueResponse,
    ProspectDetail,
    ProspectListResponse,
    ProspectSummary,
)
from app.core.blockers import (
    Blocker,
    classify_buyers,
    not_fit_person_ids,
    open_reviews,
    tally,
)
from app.db import get_db
from app.models.base import BuyerTier, ProspectStatus
from app.models.evidence import Evidence, Source
from app.models.organization import Domain, Organization
from app.models.person import Email, Person
from app.models.prospect import Prospect
from app.models.review import PersonReview

router = APIRouter(prefix="/api", tags=["prospects"], dependencies=[Depends(require_token)])

SORTABLE = {
    "confidence": Prospect.confidence,
    "icp_score": Prospect.icp_score,
    "relevance": Prospect.buyer_relevance,
    "name": Prospect.full_name,
    "company": Prospect.company_name,
    "seniority": Prospect.buyer_tier,
    "last_evaluated_at": Prospect.last_evaluated_at,
    "first_accepted_at": Prospect.first_accepted_at,
}


def _apply_filters(
    stmt: Select,
    *,
    q: str | None,
    status: list[str] | None,
    country: list[str] | None,
    buyer_tier: list[str] | None,
    function: list[str] | None,
    email_status: list[str] | None,
    acquisition: list[str] | None,
    size_band: list[str] | None,
    source: list[str] | None,
    min_confidence: float | None,
    min_icp: float | None,
    has_email: bool | None,
    contactability: list[str] | None = None,
    missing: list[str] | None = None,
    stale: bool | None = None,
    review: str | None = None,
    organization_id: uuid.UUID | None = None,
) -> Select:
    if organization_id is not None:
        stmt = stmt.where(Prospect.organization_id == organization_id)
    if review == "undecided":
        stmt = stmt.where(
            Prospect.person_id.not_in(
                select(PersonReview.person_id).where(PersonReview.closed_at.is_(None))
            )
        )
    elif review == "active":
        stmt = stmt.where(Prospect.person_id.not_in(not_fit_person_ids()))
    elif review:
        stmt = stmt.where(
            Prospect.person_id.in_(
                select(PersonReview.person_id).where(
                    PersonReview.closed_at.is_(None), PersonReview.decision == review
                )
            )
        )
    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Prospect.full_name.ilike(pattern),
                Prospect.company_name.ilike(pattern),
                Prospect.domain.ilike(pattern),
                Prospect.email_address.ilike(pattern),
                Prospect.title.ilike(pattern),
                Prospect.city.ilike(pattern),
            )
        )
    if status:
        stmt = stmt.where(Prospect.status.in_(status))
    if country:
        stmt = stmt.where(Prospect.country_code.in_([c.upper() for c in country]))
    if buyer_tier:
        stmt = stmt.where(Prospect.buyer_tier.in_(buyer_tier))
    if function:
        stmt = stmt.where(Prospect.function.in_(function))
    if email_status:
        stmt = stmt.where(Prospect.email_status.in_(email_status))
    if acquisition:
        stmt = stmt.where(Prospect.email_acquisition.in_(acquisition))
    if size_band:
        stmt = stmt.where(Prospect.size_band.in_(size_band))
    if source:
        stmt = stmt.where(Prospect.origin_source_key.in_(source))
    if min_confidence is not None:
        stmt = stmt.where(Prospect.confidence >= min_confidence)
    if min_icp is not None:
        stmt = stmt.where(Prospect.icp_score >= min_icp)
    if contactability:
        stmt = stmt.where(Prospect.contactability.in_(contactability))
    if missing:
        # Filtering *for absence* is how an operator finds work: "which
        # prospects still need a country" is a task list, not a complaint.
        gaps = {
            "country": Prospect.country_code,
            "city": Prospect.city,
            "industry": Prospect.industry,
            "size": Prospect.size_band,
            "person_email": Prospect.email_address,
            "company_email": Prospect.company_email,
            "phone": Prospect.phone,
            "professional_url": Prospect.professional_url,
        }
        for name in missing:
            column = gaps.get(name)
            if column is None:
                continue
            if name == "size":
                # The band is a string, and "unknown" is a value the scorer
                # writes deliberately rather than a gap it left. For an operator
                # looking for work, both mean the same thing.
                stmt = stmt.where(or_(column.is_(None), column == "unknown"))
            else:
                stmt = stmt.where(column.is_(None))
    if stale is True:
        cutoff = datetime.now(timezone.utc) - timedelta(days=180)
        stmt = stmt.where(
            or_(Prospect.last_evaluated_at.is_(None), Prospect.last_evaluated_at < cutoff)
        )
    if has_email is True:
        stmt = stmt.where(Prospect.email_address.isnot(None))
    elif has_email is False:
        stmt = stmt.where(Prospect.email_address.is_(None))
    return stmt


@router.get("/prospects", response_model=ProspectListResponse)
def list_prospects(
    db: Session = Depends(get_db),
    page: Page = Depends(pagination),
    q: str | None = Query(None, max_length=200),
    status: list[str] | None = Query(None),
    country: list[str] | None = Query(None),
    buyer_tier: list[str] | None = Query(None),
    function: list[str] | None = Query(None),
    email_status: list[str] | None = Query(None),
    acquisition: list[str] | None = Query(None),
    size_band: list[str] | None = Query(None),
    source: list[str] | None = Query(None),
    min_confidence: float | None = Query(None, ge=0, le=1),
    min_icp: float | None = Query(None, ge=0, le=100),
    has_email: bool | None = Query(None),
    contactability: list[str] | None = Query(None),
    missing: list[str] | None = Query(None, description="fields that must be absent"),
    stale: bool | None = Query(None),
    blocker: Literal["ready", "more_work", "nothing_published", "no_email"] | None = Query(None),
    review: Literal["undecided", "active", "keep", "research", "not_fit"] | None = Query(
        None, description="active = everyone except not_fit"
    ),
    organization_id: uuid.UUID | None = Query(None),
    sort: str = Query("confidence"),
    order: Literal["asc", "desc"] = Query("desc"),
) -> ProspectListResponse:
    if sort not in SORTABLE:
        raise HTTPException(400, f"sort must be one of: {', '.join(sorted(SORTABLE))}")

    filters = dict(
        q=q, status=status, country=country, buyer_tier=buyer_tier, function=function,
        email_status=email_status, acquisition=acquisition, size_band=size_band,
        source=source, min_confidence=min_confidence, min_icp=min_icp, has_email=has_email,
        contactability=contactability, missing=missing, stale=stale, review=review,
        organization_id=organization_id,
    )
    blockers = classify_buyers(db)
    reviews = open_reviews(db)

    matching = db.execute(_apply_filters(select(Prospect.person_id), **filters)).scalars().all()
    by_blocker = tally(blockers[i].group for i in matching if i in blockers)
    total = by_blocker[blocker] if blocker else len(matching)

    column = SORTABLE[sort]
    direction = desc if order == "desc" else asc
    listing = _apply_filters(select(Prospect), **filters)
    if blocker:
        listing = listing.where(
            Prospect.person_id.in_([i for i, b in blockers.items() if b.group == blocker])
        )
    rows = db.execute(
        listing
        .order_by(direction(column).nullslast(), Prospect.id)
        .limit(page.limit)
        .offset(page.offset)
    ).scalars().all()

    return ProspectListResponse(
        total=total, limit=page.limit, offset=page.offset,
        items=[summarise(p, blockers, reviews) for p in rows],
        funnel=funnel_counts(db),
        blockers=by_blocker,
    )


def summarise(
    prospect: Prospect,
    blockers: dict[uuid.UUID, Blocker],
    reviews: dict[uuid.UUID, PersonReview],
) -> ProspectSummary:
    """The stored row plus the two things computed or decided about it."""
    out = ProspectSummary.model_validate(prospect)
    blocker = blockers.get(prospect.person_id)
    if blocker is not None:
        out.blocker = blocker.group
        out.blocker_why = blocker.why
        out.blocker_next = blocker.next_step
        out.tried = blocker.tried
    review = reviews.get(prospect.person_id)
    if review is not None:
        out.review = str(review.decision)
    return out


def funnel_counts(db: Session) -> dict[str, int]:
    """The real business funnel, ending where the product ends."""
    by_status = dict(
        db.execute(
            select(Prospect.status, func.count(Prospect.id)).group_by(Prospect.status)
        ).all()
    )
    return {
        "organizations": db.execute(
            select(func.count(Organization.id)).where(Organization.status != "merged")
        ).scalar_one(),
        "buyers": db.execute(
            select(func.count(Person.id)).where(Person.buyer_tier != BuyerTier.NON_BUYER)
        ).scalar_one(),
        "prospects": db.execute(select(func.count(Prospect.id))).scalar_one(),
        **{
            status.value: int(by_status.get(status, 0))
            for status in ProspectStatus
        },
    }


@router.get("/prospects/{prospect_id}", response_model=ProspectDetail)
def get_prospect(prospect_id: uuid.UUID, db: Session = Depends(get_db)) -> ProspectDetail:
    """One prospect and its full chain: person → role → organization → contact
    → evidence → confidence → source history."""
    prospect = db.get(Prospect, prospect_id)
    if prospect is None:
        raise HTTPException(404, "prospect not found")

    person = db.get(Person, prospect.person_id)
    organization = db.get(Organization, prospect.organization_id)

    emails = db.execute(
        select(Email).where(Email.person_id == prospect.person_id)
    ).scalars().all()

    domains = db.execute(
        select(Domain).where(Domain.organization_id == prospect.organization_id)
    ).scalars().all()

    # Person-level evidence answers "why do we believe this person works here
    # and holds this role?"; organization-level evidence answers "why is this
    # company in scope?". Both belong on the page, separated.
    person_evidence = db.execute(
        select(Evidence, Source.key, Source.trust_score)
        .outerjoin(Source, Evidence.source_id == Source.id)
        .where(Evidence.subject_type == "person", Evidence.subject_id == prospect.person_id)
        .order_by(Evidence.observed_at.desc())
        .limit(50)
    ).all()

    organization_evidence = db.execute(
        select(Evidence, Source.key, Source.trust_score)
        .outerjoin(Source, Evidence.source_id == Source.id)
        .where(
            Evidence.organization_id == prospect.organization_id,
            Evidence.subject_type == "organization",
            Evidence.is_current.is_(True),
        )
        .order_by(Evidence.observed_at.desc())
        .limit(50)
    ).all()

    def serialise(rows) -> list[dict[str, Any]]:
        return [
            {
                "id": str(e.id), "attribute": e.attribute,
                "value": e.value_text, "value_json": e.value_json,
                "source": key, "source_trust": trust, "source_url": e.source_url,
                "collector": e.collector, "collector_version": e.collector_version,
                "extraction_locator": e.extraction_locator,
                "context_snippet": e.context_snippet,
                "confidence": e.confidence,
                "verification_state": str(e.verification_state),
                "observed_at": e.observed_at, "observation_count": e.observation_count,
            }
            for e, key, trust in rows
        ]

    return ProspectDetail(
        **summarise(prospect, classify_buyers(db), open_reviews(db)).model_dump(),
        acceptance_reasons=prospect.acceptance_reasons,
        organization_confidence=prospect.organization_confidence,
        identity_confidence=prospect.identity_confidence,
        role_confidence=prospect.role_confidence,
        contact_confidence=prospect.contact_confidence,
        linkedin_url=person.linkedin_url if person else None,
        company_address=organization.headquarters_address if organization else None,
        # company_email and industry are NOT passed here. Both are now fields
        # on ProspectSummary, so model_dump() already supplies them, and
        # passing them again is a TypeError before __init__ ever runs — every
        # request for a prospect's detail returned 500. The denormalised copy
        # on the prospect row is the one to use: it is what the list view shows,
        # and the two views must not disagree.
        employee_count=organization.employee_count if organization else None,
        emails=[
            {
                "address": e.address, "status": str(e.status),
                "acquisition": getattr(e, "acquisition_method", None) or e.origin,
                "pattern_used": e.pattern_used, "confidence": e.confidence,
                "has_mx": e.has_mx, "last_validated_at": e.last_validated_at,
            }
            for e in emails
        ],
        domains=[
            {"hostname": d.hostname, "status": str(d.status), "is_primary": d.is_primary,
             "confidence": d.confidence, "title": d.title}
            for d in domains
        ],
        person_evidence=serialise(person_evidence),
        organization_evidence=serialise(organization_evidence),
    )

@router.get("/contact-queue", response_model=ContactQueueResponse)
def contact_queue(
    gap: str | None = Query(None, description="filter to one gap"),
    limit: int = Query(200, ge=1, le=1000),
    session: Session = Depends(get_db),
    _: None = Depends(require_token),
) -> ContactQueueResponse:
    """Buyers with no usable contact, each with the reason and the next move.

    This is the product's actual work queue. A buyer without a contact is not
    a failure to be hidden — it is a specific, closeable task, and the whole
    point of diagnosing rather than counting is that the operator can see which
    ones are closeable and which are finished.
    """
    from app.core.contact_diagnostics import GAP_REMEDY, diagnose_all, gap_distribution

    diagnoses = diagnose_all(session)
    distribution = gap_distribution(diagnoses)
    if gap:
        diagnoses = [d for d in diagnoses if d.gap.value == gap]

    counts = dict(
        session.execute(
            select(Evidence.subject_id, func.count(Evidence.id))
            .where(Evidence.subject_type == "person")
            .group_by(Evidence.subject_id)
        ).all()
    )

    items: list[ContactQueueItem] = []
    for diagnosis in diagnoses[:limit]:
        items.append(
            ContactQueueItem(
                person_id=str(diagnosis.person_id),
                full_name=diagnosis.full_name,
                title=diagnosis.title,
                buyer_tier=diagnosis.buyer_tier,
                organization=diagnosis.organization,
                domain=diagnosis.domain,
                gap=diagnosis.gap.value,
                detail=diagnosis.detail,
                next_action=GAP_REMEDY.get(diagnosis.gap, ""),
                strategies_attempted=diagnosis.strategies_tried,
                requests_spent=diagnosis.requests_spent,
                evidence_count=int(counts.get(diagnosis.person_id, 0)),
                confidence=round(float(diagnosis.pattern_confidence or 0.0), 2),
                pages_stored=diagnosis.pages_stored,
                profile_url=diagnosis.profile_url,
                linkedin_url=diagnosis.linkedin_url,
            )
        )
    return ContactQueueResponse(items=items, total=len(diagnoses), gaps=distribution)
