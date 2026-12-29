"""The operator's decisions: keep, research more, not a fit, and undo."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import require_token
from app.core.blockers import classify_buyers, open_reviews, tally
from app.core.contact_diagnostics import ContactGap
from app.db import get_db
from app.jobq import enqueue
from app.logging_setup import get_logger
from app.models.base import BuyerTier, JobStatus
from app.models.ops import Job
from app.models.person import Person
from app.models.prospect import Prospect
from app.models.review import PersonReview, ReviewDecision

log = get_logger(__name__)
router = APIRouter(prefix="/api", tags=["reviews"], dependencies=[Depends(require_token)])

#: Gaps where the company's own site has barely been read. Searching for one
#: person there repeats the same absence; the site has to be read first.
_NEEDS_SITE = {ContactGap.SITE_BARELY_CRAWLED.value, ContactGap.NOT_ATTEMPTED.value}


class ReviewIn(BaseModel):
    decision: ReviewDecision
    note: str | None = Field(default=None, max_length=2000)


class ReviewOut(BaseModel):
    id: uuid.UUID
    person_id: uuid.UUID
    prospect_id: uuid.UUID | None = None
    full_name: str
    decision: str
    note: str | None = None
    created_at: datetime


def _research_key(person_id: uuid.UUID) -> str:
    return f"contact.acquire:person:{person_id}"


def _out(db: Session, review: PersonReview) -> ReviewOut:
    person = db.get(Person, review.person_id)
    return ReviewOut(
        id=review.id, person_id=review.person_id,
        prospect_id=db.scalar(
            select(Prospect.id).where(Prospect.person_id == review.person_id)
        ),
        full_name=person.full_name if person else "",
        decision=str(review.decision), note=review.note, created_at=review.created_at,
    )


def _cancel_pending_research(db: Session, person_id: uuid.UUID) -> None:
    db.execute(
        update(Job)
        .where(
            Job.dedup_key == _research_key(person_id),
            Job.status == JobStatus.PENDING.value,
        )
        .values(status=JobStatus.CANCELLED.value, finished_at=datetime.now(timezone.utc))
    )


@router.get("/blockers")
def blocker_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    """How many buyers can be written to, and what stops the rest.

    People marked "not a fit" are left out of the groups and reported on their
    own, so the four groups plus ``not_fit`` always equal ``found``.
    """
    blockers = classify_buyers(db)
    reviews = {k: str(v.decision) for k, v in open_reviews(db).items() if k in blockers}
    decisions = dict.fromkeys((d.value for d in ReviewDecision), 0)
    for decision in reviews.values():
        decisions[decision] += 1
    active = {k: b for k, b in blockers.items() if reviews.get(k) != "not_fit"}
    return {
        "found": len(blockers),
        "total": len(active),
        "groups": tally(b.group for b in active.values()),
        "undecided": tally(b.group for k, b in active.items() if k not in reviews),
        "decisions": decisions,
    }


@router.post("/people/{person_id}/review", response_model=ReviewOut, status_code=201)
def decide(
    person_id: uuid.UUID, body: ReviewIn, db: Session = Depends(get_db)
) -> ReviewOut:
    # Locked so a double click cannot open two decisions for one person.
    person = db.execute(
        select(Person).where(Person.id == person_id).with_for_update()
    ).scalar_one_or_none()
    if person is None or person.buyer_tier == BuyerTier.NON_BUYER:
        raise HTTPException(404, "person not found")

    now = datetime.now(timezone.utc)
    current = db.scalar(
        select(PersonReview).where(
            PersonReview.person_id == person_id, PersonReview.closed_at.is_(None)
        )
    )
    if current is not None:
        current.closed_at, current.closed_reason = now, "replaced"
        _cancel_pending_research(db, person_id)
        db.flush()

    review = PersonReview(
        person_id=person_id, decision=body.decision, note=body.note,
        replaced_id=current.id if current is not None else None,
    )
    db.add(review)
    db.flush()

    if body.decision == ReviewDecision.RESEARCH:
        blocker = classify_buyers(db).get(person_id)
        if blocker is not None and blocker.gap in _NEEDS_SITE:
            enqueue(
                db, "buyer.discover", {"organization_id": str(person.organization_id)},
                priority=75.0, dedup_key=f"buyer.discover:{person.organization_id}",
            )
        enqueue(
            db, "contact.acquire",
            {"person_id": str(person_id), "review_id": str(review.id)},
            # Someone is waiting for this one, so it goes ahead of the sweep,
            # but after the site read it may depend on.
            priority=70.0, dedup_key=_research_key(person_id),
        )

    db.commit()
    log.info("review.decided", person_id=str(person_id), decision=body.decision.value)
    return _out(db, review)


@router.post("/people/{person_id}/review/undo", response_model=ReviewOut)
def undo_for_person(person_id: uuid.UUID, db: Session = Depends(get_db)) -> ReviewOut:
    return _undo(
        db, select(PersonReview).where(PersonReview.person_id == person_id)
    )


@router.post("/reviews/undo", response_model=ReviewOut)
def undo_last(db: Session = Depends(get_db)) -> ReviewOut:
    """Reverse the most recent decision that still stands."""
    return _undo(db, select(PersonReview))


def _undo(db: Session, stmt) -> ReviewOut:
    review = db.scalar(
        stmt.where(PersonReview.closed_at.is_(None))
        .order_by(PersonReview.created_at.desc(), PersonReview.id)
        .limit(1)
        .with_for_update()
    )
    if review is None:
        raise HTTPException(404, "nothing to undo")
    review.closed_at = datetime.now(timezone.utc)
    review.closed_reason = "undone"
    if review.decision == ReviewDecision.RESEARCH:
        _cancel_pending_research(db, review.person_id)
    db.flush()
    previous = db.get(PersonReview, review.replaced_id) if review.replaced_id else None
    # A replaced research request is not reopened: its job was cancelled, and
    # reopening the row would show a search that nothing is running.
    if previous is not None and previous.decision != ReviewDecision.RESEARCH:
        previous.closed_at = previous.closed_reason = None
    db.commit()
    log.info("review.undone", person_id=str(review.person_id))
    return _out(db, review)
