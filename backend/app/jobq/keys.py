"""Canonical deduplication keys.

A dedup key is an identity claim: "this unit of work is already queued". Two
producers that mean the same work and spell it differently do not deduplicate,
and the queue happily runs both.

That is not hypothetical. Three call sites enqueued `prospect.evaluate` for the
same organization under `prospect.evaluate:{org}`,
`prospect.evaluate:after-contact:{org}` and `prospect.evaluate:after-email:{org}`.
Dedup applied within each producer and never between them, so buyer discovery,
contact acquisition and email inference finishing near each other produced three
concurrent evaluations of the same people — racing a unique constraint that then
had to catch what the keys should have prevented.

Keys live here so a new producer has one obvious place to look, and so the
identity cannot drift by being retyped.
"""

from __future__ import annotations

from typing import Any


def evaluate_organization(organization_id: Any) -> str:
    """Evaluate every buyer at one organization.

    Deliberately not qualified by *why* it was requested. "Re-evaluate this
    organization's buyers because contacts changed" and "…because emails
    changed" are the same work, and the trigger is not part of the identity.
    """
    return f"prospect.evaluate:org:{organization_id}"


def evaluate_person(person_id: Any) -> str:
    """Evaluate one person."""
    return f"prospect.evaluate:person:{person_id}"


def infer_emails(organization_id: Any) -> str:
    return f"email.infer:org:{organization_id}"


def acquire_contact(person_id: Any) -> str:
    return f"contact.acquire:person:{person_id}"


def discover_buyers(organization_id: Any) -> str:
    return f"buyer.discover:org:{organization_id}"
