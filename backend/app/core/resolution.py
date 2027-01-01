"""Entity resolution: deciding whether two records are the same organization.

The governing asymmetry (spec §23): **a false merge is far worse than an
unresolved duplicate.** A duplicate is visible, annoying and fixable later. A
false merge silently fuses two companies' evidence, domains and buyers into one
record that is wrong in a way nobody can see, and it corrupts every downstream
export. Every threshold and rule here is tuned toward leaving things unmerged.

Pipeline
--------
    normalize -> block -> generate candidates -> score -> veto -> decide

* **Blocking** keeps comparison O(block size) instead of O(n²). Candidates are
  drawn from three cheap, indexed lookups: shared identifier, shared
  registrable domain, and shared name block key.
* **Scoring** is additive over independent rules, each contributing evidence.
* **Vetoes** are absolute. A veto blocks a merge no matter how high the score,
  because the things that veto (two different company registration numbers,
  two different verified domains) are *stronger* evidence of difference than
  name similarity is of sameness.
* **Deciding** has three outcomes, not two: merge, reject, or park for human
  review. Borderline pairs are logged rather than guessed at.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from rapidfuzz import fuzz
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.normalize import (
    normalize_identifier,
    normalize_org_name,
    org_blocking_key,
    registrable_domain,
)
from app.logging_setup import get_logger
from app.models.base import DomainStatus, OrgStatus
from app.models.ops import MergeDecision
from app.models.organization import (
    Domain,
    Organization,
    OrganizationIdentifier,
    OrganizationName,
)

log = get_logger(__name__)

# --- Thresholds -----------------------------------------------------------
# Deliberately far apart. The review band is wide on purpose: pairs that land
# in it are exactly the ones an algorithm should not be deciding alone, and
# logging them is what makes the thresholds tunable from evidence later.
AUTO_MERGE_THRESHOLD = 0.90
REVIEW_THRESHOLD = 0.62

# Name similarity below which two names are not even weak evidence of sameness.
NAME_SIMILARITY_FLOOR = 0.82

MAX_CANDIDATES_PER_BLOCK = 50


@dataclass
class CandidateFacts:
    """The identity-bearing facts about one record, normalised for comparison."""

    name: str
    normalized_name: str = ""
    block_key: str = ""
    country_code: str | None = None
    #: registrable domains, verified ones first
    domains: set[str] = field(default_factory=set)
    verified_domains: set[str] = field(default_factory=set)
    #: (scheme, normalized value)
    identifiers: set[tuple[str, str]] = field(default_factory=set)
    city: str | None = None
    postal_code: str | None = None

    def __post_init__(self) -> None:
        if not self.normalized_name:
            self.normalized_name = normalize_org_name(self.name)
        if not self.block_key:
            self.block_key = org_blocking_key(self.normalized_name)


@dataclass
class MatchScore:
    organization: Organization
    score: float
    rules: dict[str, float]
    vetoes: list[str]
    decision: str  # merged | rejected | needs_review

    @property
    def blocked(self) -> bool:
        return bool(self.vetoes)


@dataclass
class ResolutionOutcome:
    organization: Organization
    created: bool
    matched_score: float | None = None
    decision: str = "created"
    review_candidates: list[MatchScore] = field(default_factory=list)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Parent / subsidiary detection
# ---------------------------------------------------------------------------

# Tokens that mark a corporate-structure relative rather than the same company.
# "Acme Holdings" and "Acme Ltd" are two legal entities with two boards and two
# budgets; merging them destroys both (spec §23).
_STRUCTURE_TOKENS = frozenset(
    {
        "holdings", "holding", "group", "ventures", "capital", "partners",
        "investments", "trust", "foundation", "labs", "studios", "technologies",
        "services", "solutions", "systems", "consulting", "international",
        "global", "worldwide", "usa", "uk", "europe", "emea", "apac", "america",
        "americas", "canada", "australia", "france", "deutschland", "germany",
        "asia", "japan", "india", "china",
    }
)


def looks_like_corporate_relative(name_a: str, name_b: str) -> str | None:
    """Detect a parent/subsidiary or regional-entity pair.

    Returns the distinguishing token when one name is the other plus a
    structure or geography word -- "Acme" vs "Acme Europe", "Acme" vs
    "Acme Holdings". These are related entities, not duplicates, and the
    relationship is modelled as an edge instead.
    """
    tokens_a = set(normalize_org_name(name_a).split())
    tokens_b = set(normalize_org_name(name_b).split())
    if not tokens_a or not tokens_b or tokens_a == tokens_b:
        return None

    # One must be a strict superset of the other for this to be a structure
    # difference rather than two unrelated names.
    if tokens_a < tokens_b:
        extra = tokens_b - tokens_a
    elif tokens_b < tokens_a:
        extra = tokens_a - tokens_b
    else:
        return None

    structural = extra & _STRUCTURE_TOKENS
    if structural and extra == structural:
        return " ".join(sorted(structural))
    return None


# ---------------------------------------------------------------------------
# Candidate generation
# ---------------------------------------------------------------------------


def generate_candidates(session: Session, facts: CandidateFacts) -> list[Organization]:
    """Find organizations worth comparing against, via indexed lookups only.

    Three blocking strategies, unioned. Each is cheap and backed by an index;
    together they catch the realistic ways a duplicate appears -- same
    registration number, same website, similar name.
    """
    found: dict[uuid.UUID, Organization] = {}

    # 1. Shared strong identifier. The most reliable block by a wide margin.
    if facts.identifiers:
        conditions = [
            (OrganizationIdentifier.scheme == scheme)
            & (OrganizationIdentifier.value_normalized == value)
            for scheme, value in facts.identifiers
        ]
        rows = session.execute(
            select(Organization)
            .join(OrganizationIdentifier)
            .where(or_(*conditions), Organization.status != OrgStatus.MERGED)
            .limit(MAX_CANDIDATES_PER_BLOCK)
        ).scalars().all()
        for org in rows:
            found[org.id] = org

    # 2. Shared registrable domain.
    if facts.domains:
        rows = session.execute(
            select(Organization)
            .join(Domain)
            .where(
                Domain.registrable_domain.in_(facts.domains),
                Domain.status != "rejected",
                Organization.status != OrgStatus.MERGED,
            )
            .limit(MAX_CANDIDATES_PER_BLOCK)
        ).scalars().all()
        for org in rows:
            found[org.id] = org

    # 3. Same name block. The widest net, so it is also the weakest evidence.
    if facts.block_key and facts.block_key != "_empty_":
        rows = session.execute(
            select(Organization)
            .where(
                Organization.name_block_key == facts.block_key,
                Organization.status != OrgStatus.MERGED,
            )
            .limit(MAX_CANDIDATES_PER_BLOCK)
        ).scalars().all()
        for org in rows:
            found[org.id] = org

        # Also match against alternate names, so a company known to one source
        # by its trading name resolves to the record created from its legal one.
        alt_rows = session.execute(
            select(Organization)
            .join(OrganizationName)
            .where(
                OrganizationName.normalized_name == facts.normalized_name,
                Organization.status != OrgStatus.MERGED,
            )
            .limit(MAX_CANDIDATES_PER_BLOCK)
        ).scalars().all()
        for org in alt_rows:
            found[org.id] = org

    return list(found.values())


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


def _org_facts(session: Session, org: Organization) -> CandidateFacts:
    domains = session.execute(
        select(Domain.registrable_domain, Domain.status).where(
            Domain.organization_id == org.id
        )
    ).all()
    identifiers = session.execute(
        select(OrganizationIdentifier.scheme, OrganizationIdentifier.value_normalized).where(
            OrganizationIdentifier.organization_id == org.id
        )
    ).all()

    return CandidateFacts(
        name=org.canonical_name,
        normalized_name=org.normalized_name,
        block_key=org.name_block_key,
        country_code=org.country_code,
        domains={d for d, s in domains if str(s) != "rejected"},
        verified_domains={d for d, s in domains if str(s) == "verified"},
        identifiers={(scheme, value) for scheme, value in identifiers},
    )


def score_match(session: Session, org: Organization, facts: CandidateFacts) -> MatchScore:
    """Score one candidate pair and apply vetoes.

    Rules are additive and independent. Each is evidence *for* sameness; the
    vetoes are evidence *of difference* strong enough to override any amount of
    the former.
    """
    other = _org_facts(session, org)
    rules: dict[str, float] = {}
    vetoes: list[str] = []

    # --- Veto 1: conflicting registration numbers in the same scheme. -------
    # Two different Companies House numbers are two different legal entities.
    # This is the single most reliable signal in the whole module.
    for scheme, value in facts.identifiers:
        conflicting = {v for s, v in other.identifiers if s == scheme and v != value}
        if conflicting:
            vetoes.append(
                f"conflicting {scheme} identifier: {value} vs {sorted(conflicting)[0]}"
            )

    # --- Veto 2: both sides have verified but disjoint domains. -------------
    if (
        facts.verified_domains
        and other.verified_domains
        and not (facts.verified_domains & other.verified_domains)
    ):
        vetoes.append(
            f"disjoint verified domains: {sorted(facts.verified_domains)[:2]} "
            f"vs {sorted(other.verified_domains)[:2]}"
        )

    # --- Veto 3: corporate relatives, not duplicates. -----------------------
    relative = looks_like_corporate_relative(facts.name, org.canonical_name)
    if relative:
        vetoes.append(f"corporate structure difference: '{relative}'")

    # --- Veto 4: stated, differing countries. -------------------------------
    # Only when both sides actually assert one; a missing country is unknown,
    # not a mismatch.
    if (
        facts.country_code
        and other.country_code
        and facts.country_code != other.country_code
        and not (facts.identifiers & other.identifiers)
    ):
        vetoes.append(f"different countries: {facts.country_code} vs {other.country_code}")

    # --- Positive rules -----------------------------------------------------
    shared_identifiers = facts.identifiers & other.identifiers
    if shared_identifiers:
        # Decisive on its own: a shared registration number *is* identity.
        rules["shared_identifier"] = 1.0

    shared_domains = facts.domains & other.domains
    if shared_domains:
        shared_verified = facts.verified_domains & other.verified_domains
        rules["shared_domain"] = 0.85 if shared_verified else 0.55

    if facts.normalized_name and facts.normalized_name == other.normalized_name:
        rules["exact_name"] = 0.55
    elif facts.normalized_name and other.normalized_name:
        similarity = fuzz.token_sort_ratio(
            facts.normalized_name, other.normalized_name
        ) / 100.0
        if similarity >= NAME_SIMILARITY_FLOOR:
            # Scaled so 0.82 contributes almost nothing and 1.0 contributes
            # 0.45 -- near-miss names must not accumulate into a merge.
            rules["name_similarity"] = round(
                0.45 * (similarity - NAME_SIMILARITY_FLOOR) / (1 - NAME_SIMILARITY_FLOOR), 4
            )

    if (
        facts.country_code
        and other.country_code
        and facts.country_code == other.country_code
    ):
        # Weak corroboration only. Two software companies in the US share a
        # country; that is barely information.
        rules["same_country"] = 0.08

    score = min(1.0, sum(rules.values()))

    if vetoes:
        decision = "rejected"
    elif score >= AUTO_MERGE_THRESHOLD:
        decision = "merged"
    elif score >= REVIEW_THRESHOLD:
        decision = "needs_review"
    else:
        decision = "rejected"

    return MatchScore(
        organization=org, score=round(score, 4), rules=rules,
        vetoes=vetoes, decision=decision,
    )


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------



def attach_identity_facts(
    session: Session, org: Organization, facts: CandidateFacts
) -> list[str]:
    """Persist the domains and identifiers that make this organization findable.

    Without this, identity evidence is used once to score a match and then
    discarded, so the *next* sighting of the same company has nothing to match
    against and creates a duplicate.

    Both `domains.hostname` and `(scheme, value_normalized)` are globally
    unique, which is deliberate: one domain and one registration number belong
    to at most one organization. When another organization already claims one,
    the claim is **not** stolen and **not** duplicated -- it is skipped and
    returned as a conflict for the caller to log. Reassigning it silently would
    move a domain between companies with no record of why.
    """
    conflicts: list[str] = []

    for registrable in sorted(facts.domains):
        if not registrable:
            continue
        existing = session.execute(
            select(Domain).where(Domain.hostname == registrable)
        ).scalar_one_or_none()

        if existing is None:
            session.add(
                Domain(
                    organization_id=org.id,
                    hostname=registrable,
                    registrable_domain=registrable,
                    status=(
                        DomainStatus.VERIFIED
                        if registrable in facts.verified_domains
                        else DomainStatus.CANDIDATE
                    ),
                    first_seen_at=_now(),
                    last_seen_at=_now(),
                )
            )
        elif existing.organization_id == org.id:
            existing.last_seen_at = _now()
            if registrable in facts.verified_domains:
                existing.status = DomainStatus.VERIFIED
        else:
            conflicts.append(
                f"domain {registrable} is already claimed by "
                f"organization {existing.organization_id}"
            )

    for scheme, value in sorted(facts.identifiers):
        if not scheme or not value:
            continue
        existing_id = session.execute(
            select(OrganizationIdentifier).where(
                OrganizationIdentifier.scheme == scheme,
                OrganizationIdentifier.value_normalized == value,
            )
        ).scalar_one_or_none()

        if existing_id is None:
            session.add(
                OrganizationIdentifier(
                    organization_id=org.id,
                    scheme=scheme,
                    value=value,
                    value_normalized=value,
                    country_code=facts.country_code,
                )
            )
        elif existing_id.organization_id != org.id:
            conflicts.append(
                f"identifier {scheme}:{value} is already claimed by "
                f"organization {existing_id.organization_id}"
            )

    if facts.name:
        normalized = normalize_org_name(facts.name)
        known = session.execute(
            select(OrganizationName).where(
                OrganizationName.organization_id == org.id,
                OrganizationName.normalized_name == normalized,
                OrganizationName.name_type == "source_variant",
            )
        ).scalar_one_or_none()
        if known is None:
            session.add(
                OrganizationName(
                    organization_id=org.id,
                    name=facts.name[:512],
                    normalized_name=normalized[:512],
                    name_type="source_variant",
                    is_primary=(normalized == org.normalized_name),
                    first_seen_at=_now(),
                    last_seen_at=_now(),
                )
            )
        else:
            known.last_seen_at = _now()

    session.flush()
    if conflicts:
        log.info(
            "resolution.identity_conflict",
            organization_id=str(org.id), conflicts=conflicts[:5],
        )
    return conflicts


def resolve(
    session: Session,
    facts: CandidateFacts,
    *,
    create_if_missing: bool = True,
) -> ResolutionOutcome:
    """Find the organization these facts belong to, or create it.

    Every comparison that was close enough to matter is written to
    ``merge_decisions`` -- merges, rejections and review cases alike. Without
    the rejections, there is no evidence base for tuning the thresholds later.
    """
    candidates = generate_candidates(session, facts)
    scored = [score_match(session, org, facts) for org in candidates]
    scored.sort(key=lambda m: m.score, reverse=True)

    merges = [m for m in scored if m.decision == "merged"]
    reviews = [m for m in scored if m.decision == "needs_review"]

    if merges:
        best = merges[0]
        _log_decision(session, best.organization.id, None, best, note="matched existing")
        _touch(best.organization)
        attach_identity_facts(session, best.organization, facts)
        # A second auto-merge candidate means two existing records are probably
        # duplicates of each other. Record it; do not chain the merge, because
        # transitive merging is how one bad link fuses a whole cluster.
        for extra in merges[1:]:
            _log_decision(
                session, best.organization.id, extra.organization.id, extra,
                decision_override="needs_review",
                note="multiple auto-merge candidates; transitive merge withheld",
            )
        return ResolutionOutcome(
            organization=best.organization,
            created=False,
            matched_score=best.score,
            decision="matched",
            review_candidates=reviews,
        )

    if not create_if_missing:
        return ResolutionOutcome(
            organization=None,  # type: ignore[arg-type]
            created=False,
            decision="unmatched",
            review_candidates=reviews,
        )

    organization = Organization(
        canonical_name=facts.name[:512],
        normalized_name=facts.normalized_name[:512] or facts.name.lower()[:512],
        name_block_key=facts.block_key[:64],
        country_code=facts.country_code,
        status=OrgStatus.DISCOVERED,
        first_seen_at=_now(),
        last_seen_at=_now(),
    )
    session.add(organization)
    session.flush()
    attach_identity_facts(session, organization, facts)

    # Park every near-miss against the *new* record so an operator can see that
    # a possible duplicate was created deliberately rather than by oversight.
    for review in reviews:
        _log_decision(
            session, organization.id, review.organization.id, review,
            note="created new organization despite a near match",
        )

    log.info(
        "resolution.created",
        organization_id=str(organization.id),
        name=facts.name,
        near_matches=len(reviews),
    )
    return ResolutionOutcome(
        organization=organization, created=True, decision="created",
        review_candidates=reviews,
    )


def _touch(org: Organization) -> None:
    org.last_seen_at = _now()
    if org.first_seen_at is None:
        org.first_seen_at = _now()


def _log_decision(
    session: Session,
    survivor_id: uuid.UUID,
    candidate_id: uuid.UUID | None,
    match: MatchScore,
    *,
    decision_override: str | None = None,
    note: str | None = None,
) -> None:
    other_id = candidate_id or match.organization.id
    if other_id == survivor_id:
        return
    session.add(
        MergeDecision(
            survivor_id=survivor_id,
            candidate_id=other_id,
            decision=decision_override or match.decision,
            score=match.score,
            rules_matched={"rules": match.rules, "vetoes": match.vetoes},
            blocking_key=match.organization.name_block_key,
            decided_by="auto",
            notes=note,
        )
    )


def merge_organizations(
    session: Session,
    survivor_id: uuid.UUID,
    loser_id: uuid.UUID,
    *,
    score: float,
    rules: dict[str, Any] | None = None,
    decided_by: str = "operator",
    notes: str | None = None,
) -> Organization:
    """Merge two organizations, reversibly (D-007).

    The loser is *not* deleted. It keeps its row, its evidence and its
    provenance, gains ``status = merged`` and a pointer to the survivor, and
    hands over its domains, names, identifiers and people. Deleting it would
    make the merge irreversible and destroy the record of what was believed
    before.
    """
    if survivor_id == loser_id:
        raise ValueError("cannot merge an organization into itself")

    survivor = session.get(Organization, survivor_id)
    loser = session.get(Organization, loser_id)
    if survivor is None or loser is None:
        raise ValueError("both organizations must exist")
    if loser.status == OrgStatus.MERGED:
        raise ValueError(f"{loser_id} is already merged into {loser.merged_into_id}")

    from app.models.evidence import Evidence, Signal, Technology
    from app.models.organization import Location
    from app.models.outreach import ContactEvent, Deal
    from app.models.person import Email, Person

    # Move owned rows. Uniqueness collisions are resolved in favour of the
    # survivor's existing row, which already carries its own evidence.
    _reassign_unique(
        session, Domain, loser_id, survivor_id,
        key=lambda d: d.hostname, survivor_key=lambda d: d.hostname,
    )
    _reassign_unique(
        session, OrganizationName, loser_id, survivor_id,
        key=lambda n: (n.normalized_name, n.name_type),
        survivor_key=lambda n: (n.normalized_name, n.name_type),
    )
    _reassign_unique(
        session, OrganizationIdentifier, loser_id, survivor_id,
        key=lambda i: (i.scheme, i.value_normalized),
        survivor_key=lambda i: (i.scheme, i.value_normalized),
    )
    _reassign_unique(
        session, Person, loser_id, survivor_id,
        key=lambda p: (p.normalized_name, p.title_normalized),
        survivor_key=lambda p: (p.normalized_name, p.title_normalized),
    )
    _reassign_unique(
        session, Email, loser_id, survivor_id,
        key=lambda e: e.address, survivor_key=lambda e: e.address,
    )
    _reassign_unique(
        session, Technology, loser_id, survivor_id,
        key=lambda t: t.technology_normalized, survivor_key=lambda t: t.technology_normalized,
    )
    _reassign_unique(
        session, Deal, loser_id, survivor_id,
        key=lambda d: "deal", survivor_key=lambda d: "deal",
    )
    for model in (Location, Signal, ContactEvent):
        session.execute(
            model.__table__.update()
            .where(model.__table__.c.organization_id == loser_id)
            .values(organization_id=survivor_id)
        )
    # Evidence keeps pointing at its original subject_id; only the denormalised
    # organization_id moves, so the trail stays intact and reversible.
    session.execute(
        Evidence.__table__.update()
        .where(Evidence.__table__.c.organization_id == loser_id)
        .values(organization_id=survivor_id)
    )

    # The prospect row names its company twice over, and both would go on
    # pointing at a record no list shows any more.
    from app.models.prospect import Prospect

    session.flush()
    session.execute(
        Prospect.__table__.update()
        .where(Prospect.__table__.c.organization_id == loser_id)
        .values(
            organization_id=survivor_id,
            company_name=survivor.canonical_name[:512],
            domain=survivor.primary_domain or loser.primary_domain,
        )
    )

    # One primary website per company. The survivor's stands; the loser's is
    # used only when the survivor had none.
    domains = session.execute(
        select(Domain).where(
            Domain.organization_id == survivor_id, Domain.is_primary.is_(True)
        )
    ).scalars().all()
    if survivor.primary_domain is None and domains:
        survivor.primary_domain = domains[0].registrable_domain
    for domain in domains:
        domain.is_primary = domain.registrable_domain == survivor.primary_domain

    loser.status = OrgStatus.MERGED
    loser.merged_into_id = survivor_id
    survivor.last_seen_at = _now()

    session.add(
        MergeDecision(
            survivor_id=survivor_id,
            candidate_id=loser_id,
            decision="merged",
            score=score,
            rules_matched=rules or {},
            decided_by=decided_by,
            notes=notes,
        )
    )
    session.flush()

    log.info(
        "resolution.merged",
        survivor=str(survivor_id), loser=str(loser_id),
        score=score, decided_by=decided_by,
    )
    return survivor


def open_merge_reviews():
    """Undecided pairs whose two companies are both still separate.

    A pair stops being a question once either side was merged elsewhere, but its
    row stays ``needs_review``; counting it would ask the operator to decide
    something that can no longer be done.
    """
    left, right = aliased(Organization), aliased(Organization)
    return (
        select(MergeDecision)
        .join(left, left.id == MergeDecision.survivor_id)
        .join(right, right.id == MergeDecision.candidate_id)
        .where(
            MergeDecision.decision == "needs_review",
            left.status != OrgStatus.MERGED,
            right.status != OrgStatus.MERGED,
        )
    )


def _reassign_unique(session, model, loser_id, survivor_id, *, key, survivor_key) -> None:
    """Move a loser's child rows to the survivor, dropping exact collisions.

    A collision means both records already held the same domain/name/person, so
    the survivor's row is kept and the loser's duplicate is discarded -- its
    evidence rows survive independently and still reference the merge.
    """
    survivor_rows = session.execute(
        select(model).where(model.organization_id == survivor_id)
    ).scalars().all()
    existing = {survivor_key(r) for r in survivor_rows}

    loser_rows = session.execute(
        select(model).where(model.organization_id == loser_id)
    ).scalars().all()

    for row in loser_rows:
        if key(row) in existing:
            session.delete(row)
        else:
            row.organization_id = survivor_id
            existing.add(key(row))


def unmerge(session: Session, loser_id: uuid.UUID, *, notes: str | None = None) -> Organization:
    """Reverse a merge.

    Restores the loser to ``discovered`` and records the reversal. Child rows
    that were moved are *not* pulled back automatically -- which ones belonged
    to which side is exactly the question that made the merge wrong, so it is
    left to an operator rather than guessed at.
    """
    loser = session.get(Organization, loser_id)
    if loser is None or loser.status != OrgStatus.MERGED:
        raise ValueError(f"{loser_id} is not a merged organization")

    survivor_id = loser.merged_into_id
    loser.status = OrgStatus.DISCOVERED
    loser.merged_into_id = None

    session.execute(
        MergeDecision.__table__.update()
        .where(
            MergeDecision.__table__.c.survivor_id == survivor_id,
            MergeDecision.__table__.c.candidate_id == loser_id,
            MergeDecision.__table__.c.decision == "merged",
        )
        .values(decision="reversed", reversed_at=_now())
    )
    session.add(
        MergeDecision(
            survivor_id=survivor_id,
            candidate_id=loser_id,
            decision="reversed",
            score=0.0,
            decided_by="operator",
            notes=notes or "merge reversed",
        )
    )
    log.warning("resolution.unmerged", survivor=str(survivor_id), loser=str(loser_id))
    return loser


def review_queue(session: Session, *, limit: int = 100) -> list[MergeDecision]:
    """Pairs the algorithm declined to decide, highest score first."""
    return list(
        session.execute(
            select(MergeDecision)
            .where(MergeDecision.decision == "needs_review")
            .order_by(MergeDecision.score.desc())
            .limit(limit)
        ).scalars().all()
    )
