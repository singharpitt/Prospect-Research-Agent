"""What a Brief means once its companies are in the ordinary pipeline.

A brief's companies are normal rows: other sources may find them too, and two
briefs may share one. So a brief never edits a shared record to suit itself.
Its settings act in two places instead:

* **On the way in** -- which scoring profile judges a company, and which roles
  are worth storing (:func:`score_for_pipeline`, :func:`wanted_roles`).
* **On the way out** -- which companies and people count as this brief's
  results (:func:`brief_results`). The screen, the run counters and the CSV all
  read that one function, so they cannot disagree.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field, replace

from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Session

from app.core.blockers import BLOCKERS, classify_buyers, open_reviews, tally
from app.core.buyer import normalize_title
from app.core.icp import (
    LOCAL_PROFILE,
    WORLD_PROFILE,
    ICPProfile,
    ICPResult,
    profile_for,
    score_organization,
    size_band,
)
from app.core.labels import email_label, label_present
from app.core.outreach import imported_ids
from app.models.base import BuyerTier, OrgStatus, ProspectStatus
from app.models.brief import Brief, FieldStrictness
from app.models.evidence import Evidence, Source
from app.models.icp import IcpProfileRow
from app.models.organization import Organization
from app.models.person import Person
from app.models.prospect import Prospect

SOURCE_PREFIX = "brief:"


def source_key(brief_id: uuid.UUID) -> str:
    return f"{SOURCE_PREFIX}{brief_id}"


# --- roles ----------------------------------------------------------------

#: Common short forms, so "ceo" finds "Chief Executive Officer" and back.
_ROLE_FORMS = {
    "ceo": "chief executive officer", "cto": "chief technology officer",
    "cfo": "chief financial officer", "coo": "chief operating officer",
    "cmo": "chief marketing officer", "cro": "chief revenue officer",
    "cpo": "chief product officer", "vp": "vice president",
    "svp": "senior vice president", "evp": "executive vice president",
    "md": "managing director", "hr": "human resources",
}
_FILLER = {"of", "the", "and", "for", "a", "an", "at", "in"}


def _role_words(text: str | None) -> set[str]:
    words = re.findall(r"[^\W_]+", (text or "").lower())
    out: set[str] = set()
    for word in words:
        out.update(_ROLE_FORMS.get(word, word).split())
    # "co-founder" arrives as two words and "cofounder" as one; both are founders.
    if "cofounder" in out:
        out.add("founder")
    return out - _FILLER


def role_matches(title: str | None, roles: list[str]) -> bool:
    """Does this title hold one of the wanted roles? No roles means everyone."""
    if not roles:
        return True
    held = _role_words(title) | _role_words(normalize_title(title))
    return any(words and words <= held for words in map(_role_words, roles))


# --- which briefs own a company -------------------------------------------


def briefs_of(session: Session, organization_id: uuid.UUID) -> list[Brief]:
    """Briefs whose runs produced this company, newest first."""
    return list(
        session.execute(
            select(Brief)
            .where(
                Brief.id.in_(
                    select(
                        cast(func.substr(Source.key, len(SOURCE_PREFIX) + 1), PGUUID(as_uuid=True))
                    )
                    .join(Evidence, Evidence.source_id == Source.id)
                    .where(
                        Evidence.organization_id == organization_id,
                        Source.key.like(f"{SOURCE_PREFIX}%"),
                    )
                )
            )
            .order_by(Brief.created_at.desc(), Brief.id)
        ).scalars()
    )


def organization_ids(session: Session, brief_id: uuid.UUID) -> list[uuid.UUID]:
    """Companies this brief's own source has touched."""
    return list(
        session.execute(
            select(Evidence.organization_id)
            .join(Source, Source.id == Evidence.source_id)
            .where(
                Source.key == source_key(brief_id),
                Evidence.organization_id.is_not(None),
            )
            .distinct()
        ).scalars()
    )


def _pasted(brief: Brief) -> set[str]:
    return set((brief.company_filters or {}).get("websites") or [])


def scoring_profile(session: Session, brief: Brief, organization: Organization) -> ICPProfile:
    """The brief's profile with the brief's own geography as the country rule.

    A profile lists the countries worth *discovering* in. A brief that names a
    country has already answered that question, and leaving the profile's list
    in force rejected every company in any country not on it. A website the
    operator pasted needs no country rule at all: they chose it by hand.
    """
    country = (brief.geography or {}).get("country")
    asserted = organization.primary_domain in _pasted(brief)
    return replace(
        profile_for(session, brief.icp_profile_key),
        allowed_countries=[] if asserted or not country else [country],
    )


