"""Who can be called or written to, and what already happened with them.

The unit is a company. Its names come from two places: people read from its
website, and names on a list the operator imported.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.blockers import not_fit_person_ids
from app.models.base import BuyerTier, OrgStatus
from app.models.evidence import Evidence, Source
from app.models.organization import Location, Organization
from app.models.outreach import ContactEvent, EmailTemplate
from app.models.person import Person, SuppressionEntry
from app.models.prospect import Prospect

LISTED_PERSON = "organization.listed_person"
IMPORT_PREFIX = "import:"
USABLE = ("deliverable", "accept_all", "unknown")
VIEWS = ("due", "new", "later", "interested", "done")


def imported_ids():
    """Subquery of companies that came from, or matched, an imported list."""
    return (
        select(Evidence.organization_id)
        .join(Source, Source.id == Evidence.source_id)
        .where(Source.key.startswith(IMPORT_PREFIX), Evidence.organization_id.is_not(None))
    )


@dataclass
class Contact:
    name: str
    role: str | None = None
    phone: str | None = None
    email: str | None = None


@dataclass
class Target:
    organization: Organization
    city: str | None = None
    contacts: list[Contact] = field(default_factory=list)
    #: On a list the operator imported.
    imported: bool = False
    #: Where that list says the entry came from.
    found_in: str | None = None
    events: list[ContactEvent] = field(default_factory=list)
    suppressed: set[str] = field(default_factory=set)

    @property
    def phones(self) -> list[str]:
        return list(dict.fromkeys(
            n for n in [*(c.phone for c in self.contacts), self.organization.phone] if n
        ))

    @property
    def emails(self) -> list[str]:
        """Named people's own addresses first, then the company mailbox."""
        every = [*(c.email for c in self.contacts), self.organization.contact_email]
        return [
            a for a in dict.fromkeys(a.lower() for a in every if a)
            if a not in self.suppressed
        ]

    def latest(self, channel: str) -> ContactEvent | None:
        return next((e for e in self.events if e.channel == channel), None)

    def view(self, channel: str, today: date) -> str:
        """The one tab this company belongs to, so the tabs add up."""
        last = self.latest(channel)
        if last is None:
            return "new"
        if last.outcome in ("not_interested", "wrong_number"):
            return "done"
        if last.follow_up_on is not None and last.follow_up_on <= today:
            return "due"
        if last.outcome == "interested":
            return "interested"
        if last.follow_up_on is not None:
            return "later"
        # An unanswered call without a date would otherwise be forgotten.
        return "done" if channel == "email" else "due"


def load_targets(
    session: Session, organization_id: uuid.UUID | None = None
) -> list[Target]:
    """Every company the operator may contact, in a handful of queries.

    With an id, that one company whatever its state; otherwise companies on the
    do-not-contact list, and rejected ones nobody imported, are left out.
    """
    stmt = select(Organization).where(Organization.status != OrgStatus.MERGED)
    if organization_id is not None:
        stmt = stmt.where(Organization.id == organization_id)
    else:
        stmt = stmt.where(
            Organization.status.in_([OrgStatus.QUALIFIED, OrgStatus.ACTIVE])
            | Organization.id.in_(imported_ids())
        )
    targets = {o.id: Target(o) for o in session.execute(stmt).scalars()}

    def one(statement, column):
        return statement.where(column == organization_id) if organization_id else statement

    for org_id, city in session.execute(
        one(select(Location.organization_id, Location.city), Location.organization_id)
        .order_by(Location.is_primary.desc())
    ):
        if org_id in targets and city and not targets[org_id].city:
            targets[org_id].city = city

    blocked = defaultdict(set)
    for kind, value in session.execute(
        select(SuppressionEntry.entry_type, SuppressionEntry.value_normalized)
    ):
        blocked[kind].add(value)

    rows = session.execute(
        one(
            select(Person, Prospect.email_address, Prospect.email_status,
                   Prospect.email_acquisition)
            .outerjoin(Prospect, Prospect.person_id == Person.id)
            .where(
                Person.buyer_tier != BuyerTier.NON_BUYER,
                Person.id.not_in(not_fit_person_ids()),
            ),
            Person.organization_id,
        ).order_by(Person.seniority_rank, Person.confidence.desc())
    )
    for person, address, status, acquisition in rows:
        target = targets.get(person.organization_id)
        if target is None or person.normalized_name in blocked["person"]:
            continue
        usable = status in USABLE and acquisition != "pattern_inferred"
        target.contacts.append(
            Contact(person.full_name, person.title_raw, person.phone, address if usable else None)
        )

    from app.core.normalize import normalize_person_name

    for evidence in session.execute(
        one(select(Evidence).where(Evidence.attribute == LISTED_PERSON), Evidence.organization_id)
        .order_by(Evidence.first_seen_at, Evidence.id)
    ).scalars():
        target = targets.get(evidence.organization_id)
        name = evidence.value_text or ""
        detail = evidence.value_json or {}
        if target is None:
            continue
        # An owner read off a shop's own page is a fact about it, not a list entry.
        target.imported = target.imported or evidence.collector != "operator.owner"
        target.found_in = target.found_in or detail.get("found_in")
        if not name or normalize_person_name(name) in blocked["person"]:
            continue
        known = {c.name.lower() for c in target.contacts}
        if name.lower() not in known:
            target.contacts.append(Contact(name, detail.get("role"), detail.get("other_phone")))

    for event in session.execute(
        one(select(ContactEvent).where(ContactEvent.undone_at.is_(None)),
            ContactEvent.organization_id)
        .order_by(ContactEvent.created_at.desc())
    ).scalars():
        if event.organization_id in targets:
            targets[event.organization_id].events.append(event)

    out = []
    for target in targets.values():
        org = target.organization
        target.suppressed = blocked["email"]
        off_limits = str(org.id) in blocked["organization"] or (
            org.primary_domain in blocked["domain"]
        )
        if off_limits:
            if organization_id is None:
                continue
            # Shown when asked for by id, with nothing left to dial or write to.
            target.contacts = []
            target.suppressed = {*blocked["email"], (org.contact_email or "").lower()}
        out.append(target)
    return out


def is_off_limits(session: Session, organization: Organization) -> bool:
    values = [str(organization.id)] + (
        [organization.primary_domain] if organization.primary_domain else []
    )
    return session.scalar(
        select(SuppressionEntry.id).where(
            SuppressionEntry.entry_type.in_(["organization", "domain"]),
            SuppressionEntry.value_normalized.in_(values),
        ).limit(1)
    ) is not None


# --- Templates -------------------------------------------------------------

FIELDS = ("name", "company", "product", "city")
#: What reads naturally when a detail is not known.
FALLBACK = {
    "name": "Sir/Madam", "company": "your company", "product": "your products",
    "city": "your city",
}
_FIELD_RE = re.compile(r"\{(\w+)\}")


def unknown_fields(*texts: str) -> list[str]:
    found = {m for text in texts for m in _FIELD_RE.findall(text)}
    return sorted(found - set(FIELDS))


def fill(text: str, values: dict[str, str | None]) -> str:
    return _FIELD_RE.sub(
        lambda m: values.get(m[1]) or FALLBACK.get(m[1], m[0]), text
    )


def missing_fields(template: EmailTemplate, values: dict[str, str | None]) -> list[str]:
    used = set(_FIELD_RE.findall(f"{template.subject}\n{template.body}"))
    return [f for f in FIELDS if f in used and not values.get(f)]


def with_signature(body: str, signature: str) -> str:
    return f"{body.rstrip()}\n\n{signature.strip()}" if signature.strip() else body.rstrip()
