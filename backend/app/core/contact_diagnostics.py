"""Why does this buyer have no usable contact?

Contact acquisition is the platform's bottleneck, and "no contact found" is not
a diagnosis — it is the absence of one. This module classifies *why* each
qualified buyer is unreachable, so effort goes to the failure mode that
actually dominates rather than to whichever strategy is easiest to write.

The classification is deliberately about **what the platform already knows**,
not about what might exist somewhere on the internet. A buyer whose company
publishes a team page with no addresses is a different problem from one whose
company has an address pattern we could apply but have never observed, and
those two call for completely different work.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.base import BuyerTier, EmailStatus, ProspectStatus
from app.models.evidence import Evidence, RawDocument
from app.models.organization import Organization
from app.models.person import DomainEmailProfile, Email, Person
from app.models.prospect import Prospect


class ContactGap(str, Enum):
    """Why a buyer is not reachable. Ordered from most to least tractable."""

    #: An address exists for this person and is usable — no gap.
    RESOLVED = "resolved"
    #: We hold addresses at this domain and know the pattern, but never applied
    #: it to this person. Purely a pipeline gap; no new crawling needed.
    PATTERN_KNOWN_NOT_APPLIED = "pattern_known_not_applied"
    #: Addresses exist at this domain but too few agree to establish a pattern.
    #: One more observed address would unlock everyone at the company.
    PATTERN_UNDETERMINED = "pattern_undetermined"
    #: The company publishes only role mailboxes (info@, hello@). Reaches the
    #: company, never the individual.
    COMPANY_MAILBOX_ONLY = "company_mailbox_only"
    #: Pages were fetched and parsed and contained no address at all.
    NO_ADDRESS_ON_FETCHED_PAGES = "no_address_on_fetched_pages"
    #: The person has a page of their own that was never fetched — an author
    #: page, a profile link on the team card.
    PERSON_PAGE_NOT_FETCHED = "person_page_not_fetched"
    #: The organization's own site was barely crawled, so absence of an address
    #: is not evidence of anything.
    SITE_BARELY_CRAWLED = "site_barely_crawled"
    #: An address exists but failed validation.
    ADDRESS_REJECTED = "address_rejected"
    #: The domain publishes no MX, so no address there can be delivered.
    DOMAIN_ACCEPTS_NO_MAIL = "domain_accepts_no_mail"
    #: Contact acquisition never ran for this organization.
    NOT_ATTEMPTED = "not_attempted"
    #: Every free strategy ran and found nothing. Terminal: the company does
    #: not publish personal contact details, and no amount of re-running
    #: changes that. Distinguishing this from "not tried" is what stops the
    #: pipeline spending budget proving the same absence repeatedly.
    NO_PUBLIC_CONTACT = "no_public_contact"


#: How each gap should be worked. Kept beside the enum so a new gap cannot be
#: added without someone deciding what to do about it.
GAP_REMEDY: dict[ContactGap, str] = {
    ContactGap.RESOLVED: "none",
    ContactGap.PATTERN_KNOWN_NOT_APPLIED: "apply the known pattern (no crawling)",
    ContactGap.PATTERN_UNDETERMINED: "find one more observed address at this domain",
    ContactGap.COMPANY_MAILBOX_ONLY: "look for person-level addresses elsewhere",
    ContactGap.NO_ADDRESS_ON_FETCHED_PAGES: "try additional public sources",
    ContactGap.PERSON_PAGE_NOT_FETCHED: "fetch the person's own page",
    ContactGap.SITE_BARELY_CRAWLED: "crawl more of the company's own site",
    ContactGap.ADDRESS_REJECTED: "investigate the rejection",
    ContactGap.DOMAIN_ACCEPTS_NO_MAIL: "no email is possible; seek another channel",
    ContactGap.NOT_ATTEMPTED: "run contact acquisition",
    ContactGap.NO_PUBLIC_CONTACT: "none — nothing public exists; needs a paid source or a different channel",
}

#: Strategies that must all have run before absence means anything.
EXHAUSTIVE_STRATEGIES = {"stored_pages", "person_page", "personal_site"}

# Below this, absence of an address says more about our crawling than about the
# company.
MIN_PAGES_FOR_ABSENCE_TO_MEAN_ANYTHING = 3


@dataclass
class BuyerDiagnosis:
    person_id: Any
    full_name: str
    title: str | None
    buyer_tier: str
    organization: str
    domain: str | None
    gap: ContactGap
    detail: str
    #: Things the platform holds that a strategy could act on.
    pages_stored: int = 0
    org_addresses: int = 0
    person_addresses: int = 0
    role_addresses: int = 0
    domain_has_mx: bool | None = None
    known_pattern: str | None = None
    pattern_confidence: float = 0.0
    profile_url: str | None = None
    linkedin_url: str | None = None
    #: What the contact search already ran for this person, in order.
    strategies_tried: list[str] = field(default_factory=list)
    requests_spent: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "person_id": str(self.person_id),
            "full_name": self.full_name,
            "title": self.title,
            "buyer_tier": self.buyer_tier,
            "organization": self.organization,
            "domain": self.domain,
            "gap": self.gap.value,
            "remedy": GAP_REMEDY[self.gap],
            "detail": self.detail,
            "pages_stored": self.pages_stored,
            "org_addresses": self.org_addresses,
            "person_addresses": self.person_addresses,
            "role_addresses": self.role_addresses,
            "domain_has_mx": self.domain_has_mx,
            "known_pattern": self.known_pattern,
            "profile_url": self.profile_url,
            "linkedin_url": self.linkedin_url,
        }


class _OrgCache:
    """Memoises the organization-scoped half of a diagnosis.

    Four of the eight queries a diagnosis makes are about the *organization*,
    not the person — its record, its addresses, how many pages are stored, its
    domain's mail profile. Colleagues share all four, so repeating them per
    buyer made the queue endpoint scale with people rather than with companies.
    """

    __slots__ = (
        "session", "_orgs", "_emails", "_pages", "_profiles", "_person_emails",
        "_bulk", "_searches", "_employment",
    )

    def __init__(self, session: Session):
        self.session = session
        self._orgs: dict[Any, Organization | None] = {}
        self._emails: dict[Any, list[Email]] = {}
        self._pages: dict[Any, int] = {}
        self._profiles: dict[str, Any] = {}
        #: Loaded in one query for the whole run; None until then, so a
        #: single-person diagnosis still falls back to a targeted query rather
        #: than reading the whole table.
        self._person_emails: dict[Any, list[Email]] | None = None
        #: True once every table below was read whole. A miss then means "there
        #: is none", not "go and look".
        self._bulk = False
        self._searches: dict[Any, Evidence] = {}
        self._employment: dict[Any, list[Evidence]] = {}

    def preload(self) -> None:
        """Read everything a full-corpus diagnosis needs in a handful of queries.

        The list, home and company screens all need every buyer's blocker at
        once. Asking per person cost two evidence queries each, which is
        seconds of latency on a page that is opened constantly.
        """
        self.preload_person_emails()
        self._orgs = {
            o.id: o for o in self.session.execute(select(Organization)).scalars()
        }
        for email in self.session.execute(select(Email)).scalars():
            self._emails.setdefault(email.organization_id, []).append(email)
        self._pages = dict(
            self.session.execute(
                select(RawDocument.organization_id, func.count(RawDocument.id))
                .where(RawDocument.organization_id.is_not(None))
                .group_by(RawDocument.organization_id)
            ).all()
        )
        self._profiles = {
            p.domain: p
            for p in self.session.execute(select(DomainEmailProfile)).scalars()
        }
        for row in self.session.execute(
            select(Evidence)
            .where(
                Evidence.subject_type == "person",
                Evidence.attribute.in_(["person.contact_search", "person.employment"]),
            )
            .order_by(Evidence.observed_at.asc())
        ).scalars():
            if row.attribute == "person.contact_search":
                self._searches[row.subject_id] = row  # the newest wins
            else:
                self._employment.setdefault(row.subject_id, []).append(row)
        self._bulk = True

    def employment(self, person_id) -> list[Evidence]:
        if self._bulk:
            return self._employment.get(person_id, [])
        return list(
            self.session.execute(
                select(Evidence).where(
                    Evidence.subject_type == "person",
                    Evidence.subject_id == person_id,
                    Evidence.attribute == "person.employment",
                )
            ).scalars()
        )

    def search(self, person_id) -> Evidence | None:
        if self._bulk:
            return self._searches.get(person_id)
        return self.session.execute(
            select(Evidence)
            .where(
                Evidence.subject_type == "person",
                Evidence.subject_id == person_id,
                Evidence.attribute == "person.contact_search",
            )
            .order_by(Evidence.observed_at.desc())
            .limit(1)
        ).scalar_one_or_none()

    def preload_person_emails(self) -> None:
        rows: dict[Any, list[Email]] = {}
        for email in self.session.execute(
            select(Email).where(Email.person_id.is_not(None))
        ).scalars():
            rows.setdefault(email.person_id, []).append(email)
        self._person_emails = rows

    def person_emails(self, person_id) -> list[Email]:
        if self._person_emails is not None:
            return self._person_emails.get(person_id, [])
        return list(
            self.session.execute(
                select(Email).where(Email.person_id == person_id)
            ).scalars()
        )

    def organization(self, organization_id):
        if organization_id not in self._orgs and not self._bulk:
            self._orgs[organization_id] = self.session.get(Organization, organization_id)
        return self._orgs.get(organization_id)

    def emails(self, organization_id) -> list[Email]:
        if self._bulk:
            return self._emails.get(organization_id, [])
        if organization_id not in self._emails:
            self._emails[organization_id] = list(
                self.session.execute(
                    select(Email).where(Email.organization_id == organization_id)
                ).scalars()
            )
        return self._emails[organization_id]

    def pages(self, organization_id) -> int:
        if self._bulk:
            return self._pages.get(organization_id, 0)
        if organization_id not in self._pages:
            self._pages[organization_id] = self.session.execute(
                select(func.count(RawDocument.id)).where(
                    RawDocument.organization_id == organization_id
                )
            ).scalar_one()
        return self._pages[organization_id]

    def profile(self, domain: str | None):
        if not domain:
            return None
        if self._bulk:
            return self._profiles.get(domain)
        if domain not in self._profiles:
            self._profiles[domain] = self.session.execute(
                select(DomainEmailProfile).where(DomainEmailProfile.domain == domain)
            ).scalar_one_or_none()
        return self._profiles[domain]


def diagnose_buyer(
    session: Session, person: Person, *, cache: "_OrgCache | None" = None
) -> BuyerDiagnosis:
    """Classify why one buyer is unreachable."""
    cache = cache or _OrgCache(session)
    organization = cache.organization(person.organization_id)
    domain = organization.primary_domain if organization else None

    person_emails = cache.person_emails(person.id)
    org_emails = cache.emails(person.organization_id)
    role_emails = [e for e in org_emails if e.is_role_account]

    pages = cache.pages(person.organization_id)
    profile = cache.profile(domain)

    # A team card often links to the person's own page; the extractor records
    # it even when nothing has fetched it yet.
    profile_url = None
    for evidence in cache.employment(person.id):
        if evidence.value_json:
            profile_url = evidence.value_json.get("profile_url") or profile_url

    search = cache.search(person.id)
    searched = (search.value_json or {}) if search else {}

    base = dict(
        person_id=person.id,
        full_name=person.full_name,
        title=person.title_raw,
        buyer_tier=str(person.buyer_tier),
        organization=organization.canonical_name if organization else "?",
        domain=domain,
        pages_stored=int(pages),
        org_addresses=len(org_emails),
        person_addresses=len(person_emails),
        role_addresses=len(role_emails),
        domain_has_mx=profile.has_mx if profile else None,
        known_pattern=profile.dominant_pattern if profile else None,
        pattern_confidence=profile.pattern_confidence if profile else 0.0,
        profile_url=profile_url,
        linkedin_url=person.linkedin_url,
        strategies_tried=list(searched.get("strategies_run") or []),
        requests_spent=int(searched.get("requests_spent") or 0),
    )

    usable = [
        e for e in person_emails
        if e.status in (EmailStatus.DELIVERABLE, EmailStatus.ACCEPT_ALL)
    ]
    if usable:
        return BuyerDiagnosis(
            **base, gap=ContactGap.RESOLVED,
            detail=f"{usable[0].address} ({usable[0].status})",
        )

    if person_emails:
        return BuyerDiagnosis(
            **base, gap=ContactGap.ADDRESS_REJECTED,
            detail=f"{person_emails[0].address} is {person_emails[0].status}",
        )

    if pages == 0:
        return BuyerDiagnosis(
            **base, gap=ContactGap.NOT_ATTEMPTED,
            detail="no pages have been fetched for this organization",
        )

    # Did the waterfall actually run to exhaustion for this person?
    exhausted = EXHAUSTIVE_STRATEGIES <= set(searched.get("strategies_run") or [])

    if profile and profile.has_mx is False:
        return BuyerDiagnosis(
            **base, gap=ContactGap.DOMAIN_ACCEPTS_NO_MAIL,
            detail=f"{domain} publishes no MX record",
        )

    # Read the thresholds from the strategy itself rather than restating them.
    # A diagnostic that promises a remedy the strategy will decline to apply is
    # worse than no diagnostic: it sends effort at a gap that is already closed
    # as far as the pipeline is concerned.
    from app.core.contact_strategies import DomainPatternStrategy

    if profile and profile.dominant_pattern:
        strong_enough = (
            profile.pattern_sample_size >= DomainPatternStrategy.MIN_SAMPLES
            and profile.pattern_confidence >= DomainPatternStrategy.MIN_PATTERN_CONFIDENCE
        )
        if strong_enough:
            return BuyerDiagnosis(
                **base, gap=ContactGap.PATTERN_KNOWN_NOT_APPLIED,
                detail=(
                    f"{domain} uses {profile.dominant_pattern} "
                    f"(confidence {profile.pattern_confidence:.2f}, "
                    f"{profile.pattern_sample_size} samples) but no address was "
                    f"generated for this person"
                ),
            )
        return BuyerDiagnosis(
            **base, gap=ContactGap.PATTERN_UNDETERMINED,
            detail=(
                f"{domain} looks like {profile.dominant_pattern} but only "
                f"{profile.pattern_sample_size} observed address(es) support it; "
                f"{DomainPatternStrategy.MIN_SAMPLES} are required before it is "
                f"applied to anyone else"
            ),
        )

    personal_org_addresses = [e for e in org_emails if not e.is_role_account]
    if personal_org_addresses:
        return BuyerDiagnosis(
            **base, gap=ContactGap.PATTERN_UNDETERMINED,
            detail=(
                f"{len(personal_org_addresses)} personal address(es) at {domain}, "
                "too few agreeing to establish a pattern"
            ),
        )

    if role_emails:
        mailboxes = ", ".join(e.address for e in role_emails[:3])
        if exhausted:
            # Both facts are true, but only one answers "would more work help?".
            # A company mailbox does not become a personal contact by trying
            # again, and the search has already been to exhaustion.
            return BuyerDiagnosis(
                **base, gap=ContactGap.NO_PUBLIC_CONTACT,
                detail=(
                    f"every free strategy ran; the company publishes only "
                    f"{mailboxes} and no personal contact for anyone"
                ),
            )
        return BuyerDiagnosis(
            **base, gap=ContactGap.COMPANY_MAILBOX_ONLY,
            detail=f"only role mailboxes: {mailboxes}",
        )

    if profile_url:
        return BuyerDiagnosis(
            **base, gap=ContactGap.PERSON_PAGE_NOT_FETCHED,
            detail=f"a page of their own is linked but was never fetched: {profile_url}",
        )

    if pages < MIN_PAGES_FOR_ABSENCE_TO_MEAN_ANYTHING:
        return BuyerDiagnosis(
            **base, gap=ContactGap.SITE_BARELY_CRAWLED,
            detail=f"only {pages} page(s) stored; absence proves little",
        )

    if exhausted:
        return BuyerDiagnosis(
            **base, gap=ContactGap.NO_PUBLIC_CONTACT,
            detail=(
                f"every free strategy ran against {pages} stored page(s), this "
                f"person's own page and any site it linked; nothing public exists"
            ),
        )

    return BuyerDiagnosis(
        **base, gap=ContactGap.NO_ADDRESS_ON_FETCHED_PAGES,
        detail=f"{pages} pages parsed, no address of any kind found",
    )


def diagnose_all(session: Session, *, only_unreachable: bool = True) -> list[BuyerDiagnosis]:
    """Diagnose every buyer, or only the ones without a usable contact."""
    stmt = select(Person).where(Person.buyer_tier != BuyerTier.NON_BUYER)
    if only_unreachable:
        stmt = stmt.join(
            Prospect, Prospect.person_id == Person.id, isouter=True
        ).where(
            (Prospect.id.is_(None))
            | (Prospect.status != ProspectStatus.ACCEPTED)
        )
    people = session.execute(stmt).scalars().unique().all()
    cache = _OrgCache(session)
    cache.preload()
    return [diagnose_buyer(session, person, cache=cache) for person in people]


def gap_distribution(diagnoses: list[BuyerDiagnosis]) -> list[dict[str, Any]]:
    """Counts per gap, most common first — the thing that decides what to build."""
    counts: dict[ContactGap, int] = {}
    for diagnosis in diagnoses:
        counts[diagnosis.gap] = counts.get(diagnosis.gap, 0) + 1
    return [
        {
            "gap": gap.value,
            "count": count,
            "share": round(count / len(diagnoses), 3) if diagnoses else 0.0,
            "remedy": GAP_REMEDY[gap],
        }
        for gap, count in sorted(counts.items(), key=lambda kv: -kv[1])
    ]
