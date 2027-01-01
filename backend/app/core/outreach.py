"""Who can be called or written to, and what already happened with them.

The unit is a company. Its names come from two places: people read from its
website, and names on a list the operator imported.
"""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

import phonenumbers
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
BRIEF_PREFIX = "brief:"
#: New companies offered in one day, so a day's list can be finished.
NEW_PER_DAY = 20
_LIMITED = re.compile(r"\b(?:ltd|limited|llp|plc|pvt)\b", re.IGNORECASE)
CHANNELS = ("call", "email", "whatsapp")
#: Owners read off a company's own page, as opposed to names on a list.
OWNER_COLLECTORS = ("operator.owner", "site.owner")
#: Where even a company must generally agree before a first marketing email.
ASK_FIRST = ("DE", "AT", "CH", "IT", "ES", "PL", "DK")
#: Mobile numbers in India, Britain and Germany; other countries are looked up.
_MOBILE = re.compile(r"\+(?:91[6-9]\d{9}|447\d{9}|491[567]\d{8,9})")
VIEWS = ("due", "new", "later", "interested", "done")


def is_mobile(number: str) -> bool:
    """May be on WhatsApp. ``number`` is digits with a leading "+"; a landline is not."""
    if number.startswith(("+91", "+44", "+49")):
        return bool(_MOBILE.fullmatch(number))
    try:
        parsed = phonenumbers.parse(number, None)
    except phonenumbers.NumberParseException:
        return False
    kind = phonenumbers.number_type(parsed)
    # In +1 the two cannot be told apart, so the answer says nothing.
    return kind == phonenumbers.PhoneNumberType.MOBILE or (
        kind == phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE and parsed.country_code != 1)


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
    #: Briefs that found this company.
    briefs: set[uuid.UUID] = field(default_factory=set)
    #: Where that list says the entry came from.
    found_in: str | None = None
    events: list[ContactEvent] = field(default_factory=list)
    suppressed: set[str] = field(default_factory=set)

    @property
    def limited(self) -> bool:
        """Its name or its pages show a limited company. False means not shown."""
        org = self.organization
        return bool(_LIMITED.search(f"{org.legal_form or ''} {org.canonical_name}"))

    @property
    def check_first(self) -> bool:
        """In the UK a sole trader must agree before a first email; elsewhere, see ASK_FIRST."""
        country = self.organization.country_code
        return country in ASK_FIRST or (country == "GB" and not self.limited)

    @property
    def best_channel(self) -> str:
        email_first = self.organization.country_code != "IN" and not self.check_first
        if self.emails and (email_first or not self.phones):
            return "email"
        return "call"

    @property
    def phones(self) -> list[str]:
        return list(dict.fromkeys(
            n for n in [*(c.phone for c in self.contacts), self.organization.phone] if n
        ))

    @property
    def mobiles(self) -> list[str]:
        digits = [re.sub(r"[^\d+]", "", p) for p in self.phones]
        return [d for d in dict.fromkeys(digits) if is_mobile(d)]

    def unanswered(self, channel: str) -> int:
        """Messages sent in a row with nothing back."""
        count = 0
        for event in self.events:
            if event.channel == channel:
                if event.outcome != "sent":
                    break
                count += 1
        return count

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
        if self.events and self.events[0].outcome == "not_interested":
            return "done"  # A no on the phone is a no to email too.
        last = self.latest(channel)
        if last is None:
            return "new"
        if last.outcome in ("not_interested", "wrong_number", "bounced"):
            return "done"
        if last.follow_up_on is not None and last.follow_up_on <= today:
            return "due"
        if last.outcome == "interested":
            return "interested"
        if last.follow_up_on is not None:
            return "later"
        if last.outcome == "replied":
            return "due"  # They wrote back and wait for an answer.
        # An unanswered call without a date would otherwise be forgotten.
        return "due" if channel == "call" else "done"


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

    for org_id, key in session.execute(
        one(
            select(Evidence.organization_id, Source.key)
            .join(Source, Source.id == Evidence.source_id)
            .where(Source.key.startswith(BRIEF_PREFIX), Evidence.organization_id.is_not(None))
            .distinct(),
            Evidence.organization_id,
        )
    ):
        if org_id in targets:
            targets[org_id].briefs.add(uuid.UUID(key.removeprefix(BRIEF_PREFIX)))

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
        target.imported = target.imported or evidence.collector not in OWNER_COLLECTORS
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


# --- One day's work ----------------------------------------------------------


