"""Field-level coverage over the prospect corpus.

The platform used to answer one question — "does this buyer have a contact?" —
and that single number hid everything. A buyer with a company mailbox, a
switchboard, a postal address and a full role trail scored the same zero as a
buyer about whom nothing is known.

Coverage answers a different question for every field, and keeps three ideas
apart that are easy to collapse:

* **completeness** — how much do we know about this prospect?
* **contactability** — how directly can we reach *this person*?
* **confidence** — how well supported is each individual field?

A record can be complete and uncontactable, or contactable and thin.
"""

from __future__ import annotations

from dataclasses import dataclass, field as dataclass_field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.base import BuyerTier, Contactability, EmailStatus, ProspectStatus
from app.models.organization import Location, Organization
from app.models.person import Email, Person, PersonSurface
from app.models.prospect import Prospect

#: Beyond this, a prospect's evidence is old enough that a role may have changed.
STALE_AFTER = timedelta(days=180)

#: Fields reported, in the order an operator reads them.
FIELD_ORDER = [
    "person_name", "role_title", "organization", "domain",
    "country", "city", "postal_address",
    "company_size", "industry", "description",
    "person_email", "company_email", "person_phone", "company_phone",
    "booking_link", "personal_site", "professional_url",
    "icp_score", "role_evidence", "confidence", "freshness",
]


@dataclass
class FieldCoverage:
    name: str
    populated: int = 0
    observed: int = 0
    inferred: int = 0
    stale: int = 0
    #: Distinct sources that contributed, summed across prospects.
    source_count: int = 0
    confidence_sum: float = 0.0

    def as_dict(self, total: int) -> dict[str, Any]:
        return {
            "field": self.name,
            "populated": self.populated,
            "missing": total - self.populated,
            "coverage_pct": round(100 * self.populated / total, 1) if total else 0.0,
            "observed": self.observed,
            "inferred": self.inferred,
            "stale": self.stale,
            "source_count": self.source_count,
            "mean_confidence": (
                round(self.confidence_sum / self.populated, 2) if self.populated else 0.0
            ),
        }


@dataclass
class CoverageReport:
    total_buyers: int = 0
    fields: dict[str, FieldCoverage] = dataclass_field(default_factory=dict)
    contactability: dict[str, int] = dataclass_field(default_factory=dict)
    prospect_status: dict[str, int] = dataclass_field(default_factory=dict)
    #: Buyers with a real person, a buyer role, a resolved organization, a
    #: verified domain, evidence, **and at least one working contact route** --
    #: person-level or company-level. The product's unit of output.
    useful_prospects: int = 0

    def track(
        self, name: str, present: bool, *,
        observed: bool = True, stale: bool = False,
        confidence: float = 0.0, sources: int = 0,
    ) -> None:
        entry = self.fields.setdefault(name, FieldCoverage(name))
        if not present:
            return
        entry.populated += 1
        entry.observed += int(observed)
        entry.inferred += int(not observed)
        entry.stale += int(stale)
        entry.source_count += sources
        entry.confidence_sum += confidence

    def as_dict(self) -> dict[str, Any]:
        total = self.total_buyers
        ordered = [
            self.fields[name].as_dict(total)
            for name in FIELD_ORDER
            if name in self.fields
        ]
        direct = self.contactability.get("person_email", 0) + self.contactability.get(
            "person_contact", 0
        )
        company = self.contactability.get("company_only", 0)
        return {
            "total_buyers": total,
            "fields": ordered,
            "contactability": self.contactability,
            "prospect_status": self.prospect_status,
            # The headline the old presentation could not express: a buyer
            # reachable only through their employer's mailbox is a usable
            # record, not a failure. Reported beside the direct count, never
            # merged into it.
            "useful_prospects": self.useful_prospects,
            "useful_prospect_pct": _pct(self.useful_prospects, total),
            "direct_contact_prospects": direct,
            "company_contact_prospects": company,
            "no_contact_prospects": self.contactability.get("none", 0),
            # The three headline splits the directive asks never to be collapsed.
            "direct_person_contact_pct": _pct(
                self.contactability.get("person_email", 0)
                + self.contactability.get("person_contact", 0),
                total,
            ),
            "company_contact_only_pct": _pct(
                self.contactability.get("company_only", 0), total
            ),
            "no_contact_pct": _pct(self.contactability.get("none", 0), total),
        }


