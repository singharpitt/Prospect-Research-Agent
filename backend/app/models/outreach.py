"""What the operator did with a contact: calls, emails, templates, searches."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    Str32,
    Str128,
    Str255,
    Str512,
    TimestampMixin,
    uuid_pk,
)

CALL_OUTCOMES = ("no_answer", "call_back", "interested", "not_interested", "wrong_number")


class ContactEvent(Base, TimestampMixin):
    """One call or one email. Undone rows are kept, and count for nothing."""

    __tablename__ = "contact_events"

    id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    #: Kept as text: many listed owners have a name and no person record.
    person_name: Mapped[str | None] = mapped_column(Str255, nullable=True)
    #: call | email
    channel: Mapped[str] = mapped_column(Str32, nullable=False)
    #: One of CALL_OUTCOMES, or "sent" for an email.
    outcome: Mapped[str] = mapped_column(Str32, nullable=False)
    #: The number called or the address written to.
    address: Mapped[str | None] = mapped_column(Str255, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    follow_up_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    #: The exact text that was sent.
    subject: Mapped[str | None] = mapped_column(Str512, nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_contact_events_latest", "organization_id", "channel", "created_at"),
    )


class EmailTemplate(Base, TimestampMixin):
    __tablename__ = "email_templates"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(Str128, nullable=False, unique=True)
    subject: Mapped[str] = mapped_column(Str512, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    #: Held apart from the body so it is never sent to the AI service.
    signature: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")


class WebSearch(Base, TimestampMixin):
    """One paid-for search and its answer, reused instead of asking again."""

    __tablename__ = "web_searches"

    id: Mapped[uuid.UUID] = uuid_pk()
    provider: Mapped[str] = mapped_column(Str32, nullable=False)
    #: Lower-cased query text and country.
    query_key: Mapped[str] = mapped_column(Str512, nullable=False, index=True)
    results: Mapped[list] = mapped_column(JSONB, nullable=False)
    credits: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
