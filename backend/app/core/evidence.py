"""Recording observations and resolving them into a single believed value.

This is where EDR-010 lives. Two numbers stay separate throughout:

``Source.trust_score``
    How reliable is this source in general? Slow-moving, learned from measured
    agreement and contradiction across many observations.

``Evidence.confidence``
    How sure are we about *this* observation? A property of the extraction --
    a value read from a structured API field is not as uncertain as one
    regex-matched out of prose, even from the same source.

Resolution multiplies them, together with recency and corroboration. Collapsing
them into one score at write time would destroy the ability to answer "is this
wrong because the source is unreliable, or because this one page was odd?" --
and that question is what makes source trust tunable at all.

Nothing here overwrites history. A changed value writes a new row; the previous
row keeps its ``observed_at`` and simply stops being ``is_current``.
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.normalize import normalize_org_name
from app.logging_setup import get_logger
from app.models.base import VerificationState
from app.models.evidence import Evidence, Source

log = get_logger(__name__)

# Confidence a collector should attach, by how the value was obtained. These
# are the defaults; a collector may override when it knows better.
CONFIDENCE_STRUCTURED_FIELD = 0.95   # a named field in a JSON API response
CONFIDENCE_MICRODATA = 0.85         # schema.org / OpenGraph markup
CONFIDENCE_SELECTOR = 0.70          # a targeted CSS selector on a known layout
CONFIDENCE_HEURISTIC = 0.45         # pattern-matched out of free text
CONFIDENCE_INFERRED = 0.30          # derived, not observed

# How quickly an observation's weight decays. A company's employee count from
# three years ago is not evidence about today, but a *registered address* from
# three years ago largely still is -- so the half-life is per-attribute.
# How much independent agreement is worth. Bounded on purpose: agreement
# between sources that copied each other is not independent evidence, and the
# platform cannot tell the difference, so the bonus must never be large enough
# to overturn a substantially more trustworthy source on its own.
CORROBORATION_WEIGHT = 0.35
MAX_CORROBORATION_MULTIPLIER = 1.6

DEFAULT_HALF_LIFE_DAYS = 365.0
ATTRIBUTE_HALF_LIFE_DAYS: dict[str, float] = {
    "organization.employee_count": 180.0,
    "organization.description": 540.0,
    "organization.industry": 730.0,
    "organization.founded_year": 3650.0,   # effectively immutable
    "organization.legal_form": 1825.0,
    "domain.primary": 365.0,
    "person.title": 270.0,                 # people change roles
    "person.email": 365.0,
    "location.address": 730.0,
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def normalize_value(attribute: str, value: Any) -> str | None:
    """Comparison key for an observed value.

    Two sources "agreeing" is a string equality test on this key, so the
    normalisation has to match how the attribute is actually written in the
    wild -- names get full organization-name normalisation, numbers get
    canonical numeric form, everything else gets a casefold and trim.
    """
    if value is None:
        return None
    if attribute.endswith(".name") or attribute in ("organization.canonical_name",):
        return normalize_org_name(str(value))[:512] or None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        # Render 200 and 200.0 identically, or the same fact from two sources
        # would read as a contradiction.
        return str(int(value)) if float(value).is_integer() else repr(float(value))
    text = str(value).strip().casefold()
    return text[:512] or None


def record(
    session: Session,
    *,
    subject_type: str,
    subject_id: uuid.UUID,
    attribute: str,
    value: Any = None,
    value_json: dict | None = None,
    source_id: uuid.UUID | None,
    collector: str,
    collector_version: str,
    organization_id: uuid.UUID | None = None,
    confidence: float = CONFIDENCE_SELECTOR,
    observed_at: datetime | None = None,
    source_url: str | None = None,
    raw_document_id: uuid.UUID | None = None,
    extraction_locator: str | None = None,
    context_snippet: str | None = None,
) -> Evidence:
    """Record one observation, or re-confirm an identical earlier one.

    Idempotent by design: the same source asserting the same value for the same
    attribute is one observation seen again, not a new fact. Re-running a
    source therefore strengthens evidence rather than duplicating it, which is
    what lets every handler be safely replayed.
    """
    now = _now()
    observed_at = _aware(observed_at) or now
    value_normalized = normalize_value(attribute, value if value is not None else value_json)

    existing = session.execute(
        select(Evidence).where(
            Evidence.subject_type == subject_type,
            Evidence.subject_id == subject_id,
            Evidence.attribute == attribute,
            Evidence.source_id == source_id,
            Evidence.value_normalized == value_normalized,
        )
    ).scalar_one_or_none()

    if existing is not None:
        existing.observation_count += 1
        existing.last_seen_at = max(_aware(existing.last_seen_at) or now, observed_at)
        # Seeing the same thing again should not *lower* our confidence in it.
        existing.confidence = max(existing.confidence, confidence)
        if raw_document_id is not None:
            existing.raw_document_id = raw_document_id
        # Deduplication keys on the normalised *value*, so two observations
        # that agree on the value can still differ in their detail. The contact
        # search records "0 candidate(s)" as its value and which strategies ran
        # in the payload: keeping the first payload meant a later run that
        # tried more strategies was recorded as though it had not, so the
        # diagnosis could never conclude the search was exhausted and
        # NO_PUBLIC_CONTACT was unreachable for exactly the buyers it exists
        # to describe. The newest observation's detail wins; the value, which
        # is what was deduplicated on, does not change.
        if value_json is not None and value_json != existing.value_json:
            existing.value_json = value_json
        if observed_at > (_aware(existing.observed_at) or observed_at):
            existing.observed_at = observed_at
        return existing

    evidence = Evidence(
        subject_type=subject_type,
        subject_id=subject_id,
        organization_id=organization_id,
        attribute=attribute,
        value_text=None if value is None else str(value)[:100_000],
        value_json=value_json,
        value_normalized=value_normalized,
        source_id=source_id,
        source_url=(source_url or "")[:8000] or None,
        raw_document_id=raw_document_id,
        collector=collector[:64],
        collector_version=collector_version[:32],
        extraction_locator=(extraction_locator or "")[:512] or None,
        context_snippet=(context_snippet or "")[:2000] or None,
        observed_at=observed_at,
        first_seen_at=observed_at,
        last_seen_at=observed_at,
        observation_count=1,
        confidence=max(0.0, min(1.0, confidence)),
        verification_state=VerificationState.UNVERIFIED,
        is_current=False,
    )
    session.add(evidence)
    session.flush()
    return evidence


def _recency_weight(observed_at: datetime, attribute: str, now: datetime) -> float:
    """Exponential decay on the attribute's half-life, floored at 0.05.

    The floor matters: old evidence must still outrank *no* evidence, so a
    stale observation never decays to the point where an unsupported guess
    would win.
    """
    half_life = ATTRIBUTE_HALF_LIFE_DAYS.get(attribute, DEFAULT_HALF_LIFE_DAYS)
    age_days = max(0.0, (now - observed_at).total_seconds() / 86400.0)
    return max(0.05, math.pow(0.5, age_days / half_life))


def resolve_attribute(
    session: Session,
    *,
    subject_type: str,
    subject_id: uuid.UUID,
    attribute: str,
) -> dict[str, Any] | None:
    """Decide the believed value for one attribute and mark it current.

    Scoring, per candidate value (grouped across sources that agree):

        score = best supporting contribution × corroboration bonus

    where a contribution is ``source_trust × evidence_confidence × recency ×
    repeat_bonus``, and the bonus grows logarithmically with the number of
    *distinct* sources that agree, capped.

    Summing contributions linearly instead would be wrong here, and dangerously
    so: web sources are not independent. Half a dozen scraped directories that
    all copied the same original would collectively outvote a company registry,
    turning an echo chamber into a majority. Taking the best supporting source
    and adding a bounded bonus for agreement keeps corroboration meaningful
    without letting source count substitute for source quality.

    Returns the decision, including the runner-up and every contributing
    source, so the UI can show *why* — and returns ``None`` when there is no
    evidence at all rather than inventing a value.
    """
    now = _now()

    rows = session.execute(
        select(Evidence, Source.trust_score, Source.key)
        .outerjoin(Source, Evidence.source_id == Source.id)
        .where(
            Evidence.subject_type == subject_type,
            Evidence.subject_id == subject_id,
            Evidence.attribute == attribute,
        )
    ).all()

    if not rows:
        return None

    candidates: dict[str | None, dict[str, Any]] = {}
    for evidence, trust_score, source_key in rows:
        # Evidence with no source row is treated as barely trusted rather than
        # discarded -- it is still an observation, just an unattributed one.
        trust = 0.3 if trust_score is None else float(trust_score)
        recency = _recency_weight(_aware(evidence.observed_at) or now, attribute, now)
        # Repeated independent sightings add weight, with sharply diminishing
        # returns so a chatty source cannot outvote a careful one.
        repeat_bonus = 1.0 + min(0.5, 0.1 * math.log1p(evidence.observation_count - 1))
        contribution = trust * evidence.confidence * recency * repeat_bonus

        entry = candidates.setdefault(
            evidence.value_normalized,
            {
                "value_normalized": evidence.value_normalized,
                "score": 0.0,
                "evidence_ids": [],
                "source_keys": set(),
                "best_evidence": evidence,
                "best_contribution": -1.0,
                "latest_observed_at": _aware(evidence.observed_at),
            },
        )
        entry["evidence_ids"].append(evidence.id)
        if source_key:
            entry["source_keys"].add(source_key)
        if contribution > entry["best_contribution"]:
            entry["best_contribution"] = contribution
            entry["best_evidence"] = evidence
        observed = _aware(evidence.observed_at)
        if observed and (entry["latest_observed_at"] is None or observed > entry["latest_observed_at"]):
            entry["latest_observed_at"] = observed

    # Collapse each candidate to best-contribution x corroboration bonus.
    for entry in candidates.values():
        distinct = len(entry["source_keys"]) or 1
        entry["corroboration_multiplier"] = min(
            MAX_CORROBORATION_MULTIPLIER,
            1.0 + CORROBORATION_WEIGHT * math.log1p(distinct - 1),
        )
        entry["score"] = entry["best_contribution"] * entry["corroboration_multiplier"]

    ranked = sorted(candidates.values(), key=lambda c: c["score"], reverse=True)
    winner = ranked[0]
    runner_up = ranked[1] if len(ranked) > 1 else None

    # Verification state describes the *shape of the disagreement*, which is
    # different information from the score.
    distinct_sources = len(winner["source_keys"])
    if runner_up is not None and runner_up["score"] > 0:
        margin = winner["score"] / (winner["score"] + runner_up["score"])
        # A near-tie between different values is a genuine conflict, not a
        # weakly-held belief; flag it so it can be surfaced and investigated.
        if margin < 0.65:
            state = VerificationState.CONFLICTED
        elif distinct_sources >= 2:
            state = VerificationState.CORROBORATED
        else:
            state = VerificationState.UNVERIFIED
    elif distinct_sources >= 2:
        state = VerificationState.CORROBORATED
    else:
        state = VerificationState.UNVERIFIED

    winning_evidence: Evidence = winner["best_evidence"]

    # Flip is_current atomically for this attribute: exactly one row wins.
    session.execute(
        update(Evidence)
        .where(
            Evidence.subject_type == subject_type,
            Evidence.subject_id == subject_id,
            Evidence.attribute == attribute,
        )
        .values(is_current=False)
        .execution_options(synchronize_session="fetch")
    )
    session.execute(
        update(Evidence)
        .where(Evidence.id.in_(winner["evidence_ids"]))
        .values(verification_state=state.value)
        .execution_options(synchronize_session="fetch")
    )
    session.execute(
        update(Evidence)
        .where(Evidence.id == winning_evidence.id)
        .values(is_current=True)
        .execution_options(synchronize_session="fetch")
    )
    if runner_up is not None and state == VerificationState.CONFLICTED:
        session.execute(
            update(Evidence)
            .where(Evidence.id.in_(runner_up["evidence_ids"]))
            .values(verification_state=VerificationState.CONFLICTED.value)
            .execution_options(synchronize_session="fetch")
        )

    total_score = sum(c["score"] for c in ranked) or 1.0
    return {
        "attribute": attribute,
        "value": winning_evidence.value_text,
        "value_json": winning_evidence.value_json,
        "value_normalized": winner["value_normalized"],
        "evidence_id": winning_evidence.id,
        "score": round(winner["score"], 4),
        "confidence": round(winner["score"] / total_score, 4),
        "verification_state": state.value,
        "supporting_sources": sorted(winner["source_keys"]),
        "supporting_evidence_count": len(winner["evidence_ids"]),
        "competing_values": len(ranked) - 1,
        "runner_up_value": runner_up["value_normalized"] if runner_up else None,
        "observed_at": winner["latest_observed_at"],
    }


def current_values(
    session: Session, *, subject_type: str, subject_id: uuid.UUID
) -> dict[str, Evidence]:
    """Every attribute's currently-believed evidence row, keyed by attribute."""
    rows = session.execute(
        select(Evidence).where(
            Evidence.subject_type == subject_type,
            Evidence.subject_id == subject_id,
            Evidence.is_current.is_(True),
        )
    ).scalars().all()
    return {e.attribute: e for e in rows}


