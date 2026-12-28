"""Writing the do-not-contact list.

The four job handlers that read :class:`SuppressionEntry` (``contacts``,
``emails``, ``prospects`` and acceptance in ``core.prospect``) have always had
no way to *write* one: the table existed, the reads were wired, and nothing in
the application ever inserted a row. A suppression list that can only be read
is not a safeguard, so this module is the missing writer.

Normalisation is the whole correctness question. A suppression only works if
the value stored here is byte-for-byte what the readers compare against, so the
normalisation below is deliberately the *same* function each reader already
applies to the value it checks:

* ``email``        -> ``address.strip().lower()`` (as ``emails._is_suppressed``)
* ``domain``       -> ``registrable_domain(normalize_hostname(...))`` (the form
  ``organization.primary_domain`` is stored in)
* ``organization`` -> the organization's UUID as a string (as ``prospects``)
* ``person``       -> ``normalize_person_name(...)`` (as ``prospects`` compares
  against ``person.normalized_name``)

Getting this wrong is silent: the row inserts, the reader never matches it, and
a person asked not to be contacted stays contactable. Every path therefore runs
through :func:`normalize_suppression_value`, and the tests assert the stored
value equals what the readers look for.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.normalize import (
    normalize_hostname,
    normalize_person_name,
    registrable_domain,
)
from app.logging_setup import get_logger
from app.models.person import SuppressionEntry

log = get_logger(__name__)

#: The entry types the readers understand. Anything else would insert a row no
#: reader ever consults, which is worse than refusing it.
VALID_ENTRY_TYPES = frozenset({"email", "domain", "organization", "person"})


class SuppressionError(ValueError):
    """A suppression could not be written as asked (bad type or empty value)."""


def normalize_suppression_value(entry_type: str, value: str) -> str:
    """Normalise ``value`` into the exact form the readers compare against.

    Raises :class:`SuppressionError` for an unknown ``entry_type`` or a value
    that normalises to nothing, because a blank suppression would match every
    record with an empty field rather than nothing.
    """
    if entry_type not in VALID_ENTRY_TYPES:
        raise SuppressionError(
            f"unknown entry_type {entry_type!r}; expected one of "
            f"{sorted(VALID_ENTRY_TYPES)}"
        )
    if value is None:
        raise SuppressionError("suppression value must not be empty")

    raw = str(value).strip()
    if not raw:
        raise SuppressionError("suppression value must not be empty")

    if entry_type == "email":
        normalized = raw.lower()
    elif entry_type == "domain":
        # Match the stored primary-domain form: a registrable domain, lowercased.
        # Fall back to a plain lowercase only if the host parser rejects it, so
        # an operator who types "example.co.uk" is never silently dropped.
        normalized = registrable_domain(normalize_hostname(raw)) or raw.lower()
    elif entry_type == "organization":
        # The readers compare against ``str(organization.id)``, so the value
        # must be a real UUID string -- an arbitrary label would never match.
        try:
            normalized = str(uuid.UUID(raw))
        except (ValueError, AttributeError) as exc:
            raise SuppressionError(
                f"organization suppression needs the organization's UUID, got {raw!r}"
            ) from exc
    else:  # person
        normalized = normalize_person_name(raw)

    if not normalized:
        raise SuppressionError(
            f"{entry_type} value {value!r} normalised to nothing"
        )
    return normalized


def add_suppression(
    session: Session,
    entry_type: str,
    value: str,
    *,
    reason: str | None = None,
    created_by: str | None = None,
) -> SuppressionEntry:
    """Add a do-not-contact entry, or return the existing one.

    Idempotent: the table's ``(entry_type, value_normalized)`` unique constraint
    means re-adding the same suppression is a no-op that returns the row already
    there, so an operator can run this twice without an error. A later call may
    update ``reason``/``created_by`` if they were previously blank, so nothing
    is lost.
    """
    normalized = normalize_suppression_value(entry_type, value)

    existing = session.execute(
        select(SuppressionEntry).where(
            SuppressionEntry.entry_type == entry_type,
            SuppressionEntry.value_normalized == normalized,
        )
    ).scalar_one_or_none()

    if existing is not None:
        changed = False
        if reason and not existing.reason:
            existing.reason = reason
            changed = True
        if created_by and not existing.created_by:
            existing.created_by = created_by
            changed = True
        if changed:
            session.flush()
        log.info(
            "suppression.exists",
            entry_type=entry_type, value=normalized, updated=changed,
        )
        return existing

    entry = SuppressionEntry(
        entry_type=entry_type,
        value_normalized=normalized,
        reason=reason,
        created_by=created_by,
    )
    session.add(entry)
    session.flush()
    log.info("suppression.added", entry_type=entry_type, value=normalized)
    return entry


def remove_suppression(session: Session, entry_type: str, value: str) -> bool:
    """Remove a suppression. Returns True if a row was deleted."""
    normalized = normalize_suppression_value(entry_type, value)
    existing = session.execute(
        select(SuppressionEntry).where(
            SuppressionEntry.entry_type == entry_type,
            SuppressionEntry.value_normalized == normalized,
        )
    ).scalar_one_or_none()
    if existing is None:
        return False
    session.delete(existing)
    session.flush()
    log.info("suppression.removed", entry_type=entry_type, value=normalized)
    return True


def list_suppressions(
    session: Session, entry_type: str | None = None
) -> Sequence[SuppressionEntry]:
    """Every suppression, newest first, optionally filtered by type."""
    if entry_type is not None and entry_type not in VALID_ENTRY_TYPES:
        raise SuppressionError(
            f"unknown entry_type {entry_type!r}; expected one of "
            f"{sorted(VALID_ENTRY_TYPES)}"
        )
    query = select(SuppressionEntry).order_by(SuppressionEntry.created_at.desc())
    if entry_type is not None:
        query = query.where(SuppressionEntry.entry_type == entry_type)
    return session.execute(query).scalars().all()
