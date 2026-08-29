"""``source.discover`` -- run a source adapter and turn its candidates into
resolved organizations with evidence.

This is the head of the pipeline. It deliberately does very little itself:
the adapter observes, entity resolution decides identity, and this handler
wires the two together and records what happened.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import evidence as ev
from app.core.normalize import normalize_country_code, registrable_domain
from app.core.resolution import CandidateFacts, resolve
from app.jobq import enqueue
from app.logging_setup import get_logger
from app.models.evidence import Signal, Source
from app.models.ops import Job
from app.models.organization import Organization
from app.sources import OrgCandidate, get_adapter
from app.workers.registry import handler

log = get_logger(__name__)

# Domain hints below this weight are not worth a verification fetch: the
# evidence for them is too thin to justify contacting a host.
MIN_DOMAIN_HINT_WEIGHT = 0.25

# How many candidate domains to actually fetch per organization. Three covers
# the realistic cases (primary blocked, satellite ranked first, ccTLD vs .com)
# without turning one discovery into a crawl.
MAX_DOMAIN_CANDIDATES = 3


@handler("source.discover")
def discover_source(session: Session, job: Job) -> dict[str, Any]:
    source_id = job.payload.get("source_id")
    if not source_id:
        raise ValueError("source.discover requires a source_id")

    source = session.get(Source, uuid.UUID(str(source_id)))
    if source is None:
        raise ValueError(f"source {source_id} not found")
    if not source.enabled:
        return {"skipped": "source is disabled"}

    adapter = get_adapter(session, source)
    source.last_run_at = datetime.now(timezone.utc)

    created = 0
    matched = 0
    processed = 0

    for candidate in adapter.discover():
        try:
            outcome = _ingest_candidate(session, source, candidate)
        except Exception as exc:  # noqa: BLE001
            # One malformed candidate must not lose the whole batch. The rest
            # of the run is still valuable, and the failure is recorded.
            adapter.result.errors.append(f"{candidate.external_id}: {exc}")
            log.warning(
                "discovery.candidate_failed",
                source=source.key, external_id=candidate.external_id,
                error=str(exc)[:300],
            )
            session.rollback()
            continue

        processed += 1
        if outcome["created"]:
            created += 1
        else:
            matched += 1
        # Commit per candidate: a long run should not lose everything to a
        # failure near the end, and each candidate is independently complete.
        session.commit()

    stats = adapter.result.as_dict()
    source.records_seen = (source.records_seen or 0) + stats["records_seen"]
    source.organizations_created = (source.organizations_created or 0) + created
    source.fetch_successes = (source.fetch_successes or 0) + stats["fetch_successes"]
    source.fetch_failures = (source.fetch_failures or 0) + stats["fetch_failures"]
    if processed:
        source.last_success_at = datetime.now(timezone.utc)

    log.info(
        "discovery.completed",
        source=source.key, processed=processed,
        created=created, matched=matched, errors=len(stats["errors"]),
    )
    return {
        "processed": processed, "created": created, "matched": matched, **stats
    }


def _ingest_candidate(
    session: Session, source: Source, candidate: OrgCandidate
) -> dict[str, Any]:
    """Resolve one candidate to an organization and record its evidence."""
    domain_hints = {
        h.registrable for h in candidate.domain_hints
        if h.weight >= MIN_DOMAIN_HINT_WEIGHT and h.registrable
    }

    facts = CandidateFacts(
        name=candidate.name,
        country_code=normalize_country_code(candidate.country_code),
        domains=domain_hints,
        # Nothing is verified yet -- verification is a separate job, and
        # claiming it here would let an unchecked guess win an entity-resolution
        # veto it has not earned.
        verified_domains=set(),
    )

    outcome = resolve(session, facts)
    organization = outcome.organization

    _record_attributes(session, source, organization, candidate)
    _record_domain_hints(session, source, organization, candidate)
    _record_signals(session, organization, source, candidate)

    organization.last_seen_at = datetime.now(timezone.utc)

    # Verify the best domain hint, then score. Scoring is enqueued regardless:
    # an organization that fails the domain gate should be marked rejected
    # rather than sitting in `discovered` forever.
    # Verify several candidates, not only the best one. Observed live: the
    # top-ranked hint is often blocked by bot protection (403) or is a
    # satellite domain, and checking a single candidate left obviously-real
    # companies -- Dropbox, Stripe, Robinhood -- with no domain at all. Each
    # extra check is one cheap HTTP request against a different host.
    verifiable = [
        h for h in candidate.domain_hints if h.weight >= MIN_DOMAIN_HINT_WEIGHT
    ][:MAX_DOMAIN_CANDIDATES]

    if verifiable:
        for rank, hint in enumerate(verifiable):
            enqueue(
                session, "domain.verify",
                {
                    "organization_id": str(organization.id),
                    "hostname": hint.registrable,
                    "source_id": str(source.id),
                    "hint_weight": hint.weight,
                },
                # Descending priority so the strongest candidate is checked
                # first and usually settles the question before the rest run.
                priority=50.0 + 10.0 * hint.weight - rank,
                dedup_key=f"domain.verify:{hint.registrable}",
                target_host=hint.registrable,
            )
    else:
        enqueue(
            session, "org.score_icp",
            {"organization_id": str(organization.id)},
            priority=10.0,
            dedup_key=f"org.score_icp:{organization.id}",
        )

    return {"created": outcome.created, "organization_id": str(organization.id)}


def _record_attributes(
    session: Session, source: Source, organization: Organization, candidate: OrgCandidate
) -> None:
    for observation in candidate.attributes:
        ev.record(
            session,
            subject_type="organization",
            subject_id=organization.id,
            organization_id=organization.id,
            attribute=observation.attribute,
            value=observation.value,
            value_json=observation.value_json,
            source_id=source.id,
            source_url=candidate.source_url,
            raw_document_id=candidate.raw_document_id,
            collector=f"{source.adapter}",
            collector_version=str(getattr(source, "version", "1")),
            confidence=observation.confidence,
            observed_at=candidate.observed_at,
            extraction_locator=observation.locator,
            context_snippet=observation.context,
        )

    # Resolve the attributes that feed the organization row, so the record the
    # API serves reflects the best current evidence rather than whichever
    # source happened to write last.
    _apply_resolved(session, organization, "organization.name", "canonical_name")
    _apply_resolved(session, organization, "organization.country_code", "country_code")
    _apply_resolved(session, organization, "organization.description", "description")
    _apply_resolved(session, organization, "organization.industry", "industry")


def _apply_resolved(
    session: Session, organization: Organization, attribute: str, column: str
) -> None:
    resolved = ev.resolve_attribute(
        session,
        subject_type="organization",
        subject_id=organization.id,
        attribute=attribute,
    )
    if resolved and resolved.get("value"):
        value = resolved["value"]
        if column == "country_code":
            value = normalize_country_code(value)
            if not value:
                return
        setattr(organization, column, value[:512] if isinstance(value, str) else value)


def _record_domain_hints(
    session: Session, source: Source, organization: Organization, candidate: OrgCandidate
) -> None:
    """Record each proposed domain as evidence, with why it was proposed.

    The hint is evidence, not a decision. Verification promotes one of them to
    the organization's domain; until then the reasoning stays visible.
    """
    for hint in candidate.domain_hints:
        ev.record(
            session,
            subject_type="organization",
            subject_id=organization.id,
            organization_id=organization.id,
            attribute="domain.candidate",
            value=hint.registrable,
            value_json={
                "weight": hint.weight,
                "reason": hint.reason,
                "occurrences": hint.occurrences,
                "sample_urls": hint.sample_urls[:3],
            },
            source_id=source.id,
            source_url=candidate.source_url,
            raw_document_id=candidate.raw_document_id,
            collector="domain_inference",
            collector_version="1",
            # A hint is an inference from links, never a stated fact.
            confidence=min(ev.CONFIDENCE_SELECTOR, hint.weight),
            observed_at=candidate.observed_at,
            context_snippet=hint.reason,
        )


def _record_signals(
    session: Session, organization: Organization, source: Source, candidate: OrgCandidate
) -> None:
    for observation in candidate.signals:
        observed_at = observation.observed_at or candidate.observed_at
        existing = session.execute(
            select(Signal).where(
                Signal.organization_id == organization.id,
                Signal.signal_type == observation.signal_type,
                Signal.source_id == source.id,
                Signal.observed_at == observed_at,
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.strength = observation.strength
            existing.value_json = observation.value_json
            existing.decays_at = observation.decays_at
            continue

        session.add(
            Signal(
                organization_id=organization.id,
                signal_type=observation.signal_type,
                value_text=observation.value_text,
                value_json=observation.value_json,
                strength=observation.strength,
                observed_at=observed_at,
                decays_at=observation.decays_at,
                source_id=source.id,
            )
        )
