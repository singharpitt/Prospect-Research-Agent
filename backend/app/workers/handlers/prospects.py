"""``prospect.evaluate`` -- assemble and judge the platform's output unit.

Everything upstream feeds this. The handler gathers what is known about one
person — who they are, that they work where we think they do, what authority
the role carries, and how to reach them — hands it to the acceptance model, and
materialises the verdict as a ``Prospect`` row.

It runs after contact discovery rather than as part of it, so a prospect is
re-judged whenever any of its inputs changes, and the reasoning is written down
each time.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core import evidence as ev
from app.core.icp import get_profile, size_band
from app.core.prospect import ProspectInput, evaluate as evaluate_acceptance, refresh_interval
from app.logging_setup import get_logger
from app.models.base import (
    SurfaceKind,
    BuyerTier,
    DomainStatus,
    EmailStatus,
    OrgStatus,
    ProspectStatus,
)
from app.models.evidence import Evidence, Source
from app.models.ops import Job
from app.models.organization import Domain, Location, Organization

from app.models.person import PersonSurface, Email, Person, SuppressionEntry
from app.models.prospect import Prospect
from app.workers.registry import handler

log = get_logger(__name__)


@handler("prospect.evaluate")
def evaluate_prospects(session: Session, job: Job) -> dict[str, Any]:
    """Evaluate one person, or every buyer at one organization."""
    person_id = job.payload.get("person_id")
    organization_id = job.payload.get("organization_id")

    if person_id:
        people = [session.get(Person, uuid.UUID(str(person_id)))]
        people = [p for p in people if p is not None]
    elif organization_id:
        people = list(
            session.execute(
                select(Person)
                .where(
                    Person.organization_id == uuid.UUID(str(organization_id)),
                    Person.buyer_tier != BuyerTier.NON_BUYER,
                )
                # A stable order matters because each person is locked in turn:
                # two workers walking the same organization in different orders
                # can take the locks in opposite sequences and deadlock, and a
                # person-scoped job blocked behind them hits the statement
                # timeout. Ordering makes the sequence identical for everyone.
                .order_by(Person.id)
            ).scalars().all()
        )
    else:
        raise ValueError("prospect.evaluate requires person_id or organization_id")

    if not people:
        return {"skipped": "no people to evaluate"}

    outcomes: dict[str, int] = {}
    for person in people:
        status = _evaluate_person(session, person)
        outcomes[status.value] = outcomes.get(status.value, 0) + 1

    # Every person in a batch belongs to one organization, so one sync covers
    # them all.
    for organization_id in {p.organization_id for p in people}:
        _sync_organization_status(session, organization_id)

    log.info("prospects.evaluated", count=len(people), outcomes=outcomes)
    return {"evaluated": len(people), **outcomes}


def _evaluate_person(session: Session, person: Person) -> ProspectStatus:
    organization = session.get(Organization, person.organization_id)
    if organization is None:  # pragma: no cover - defensive
        return ProspectStatus.REJECTED

    # Taken *before* the reads it protects. Held after them, it prevented the
    # duplicate insert and nothing else: two workers could each compute a
    # verdict from the same pre-lock snapshot, and the one that committed
    # second would write its stale judgement over a fresher one — including
    # over an acceptance made from an address it had not seen. The lock is
    # transaction-scoped, so the commit or rollback releases it with no
    # explicit unlock, and the unique constraint remains the last boundary
    # rather than the first.
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"prospect:{person.id}"},
    )

    candidate = _gather(session, person, organization)
    result = evaluate_acceptance(candidate)
    now = datetime.now(timezone.utc)

    email = _best_email(session, person)

    prospect = session.execute(
        select(Prospect).where(Prospect.person_id == person.id)
    ).scalar_one_or_none()

    if prospect is None:
        prospect = Prospect(person_id=person.id, organization_id=organization.id)
        session.add(prospect)

    was_accepted = prospect.status == ProspectStatus.ACCEPTED

    prospect.organization_id = organization.id
    prospect.email_id = email.id if email else None
    prospect.status = result.status
    prospect.contactability = result.contactability
    location = session.execute(
        select(Location).where(Location.organization_id == organization.id)
    ).scalars().first()
    prospect.city = location.city if location else None
    prospect.industry = organization.industry
    prospect.company_email = organization.contact_email
    prospect.company_phone = organization.phone
    prospect.professional_url = _other_surface_url(session, person)
    prospect.personal_site = _surface_url(session, person, SurfaceKind.PERSONAL_SITE)
    prospect.acceptance_reasons = result.as_reasons()
    prospect.confidence = result.confidence
    prospect.organization_confidence = result.organization_confidence
    prospect.identity_confidence = result.identity_confidence
    prospect.role_confidence = result.role_confidence
    prospect.contact_confidence = result.contact_confidence
    prospect.buyer_relevance = result.buyer_relevance

    prospect.full_name = person.full_name[:255]
    prospect.title = (person.title_raw or person.title_normalized or "")[:512] or None
    prospect.buyer_tier = person.buyer_tier
    prospect.function = person.function
    prospect.company_name = organization.canonical_name[:512]
    prospect.domain = organization.primary_domain
    prospect.country_code = organization.country_code
    prospect.email_address = email.address if email else None
    prospect.email_status = str(email.status) if email else None
    prospect.email_acquisition = (
        getattr(email, "acquisition_method", None) or email.origin
    ) if email else None
    # Person only. This used to fall back to the organization's number, so a
    # shared switchboard appeared in the prospect's phone column and every
    # reader — the table, the export, the API — presented it as a direct line
    # for that individual. The company's number has its own column now.
    prospect.phone = person.phone
    prospect.booking_url = person.booking_url
    prospect.icp_score = organization.icp_score
    prospect.size_band = size_band(organization.employee_count, candidate_open_roles(session, organization))
    prospect.origin_source_key = _origin_source(session, organization)
    prospect.evidence_count = session.execute(
        select(func.count(Evidence.id)).where(Evidence.organization_id == organization.id)
    ).scalar_one()

    prospect.last_evaluated_at = now
    prospect.refresh_due_at = now + refresh_interval(result.status)
    if result.status == ProspectStatus.ACCEPTED and prospect.first_accepted_at is None:
        prospect.first_accepted_at = now

    session.flush()

    # Record the decision itself. An acceptance that cannot be explained later
    # is indistinguishable from a guess.
    ev.record(
        session,
        subject_type="person",
        subject_id=person.id,
        organization_id=organization.id,
        attribute="prospect.acceptance",
        value=result.status.value,
        value_json=result.as_reasons(),
        source_id=None,
        collector="prospect.evaluate",
        collector_version="1",
        confidence=result.confidence,
        context_snippet="; ".join(
            c.detail for c in result.criteria if c.blocking and not c.passed
        )[:500] or "all criteria passed",
    )

    if result.status == ProspectStatus.ACCEPTED and not was_accepted:
        _credit_source(session, prospect.origin_source_key)

    return result.status


def candidate_open_roles(session: Session, organization: Organization) -> int | None:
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


def _gather(session: Session, person: Person, organization: Organization) -> ProspectInput:
    """Collect the facts acceptance needs, each from its own evidence."""
    verified_domain = session.execute(
        select(Domain)
        .where(
            Domain.organization_id == organization.id,
            Domain.status == DomainStatus.VERIFIED,
            Domain.confidence >= 0.7,
        )
        .limit(1)
    ).scalar_one_or_none()

    # Employment and role are counted separately: "we believe this person works
    # here" and "we believe they hold this title" are different claims and can
    # be supported to different degrees.
    employment_evidence = session.execute(
        select(func.count(Evidence.id)).where(
            Evidence.subject_type == "person",
            Evidence.subject_id == person.id,
            Evidence.attribute.in_(["person.employment", "person.title"]),
        )
    ).scalar_one()
    role_evidence = session.execute(
        select(func.count(Evidence.id)).where(
            Evidence.subject_type == "person",
            Evidence.subject_id == person.id,
            Evidence.attribute == "person.title",
        )
    ).scalar_one()

    email = _best_email(session, person)
    profile = get_profile(organization.icp_profile_key or "global_default")

    suppressed = session.execute(
        select(SuppressionEntry).where(
            SuppressionEntry.value_normalized.in_(
                [
                    v for v in
                    [
                        (email.address if email else None),
                        organization.primary_domain,
                        str(organization.id),
                        person.normalized_name,
                    ]
                    if v
                ]
            )
        ).limit(1)
    ).scalar_one_or_none()

    return ProspectInput(
        organization_status=organization.status,
        organization_name=organization.canonical_name,
        icp_score=organization.icp_score,
        icp_passed=bool(organization.icp_score and organization.icp_score > 0)
        and organization.status
        not in (OrgStatus.REJECTED, OrgStatus.MERGED, OrgStatus.ARCHIVED),
        has_verified_domain=verified_domain is not None,
        domain=organization.primary_domain,
        full_name=person.full_name,
        title=person.title_raw,
        buyer_tier=person.buyer_tier,
        function=person.function,
        person_confidence=person.confidence,
        employment_evidence_count=int(employment_evidence),
        role_evidence_count=int(role_evidence),
        person_last_seen_at=person.last_seen_at,
        email_address=email.address if email else None,
        email_status=email.status if email else None,
        email_acquisition=(
            getattr(email, "acquisition_method", None) or email.origin
        ) if email else None,
        email_confidence=email.confidence if email else 0.0,
        personal_phone=person.phone,
        organization_phone=organization.phone,
        booking_url=person.booking_url,
        # Company-level context, kept in its own fields so that acceptance can
        # see it without any chance of it being read as a personal contact.
        organization_email=organization.contact_email,
        organization_address=organization.headquarters_address,
        personal_site=_surface_url(session, person, SurfaceKind.PERSONAL_SITE),
        professional_url=_other_surface_url(session, person),
        contact_evidence_count=1 if email else 0,
        target_functions=profile.target_functions,
        is_suppressed=suppressed is not None,
    )


def _best_email(session: Session, person: Person) -> Email | None:
    """The strongest contact path for this person.

    Ordered by usability first, then by how it was obtained: an observed
    address outranks an inferred one even when both pass the same checks.
    """
    candidates = session.execute(
        select(Email).where(Email.person_id == person.id)
    ).scalars().all()
    if not candidates:
        return None

    usable_rank = {
        EmailStatus.DELIVERABLE: 0,
        EmailStatus.ACCEPT_ALL: 1,
        EmailStatus.UNKNOWN: 2,
        EmailStatus.ROLE_ACCOUNT: 3,
    }
    acquisition_rank = {"observed": 0, "structured": 1, "provided": 2, "pattern_inferred": 3}

    return sorted(
        candidates,
        key=lambda e: (
            usable_rank.get(e.status, 9),
            acquisition_rank.get(
                getattr(e, "acquisition_method", None) or e.origin, 9
            ),
            -e.confidence,
        ),
    )[0]


def _origin_source(session: Session, organization: Organization) -> str | None:
    """Which discovery source ultimately produced this organization.

    Recorded on the prospect because sources are ranked by accepted prospects,
    not by raw records — and that link is otherwise lost by the time a prospect
    exists.
    """
    return session.execute(
        select(Source.key)
        .join(Evidence, Evidence.source_id == Source.id)
        .where(
            Evidence.organization_id == organization.id,
            Evidence.attribute == "organization.name",
        )
        .order_by(Evidence.observed_at.asc())
        .limit(1)
    ).scalar_one_or_none()


def _credit_source(session: Session, source_key: str | None) -> None:
    if not source_key:
        return
    source = session.execute(
        select(Source).where(Source.key == source_key)
    ).scalar_one_or_none()
    if source is not None:
        source.prospects_accepted = (source.prospects_accepted or 0) + 1


def _sync_organization_status(session: Session, organization_id: uuid.UUID) -> None:
    """Keep the organization's lifecycle honest about its prospects.

    ACTIVE means the organization has produced someone an operator can act on.
    An earlier version promoted on *any* buyer being stored, which marked
    ICP-rejected organizations active and left the database contradicting
    itself.
    """
    organization = session.get(Organization, organization_id)
    if organization is None:
        return
    if organization.status in (OrgStatus.MERGED, OrgStatus.ARCHIVED):
        return

    accepted = session.execute(
        select(func.count(Prospect.id)).where(
            Prospect.organization_id == organization_id,
            Prospect.status == ProspectStatus.ACCEPTED,
        )
    ).scalar_one()

    icp_ok = bool(organization.icp_score and organization.icp_score > 0)

    if accepted > 0 and icp_ok:
        organization.status = OrgStatus.ACTIVE
    elif organization.status == OrgStatus.ACTIVE:
        # No accepted prospects any more — step back rather than keeping a
        # status the data no longer supports.
        organization.status = OrgStatus.QUALIFIED if icp_ok else OrgStatus.REJECTED


def _other_surface_url(session: Session, person: Person) -> str | None:
    """The best surface that is not the person's own named domain.

    Everything from an author page to a bio on a sibling company's site counts:
    for an operator, any public page about this person is a professional URL,
    and the finer taxonomy stays on the surface row for whoever needs it.
    """
    row = session.execute(
        select(PersonSurface)
        .where(
            PersonSurface.person_id == person.id,
            PersonSurface.kind != SurfaceKind.PERSONAL_SITE,
        )
        .order_by(PersonSurface.confidence.desc())
        .limit(1)
    ).scalar_one_or_none()
    return row.url if row else None


def _surface_url(session: Session, person: Person, kind: SurfaceKind) -> str | None:
    """The best-supported surface of one kind, or None.

    Ordered by confidence so that an observed surface always outranks an
    inferred one — a candidate personal domain is not the same claim as a link
    the employer published, and the stronger claim should be the one acceptance
    sees.
    """
    row = session.execute(
        select(PersonSurface)
        .where(PersonSurface.person_id == person.id, PersonSurface.kind == kind)
        .order_by(PersonSurface.confidence.desc())
        .limit(1)
    ).scalar_one_or_none()
    return row.url if row else None
