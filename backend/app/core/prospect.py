"""Deciding whether a person is a shippable prospect.

The platform's output is not a company. It is a **qualified decision maker at
a qualified organization, reachable, with evidence behind every part of that
claim**. This module is where that judgement is made, and it is deliberately
explicit rather than a blended score: an operator asking "why is this not
accepted?" deserves the specific criterion that failed, and the pipeline needs
to know *which* gap to send work at.

Four independent confidence axes are kept apart, because they call for
completely different follow-up:

``organization`` — is this a real, qualified company?
``identity``     — is this a real person, associated with that company?
``role``         — do they hold a role with buying authority?
``contact``      — can we actually reach them, and how sure are we?

A single blended number cannot distinguish "we are unsure this person works
here" from "we are unsure this address reaches them".

Outcomes are four, not two. ``missing_contact`` and ``insufficient_evidence``
are gaps enrichment can close; ``rejected`` is a judgement that the person or
the organization is wrong. Collapsing them would throw away the distinction
between work to do and work not worth doing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from app.models.base import (
    BuyerTier,
    Contactability,
    EmailStatus,
    OrgStatus,
    ProspectStatus,
)

# --- Thresholds -----------------------------------------------------------
# An accepted prospect is one an operator can act on without checking it first,
# so the bars are set where a wrong record would waste a real outreach attempt.

MIN_ORGANIZATION_CONFIDENCE = 0.5
MIN_IDENTITY_CONFIDENCE = 0.45
MIN_ROLE_CONFIDENCE = 0.45
MIN_CONTACT_CONFIDENCE = 0.35
MIN_OVERALL_CONFIDENCE = 0.45

# Contact statuses that represent a usable path. ACCEPT_ALL is included on
# purpose: a catch-all domain does accept mail, and excluding it would discard
# most real addresses at companies that use one. It carries lower confidence
# rather than being thrown away.
USABLE_EMAIL_STATUSES = frozenset(
    {EmailStatus.DELIVERABLE, EmailStatus.ACCEPT_ALL, EmailStatus.UNKNOWN}
)

# How much confidence an address keeps by how it was obtained. An inferred
# address that passes every DNS check is still an inference.
ACQUISITION_WEIGHT = {
    "observed": 1.0,
    "structured": 0.95,
    "provided": 0.9,
    "pattern_inferred": 0.55,
}

DEFAULT_REFRESH_DAYS = {
    ProspectStatus.ACCEPTED: 45,
    ProspectStatus.MISSING_CONTACT: 14,        # the gap is closeable; retry sooner
    ProspectStatus.INSUFFICIENT_EVIDENCE: 21,
    ProspectStatus.REJECTED: 180,
    ProspectStatus.PENDING: 7,
}


@dataclass
class Criterion:
    """One acceptance test and its verdict."""

    key: str
    passed: bool
    detail: str
    #: Whether failing this makes the prospect unshippable at all, as opposed
    #: to merely weakening it.
    blocking: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {"passed": self.passed, "detail": self.detail, "blocking": self.blocking}


@dataclass
class AcceptanceResult:
    status: ProspectStatus
    #: How this person is reachable. Independent of ``status`` on purpose: the
    #: status says whether the record ships, this says by what means.
    contactability: Contactability
    confidence: float
    organization_confidence: float
    identity_confidence: float
    role_confidence: float
    contact_confidence: float
    buyer_relevance: float
    criteria: list[Criterion] = field(default_factory=list)

    @property
    def accepted(self) -> bool:
        return self.status == ProspectStatus.ACCEPTED

    @property
    def reporting_state(self) -> str:
        """The six-state view, without redefining ``accepted``.

        ``accepted`` stays exactly what it was — the export, the metrics and
        the UI all depend on it — and the finer grain is derived rather than
        substituted.
        """
        if self.status != ProspectStatus.ACCEPTED:
            return str(self.status)
        if self.contactability == Contactability.PERSON_EMAIL:
            return "accepted_with_person_email"
        return "accepted_with_person_contact"

    @property
    def blocking_failures(self) -> list[Criterion]:
        return [c for c in self.criteria if c.blocking and not c.passed]

    def as_reasons(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "criteria": {c.key: c.as_dict() for c in self.criteria},
            "confidence": {
                "overall": round(self.confidence, 4),
                "organization": round(self.organization_confidence, 4),
                "identity": round(self.identity_confidence, 4),
                "role": round(self.role_confidence, 4),
                "contact": round(self.contact_confidence, 4),
            },
            "buyer_relevance": round(self.buyer_relevance, 4),
            "blocking_failures": [c.key for c in self.blocking_failures],
        }


@dataclass
class ProspectInput:
    """Everything acceptance needs, gathered by the caller.

    A plain object rather than ORM rows, so the decision can be unit-tested and
    reasoned about without a database.
    """

    # Organization
    organization_status: OrgStatus
    organization_name: str
    icp_score: float | None = None
    icp_passed: bool = False
    has_verified_domain: bool = False
    domain: str | None = None

    # Person
    full_name: str = ""
    title: str | None = None
    buyer_tier: BuyerTier = BuyerTier.NON_BUYER
    function: str | None = None
    person_confidence: float = 0.0
    #: Evidence that this person is associated with this organization at all —
    #: distinct from confidence in their title.
    employment_evidence_count: int = 0
    role_evidence_count: int = 0
    person_last_seen_at: datetime | None = None

    # Contact
    email_address: str | None = None
    email_status: EmailStatus | None = None
    email_acquisition: str | None = None
    email_confidence: float = 0.0
    #: A number belonging to this person. Distinct from the company's, because
    #: a switchboard shared by everyone at the company does not identify anyone.
    personal_phone: str | None = None
    organization_phone: str | None = None
    #: A scheduling link this person published.
    booking_url: str | None = None
    contact_evidence_count: int = 0
    #: The company's own mailbox. Never this person's, and kept in a separate
    #: field so it cannot be read as one by accident.
    organization_email: str | None = None
    organization_address: str | None = None
    #: Public surfaces belonging to this person — a personal site, an author
    #: page, a profile. A way to learn about them, and sometimes to reach them.
    personal_site: str | None = None
    professional_url: str | None = None

    # ICP context
    target_functions: list[str] = field(default_factory=list)
    is_suppressed: bool = False


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _staleness_penalty(last_seen: datetime | None) -> float:
    """Confidence decays as an observation ages.

    A title observed two years ago is weak evidence about today — people change
    roles — but it is still better than nothing, so the penalty floors out
    rather than reaching zero.
    """
    if last_seen is None:
        return 0.85
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    age_days = max(0.0, (_now() - last_seen).total_seconds() / 86400.0)
    if age_days <= 90:
        return 1.0
    if age_days <= 365:
        return 0.9
    if age_days <= 730:
        return 0.75
    return 0.6


def buyer_relevance(
    tier: BuyerTier, function: str | None, target_functions: list[str]
) -> float:
    """How well this buyer fits what the ICP is actually looking for.

    Seniority alone is the wrong ranking: a relevant Head of Marketing beats an
    irrelevant Chief Legal Officer for most offers. Tier sets the ceiling,
    function decides where within it the person lands.
    """
    tier_weight = {
        BuyerTier.TIER_1: 1.0,
        BuyerTier.TIER_2: 0.9,
        BuyerTier.TIER_3: 0.75,
        BuyerTier.TIER_4: 0.55,
        BuyerTier.NON_BUYER: 0.0,
    }[tier]

    if tier_weight == 0.0:
        # Not a buyer at all; nothing below can rescue that.
        return 0.0

    if not target_functions:
        # No stated preference, so seniority is all there is to go on.
        return tier_weight

    if function and function.lower() in {f.lower() for f in target_functions}:
        return tier_weight

    # How much a function mismatch costs depends on what the role actually
    # owns. A founder owns everything, so the mismatch barely matters. A CFO
    # owns finance — for a marketing tool they are the wrong buyer despite
    # outranking the Head of Marketing, and treating the two the same would
    # rank the whole C-suite above every functional owner regardless of fit.
    mismatch_penalty = {
        BuyerTier.TIER_1: 0.9,   # runs the company
        BuyerTier.TIER_2: 0.7,   # runs one function, at executive level
        BuyerTier.TIER_3: 0.5,   # runs one function
        BuyerTier.TIER_4: 0.45,  # runs part of one function
    }[tier]
    return tier_weight * mismatch_penalty


def contact_confidence(
    *,
    email_status: EmailStatus | None,
    acquisition: str | None,
    base_confidence: float,
    has_personal_phone: bool = False,
    has_organization_phone: bool = False,
    has_booking_link: bool = False,
) -> tuple[float, str]:
    """Confidence in the contact path, and a sentence explaining it.

    A personal number and the company switchboard are not the same thing.
    Observed live: five people at one agency all carried the same
    organization-level number, and one of them was accepted on it — shipping
    "call reception and ask for Richard" as a qualified contact. A shared
    switchboard belongs in the same category as a role mailbox: it reaches the
    company, not the individual, and cannot on its own make a prospect.
    """
    if email_status is None:
        if has_personal_phone:
            return 0.6, "direct phone number; no email address"
        if has_booking_link:
            # Published by the person, explicitly to be contacted. A narrower
            # channel than email, and rated accordingly — but for buyers whose
            # companies publish no addresses at all it is the only one there is.
            return 0.6, "scheduling link the person published; no email address"
        if has_organization_phone:
            return 0.3, (
                "company switchboard only — reaches the organization, not this "
                "individual"
            )
        return 0.0, "no contact path"

    if email_status in (
        EmailStatus.INVALID_SYNTAX,
        EmailStatus.NO_DOMAIN,
        EmailStatus.NO_MX,
        EmailStatus.DISPOSABLE,
        EmailStatus.UNDELIVERABLE,
    ):
        return 0.0, f"email is not usable ({email_status.value})"

    if email_status == EmailStatus.ROLE_ACCOUNT:
        # Reaches a function, not this person.
        return 0.25, "role mailbox: reaches the company, not this individual"

    weight = ACQUISITION_WEIGHT.get(acquisition or "observed", 0.5)
    score = max(0.0, min(1.0, base_confidence * weight))

    if acquisition == "pattern_inferred":
        detail = (
            f"address generated from the organization's observed pattern and "
            f"{email_status.value} on DNS checks — inferred, not seen"
        )
    else:
        detail = f"address observed directly and {email_status.value} on DNS checks"

    if email_status == EmailStatus.ACCEPT_ALL:
        # Acceptance proves nothing on a catch-all domain.
        score *= 0.8
        detail += "; the domain accepts all mail, so acceptance proves nothing"

    return score, detail


def evaluate(candidate: ProspectInput) -> AcceptanceResult:
    """Decide whether this person is a shippable prospect."""
    criteria: list[Criterion] = []

    # --- Suppression, first and absolutely ---------------------------------
    if candidate.is_suppressed:
        criteria.append(
            Criterion("suppression", False, "on the do-not-contact list", blocking=True)
        )
        return AcceptanceResult(
            ProspectStatus.SUPPRESSED, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, criteria
        )
    criteria.append(Criterion("suppression", True, "not suppressed"))

    # --- Organization ------------------------------------------------------
    org_ok = candidate.organization_status not in (
        OrgStatus.REJECTED, OrgStatus.MERGED, OrgStatus.ARCHIVED
    )
    criteria.append(
        Criterion(
            "organization.status", org_ok,
            f"organization is {candidate.organization_status}",
        )
    )
    criteria.append(
        Criterion(
            "organization.icp", candidate.icp_passed,
            f"ICP score {candidate.icp_score}" if candidate.icp_score is not None
            else "not yet scored against the ICP",
        )
    )
    criteria.append(
        Criterion(
            "organization.domain", candidate.has_verified_domain,
            f"verified domain {candidate.domain}" if candidate.has_verified_domain
            else "no verified domain",
        )
    )

    organization_confidence = 0.0
    if org_ok:
        organization_confidence = 0.5
        if candidate.has_verified_domain:
            organization_confidence += 0.3
        if candidate.icp_passed:
            organization_confidence += 0.2
    organization_confidence = min(1.0, organization_confidence)

    # --- Person identity ---------------------------------------------------
    has_name = bool(candidate.full_name and len(candidate.full_name.split()) >= 2)
    criteria.append(
        Criterion(
            "person.identity", has_name,
            f"named individual: {candidate.full_name}" if has_name
            else "no identifiable person",
        )
    )

    employed = candidate.employment_evidence_count > 0
    criteria.append(
        Criterion(
            "person.employment", employed,
            f"{candidate.employment_evidence_count} observation(s) placing this "
            f"person at {candidate.organization_name}" if employed
            else "no evidence linking this person to the organization",
        )
    )

    staleness = _staleness_penalty(candidate.person_last_seen_at)
    identity_confidence = 0.0
    if has_name:
        identity_confidence = candidate.person_confidence * staleness
        if candidate.employment_evidence_count >= 2:
            # Independent re-observation is what turns one page into a fact.
            identity_confidence = min(1.0, identity_confidence * 1.15)
    identity_confidence = max(0.0, min(1.0, identity_confidence))

    # --- Role --------------------------------------------------------------
    is_buyer = candidate.buyer_tier != BuyerTier.NON_BUYER
    criteria.append(
        Criterion(
            "person.role", is_buyer,
            f"{candidate.buyer_tier} — {candidate.title}" if is_buyer
            else f"no buying authority: {candidate.title or 'unknown title'}",
        )
    )

    relevance = buyer_relevance(
        candidate.buyer_tier, candidate.function, candidate.target_functions
    )
    role_confidence = 0.0
    if is_buyer:
        role_confidence = candidate.person_confidence * staleness
        if candidate.role_evidence_count >= 2:
            role_confidence = min(1.0, role_confidence * 1.15)
    role_confidence = max(0.0, min(1.0, role_confidence))

    # --- Contact -----------------------------------------------------------
    email_usable = (
        candidate.email_status is not None
        and candidate.email_status in USABLE_EMAIL_STATUSES
    )
    # "Reachable" means reachable *as this person*. A company switchboard is
    # recorded and exported, but it does not by itself make someone a prospect.
    reachable = (
        email_usable or bool(candidate.personal_phone) or bool(candidate.booking_url)
    )
    criteria.append(
        Criterion(
            "contact.exists", reachable,
            candidate.email_address
            or candidate.personal_phone
            or candidate.booking_url
            or (
                f"only a company switchboard ({candidate.organization_phone})"
                if candidate.organization_phone
                else "no contact path found"
            ),
        )
    )

    contact_score, contact_detail = contact_confidence(
        email_status=candidate.email_status,
        acquisition=candidate.email_acquisition,
        base_confidence=candidate.email_confidence,
        has_personal_phone=bool(candidate.personal_phone),
        has_organization_phone=bool(candidate.organization_phone),
        has_booking_link=bool(candidate.booking_url),
    )
    criteria.append(
        Criterion(
            "contact.confidence",
            contact_score >= MIN_CONTACT_CONFIDENCE,
            contact_detail,
        )
    )

    # --- Overall -----------------------------------------------------------
    # A geometric-style combination: a prospect is only as good as its weakest
    # necessary part, and averaging would let a strong organization mask a
    # person we cannot actually place there.
    overall = min(
        organization_confidence,
        max(identity_confidence, 0.0),
        max(role_confidence, 0.0),
    )
    overall = overall * (0.5 + 0.5 * contact_score) if reachable else overall * 0.5
    overall = round(max(0.0, min(1.0, overall * (0.7 + 0.3 * relevance))), 4)

    criteria.append(
        Criterion(
            "confidence.overall", overall >= MIN_OVERALL_CONFIDENCE,
            f"combined confidence {overall:.2f} "
            f"(minimum {MIN_OVERALL_CONFIDENCE})",
        )
    )

    reach = contactability(candidate)

    status = _decide(
        org_ok=org_ok,
        company_reachable=reach == Contactability.COMPANY_ONLY,
        icp_passed=candidate.icp_passed,
        has_verified_domain=candidate.has_verified_domain,
        is_buyer=is_buyer,
        has_name=has_name,
        employed=employed,
        reachable=reachable,
        contact_score=contact_score,
        contact_is_inferred=(candidate.email_acquisition == "pattern_inferred"),
        organization_confidence=organization_confidence,
        identity_confidence=identity_confidence,
        role_confidence=role_confidence,
        overall=overall,
    )

    return AcceptanceResult(
        status=status,
        contactability=reach,
        confidence=overall,
        organization_confidence=round(organization_confidence, 4),
        identity_confidence=round(identity_confidence, 4),
        role_confidence=round(role_confidence, 4),
        contact_confidence=round(contact_score, 4),
        buyer_relevance=round(relevance, 4),
        criteria=criteria,
    )


#: A shared mailbox, or an address that cannot receive mail at all. Acceptance
#: refuses both, and contactability must agree with it.
_NOBODY_READS = frozenset({
    EmailStatus.ROLE_ACCOUNT, EmailStatus.INVALID_SYNTAX, EmailStatus.NO_DOMAIN,
    EmailStatus.NO_MX, EmailStatus.DISPOSABLE, EmailStatus.UNDELIVERABLE,
})


def contactability(prospect: ProspectInput) -> Contactability:
    """By what means, specifically, this person can be reached.

    Answered independently of whether the record is shippable, because the two
    questions have different answers and merging them is what allowed a
    switchboard number to stand in for a direct line.

    The order is strictly person-first. A company mailbox is only ever reported
    once every person-level route has been ruled out, and it is never promoted
    into one.

    A postal address is deliberately **not** a contact route. It is a fact about
    the company, not a way to reach anybody: nothing downstream can send to it,
    and counting it promoted three Airbnb buyers to ``COMPANY_ONLY`` on the
    strength of a stored "address" that was actually a press-release headline
    (D-060). ``COMPANY_ONLY`` now means what it says -- a mailbox or a number.
    """
    if (
        prospect.email_address
        and prospect.email_status not in _NOBODY_READS
        # An inferred address is not a way to reach this person; it is a guess
        # about one. Reporting it as PERSON_EMAIL contradicted the acceptance
        # rule that refuses it, and the two must agree (D-081).
        and prospect.email_acquisition != "pattern_inferred"
    ):
        return Contactability.PERSON_EMAIL
    if prospect.personal_phone or prospect.booking_url or prospect.personal_site:
        return Contactability.PERSON_CONTACT
    if prospect.organization_email or prospect.organization_phone:
        return Contactability.COMPANY_ONLY
    return Contactability.NONE


def _decide(**f: Any) -> ProspectStatus:
    """Map the criteria onto an outcome.

    Order matters: a wrong person is rejected outright, while a right person we
    cannot reach or cannot yet defend is a gap worth working. Reporting both as
    "rejected" would hide the difference between work to do and work not worth
    doing.
    """
    # Wrong organization or wrong person — no amount of enrichment helps.
    if not f["org_ok"] or not f["is_buyer"] or not f["has_name"]:
        return ProspectStatus.REJECTED

    # The organization is not ready yet, which is upstream work, not a
    # judgement about this person.
    if not f["icp_passed"] or not f["has_verified_domain"]:
        return ProspectStatus.INSUFFICIENT_EVIDENCE

    # Right person, not reachable as an individual. Two very different
    # situations were previously reported as one: a record carrying a company
    # mailbox, a switchboard, a postal address and a full role evidence trail
    # was indistinguishable from one about which nothing at all is known.
    # Splitting them changes only the *reporting* of records that fail
    # reachability — nothing is promoted into acceptance by this.
    if not f["reachable"]:
        return (
            ProspectStatus.COMPANY_CONTACT_ONLY
            if f["company_reachable"]
            else ProspectStatus.MISSING_CONTACT
        )

    if (
        f["organization_confidence"] < MIN_ORGANIZATION_CONFIDENCE
        or f["identity_confidence"] < MIN_IDENTITY_CONFIDENCE
        or f["role_confidence"] < MIN_ROLE_CONFIDENCE
        or not f["employed"]
    ):
        return ProspectStatus.INSUFFICIENT_EVIDENCE

    if f["contact_score"] < MIN_CONTACT_CONFIDENCE or f["contact_is_inferred"]:
        # An inferred address never carries an acceptance, whatever it scores.
        # The scoring already discounts it, but a discount is not a bar: on a
        # non-catch-all domain with a strong pattern it can still clear the
        # threshold, and it did -- `s.koch@studio-gong.de` was generated from
        # the company's observed pattern and shipped as an accepted prospect.
        # Caught by the live invariant, which is the second time a scoring
        # discount has been mistaken for a rule (D-081).
        return (
            ProspectStatus.COMPANY_CONTACT_ONLY
            if f["company_reachable"]
            else ProspectStatus.MISSING_CONTACT
        )

    if f["overall"] < MIN_OVERALL_CONFIDENCE:
        return ProspectStatus.INSUFFICIENT_EVIDENCE

    return ProspectStatus.ACCEPTED


def refresh_interval(status: ProspectStatus) -> timedelta:
    return timedelta(days=DEFAULT_REFRESH_DAYS.get(status, 30))
