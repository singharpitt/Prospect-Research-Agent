"""``email.infer`` -- work out how an organization forms addresses, then apply it.

Runs entirely over already-stored documents and DNS. Nothing here fetches a
page and nothing probes a mail server (see ``app.core.email_validation`` for
why SMTP is deliberately absent).

    stored pages -> observed addresses -> pattern -> generated addresses -> DNS
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import evidence as ev
from app.core.email_validation import (
    MX_CACHE_TTL,
    assess,
    detect_mx_provider,
    infer_pattern,
    lookup_mx,
    render_pattern,
)
from app.core.evidence_store import read_document
from app.core.normalize import registrable_domain, split_person_name
from app.extraction.emails import EXTRACTOR_VERSION, extract_emails
from app.logging_setup import get_logger
from app.models.base import BuyerTier, EmailStatus
from app.models.evidence import RawDocument, Source
from app.models.ops import Job
from app.models.organization import Organization
from app.models.person import DomainEmailProfile, Email, Person, SuppressionEntry
from app.workers.registry import handler

log = get_logger(__name__)

# A pattern must clear both bars before it is used to generate addresses for
# people whose address was never observed. One matching address is a
# coincidence — plenty of local parts happen to equal a first name.
MIN_PATTERN_CONFIDENCE = 0.45
MIN_PATTERN_SAMPLES = 2

MAX_DOCUMENTS_SCANNED = 20


@handler("email.infer")
def infer_emails(session: Session, job: Job) -> dict[str, Any]:
    organization_id = job.payload.get("organization_id")
    if not organization_id:
        raise ValueError("email.infer requires an organization_id")

    organization = session.get(Organization, uuid.UUID(str(organization_id)))
    if organization is None:
        return {"skipped": "organization no longer exists"}
    if not organization.primary_domain:
        return {"skipped": "no primary domain"}

    domain = organization.primary_domain
    if _is_suppressed(session, domain):
        return {"skipped": "domain is suppressed"}

    source = session.execute(
        select(Source).where(Source.key == "company_site")
    ).scalar_one_or_none()

    people = session.execute(
        select(Person).where(
            Person.organization_id == organization.id,
            Person.buyer_tier != BuyerTier.NON_BUYER,
        )
    ).scalars().all()

    observed = _observed_addresses(session, organization, domain)
    profile = _domain_profile(session, domain)

    pattern, pattern_confidence, samples = _learn_pattern(observed, people)
    if pattern:
        profile.dominant_pattern = pattern
        profile.pattern_confidence = pattern_confidence
        profile.pattern_sample_size = samples

    stored = 0
    generated = 0

    # 1. Persist every address actually seen, matched to a person where possible.
    for address in sorted(observed):
        person = _match_person(address, people)
        if _persist_email(
            session, organization, source, address, person,
            origin="observed", pattern=None, profile=profile,
        ):
            stored += 1

    # 2. Generate for buyers with no observed address, but only when the
    #    pattern is actually established.
    if pattern and pattern_confidence >= MIN_PATTERN_CONFIDENCE and samples >= MIN_PATTERN_SAMPLES:
        existing_person_ids = {
            row.person_id
            for row in session.execute(
                select(Email).where(Email.organization_id == organization.id)
            ).scalars().all()
            if row.person_id
        }
        for person in people:
            if person.id in existing_person_ids:
                continue
            first, last = person.first_name, person.last_name
            if not first:
                first, last = split_person_name(person.full_name)
            local_part = render_pattern(pattern, first, last)
            if not local_part:
                continue
            address = f"{local_part}@{domain}"
            if _persist_email(
                session, organization, source, address, person,
                origin="pattern_inferred", pattern=pattern, profile=profile,
            ):
                generated += 1

    # Validate every stored address for this organization, not only the ones
    # on its primary domain. An address observed beside a person can sit on a
    # sibling domain — jason@basecamp.com for 37signals.com — and would
    # otherwise ship as `unknown` forever, understating a contact we actually
    # saw published.
    revalidated = _validate_existing(session, organization)

    # Contact discovery changed, so every prospect at this organization needs
    # re-judging.
    from app.jobq import enqueue
    from app.jobq import keys as job_keys

    enqueue(
        session,
        "prospect.evaluate",
        {"organization_id": str(organization.id)},
        priority=organization.priority_score,
        dedup_key=job_keys.evaluate_organization(organization.id),
    )

    if source is not None:
        source.contacts_found = (source.contacts_found or 0) + stored + generated
        source.contacts_usable = (source.contacts_usable or 0) + sum(
            1 for e in session.execute(
                select(Email).where(
                    Email.organization_id == organization.id,
                    Email.person_id.isnot(None),
                )
            ).scalars().all()
            if e.status in (EmailStatus.DELIVERABLE, EmailStatus.ACCEPT_ALL)
        )

    log.info(
        "emails.inferred",
        organization=organization.canonical_name, domain=domain,
        observed=len(observed), stored=stored, generated=generated,
        pattern=pattern, pattern_confidence=pattern_confidence,
    )
    return {
        "domain": domain,
        "observed": len(observed),
        "stored": stored,
        "generated": generated,
        "pattern": pattern,
        "pattern_confidence": pattern_confidence,
        "has_mx": profile.has_mx,
        "revalidated": revalidated,
    }


def _validate_existing(session: Session, organization: Organization) -> int:
    """Run DNS/MX over stored addresses that have never been checked.

    Addresses captured beside a person are stored immediately, without DNS, so
    discovery is not blocked on a lookup. This is where that debt is paid — and
    it uses a per-domain profile so a company's buyers cost one lookup between
    them, not one each.
    """
    rows = session.execute(
        select(Email).where(
            Email.organization_id == organization.id,
            Email.status == EmailStatus.UNKNOWN,
        )
    ).scalars().all()

    checked = 0
    profiles: dict[str, DomainEmailProfile] = {}

    for email in rows:
        profile = profiles.get(email.domain)
        if profile is None:
            profile = _domain_profile(session, email.domain)
            profiles[email.domain] = profile

        assessment = assess(
            email.address,
            mx_hosts=(profile.mx_hosts or "").split(",") if profile.mx_hosts else [],
            has_mx=profile.has_mx,
            is_catch_all=profile.is_catch_all,
        )
        email.status = assessment.status
        email.has_mx = assessment.has_mx
        email.mx_host = (assessment.mx_hosts or [None])[0]
        email.domain_resolves = assessment.domain_resolves
        email.last_validated_at = datetime.now(timezone.utc)
        # Never lower confidence in something we actually observed; validation
        # can only strengthen or leave it.
        email.confidence = max(email.confidence, assessment.confidence)
        checked += 1

    if checked:
        log.info(
            "emails.revalidated",
            organization=organization.canonical_name, count=checked,
            domains=sorted(profiles),
        )
    return checked


def _is_suppressed(session: Session, value: str) -> bool:
    return session.execute(
        select(SuppressionEntry).where(
            SuppressionEntry.entry_type.in_(["domain", "email"]),
            SuppressionEntry.value_normalized == value.lower(),
        )
    ).scalar_one_or_none() is not None


def _observed_addresses(
    session: Session, organization: Organization, domain: str
) -> set[str]:
    """Re-read the organization's stored pages for addresses.

    No fetching: these documents were already retrieved for domain
    verification and buyer discovery.
    """
    documents = session.execute(
        select(RawDocument)
        .where(RawDocument.organization_id == organization.id)
        .order_by(RawDocument.fetched_at.desc())
        .limit(MAX_DOCUMENTS_SCANNED)
    ).scalars().all()

    found: set[str] = set()
    for document in documents:
        if document.content_type and "html" not in document.content_type:
            continue
        try:
            content = read_document(document)
        except (FileNotFoundError, OSError) as exc:
            log.info("emails.document_unreadable", document_id=str(document.id), error=str(exc)[:120])
            continue
        found |= extract_emails(
            content.decode("utf-8", errors="replace"), restrict_to_domain=domain
        )

    return found


def _domain_profile(session: Session, domain: str) -> DomainEmailProfile:
    """Fetch or refresh the cached per-domain mail profile.

    One MX lookup per domain rather than one per address: a company's buyers
    all share a domain, so this is the single biggest saving available.
    """
    profile = session.execute(
        select(DomainEmailProfile).where(DomainEmailProfile.domain == domain)
    ).scalar_one_or_none()

    now = datetime.now(timezone.utc)
    fresh = (
        profile is not None
        and profile.last_checked_at is not None
        and (
            profile.last_checked_at.replace(tzinfo=timezone.utc)
            if profile.last_checked_at.tzinfo is None
            else profile.last_checked_at
        )
        > now - MX_CACHE_TTL
    )

    if profile is None:
        profile = DomainEmailProfile(domain=domain)
        session.add(profile)
        session.flush()

    if not fresh:
        has_mx, hosts = lookup_mx(domain)
        profile.has_mx = has_mx
        profile.mx_hosts = ",".join(hosts[:10]) or None
        profile.mx_provider = detect_mx_provider(hosts)
        profile.last_checked_at = now

    return profile


def _learn_pattern(
    observed: set[str], people: list[Person]
) -> tuple[str | None, float, int]:
    pairs: list[tuple[str, str | None, str | None]] = []
    for address in observed:
        local_part = address.partition("@")[0]
        person = _match_person(address, people)
        if person is None:
            continue
        first = person.first_name
        last = person.last_name
        if not first:
            first, last = split_person_name(person.full_name)
        pairs.append((local_part, first, last))

    return infer_pattern(pairs)


def _match_person(address: str, people: list[Person]) -> Person | None:
    """Attach an observed address to the buyer it most likely belongs to.

    Requires the local part to actually contain the person's name tokens; a
    fuzzy match here would attach one colleague's address to another, which is
    worse than leaving it unattached.
    """
    local_part = address.partition("@")[0].lower()
    normalized = "".join(ch for ch in local_part if ch.isalpha())
    if not normalized:
        return None

    best: tuple[int, Person] | None = None
    for person in people:
        first = (person.first_name or "").lower()
        last = (person.last_name or "").lower()
        if not first:
            first, last = split_person_name(person.full_name)
            first, last = (first or ""), (last or "")

        score = 0
        if first and last and first in normalized and last in normalized:
            score = 3
        elif last and len(last) >= 4 and last in normalized:
            score = 2
        elif first and len(first) >= 4 and first == normalized:
            score = 1

        if score and (best is None or score > best[0]):
            best = (score, person)

    return best[1] if best else None


def _persist_email(
    session: Session,
    organization: Organization,
    source: Source | None,
    address: str,
    person: Person | None,
    *,
    origin: str,
    pattern: str | None,
    profile: DomainEmailProfile,
) -> bool:
    assessment = assess(
        address,
        mx_hosts=(profile.mx_hosts or "").split(",") if profile.mx_hosts else [],
        has_mx=profile.has_mx,
        is_catch_all=profile.is_catch_all,
    )

    if assessment.status in (EmailStatus.INVALID_SYNTAX, EmailStatus.DISPOSABLE):
        return False
    if _is_suppressed(session, address):
        return False

    existing = session.execute(
        select(Email).where(
            Email.organization_id == organization.id,
            Email.address == assessment.address,
        )
    ).scalar_one_or_none()

    now = datetime.now(timezone.utc)

    if existing is not None:
        existing.status = assessment.status
        existing.has_mx = assessment.has_mx
        existing.mx_host = (assessment.mx_hosts or [None])[0]
        existing.last_validated_at = now
        # An address seen on a page outranks one we generated, so a later
        # observation upgrades the record rather than being discarded.
        if origin == "observed" and existing.origin != "observed":
            existing.origin = "observed"
            existing.acquisition_method = "observed"
            existing.pattern_used = None
            existing.confidence = max(existing.confidence, assessment.confidence)
        if person is not None and existing.person_id is None:
            existing.person_id = person.id
        return False

    session.add(
        Email(
            person_id=person.id if person else None,
            organization_id=organization.id,
            address=assessment.address[:255],
            local_part=assessment.local_part[:128],
            domain=assessment.domain[:255],
            origin=origin,
            acquisition_method=origin,
            pattern_used=pattern,
            status=assessment.status,
            syntax_valid=assessment.syntax_valid,
            domain_resolves=assessment.domain_resolves,
            has_mx=assessment.has_mx,
            mx_host=(assessment.mx_hosts or [None])[0],
            is_role_account=assessment.is_role_account,
            is_disposable=assessment.is_disposable,
            is_free_provider=assessment.is_free_provider,
            # A generated address is an inference, not an observation, and its
            # confidence must say so even when every check passes.
            confidence=assessment.confidence * (1.0 if origin == "observed" else 0.7),
            last_validated_at=now,
        )
    )
    session.flush()

    ev.record(
        session,
        subject_type="email",
        subject_id=organization.id,
        organization_id=organization.id,
        attribute="person.email",
        value=assessment.address,
        value_json={
            "status": str(assessment.status),
            "origin": origin,
            "pattern": pattern,
            "reasons": assessment.reasons,
            "mx_provider": assessment.mx_provider,
        },
        source_id=source.id if source else None,
        collector="email.infer",
        collector_version=EXTRACTOR_VERSION,
        confidence=assessment.confidence,
        context_snippet="; ".join(assessment.reasons)[:500],
    )
    return True
