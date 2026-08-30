"""Buyers, not employees (spec §24).

A ``Person`` row exists only because the title matched a buying-authority
pattern for this organization's size band. The platform deliberately does not
model the general workforce: collecting every employee costs compute and
crawl budget while adding no buying authority.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    Base,
    BuyerTier,
    EmailStatus,
    Str32,
    Str64,
    Str128,
    Str255,
    Str512,
    TimestampMixin,
    VerificationState,
    enum_column,
    uuid_pk,
)


class Person(Base, TimestampMixin):
    __tablename__ = "people"

    id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # --- Name ---
    full_name: Mapped[str] = mapped_column(Str255, nullable=False)
    normalized_name: Mapped[str] = mapped_column(Str255, nullable=False, index=True)
    first_name: Mapped[str | None] = mapped_column(Str128, nullable=True)
    last_name: Mapped[str | None] = mapped_column(Str128, nullable=True)

    # --- Role ---
    title_raw: Mapped[str | None] = mapped_column(Str512, nullable=True)
    title_normalized: Mapped[str | None] = mapped_column(Str255, nullable=True)
    buyer_tier: Mapped[BuyerTier] = enum_column(
        BuyerTier, nullable=False, default=BuyerTier.NON_BUYER, index=True
    )
    # Ranked function: sales | marketing | finance | technology | operations |
    # people | procurement | product | executive | legal | other
    function: Mapped[str | None] = mapped_column(Str32, nullable=True, index=True)
    seniority_rank: Mapped[int] = mapped_column(
        Integer, nullable=False, default=99, server_default="99"
    )
    is_current: Mapped[bool] = mapped_column(nullable=False, default=True)

    # --- Contact (non-email) ---
    linkedin_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone: Mapped[str | None] = mapped_column(Str64, nullable=True)
    #: A scheduling link the person published. A narrower channel than email —
    #: you cannot send a message to it — but they published it precisely to be
    #: contacted, which for many decision makers is the only channel that
    #: exists at all.
    booking_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Quality ---
    confidence: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    verification_state: Mapped[VerificationState] = enum_column(
        VerificationState, nullable=False, default=VerificationState.UNVERIFIED
    )
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    emails: Mapped[list["Email"]] = relationship(
        back_populates="person", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="person_confidence_range"),
        # Same human, same org, same role -> one row. Re-observation updates
        # last_seen_at instead of inserting a duplicate.
        UniqueConstraint(
            "organization_id", "normalized_name", "title_normalized", name="person_identity"
        ),
        Index("ix_people_buyer_lookup", "organization_id", "buyer_tier", "seniority_rank"),
        Index(
            "ix_people_normalized_name_trgm", "normalized_name",
            postgresql_using="gin",
            postgresql_ops={"normalized_name": "gin_trgm_ops"},
        ),
    )


class Email(Base, TimestampMixin):
    """An email address attached to a buyer.

    ``status`` records the strongest conclusion the free validation waterfall
    reached (spec §26). ``ACCEPT_ALL`` is deliberately distinct from
    ``DELIVERABLE``: a catch-all domain accepts everything, so acceptance
    proves nothing about the mailbox.
    """

    __tablename__ = "emails"

    id: Mapped[uuid.UUID] = uuid_pk()
    person_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("people.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    address: Mapped[str] = mapped_column(Str255, nullable=False)
    local_part: Mapped[str] = mapped_column(Str128, nullable=False)
    domain: Mapped[str] = mapped_column(Str255, nullable=False, index=True)

    # How the address was obtained. Kept as its own axis from `status`, which
    # describes only whether it validates: an inferred address that passes
    # every DNS check is still an inference, and collapsing the two is the
    # overclaim that makes bought contact lists worthless.
    # observed | structured | pattern_inferred | provided
    acquisition_method: Mapped[str] = mapped_column(
        Str32, nullable=False, default="observed", server_default="'observed'", index=True
    )
    # Retained for compatibility; mirrors acquisition_method.
    origin: Mapped[str] = mapped_column(Str32, nullable=False, default="observed")
    # e.g. "{first}.{last}" when inferred from a known org pattern
    pattern_used: Mapped[str | None] = mapped_column(Str64, nullable=True)

    status: Mapped[EmailStatus] = enum_column(
        EmailStatus, nullable=False, default=EmailStatus.UNKNOWN, index=True
    )
    syntax_valid: Mapped[bool | None] = mapped_column(nullable=True)
    domain_resolves: Mapped[bool | None] = mapped_column(nullable=True)
    has_mx: Mapped[bool | None] = mapped_column(nullable=True)
    mx_host: Mapped[str | None] = mapped_column(Str255, nullable=True)
    is_role_account: Mapped[bool | None] = mapped_column(nullable=True)
    is_disposable: Mapped[bool | None] = mapped_column(nullable=True)
    is_free_provider: Mapped[bool | None] = mapped_column(nullable=True)

    confidence: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    last_validated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )

    person: Mapped[Person | None] = relationship(back_populates="emails")

    __table_args__ = (
        UniqueConstraint("organization_id", "address", name="email_unique_per_org"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="email_confidence_range"),
    )


class DomainEmailProfile(Base, TimestampMixin):
    """What we have learned about how one domain forms and accepts email.

    Cached per registrable domain so the MX lookup and catch-all determination
    happen once rather than per address (spec §45 -- cache reuse).
    """

    __tablename__ = "domain_email_profiles"

    id: Mapped[uuid.UUID] = uuid_pk()
    domain: Mapped[str] = mapped_column(Str255, nullable=False, unique=True)

    has_mx: Mapped[bool | None] = mapped_column(nullable=True)
    mx_hosts: Mapped[str | None] = mapped_column(Text, nullable=True)
    mx_provider: Mapped[str | None] = mapped_column(Str64, nullable=True)
    is_catch_all: Mapped[bool | None] = mapped_column(nullable=True)
    # Most frequently observed local-part pattern, e.g. "{first}.{last}".
    dominant_pattern: Mapped[str | None] = mapped_column(Str64, nullable=True)
    pattern_sample_size: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    pattern_confidence: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )


class SuppressionEntry(Base, TimestampMixin):
    """Do-not-contact / do-not-store list (spec §40).

    Checked before a prospect is exported. Kept as its own table so a
    suppression survives re-discovery of the same organization or person.
    """

    __tablename__ = "suppression_entries"

    id: Mapped[uuid.UUID] = uuid_pk()
    # domain | email | organization | person
    entry_type: Mapped[str] = mapped_column(Str32, nullable=False)
    value_normalized: Mapped[str] = mapped_column(Str255, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(Str64, nullable=True)

    __table_args__ = (
        UniqueConstraint("entry_type", "value_normalized", name="suppression_unique"),
    )