def evidence_trail(
    session: Session, *, organization_id: uuid.UUID, limit: int = 500
) -> list[Evidence]:
    """Full provenance for an organization, newest first. Powers the UI's
    "why do we believe this?" view."""
    return list(
        session.execute(
            select(Evidence)
            .where(Evidence.organization_id == organization_id)
            .order_by(Evidence.observed_at.desc())
            .limit(limit)
        ).scalars().all()
    )


# ---------------------------------------------------------------------------
# Source trust
# ---------------------------------------------------------------------------

TRUST_MIN = 0.05
TRUST_MAX = 0.98
# How much one batch of measurements can move a source's trust. Deliberately
# small: trust is a long-run property, and letting a single bad crawl tank a
# source would make the whole ranking twitchy.
TRUST_LEARNING_RATE = 0.05


def update_source_trust(session: Session, source_id: uuid.UUID, *, reason: str) -> float | None:
    """Re-derive a source's trust from its measured agreement record.

    The observable signal is how often this source's claims end up agreeing
    with the resolved value (corroborations) versus contradicting it
    (contradictions). Trust moves toward that ratio slowly, and every change is
    written to ``source_trust_history`` so drift stays explainable.
    """
    from app.models.evidence import SourceTrustHistory

    source = session.get(Source, source_id)
    if source is None:
        return None

    total = source.corroborations + source.contradictions
    if total < 20:
        # Too little evidence to justify moving trust. Guessing from three
        # observations is how a good source gets demoted by chance.
        return source.trust_score

    observed_ratio = source.corroborations / total
    old = source.trust_score
    new = old + TRUST_LEARNING_RATE * (observed_ratio - old)
    new = max(TRUST_MIN, min(TRUST_MAX, new))

    if abs(new - old) < 1e-6:
        return old

    source.trust_score = new
    session.add(
        SourceTrustHistory(
            source_id=source_id,
            old_score=old,
            new_score=new,
            reason=reason,
            metrics={
                "corroborations": source.corroborations,
                "contradictions": source.contradictions,
                "observed_ratio": round(observed_ratio, 4),
            },
        )
    )
    log.info(
        "source.trust_updated",
        source=source.key, old=round(old, 4), new=round(new, 4), reason=reason,
    )
    return new


