"""One-off repairs to stored data, each safe to run again.

``merge_duplicate_people`` joins two records of one person at one company.
``repair_false_people`` takes stray page words off a name, and deletes a record
when no name is left. ``shorten_titles`` cuts a title that ran on.
``clear_dead_jobs`` removes jobs that failed for good and that nothing
will retry. ``fix_shared_mailboxes`` settles an address held both by a person
and by their company.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core.buyer import classify_title
from app.core.normalize import normalize_person_name, split_person_name
from app.extraction.people import (
    _MAX_TITLE_WORDS_IN_PROSE, looks_like_person_name, name_in_title,
)
from app.jobq import enqueue
from app.models.base import JobStatus
from app.models.evidence import Evidence
from app.models.ops import Job
from app.models.organization import Organization
from app.models.person import Email, Person, PersonSurface
from app.models.prospect import Prospect
from app.models.review import PersonReview


def merge_duplicate_people(session: Session) -> list[str]:
    groups: dict[tuple, list[Person]] = defaultdict(list)
    for person in session.scalars(
        select(Person).order_by(Person.seniority_rank, Person.confidence.desc(), Person.created_at)
    ):
        groups[(person.organization_id, person.normalized_name)].append(person)

    merged = []
    for people in groups.values():
        keep, *others = people
        for other in others:
            for column in ("linkedin_url", "phone", "booking_url"):
                if not getattr(keep, column):
                    setattr(keep, column, getattr(other, column))
            keep.confidence = max(keep.confidence, other.confidence)
            session.execute(
                update(Email).where(Email.person_id == other.id).values(person_id=keep.id)
            )
            held = set(session.scalars(
                select(PersonSurface.url).where(PersonSurface.person_id == keep.id)))
            for surface in session.scalars(
                select(PersonSurface).where(PersonSurface.person_id == other.id)):
                if surface.url not in held:
                    surface.person_id = keep.id
            has_open = session.scalar(select(PersonReview.id).where(
                PersonReview.person_id == keep.id, PersonReview.closed_at.is_(None)))
            for review in session.scalars(
                select(PersonReview).where(PersonReview.person_id == other.id)):
                if review.closed_at is None and has_open:
                    review.closed_at, review.closed_reason = datetime.now(timezone.utc), "replaced"
                review.person_id = keep.id
            session.flush()
            _move_evidence(session, other, keep)
            session.execute(delete(Prospect).where(Prospect.person_id == other.id))
            session.expire(other)
            session.execute(delete(Person).where(Person.id == other.id))
            merged.append(keep.full_name)
        if others:
            _judge_again(session, keep.organization_id)
    return merged


def _move_evidence(session: Session, other: Person, keep: Person) -> None:
    """Move the facts, leaving out any the kept record already holds."""
    held = {
        (e.attribute, e.source_id, e.value_normalized)
        for e in session.scalars(select(Evidence).where(Evidence.subject_id == keep.id))
    }
    for fact in session.scalars(select(Evidence).where(Evidence.subject_id == other.id)):
        if (fact.attribute, fact.source_id, fact.value_normalized) in held:
            session.delete(fact)
        else:
            fact.subject_id = keep.id
    session.flush()


def _name_inside(text: str) -> str | None:
    """"Features Jane Sampleton" holds a name; "Registered Address" does not."""
    words = text.split()
    for size in range(len(words) - 1, 1, -1):
        for start in range(len(words) - size + 1):
            part = " ".join(words[start:start + size])
            if looks_like_person_name(part):
                return part
    return None


def repair_false_people(session: Session) -> tuple[list[str], list[str]]:
    """Returns what was renamed and what was deleted."""
    wrong = [
        p for p in session.scalars(select(Person))
        if not looks_like_person_name(p.full_name) or name_in_title(p.title_raw)
    ]
    renamed, gone = [], []
    for person in wrong:
        # "Get Directions", titled "Asha Verma (Owner)": the title has the name.
        titled = name_in_title(person.title_raw)
        name = titled[0] if titled else _name_inside(person.full_name)
        taken = name and session.scalar(select(Person.id).where(
            Person.organization_id == person.organization_id,
            Person.normalized_name == normalize_person_name(name)))
        if name and not taken:
            renamed.append(f"{person.full_name} -> {name}")
            person.full_name, person.normalized_name = name, normalize_person_name(name)
            person.first_name, person.last_name = split_person_name(name)
            if titled:
                person.title_raw = titled[1]
        else:
            gone.append(person)
    session.flush()
    for person in gone:
        session.execute(
            update(Email).where(Email.person_id == person.id).values(person_id=None))
        session.execute(delete(Evidence).where(
            Evidence.subject_id == person.id, Evidence.subject_type.in_(["person", "email"])))
        session.execute(delete(Prospect).where(Prospect.person_id == person.id))
        session.execute(delete(Person).where(Person.id == person.id))
    for organization_id in {p.organization_id for p in wrong}:
        _judge_again(session, organization_id)
    return renamed, [p.full_name for p in gone]


def shorten_titles(session: Session) -> list[str]:
    """Keep the first role of a title longer than the data check allows."""
    limit = _MAX_TITLE_WORDS_IN_PROSE + 1
    out = []
    for person in session.scalars(select(Person).where(Person.title_raw.is_not(None))):
        if len(person.title_raw.split()) <= limit:
            continue
        first = person.title_raw.split(" and ")[0].strip()
        if len(first.split()) <= limit and classify_title(first).is_buyer:
            person.title_raw = first
            out.append(f"{person.full_name}: {first}")
            _judge_again(session, person.organization_id)
    return out


def clear_dead_jobs(session: Session) -> int:
    return session.execute(
        delete(Job).where(Job.status == JobStatus.DEAD.value)
    ).rowcount


def fix_shared_mailboxes(session: Session) -> list[str]:
    """One address cannot be both. It is theirs if it carries their name."""
    rows = session.execute(
        select(Email, Person, Organization)
        .join(Person, Person.id == Email.person_id)
        .join(Organization, Organization.id == Person.organization_id)
        .where(Email.address == Organization.contact_email)
    ).all()
    for email, person, org in rows:
        local = email.address.partition("@")[0]
        if any(len(w) >= 4 and w in local for w in person.normalized_name.split()):
            org.contact_email = None
        else:
            email.person_id = None
        _judge_again(session, person.organization_id)
    return [f"{person.full_name} ({org.canonical_name})" for _e, person, org in rows]


def _judge_again(session: Session, organization_id) -> None:
    enqueue(
        session, "prospect.evaluate", {"organization_id": str(organization_id)},
        priority=40.0, dedup_key=f"prospect.evaluate:{organization_id}",
    )