def score_for_pipeline(
    session: Session, organization: Organization, profile_key: str | None = None
) -> ICPResult:
    """Score a company under every profile with a claim on it; first pass wins.

    A company one brief wants must not be stopped because the general profile
    does not want it, nor the reverse.
    """
    if profile_key:
        return score_organization(session, organization, profile_for(session, profile_key))

    general = profile_for(session)
    briefs = briefs_of(session, organization.id)
    profiles = [scoring_profile(session, b, organization) for b in briefs]
    if briefs and _found_by_brief(session, organization.id):
        profiles.append(general)
    else:
        profiles.insert(0, general)

    if session.scalar(
        select(Organization.id).where(
            Organization.id == organization.id, Organization.id.in_(imported_ids())
        )
    ) and session.scalar(select(IcpProfileRow.id).where(IcpProfileRow.key == LOCAL_PROFILE)):
        # The operator chose this company by hand; a missing website is no reason
        # to turn it away. Last, so a company with a website is judged as usual.
        profiles.append(profile_for(session, LOCAL_PROFILE))
    if organization.icp_profile_key == WORLD_PROFILE:
        # Its brief may have been deleted since; the general profile's short list
        # of countries must not then turn it away.
        profiles.append(profile_for(session, WORLD_PROFILE))

    first: ICPResult | None = None
    for profile in profiles:
        result = score_organization(session, organization, profile)
        if result.passed:
            return result
        first = first or result
    assert first is not None
    return first


def _found_by_brief(session: Session, organization_id: uuid.UUID) -> bool:
    """Whether a brief, rather than general discovery, saw this company first."""
    key = session.execute(
        select(Source.key)
        .join(Evidence, Evidence.source_id == Source.id)
        .where(
            Evidence.organization_id == organization_id,
            Evidence.attribute == "organization.name",
        )
        .order_by(Evidence.first_seen_at.asc())
        .limit(1)
    ).scalar_one_or_none()
    return bool(key and key.startswith(SOURCE_PREFIX))


def wanted_roles(session: Session, organization_id: uuid.UUID) -> list[str]:
    """Roles any owning brief asks for, so buyer selection does not drop them."""
    roles: list[str] = []
    for brief in briefs_of(session, organization_id):
        roles += [r for r in (brief.target_roles or []) if r not in roles]
    return roles


# --- wanted fields --------------------------------------------------------


def field_values(prospect: Prospect, person: Person | None, org: Organization | None) -> dict:
    """``{wanted field: (value, provenance label)}`` for one person."""
    linkedin = person.linkedin_url if person else None
    address = (org.headquarters_address if org else "") or ""
    company_email = prospect.company_email or (org.contact_email if org else None)
    # The company's line is a real way to reach an owner, and for a small firm
    # usually the only one. It keeps its own label so nobody takes it for a
    # direct number.
    company_line = prospect.company_phone or (org.phone if org else None)
    phone = (
        (prospect.phone, label_present(prospect.phone)) if prospect.phone
        else (company_line, "company line") if company_line else ("", "")
    )
    return {
        "company_email": (company_email or "", label_present(company_email)),
        "phone": phone,
        "linkedin_url": (linkedin or "", label_present(linkedin)),
        "socials": (prospect.professional_url or "", label_present(prospect.professional_url)),
        "person_email": (
            prospect.email_address or "",
            email_label(
                prospect.email_address, prospect.email_status, prospect.email_acquisition
            ),
        ),
        "address": (address.replace("\n", " "), label_present(address)),
        "booking_url": (prospect.booking_url or "", label_present(prospect.booking_url)),
    }


# --- results --------------------------------------------------------------


@dataclass
class BriefCompany:
    organization: Organization
    score: float | None
    size: str
    #: Null when the company counts; otherwise why this brief leaves it out.
    excluded_because: str | None = None


@dataclass
class BriefPerson:
    prospect: Prospect
    person: Person | None
    organization: Organization
    fields: dict
    blocker: str


