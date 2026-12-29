"""``contact.acquire`` -- find a way to reach one qualified buyer.

Runs the strategy waterfall for a person, stores what it finds with the chain
of reasoning that produced it, and hands the prospect back for re-evaluation.

Deliberately per-person rather than per-organization: the strategies are
person-specific (their page, their site, their name against a pattern), the
budget is per-person, and one person's expensive path should not delay
everybody else at the same company.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.acquisition.http import FetchError, fetch
from app.config import get_settings
from app.core import evidence as ev
from app.core.contact_strategies import (
    STRATEGY_VERSION,
    AcquisitionResult,
    ContactCandidate,
    StrategyContext,
    acquire_contacts,
)
from app.core.email_validation import assess
from app.core.evidence_store import store_fetch_result
from app.jobq import enqueue
from app.jobq import keys as job_keys
from app.logging_setup import get_logger
from app.models.base import BuyerTier, EmailStatus
from app.core.documents import distinct_documents
from app.models.evidence import RawDocument, Source
from app.models.ops import Job
from app.models.organization import Organization
from app.models.person import Email, Person, SuppressionEntry
from app.models.review import PersonReview
from app.workers.registry import handler

log = get_logger(__name__)

#: Outbound requests one person may cost. Small on purpose: the whole point of
#: ordering strategies by strength is that most people are resolved by the
#: cheap ones, and a person who is genuinely unreachable should not consume a
#: crawl budget proving it.
REQUEST_BUDGET_PER_PERSON = 5

#: Distinct pages handed to the contact strategies. The window used to be twelve
#: *rows*, and the table holds about seven copies of each URL, so it was spent
#: on repeats: Thoughtbot has seven distinct pages on disk and the strategies
#: saw one. Twenty-four distinct URLs is more than any company in the corpus
#: has, so this is no longer the binding constraint — the crawl is.
STORED_DOCUMENT_WINDOW = 24
MAX_PAGE_BYTES = 1024 * 1024


@handler("contact.acquire")
def acquire_contact(session: Session, job: Job) -> dict[str, Any]:
    person_id = job.payload.get("person_id")
    organization_id = job.payload.get("organization_id")

    if person_id:
        people = [session.get(Person, uuid.UUID(str(person_id)))]
        people = [p for p in people if p is not None]
    elif organization_id:
        people = list(
            session.execute(
                select(Person).where(
                    Person.organization_id == uuid.UUID(str(organization_id)),
                    Person.buyer_tier != BuyerTier.NON_BUYER,
                )
            ).scalars().all()
        )
    else:
        raise ValueError("contact.acquire requires person_id or organization_id")

    if not people:
        return {"skipped": "no buyers to work"}

    source = session.execute(
        select(Source).where(Source.key == "company_site")
    ).scalar_one_or_none()

    summary: dict[str, Any] = {
        "people": len(people), "stored": 0, "already_reachable": 0,
        "by_strategy": {}, "requests": 0, "linkedin_search_enqueued": 0,
    }

    linkedin_search = get_settings().linkedin_search_enabled

    for person in people:
        # Opt-in: if a buyer still has no LinkedIn URL from their page, queue a
        # search for it. A strict no-op unless the operator turned the feature
        # on and configured a search backend.
        if linkedin_search and not person.linkedin_url:
            if enqueue(
                session, "person.find_linkedin", {"person_id": str(person.id)},
                priority=40.0, dedup_key=f"person.find_linkedin:{person.id}",
            ) is not None:
                summary["linkedin_search_enqueued"] += 1

        if _already_reachable(session, person):
            summary["already_reachable"] += 1
            continue

        result = _acquire_for(session, person, source)
        summary["requests"] += result.requests_spent

        if result.booking_urls and not person.booking_url:
            person.booking_url = result.booking_urls[0][:2000]
            ev.record(
                session,
                subject_type="person",
                subject_id=person.id,
                organization_id=person.organization_id,
                attribute="person.booking_link",
                value=person.booking_url,
                value_json={"all_links": result.booking_urls},
                source_id=source.id if source else None,
                collector="contact.acquire",
                collector_version=STRATEGY_VERSION,
                confidence=0.8,
                context_snippet="scheduling link published on this person's page",
            )

        stored = _store(session, person, source, result)
        summary["stored"] += stored
        if stored and result.best:
            key = result.best.strategy
            summary["by_strategy"][key] = summary["by_strategy"].get(key, 0) + 1

        session.commit()

    # Newly stored addresses carry status UNKNOWN: acquisition deliberately
    # skips DNS so a lookup never blocks a fetch. email.infer pays that debt
    # with one profile lookup per domain, and prospect.evaluate then judges
    # the result.
    for organization in {p.organization_id for p in people}:
        enqueue(
            session, "email.infer", {"organization_id": str(organization)},
            priority=55.0, dedup_key=job_keys.infer_emails(organization),
        )
        enqueue(
            session, "prospect.evaluate", {"organization_id": str(organization)},
            priority=50.0, dedup_key=job_keys.evaluate_organization(organization),
        )

    _close_research_request(session, job.payload.get("review_id"))

    log.info("contacts.acquired", **summary)
    return summary


def _close_research_request(session: Session, review_id: str | None) -> None:
    """The operator asked for this search; put the person back in front of them.

    Closed by whether the search *ran*, not by whether it found anything: a
    fruitless search is also an answer, and leaving the request open would hide
    the person in a "researching" list that nothing is working on.
    """
    if not review_id:
        return
    review = session.get(PersonReview, uuid.UUID(str(review_id)))
    if review is not None and review.closed_at is None:
        review.closed_at = datetime.now(timezone.utc)
        review.closed_reason = "researched"


def _already_reachable(session: Session, person: Person) -> bool:
    existing = session.execute(
        select(Email).where(Email.person_id == person.id)
    ).scalars().all()
    return any(
        e.status in (EmailStatus.DELIVERABLE, EmailStatus.ACCEPT_ALL) for e in existing
    )


def _acquire_for(
    session: Session, person: Person, source: Source | None
) -> AcquisitionResult:
    organization = session.get(Organization, person.organization_id)
    domain = organization.primary_domain if organization else None

    # One row per distinct URL, not per fetch. The table holds roughly seven
    # copies of each page, and a twelve-row window ordered by size was filled
    # with copies of the same two pages: Thoughtbot has seven distinct URLs on
    # disk and the strategies saw one of them.
    first, _, last = (person.full_name or "").partition(" ")

    def _is_this_persons_page(document: RawDocument) -> bool:
        url = (document.url_canonical or "").lower()
        return bool(
            first and last
            and first.lower() in url
            and last.lower().split()[-1] in url
        )

    documents = distinct_documents(
        session,
        person.organization_id,
        limit=STORED_DOCUMENT_WINDOW,
        prefer=_is_this_persons_page,
    )

    def guarded_fetch(url: str):
        """The only network access a strategy gets.

        Goes through the platform's fetcher, so the SSRF guard, robots
        handling and per-host politeness apply to contact acquisition exactly
        as they do to everything else — and a strategy cannot opt out.
        """
        try:
            result = fetch(session, url, check_robots=True, max_bytes=MAX_PAGE_BYTES)
        except FetchError as exc:
            log.debug("contact.fetch_failed", url=url, error=str(exc)[:160])
            return None
        if result.ok:
            store_fetch_result(
                session, result,
                source_id=source.id if source else None,
                organization_id=person.organization_id,
            )
            session.commit()
        return result

    context = StrategyContext(
        session=session,
        organization=organization,
        person=person,
        domain=domain,
        fetch=guarded_fetch,
        stored_documents=list(documents),
        budget_requests=REQUEST_BUDGET_PER_PERSON,
    )
    return acquire_contacts(context)


def _store(
    session: Session,
    person: Person,
    source: Source | None,
    result: AcquisitionResult,
) -> int:
    """Persist what was found, strongest first, with its reasoning."""
    stored = 0
    for candidate in sorted(result.candidates, key=lambda c: -c.confidence):
        if _persist_candidate(session, person, source, candidate):
            stored += 1

    # Record the attempt even when it found nothing. "We looked and there is
    # nothing public" is a finding; silence is not, and without it the same
    # person is re-worked forever.
    organization_id = person.organization_id
    ev.record(
        session,
        subject_type="person",
        subject_id=person.id,
        organization_id=organization_id,
        attribute="person.contact_search",
        value=f"{len(result.candidates)} candidate(s)",
        value_json={
            "strategies_run": result.strategies_run,
            "strategies_skipped": result.strategies_skipped,
            "requests_spent": result.requests_spent,
            "stopped_early": result.stopped_early,
            "candidates": [
                {
                    "address": c.address,
                    "strategy": c.strategy,
                    "acquisition": c.acquisition_method,
                    "confidence": round(c.confidence, 3),
                    "chain": c.chain,
                }
                for c in result.candidates[:10]
            ],
        },
        source_id=source.id if source else None,
        collector="contact.acquire",
        collector_version=STRATEGY_VERSION,
        confidence=ev.CONFIDENCE_STRUCTURED_FIELD,
        context_snippet=result.best.reasoning if result.best else "no contact found",
    )
    return stored


def _persist_candidate(
    session: Session,
    person: Person,
    source: Source | None,
    candidate: ContactCandidate,
) -> bool:
    assessment = assess(candidate.address, skip_dns=True)
    if not assessment.syntax_valid or assessment.is_disposable:
        return False

    if _is_suppressed(session, assessment.address):
        return False

    existing = session.execute(
        select(Email).where(
            Email.organization_id == person.organization_id,
            Email.address == assessment.address,
        )
    ).scalar_one_or_none()

    if existing is not None:
        if existing.person_id is None:
            existing.person_id = person.id
        # An observation always outranks an inference; never downgrade.
        if candidate.acquisition_method == "observed" and existing.origin != "observed":
            existing.acquisition_method = "observed"
            existing.origin = "observed"
            existing.pattern_used = None
        existing.confidence = max(existing.confidence, candidate.confidence)
        return False

    # A consumer mailbox published on someone's own professional site is a
    # real way to reach them, but it is not a work address: it is likelier to
    # be filtered, likelier to be shared, and says less about their role. The
    # discount keeps it usable while ranking it below a company address.
    confidence = candidate.confidence
    if assessment.is_free_provider:
        confidence *= 0.75

    session.add(
        Email(
            person_id=person.id,
            organization_id=person.organization_id,
            address=assessment.address[:255],
            local_part=assessment.local_part[:128],
            domain=assessment.domain[:255],
            origin="observed" if candidate.acquisition_method != "pattern_inferred" else "pattern_inferred",
            acquisition_method=candidate.acquisition_method,
            status=EmailStatus.UNKNOWN,  # validated by email.infer's DNS pass
            syntax_valid=True,
            is_role_account=assessment.is_role_account,
            is_free_provider=assessment.is_free_provider,
            confidence=confidence,
        )
    )
    session.flush()

    ev.record(
        session,
        subject_type="email",
        subject_id=person.id,
        organization_id=person.organization_id,
        attribute="person.email",
        value=assessment.address,
        value_json={
            "strategy": candidate.strategy,
            "acquisition": candidate.acquisition_method,
            # The chain is what an operator needs when they ask "how do you
            # know this reaches them?".
            "chain": candidate.chain,
            "attributed_to": person.full_name,
        },
        source_id=source.id if source else None,
        source_url=candidate.evidence_url,
        collector="contact.acquire",
        collector_version=STRATEGY_VERSION,
        confidence=candidate.confidence,
        context_snippet=candidate.reasoning[:500],
    )
    return True


def _is_suppressed(session: Session, address: str) -> bool:
    return session.execute(
        select(SuppressionEntry).where(
            SuppressionEntry.entry_type.in_(["email", "domain"]),
            SuppressionEntry.value_normalized.in_(
                [address.lower(), address.partition("@")[2].lower()]
            ),
        ).limit(1)
    ).scalar_one_or_none() is not None
