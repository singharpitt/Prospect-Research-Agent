"""The operator's own judgement about a person.

Everything else in the schema is something the platform observed or computed.
This is the one thing it cannot: whether a human, having looked, wants to
pursue this person. It lives in its own table rather than on ``prospects``
because a prospect row is rewritten by every evaluation, and a decision must
survive that.

Not a do-not-contact list. "Not a fit" means *I* do not want this person; a
suppression means *they* must not be contacted. The two have different legal
weight and are kept apart on purpose.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    Str32,
    StrEnum,
    TimestampMixin,
    enum_column,
    uuid_pk,
)


class ReviewDecision(StrEnum):
    KEEP = "keep"          # worth pursuing
    RESEARCH = "research"  # look again for a way to reach them
    NOT_FIT = "not_fit"    # hide from lists and exports


class PersonReview(Base, TimestampMixin):
    """One decision. The open row, if any, is the one in force."""

    __tablename__ = "person_reviews"

    id: Mapped[uuid.UUID] = uuid_pk()
    person_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("people.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    decision: Mapped[ReviewDecision] = enum_column(ReviewDecision, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Null while the decision stands. Closed rows are history, never deleted,
    #: so undo cannot lose what was decided.
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: undone | replaced | researched
    closed_reason: Mapped[str | None] = mapped_column(Str32, nullable=True)

    #: The decision this one took over from, so undo can put it back.
    replaced_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("person_reviews.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        Index(
            "uq_person_reviews_open", "person_id", unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
    )
