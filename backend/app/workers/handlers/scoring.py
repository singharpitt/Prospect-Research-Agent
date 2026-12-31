"""``org.score_icp`` -- score an organization and move it through its lifecycle.

Scoring is also where the priority for all downstream work is set (EDR-007).
An organization that scores well gets its buyers discovered sooner; one that
fails a gate stops consuming budget entirely.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import evidence as evidence_store
from app.core.geography import infer_country, phone_country
from app.core.brief_scope import score_for_pipeline
from app.core.icp import NOT_REQUIRED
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

    # Fill the country *before* scoring, not after. The ICP is explicitly
    # geography-scoped and country coverage was zero across every organization,
    # so the gate was running on a field it did not have. Every signal used
    # here is already on disk, so this costs no request and no source load.
    inferred = _infer_missing_country(session, organization)
    recovered = _recover_fields_from_stored(session, organization)

    result = score_for_pipeline(session, organization, job.payload.get("profile_key"))
    now = datetime.now(timezone.utc)

    organization.icp_score = result.score
    organization.icp_profile_key = result.profile_key
    organization.icp_evaluated_at = now
    organization.icp_reasons = result.reasons

    if not result.passed:
        organization.status = OrgStatus.REJECTED
        organization.priority_score = 0.0
    elif result.reasons["gates"].get("domain") == NOT_REQUIRED:
        # A profile may accept a company without a website. It can be called,
        # but it is not qualified: that state promises a website to read.
        organization.status = OrgStatus.DISCOVERED
        organization.priority_score = _priority(result.score, organization)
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
        "country_inferred": inferred,
        "fields_recovered": recovered,
    }


def _remember(organization: Organization, attribute: str, field) -> None:
    """Record where a value came from, beside the value itself.

    The evidence graph keeps every observation; this keeps the resolved answer
    next to the column it explains, so nothing reads ``city`` without being able
    to see whether it was observed or inferred and how strongly.
    """
    provenance = dict(organization.attribute_provenance or {})
    provenance[attribute] = field.as_provenance()
    organization.attribute_provenance = provenance


def _recover_fields_from_stored(session: Session, organization: Organization) -> list[str]:
    """Fill empty organization fields from pages already fetched. No network."""
    from app.core.documents import distinct_documents
    from app.core.evidence_store import read_document
    from app.core.org_enrichment import (
        city_from_address,
        description_from_page,
        postal_code_from_address,
    )
    from app.models.organization import Location
    from app.models.evidence import RawDocument

    recovered: list[str] = []

    # Structured data first. It is the company describing itself in
    # machine-readable form, which beats anything read out of prose, and it
    # costs no request because the pages are already on disk.
    recovered += _recover_from_structured_data(session, organization)

    # The city belongs on a Location row, not on a new organization column.
    # The table has existed since the initial schema and has never held a row:
    # twenty-seven postal addresses were sitting in a free-text field while the
    # structured place to put them stayed empty.
    city = city_from_address(
        organization.headquarters_address, country_code=organization.country_code
    )
    if city:
        existing = session.execute(
            select(Location).where(
                Location.organization_id == organization.id,
                Location.location_type == "headquarters",
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                Location(
                    organization_id=organization.id,
                    location_type="headquarters",
                    address_raw=organization.headquarters_address,
                    city=city.value,
                    postal_code=postal_code_from_address(
                        organization.headquarters_address,
                        country_code=organization.country_code,
                    ),
                    country_code=organization.country_code,
                    is_primary=True,
                )
            )
            _remember(organization, "city", city)
            recovered.append("city")
        elif not existing.city:
            existing.city = city.value
            existing.postal_code = postal_code_from_address(
                organization.headquarters_address, country_code=organization.country_code
            )
            _remember(organization, "city", city)
            recovered.append("city")

    if not organization.description:
        # Company-owned pages only. Second-hop pages -- a founder's personal
        # site, a third-party write-up -- hang off the same organization_id
        # because that link is a real fact, but they are not the company
        # speaking about itself. Selecting by size alone gave Thoughtbot
        # Twitch's description and Clearleft Adactio's (D-050).
        documents = distinct_documents(
            session, organization.id, limit=3, company_owned_only=True
        )
        for document in documents:
            try:
                html = read_document(document).decode("utf-8", errors="replace")
            except (FileNotFoundError, OSError):
                continue
            description = description_from_page(html, source_url=document.url)
            if description:
                organization.description = description.value
                _remember(organization, "description", description)
                recovered.append("description")
                break

    return recovered


def _recover_from_structured_data(session: Session, organization: Organization) -> list[str]:
    """Company facts the company published as schema.org markup.

    Company-owned pages only, for the same reason the description is
    (D-050): a second-hop page carries somebody else's structured data.
    """
    from app.core.company_jsonld import company_facts_from_page
    from app.core.documents import distinct_documents
    from app.core.evidence_store import read_document

    recovered: list[str] = []

    for document in distinct_documents(
        session, organization.id, limit=4, company_owned_only=True
    ):
        try:
            html = read_document(document).decode("utf-8", errors="replace")
        except (FileNotFoundError, OSError):
            continue

        facts = company_facts_from_page(html, source_url=document.url)

        if facts.employee_count is not None and organization.employee_count is None:
            organization.employee_count = int(facts.employee_count.value)
            _remember(organization, "employee_count", facts.employee_count)
            recovered.append("employee_count")

        if facts.founded_year is not None and organization.founded_year is None:
            organization.founded_year = int(facts.founded_year.value)
            _remember(organization, "founded_year", facts.founded_year)
            recovered.append("founded_year")

        if facts.industry is not None and not organization.industry:
            organization.industry = facts.industry.value
            _remember(organization, "industry", facts.industry)
            recovered.append("industry")

        if facts.telephone is not None and not organization.phone:
            organization.phone = facts.telephone.value
            _remember(organization, "phone", facts.telephone)
            recovered.append("phone")

        if facts.email is not None and not organization.contact_email:
            # A company mailbox, recorded as one. It is never attached to a
            # person, and the field it lands in cannot be read as a person's.
            organization.contact_email = facts.email.value
            _remember(organization, "contact_email", facts.email)
            recovered.append("contact_email")

        if facts.address is not None and not organization.headquarters_address:
            organization.headquarters_address = facts.address.value
            _remember(organization, "headquarters_address", facts.address)
            recovered.append("headquarters_address")

        if facts.description is not None and not organization.description:
            organization.description = facts.description.value
            _remember(organization, "description", facts.description)
            recovered.append("description")

        # `sameAs` is deliberately not stored on a person. A company's LinkedIn
        # page is the company's, and writing it into a professional_url field
        # would claim an ownership that does not exist.

    # Every company-owned page is read, not just the first one that yields
    # anything. Breaking on the first hit meant a homepage supplying only a
    # description ended the scan before the contact page's phone and email were
    # seen -- and since contactability now rests solely on those two fields,
    # that break was the difference between COMPANY_ONLY and NONE. The per-field
    # guards above already make this idempotent.
    return recovered


def _country_field(guess):
    """Adapt a country inference to the shared provenance shape."""
    from app.core.org_enrichment import FieldValue

    return FieldValue(
        value=guess.country,
        source=guess.source,
        # A ccTLD or a postal address is read off a page; nothing here is a
        # guess, but nothing here is a company stating its own country either.
        state="observed" if guess.source == "address" else "inferred",
        confidence=guess.confidence,
        detail=guess.detail,
    )


def _country_field_unknown_origin(country: str):
    """Provenance for a value set before provenance was recorded."""
    from app.core.org_enrichment import FieldValue

    return FieldValue(
        value=country,
        source="earlier_pipeline",
        state="inferred",
        confidence=0.45,
        detail="set by an earlier stage; see the evidence trail for the observation",
    )


COLLECTOR = "country_inference"
COLLECTOR_VERSION = "1"


def _infer_missing_country(session: Session, organization: Organization) -> str | None:
    """Derive the country from data we already hold, or leave it unknown.

    Only fills a gap: an observed country is never overwritten by an inference.
    The signal that produced it is recorded as evidence with its own
    confidence, because "the postal address says Germany" and "the phone number
    is a German line" are different strengths of claim and the operator has to
    be able to tell which one they are looking at.
    """
    if organization.country_code:
        # The value is already set, but it may predate provenance being
        # recorded. Backfill the reason without touching the value: a country
        # whose origin nobody can see is only marginally better than none,
        # because a reader cannot tell an observation from an inference.
        if "country_code" not in (organization.attribute_provenance or {}):
            existing = infer_country(
                address=organization.headquarters_address,
                domain=organization.primary_domain,
                phone=organization.phone,
            )
            if existing and existing.country == organization.country_code:
                _remember(organization, "country_code", _country_field(existing))
            else:
                # Set by an earlier mechanism whose reasoning we cannot
                # reconstruct here. Say so rather than invent one.
                _remember(
                    organization,
                    "country_code",
                    _country_field_unknown_origin(organization.country_code),
                )
        return None

    guess = infer_country(
        address=organization.headquarters_address,
        domain=organization.primary_domain,
        phone=organization.phone,
    )
    if guess is None:
        # The dialling code is recorded as an observation but does not set the
        # field. It was wrong three times in nine on this corpus, and the
        # evidence graph is the right place for a signal that is worth keeping
        # and not worth acting on alone — if a stronger source later agrees,
        # resolution has it; if nothing does, the country stays honestly unknown.
        weak = phone_country(organization.phone)
        if weak:
            evidence_store.record(
                session,
                subject_type="organization",
                subject_id=organization.id,
                organization_id=organization.id,
                attribute="organization.country_code",
                value=weak,
                source_id=None,
                collector=COLLECTOR,
                collector_version=COLLECTOR_VERSION,
                confidence=0.35,
                context_snippet=(
                    f"{organization.phone} is registered in {weak}; a dialling "
                    f"code says where a line is, not where the company is"
                ),
            )
        return None

    organization.country_code = guess.country
    # The evidence graph holds the observation; the denormalised provenance
    # holds the resolved answer beside the column it explains. Recording only
    # the first means a reader of country_code cannot tell observed from
    # inferred without a second query, which is the whole point of D-037.
    _remember(organization, "country_code", _country_field(guess))
    evidence_store.record(
        session,
        subject_type="organization",
        subject_id=organization.id,
        organization_id=organization.id,
        attribute="organization.country_code",
        value=guess.country,
        source_id=None,
        collector=COLLECTOR,
        collector_version=COLLECTOR_VERSION,
        confidence=guess.confidence,
        context_snippet=guess.detail,
    )
    log.info(
        "country.inferred",
        organization_id=str(organization.id),
        country=guess.country, signal=guess.source, detail=guess.detail,
    )
    return guess.country


def _priority(icp_score: float, organization: Organization) -> float:
    """Work priority for downstream jobs.

    ICP fit dominates, with a bonus for records that are still incomplete --
    an organization we know little about has more to gain from enrichment than
    one already fully described.
    """
    completeness_gap = 0.0 if organization.primary_domain else 10.0
    freshness_bonus = 5.0 if organization.last_enriched_at is None else 0.0
    return round(icp_score + completeness_gap + freshness_bonus, 2)