def _pct(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


def compute_coverage(session: Session) -> CoverageReport:
    """Field coverage across every buyer. Reads only; spends nothing."""
    now = datetime.now(timezone.utc)
    report = CoverageReport()

    buyers = session.execute(
        select(Person).where(Person.buyer_tier != BuyerTier.NON_BUYER)
    ).scalars().all()
    report.total_buyers = len(buyers)
    if not buyers:
        return report

    organizations = {
        o.id: o for o in session.execute(select(Organization)).scalars()
    }
    locations: dict[Any, Location] = {}
    for location in session.execute(select(Location)).scalars():
        locations.setdefault(location.organization_id, location)

    emails: dict[Any, list[Email]] = {}
    for email in session.execute(select(Email)).scalars():
        if email.person_id:
            emails.setdefault(email.person_id, []).append(email)

    surfaces: dict[Any, list[PersonSurface]] = {}
    for surface in session.execute(select(PersonSurface)).scalars():
        surfaces.setdefault(surface.person_id, []).append(surface)

    prospects = {
        p.person_id: p for p in session.execute(select(Prospect)).scalars()
    }

    for person in buyers:
        organization = organizations.get(person.organization_id)
        provenance = (organization.attribute_provenance or {}) if organization else {}
        location = locations.get(person.organization_id)
        mine = emails.get(person.id, [])
        my_surfaces = surfaces.get(person.id, [])
        prospect = prospects.get(person.id)

        stale = bool(
            person.last_seen_at
            and (now - _aware(person.last_seen_at)) > STALE_AFTER
        )

        report.track("person_name", bool(person.full_name), confidence=person.confidence or 0)
        report.track("role_title", bool(person.title_raw), stale=stale,
                     confidence=person.confidence or 0)
        report.track("organization", bool(organization and organization.canonical_name))
        report.track("domain", bool(organization and organization.primary_domain))

        country = provenance.get("country_code") or {}
        report.track(
            "country", bool(organization and organization.country_code),
            observed=country.get("state") != "inferred",
            confidence=float(country.get("confidence") or 0.5),
            sources=1 if country else 0,
        )
        city = provenance.get("city") or {}
        report.track(
            "city", bool(location and location.city),
            observed=city.get("state") != "inferred",
            confidence=float(city.get("confidence") or 0.5),
        )
        report.track(
            "postal_address",
            bool((location and location.address_raw) or (organization and organization.headquarters_address)),
        )
        report.track("company_size", bool(organization and (organization.employee_count or organization.employee_range)))
        report.track("industry", bool(organization and organization.industry))
        report.track("description", bool(organization and organization.description))

        # Person and company contacts counted apart, always.
        person_emails = [e for e in mine if not e.is_role_account]
        report.track(
            "person_email", bool(person_emails),
            observed=bool(person_emails) and person_emails[0].acquisition_method == "observed",
            confidence=person_emails[0].confidence if person_emails else 0.0,
        )
        report.track("company_email", bool(organization and organization.contact_email))
        report.track("person_phone", bool(person.phone))
        report.track("company_phone", bool(organization and organization.phone))
        report.track("booking_link", bool(person.booking_url))

        personal = [s for s in my_surfaces if s.kind == "personal_site"]
        professional = [s for s in my_surfaces if s.kind != "personal_site"]
        report.track("personal_site", bool(personal),
                     observed=bool(personal) and personal[0].state == "observed",
                     confidence=personal[0].confidence if personal else 0.0)
        report.track("professional_url", bool(professional),
                     observed=bool(professional) and professional[0].state == "observed",
                     confidence=professional[0].confidence if professional else 0.0)

        report.track("icp_score", bool(organization and organization.icp_score is not None),
                     confidence=(organization.icp_score or 0) / 100 if organization else 0)
        report.track("role_evidence", bool(person.title_normalized))
        report.track("confidence", bool(person.confidence), confidence=person.confidence or 0)
        report.track("freshness", bool(person.last_seen_at), stale=stale)

        state = str(prospect.contactability) if prospect else str(Contactability.NONE)
        report.contactability[state] = report.contactability.get(state, 0) + 1
        status = str(prospect.status) if prospect else str(ProspectStatus.PENDING)
        report.prospect_status[status] = report.prospect_status.get(status, 0) + 1

        # A usable record: the identity core, plus some way to reach them. The
        # route may be the company's -- that is the point, and it is why this is
        # counted separately from `accepted` rather than folded into it.
        reachable = state != str(Contactability.NONE)
        identified = bool(
            person.full_name
            and person.title_normalized
            and organization is not None
            and organization.primary_domain
        )
        # The label on this number promises evidence and a surviving record, so
        # the count has to check both. Without them a rejected, zero-evidence
        # row with a company mailbox incremented the headline the dashboard
        # calls "the product's unit of output".
        evidenced = bool(prospect and prospect.evidence_count)
        not_rejected = not prospect or str(prospect.status) != str(ProspectStatus.REJECTED)
        if reachable and identified and evidenced and not_rejected:
            report.useful_prospects += 1

    return report


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
