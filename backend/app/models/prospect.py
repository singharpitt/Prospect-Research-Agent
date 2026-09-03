"""The prospect — the platform's actual output unit.

Everything upstream exists to produce rows in this table. An organization is
context; a person is the thing a salesperson can act on. Until this record
exists, with a contact path and evidence behind it, the pipeline has produced
an input, not an output.

The row deliberately duplicates a little denormalised data (organization name,
domain, title, email) so the prospect table can be listed and exported without
a five-way join on the hot path. The authoritative values remain on the parent
entities; these are a materialised view of the accepted state.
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
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    Contactability,
    Base,
    BuyerTier,
    ProspectStatus,
    Str32,
    Str64,
    Str128,
    Str255,
    Str512,
    TimestampMixin,
    enum_column,
    uuid_pk,
)


class Prospect(Base, TimestampMixin):
    __tablename__ = "prospects"

    id: Mapped[uuid.UUID] = uuid_pk()

    #: By what means this person can be reached. Separate from ``status``:
    #: the status says whether the record is shippable, this says how they are
    #: reachable, and keeping them apart is what stops a switchboard number
    #: reading as a direct line.
    contactability: Mapped[str] = enum_column(
        Contactability,
        default=Contactability.NONE,
        # A server default is required, not cosmetic: without one this column
        # cannot be added NOT NULL to a table that already has rows, and the
        # migration fails on any database with data in it.
        server_default="'none'",
        index=True,
    )

    # --- The three things a prospect is made of ---
    person_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("people.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    #: The contact path this prospect ships with. Null means the person
    #: qualifies but cannot be reached, which is a distinct outcome from being
    #: rejected — it is a gap enrichment can close.
    email_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("emails.id", ondelete="SET NULL"), nullable=True
    )

    # --- Acceptance ---
    status: Mapped[ProspectStatus] = enum_column(
        ProspectStatus, nullable=False, default=ProspectStatus.PENDING, index=True
    )
    #: Every criterion and its verdict. This is what lets the UI answer "why is
    #: this not accepted?" without re-deriving the decision.
    acceptance_reasons: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # --- Confidence, kept as separate axes ---
    # One blended number cannot distinguish "we are unsure this person works
    # here" from "we are unsure this address reaches them", and those call for
    # completely different follow-up work.
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, index=True)
    organization_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    identity_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    role_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    contact_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    #: How well this buyer fits the ICP's target functions — a relevant Tier-3
    #: is worth more than an irrelevant Tier-2.
    buyer_relevance: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    # --- Denormalised for listing and export ---
    full_name: Mapped[str] = mapped_column(Str255, nullable=False)
    title: Mapped[str | None] = mapped_column(Str512, nullable=True)
    buyer_tier: Mapped[BuyerTier] = enum_column(
        BuyerTier, nullable=False, default=BuyerTier.NON_BUYER, index=True
    )
    function: Mapped[str | None] = mapped_column(Str32, nullable=True, index=True)
    company_name: Mapped[str] = mapped_column(Str512, nullable=False)
    domain: Mapped[str | None] = mapped_column(Str255, nullable=True, index=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True, index=True)
    city: Mapped[str | None] = mapped_column(Str128, nullable=True)
    industry: Mapped[str | None] = mapped_column(Str128, nullable=True)
    #: The organization's own contact points, denormalised beside the person's
    #: so the table can show both without ever merging them. A reader has to be
    #: able to see at a glance which of the two they are looking at.
    company_email: Mapped[str | None] = mapped_column(Str255, nullable=True)
    company_phone: Mapped[str | None] = mapped_column(Str64, nullable=True)
    #: Public surfaces belonging to the person.
    professional_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    personal_site: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_address: Mapped[str | None] = mapped_column(Str255, nullable=True)
    email_status: Mapped[str | None] = mapped_column(Str32, nullable=True, index=True)
    email_acquisition: Mapped[str | None] = mapped_column(Str32, nullable=True)
    phone: Mapped[str | None] = mapped_column(Str64, nullable=True)
    booking_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    icp_score: Mapped[float | None] = mapped_column(Float, nullable=True, index=True)
    size_band: Mapped[str | None] = mapped_column(Str32, nullable=True, index=True)

    # --- Provenance and freshness ---
    #: Which discovery source ultimately produced this prospect. Source ranking
    #: is by accepted prospects, not by raw records, so this has to be recorded
    #: on the prospect itself.
    origin_source_key: Mapped[str | None] = mapped_column(Str64, nullable=True, index=True)
    evidence_count: Mapped[int] = mapped_column(nullable=False, default=0)
    first_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_evaluated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refresh_due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    person = relationship("Person")
    organization = relationship("Organization")

    __table_args__ = (
        # One prospect per person. A Person is already scoped to one
        # organization, so this is the natural identity.
        UniqueConstraint("person_id", name="prospect_per_person"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="prospect_confidence_range"),
        CheckConstraint(
            "buyer_relevance >= 0 AND buyer_relevance <= 1", name="prospect_relevance_range"
        ),
        # An accepted prospect must be reachable. Enforced in the schema so no
        # code path can ship an unreachable one by accident.
        CheckConstraint(
            "status <> 'accepted' OR email_id IS NOT NULL OR phone IS NOT NULL "
            "OR booking_url IS NOT NULL",
            name="accepted_prospect_is_reachable",
        ),
        Index("ix_prospects_ranking", "status", "confidence", "icp_score"),
        Index("ix_prospects_org_tier", "organization_id", "buyer_tier"),
        # Trigram indexes for the operator's free-text search. Without them the
        # ILIKE '%…%' across these columns is a sequential scan: measured at
        # 836 ms over 200k prospects, which grows linearly and would be ~8 s at
        # two million. Declared here rather than in raw migration SQL, because
        # an index Alembic cannot see is one it will eventually drop (D-016).
        Index(
            "ix_prospects_full_name_trgm", "full_name",
            postgresql_using="gin", postgresql_ops={"full_name": "gin_trgm_ops"},
        ),
        Index(
            "ix_prospects_company_name_trgm", "company_name",
            postgresql_using="gin", postgresql_ops={"company_name": "gin_trgm_ops"},
        ),
        Index(
            "ix_prospects_email_trgm", "email_address",
            postgresql_using="gin", postgresql_ops={"email_address": "gin_trgm_ops"},
        ),
        Index(
            "ix_prospects_title_trgm", "title",
            postgresql_using="gin", postgresql_ops={"title": "gin_trgm_ops"},
        ),
    )