def record_agreement(session: Session, source_id: uuid.UUID | None, *, agreed: bool) -> None:
    """Tally one agreement or contradiction against a source."""
    if source_id is None:
        return
    source = session.get(Source, source_id)
    if source is None:
        return
    if agreed:
        source.corroborations += 1
    else:
        source.contradictions += 1


def source_scoreboard(session: Session) -> list[dict[str, Any]]:
    """Measured per-source funnel, all the way to accepted prospects (spec §28).

    Computed live rather than read from counters. Counters drift: they are
    incremented by whichever stage happens to run, never decremented, and a
    prospect that stops being accepted leaves its increment behind. Worse, the
    stage that *finds* a buyer is the company-site crawl, so incrementing there
    credited every buyer to `company_site` and showed the ATS source that
    actually discovered the organization as producing none — making the one
    table that decides where crawl budget goes actively misleading.

    Attribution follows the organization's **discovering** source throughout,
    because that is the question being asked: which source, at the top of the
    funnel, ends up producing prospects at the bottom.
    """
    from sqlalchemy import case, distinct, func, select

    from app.models.base import BuyerTier, DomainStatus, OrgStatus, ProspectStatus
    from app.models.organization import Domain, Organization
    from app.models.person import Email, Person
    from app.models.prospect import Prospect
    from app.sources import is_runnable

    sources = session.execute(select(Source).order_by(Source.key)).scalars().all()

    # The organizations each source discovered: the earliest name observation
    # attributes the organization to whoever found it first.
    first_seen = (
        select(
            Evidence.organization_id.label("organization_id"),
            func.min(Evidence.observed_at).label("first_at"),
        )
        .where(Evidence.attribute == "organization.name")
        .group_by(Evidence.organization_id)
        .subquery()
    )
    origin = (
        select(
            Evidence.organization_id.label("organization_id"),
            Source.key.label("source_key"),
        )
        .join(Source, Evidence.source_id == Source.id)
        .join(
            first_seen,
            (first_seen.c.organization_id == Evidence.organization_id)
            & (first_seen.c.first_at == Evidence.observed_at),
        )
        .where(Evidence.attribute == "organization.name")
        .subquery()
    )

    funnel_rows = session.execute(
        select(
            origin.c.source_key,
            func.count(distinct(Organization.id)).label("organizations"),
            func.count(
                distinct(
                    case(
                        (
                            Organization.status.in_(
                                [OrgStatus.QUALIFIED, OrgStatus.ACTIVE]
                            ),
                            Organization.id,
                        )
                    )
                )
            ).label("qualified"),
            func.count(distinct(Domain.id)).label("domains_resolved"),
            func.count(distinct(Person.id)).label("buyers"),
            func.count(distinct(Email.id)).label("contacts"),
            func.count(distinct(Prospect.id)).label("prospects"),
            func.count(
                distinct(
                    case((Prospect.status == ProspectStatus.ACCEPTED, Prospect.id))
                )
            ).label("accepted"),
        )
        .select_from(origin)
        .join(Organization, Organization.id == origin.c.organization_id)
        .outerjoin(
            Domain,
            (Domain.organization_id == Organization.id)
            & (Domain.status == DomainStatus.VERIFIED),
        )
        .outerjoin(
            Person,
            (Person.organization_id == Organization.id)
            & (Person.buyer_tier != BuyerTier.NON_BUYER),
        )
        .outerjoin(Email, Email.person_id == Person.id)
        .outerjoin(Prospect, Prospect.person_id == Person.id)
        .where(Organization.status != OrgStatus.MERGED)
        .group_by(origin.c.source_key)
    ).all()

    funnel = {row.source_key: row for row in funnel_rows}

    scoreboard = []
    for source in sources:
        row = funnel.get(source.key)
        organizations = int(row.organizations) if row else 0
        qualified = int(row.qualified) if row else 0
        buyers = int(row.buyers) if row else 0
        contacts = int(row.contacts) if row else 0
        accepted = int(row.accepted) if row else 0
        seen = source.records_seen or 0
        fetches = (source.fetch_successes or 0) + (source.fetch_failures or 0)

        scoreboard.append(
            {
                "key": source.key,
                "name": source.name,
                "kind": str(source.kind),
                "enabled": source.enabled,
                "runnable": is_runnable(source.adapter),
                "trust_score": round(source.trust_score, 3),
                "records_seen": seen,
                "organizations_created": organizations,
                "organizations_qualified": qualified,
                "domains_resolved": int(row.domains_resolved) if row else 0,
                "buyers_found": buyers,
                "contacts_found": contacts,
                "prospects": int(row.prospects) if row else 0,
                "prospects_accepted": accepted,
                # The metric the whole table exists for: what fraction of what
                # this source discovered became someone an operator can act on.
                "accepted_per_organization": (
                    round(accepted / organizations, 4) if organizations else None
                ),
                "qualification_rate": (
                    round(qualified / organizations, 4) if organizations else None
                ),
                "buyer_rate": round(buyers / organizations, 4) if organizations else None,
                "contact_rate": round(contacts / buyers, 4) if buyers else None,
                "creation_rate": round(organizations / seen, 4) if seen else None,
                "fetch_success_rate": (
                    round((source.fetch_successes or 0) / fetches, 4) if fetches else None
                ),
                "corroborations": source.corroborations or 0,
                "contradictions": source.contradictions or 0,
                "last_run_at": source.last_run_at,
                "last_success_at": source.last_success_at,
            }
        )
    return scoreboard