@dataclass
class BriefResults:
    companies: list[BriefCompany] = field(default_factory=list)
    people: list[BriefPerson] = field(default_factory=list)
    #: People found at matching companies but left out, by reason.
    left_out: dict[str, int] = field(default_factory=dict)

    @property
    def counts(self) -> dict[str, int]:
        return {
            "companies_found": len(self.companies),
            "companies_matched": sum(c.excluded_because is None for c in self.companies),
            "buyers_found": len(self.people),
            **tally(p.blocker for p in self.people),
        }


def _company_verdict(
    session: Session, brief: Brief, org: Organization, size: str
) -> tuple[float | None, str | None]:
    if org.status == OrgStatus.ARCHIVED:
        return org.icp_score, "Set aside: outside the area you asked for"
    filters = brief.company_filters or {}
    name = org.canonical_name.lower()
    for word in filters.get("name_excludes") or []:
        if word in name:
            return org.icp_score, f"Name contains “{word}”"

    wanted_size = filters.get("size_band")
    if brief.size_is_hard_gate and wanted_size and size not in ("unknown", wanted_size):
        return org.icp_score, f"Size is {size}, not {wanted_size}"

    if org.icp_evaluated_at is None:
        return None, None  # still being read; not a verdict

    result = score_organization(session, org, scoring_profile(session, brief, org))
    if result.passed:
        return result.score, None
    for gate, verdict in result.reasons.get("gates", {}).items():
        if str(verdict).startswith("failed"):
            return 0.0, {
                "country": "Based outside the brief's country",
                "domain": "No working website could be confirmed",
                "exclusion": "Name matches an excluded kind of company",
                "size": "Larger than the scoring profile allows",
                "domain_exclusion": "Website is on the exclusion list",
            }.get(gate, str(verdict))
    return 0.0, "Does not pass the scoring profile"


def brief_results(session: Session, brief: Brief) -> BriefResults:
    """Everything this brief found, judged by this brief's own settings."""
    out = BriefResults()
    ids = organization_ids(session, brief.id)
    if not ids:
        return out

    wanted_size = (brief.company_filters or {}).get("size_band")
    for org in session.execute(
        select(Organization).where(
            Organization.id.in_(ids), Organization.status != OrgStatus.MERGED
        )
    ).scalars():
        size = size_band(org.employee_count)
        score, excluded = _company_verdict(session, brief, org, size)
        out.companies.append(BriefCompany(org, score, size, excluded))
    # The size band ranks unless the operator made it a rule.
    out.companies.sort(
        key=lambda c: (
            c.excluded_because is not None,
            bool(wanted_size) and c.size != wanted_size,
            -(c.score or 0), c.organization.canonical_name,
        )
    )

    kept = {c.organization.id: i for i, c in enumerate(out.companies)
            if c.excluded_because is None}
    if not kept:
        return out

    blockers = classify_buyers(session)
    reviews = open_reviews(session)
    required = [
        f for f in (brief.wanted_fields or [])
        if (brief.field_strictness or {}).get(f) == FieldStrictness.REJECT_IF_MISSING.value
    ]
    companies = {c.organization.id: c.organization for c in out.companies}

    def leave_out(reason: str) -> None:
        out.left_out[reason] = out.left_out.get(reason, 0) + 1

    for prospect, person in session.execute(
        select(Prospect, Person)
        .join(Person, Person.id == Prospect.person_id)
        .where(
            Prospect.organization_id.in_(kept),
            Prospect.status != ProspectStatus.SUPPRESSED,
            Person.buyer_tier != BuyerTier.NON_BUYER,
        )
    ).all():
        review = reviews.get(prospect.person_id)
        if review is not None and str(review.decision) == "not_fit":
            leave_out("Marked not a fit")
            continue
        if not role_matches(prospect.title, brief.target_roles or []):
            leave_out("Different role")
            continue
        org = companies[prospect.organization_id]
        values = field_values(prospect, person, org)
        if any(not values[f][0] for f in required if f in values):
            leave_out("Missing a required field")
            continue
        blocker = blockers.get(prospect.person_id)
        out.people.append(
            BriefPerson(prospect, person, org, values,
                        blocker.group if blocker else BLOCKERS[1])
        )

    out.people.sort(
        key=lambda p: (
            BLOCKERS.index(p.blocker), kept[p.organization.id],
            -p.prospect.confidence, p.prospect.full_name,
        )
    )
    return out