def days_list(
    targets: list[Target], today: date, since: datetime
) -> tuple[list[tuple[Target, str]], list[tuple[Target, str]], int]:
    """Follow-ups that are due, the best new companies, and how many were begun.

    ``since`` is when the operator's day started. Companies begun since then
    use up the day's share, so the list runs out instead of refilling.
    """
    due = []
    for t in targets:
        late = [
            (t.latest(c).follow_up_on or date.min, c) for c in CHANNELS
            if t.latest(c) and t.view(c, today) == "due"
        ]
        if late:
            due.append((min(late), t))
    due.sort(key=lambda d: (d[0], d[1].organization.canonical_name.lower()))

    begun = sum(bool(t.events) and t.events[-1].created_at >= since for t in targets)
    fresh = [t for t in targets if not t.events and (t.phones or t.emails)]
    fresh.sort(key=lambda t: (
        not t.contacts, t.best_channel == "email" and t.check_first,
        not (t.phones and t.emails), not t.imported,
        -(t.organization.icp_score or 0), t.organization.canonical_name.lower(),
    ))
    return (
        [(t, channel) for (_, channel), t in due],
        [(t, t.best_channel) for t in fresh[:max(0, NEW_PER_DAY - begun)]],
        begun,
    )


# --- Results -------------------------------------------------------------------

#: Somebody was reached and said something.
ANSWERS = ("call_back", "interested", "not_interested", "replied")


@dataclass
class Tally:
    contacted: int = 0
    answered: int = 0
    interested: int = 0
    won: int = 0


def results(targets: list[Target], won: set[uuid.UUID]) -> dict[str, dict[str, Tally]]:
    """What came of it, by list, city, channel and template.

    Each company counts once in a row. An answer to an email is credited to the
    last template sent before it.
    """
    out: dict[str, dict[str, Tally]] = {
        k: defaultdict(Tally) for k in ("total", "list", "city", "channel", "template")
    }

    def count(group: str, name: str, outcomes: set[str], is_won: bool) -> None:
        row = out[group][name]
        row.contacted += 1
        row.answered += bool(outcomes & set(ANSWERS))
        row.interested += "interested" in outcomes
        row.won += is_won

    for t in targets:
        if not t.events:
            continue
        is_won = t.organization.id in won
        every = {e.outcome for e in t.events}
        count("total", "", every, is_won)
        for name in [str(b) for b in t.briefs] or ["imported" if t.imported else "other"]:
            count("list", name, every, is_won)
        count("city", t.city or "", every, is_won)
        for channel in CHANNELS:
            used = {e.outcome for e in t.events if e.channel == channel}
            if used:
                count("channel", channel, used, is_won)
        sent: dict[str, set[str]] = {}
        last = None
        for event in reversed(t.events):
            if event.channel == "call":
                continue
            if event.outcome == "sent":
                last = event.template_name or ""
                sent.setdefault(last, set())
            elif last is not None:
                sent[last].add(event.outcome)
        for name, outcomes in sent.items():
            count("template", name, outcomes, is_won and name == last)
    return out


# --- Templates -------------------------------------------------------------

FIELDS = ("name", "company", "product", "city", "finding")
#: What reads naturally when a detail is not known.
FALLBACK = {
    "name": "Sir/Madam", "company": "your company", "product": "your products",
    "city": "your city", "finding": "",
}
_FIELD_RE = re.compile(r"\{(\w+)\}")


def unknown_fields(*texts: str) -> list[str]:
    found = {m for text in texts for m in _FIELD_RE.findall(text)}
    return sorted(found - set(FIELDS))


def fill(text: str, values: dict[str, str | None]) -> str:
    filled = _FIELD_RE.sub(
        lambda m: values.get(m[1]) or FALLBACK.get(m[1], m[0]), text
    )
    # An empty field on its own line must not leave a hole.
    return re.sub(r"\n{3,}", "\n\n", filled)


def place_finding(body: str, finding: str | None) -> str:
    """Put a website problem where the template wants it, else after the greeting."""
    if not finding or "{finding}" in body:
        return body.replace("{finding}", finding or "")
    greeting, gap, rest = body.partition("\n\n")
    return f"{greeting}\n\n{finding}\n\n{rest}" if gap else f"{body}\n\n{finding}"


def missing_fields(template: EmailTemplate, values: dict[str, str | None]) -> list[str]:
    used = set(_FIELD_RE.findall(f"{template.subject}\n{template.body}"))
    return [f for f in FIELDS if f in used and not values.get(f)]


def with_signature(body: str, signature: str) -> str:
    return f"{body.rstrip()}\n\n{signature.strip()}" if signature.strip() else body.rstrip()
