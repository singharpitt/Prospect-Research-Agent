"""The one question an operator asks about a buyer: can I write to them?

``contact_diagnostics`` answers it in eleven precise ways, which is right for
deciding what to build and wrong for deciding what to do next. This module
folds those into four groups, each of which calls for a different action, and
says why in a sentence a person can read.

The four groups partition every buyer. Each belongs to exactly one, so the
numbers on the home screen always add up to the number of people found.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.contact_diagnostics import BuyerDiagnosis, ContactGap, diagnose_all
from app.models.base import BuyerTier, OrgStatus, ProspectStatus
from app.models.organization import Organization
from app.models.person import Person
from app.models.prospect import Prospect
from app.models.review import PersonReview, ReviewDecision

READY = "ready"
MORE_WORK = "more_work"
NOTHING_PUBLISHED = "nothing_published"
NO_EMAIL = "no_email"

#: Display order: from most to least actionable.
BLOCKERS = (READY, MORE_WORK, NOTHING_PUBLISHED, NO_EMAIL)

_GROUP_OF_GAP = {
    ContactGap.NO_PUBLIC_CONTACT: NOTHING_PUBLISHED,
    ContactGap.DOMAIN_ACCEPTS_NO_MAIL: NO_EMAIL,
}

_NEXT_STEP = {
    ContactGap.RESOLVED: "Look for a second public page that confirms this person",
    ContactGap.PATTERN_KNOWN_NOT_APPLIED: "Research again to build their address",
    ContactGap.PATTERN_UNDETERMINED: "Find one more address at this company",
    ContactGap.COMPANY_MAILBOX_ONLY: "Research again to look beyond the shared mailbox",
    ContactGap.NO_ADDRESS_ON_FETCHED_PAGES: "Research again on other public pages",
    ContactGap.PERSON_PAGE_NOT_FETCHED: "Research again to read their own page",
    ContactGap.SITE_BARELY_CRAWLED: "Research again to read more of the website",
    ContactGap.ADDRESS_REJECTED: "Research again for a different address",
    ContactGap.DOMAIN_ACCEPTS_NO_MAIL: "Use phone, LinkedIn or the post",
    ContactGap.NOT_ATTEMPTED: "Research to read the company website",
    ContactGap.NO_PUBLIC_CONTACT: "Write to the company mailbox, or use another channel",
}


@dataclass
class Blocker:
    group: str
    why: str
    next_step: str
    gap: str | None = None
    tried: list[str] = field(default_factory=list)
    organization_id: uuid.UUID | None = None


def _pages(count: int) -> str:
    return "1 page" if count == 1 else f"{count} pages"


def _why(d: BuyerDiagnosis, unmet: str | None) -> str:
    where = d.domain or "this company"
    match d.gap:
        case ContactGap.RESOLVED:
            return (
                "We have a working address, but the record is not proven yet"
                + (f": {unmet}" if unmet else "")
            )
        case ContactGap.PATTERN_KNOWN_NOT_APPLIED:
            return f"We know how addresses at {where} are written, but have not built this one"
        case ContactGap.PATTERN_UNDETERMINED:
            return f"We hold too few addresses at {where} to know how they are written"
        case ContactGap.COMPANY_MAILBOX_ONLY:
            return "We found only a shared company mailbox so far"
        case ContactGap.NO_ADDRESS_ON_FETCHED_PAGES:
            return f"We read {_pages(d.pages_stored)} and found no address"
        case ContactGap.PERSON_PAGE_NOT_FETCHED:
            return "They have a page of their own that we have not read"
        case ContactGap.SITE_BARELY_CRAWLED:
            return f"We have read only {_pages(d.pages_stored)} of this website"
        case ContactGap.ADDRESS_REJECTED:
            return "We found an address, but it failed our checks"
        case ContactGap.DOMAIN_ACCEPTS_NO_MAIL:
            return f"{where} is not set up to receive email"
        case ContactGap.NOT_ATTEMPTED:
            return "We have not read this company's website yet"
        case _:
            return (
                f"We tried every free method on {_pages(d.pages_stored)}. "
                "The company publishes no personal address"
            )


def _unmet_criterion(reasons: dict | None) -> str | None:
    """The first acceptance rule this person fails, in the scorer's words."""
    reasons = reasons or {}
    criteria = reasons.get("criteria") or {}
    for name in reasons.get("blocking_failures") or []:
        detail = (criteria.get(name) or {}).get("detail")
        if detail:
            return str(detail)
    return None


def classify_buyers(session: Session) -> dict[uuid.UUID, Blocker]:
    """Every buyer's blocker, keyed by person id. Suppressed people are absent.

    Computed rather than stored: it depends on the person, their colleagues'
    addresses, the domain's mail setup and the crawl, and a stored copy would
    be stale whenever any one of those moved.
    """
    prospects = {
        row.person_id: row
        for row in session.execute(
            select(
                Prospect.person_id, Prospect.status, Prospect.organization_id,
                Prospect.acceptance_reasons,
            )
        )
    }
    organization_of = dict(
        session.execute(
            select(Person.id, Person.organization_id)
            .join(Organization, Organization.id == Person.organization_id)
            .where(
                Person.buyer_tier != BuyerTier.NON_BUYER,
                # The operator set these companies aside.
                Organization.status != OrgStatus.ARCHIVED,
            )
        ).all()
    )

    out: dict[uuid.UUID, Blocker] = {}
    for person_id, organization_id in organization_of.items():
        prospect = prospects.get(person_id)
        if prospect is not None and prospect.status == ProspectStatus.ACCEPTED:
            out[person_id] = Blocker(
                READY, "We have a checked way to reach this person",
                "Write to them", organization_id=organization_id,
            )

    for diagnosis in diagnose_all(session):
        if diagnosis.person_id not in organization_of:
            continue
        prospect = prospects.get(diagnosis.person_id)
        if prospect is not None and prospect.status == ProspectStatus.SUPPRESSED:
            continue
        unmet = _unmet_criterion(prospect.acceptance_reasons) if prospect else None
        out[diagnosis.person_id] = Blocker(
            _GROUP_OF_GAP.get(diagnosis.gap, MORE_WORK),
            _why(diagnosis, unmet), _NEXT_STEP[diagnosis.gap],
            gap=diagnosis.gap.value, tried=diagnosis.strategies_tried,
            organization_id=organization_of.get(diagnosis.person_id),
        )
    return out


def open_reviews(session: Session) -> dict[uuid.UUID, PersonReview]:
    """The operator's standing decision per person."""
    return {
        r.person_id: r
        for r in session.execute(
            select(PersonReview).where(PersonReview.closed_at.is_(None))
        ).scalars()
    }


def not_fit_person_ids():
    """Subquery of people the operator ruled out, for lists and exports."""
    return select(PersonReview.person_id).where(
        PersonReview.closed_at.is_(None),
        PersonReview.decision == ReviewDecision.NOT_FIT,
    )


def tally(groups) -> dict[str, int]:
    """Counts for every group, zeroes included, so a screen never has a hole."""
    counts = dict.fromkeys(BLOCKERS, 0)
    for group in groups:
        counts[group] += 1
    return counts
