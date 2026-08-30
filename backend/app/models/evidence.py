"""Evidence, provenance and source trust (EDR-004, EDR-010).

The rule this module enforces: **nothing the platform believes is stored
without a row explaining why it believes it.**

Three concepts are kept deliberately separate:

``Source.trust_score``
    How reliable is this source *in general*? A property of the source,
    updated slowly from measured outcomes.

``Evidence.confidence``
    How sure are we that *this particular observation* is correct? A property
    of one observation -- extraction quality, page context, parser certainty.

``Evidence.verification_state``
    Has this observation been corroborated, contradicted or actively checked?

Collapsing these into one number destroys the ability to answer "is this
wrong because the source is bad, or because this one page was odd?".

Evidence is append-only. A changed value produces a new row; the old row keeps
its ``observed_at`` and stays queryable. Nothing is overwritten.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    Base,
    SourceKind,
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


class Source(Base, TimestampMixin):
    """A place data comes from, and how much we trust it.

    Sources are configuration, not code: adding a new ATS board or registry
    means inserting a row and pointing it at an existing adapter, so an
    operator can enable, disable or re-weight a source without a deploy.
    """

    __tablename__ = "sources"

    id: Mapped[uuid.UUID] = uuid_pk()
    key: Mapped[str] = mapped_column(Str64, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Str255, nullable=False)
    kind: Mapped[SourceKind] = enum_column(SourceKind, nullable=False, index=True)
    # Which adapter class handles it, e.g. "ats.greenhouse".
    adapter: Mapped[str] = mapped_column(Str64, nullable=False)
    base_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    country_codes: Mapped[str | None] = mapped_column(Str255, nullable=True)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    requires_api_key: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    config: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # --- Trust (slow-moving, evidence-driven) ---
    trust_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.5, server_default="0.5"
    )
    trust_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- Measured yield (spec §14: measure real source performance) ---
    records_seen: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    organizations_created: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    organizations_qualified: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    domains_resolved: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    buyers_found: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    contacts_found: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    contacts_usable: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    # The metric that actually decides where crawl budget goes. A source that
    # yields 100k companies and 250 prospects is worse than one yielding 20k
    # companies and 7,000 prospects, and only this column can say so.
    prospects_accepted: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    contradictions: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    corroborations: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    fetch_successes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    fetch_failures: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("trust_score >= 0 AND trust_score <= 1", name="trust_score_range"),
    )


class SourceTrustHistory(Base):
    """Audit trail of trust-score changes, so trust drift is explainable."""

    __tablename__ = "source_trust_history"

    id: Mapped[uuid.UUID] = uuid_pk()
    source_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    old_score: Mapped[float] = mapped_column(Float, nullable=False)
    new_score: Mapped[float] = mapped_column(Float, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    metrics: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RawDocument(Base, TimestampMixin):
    """A byte-for-byte record of something we fetched.

    Storing the raw response lets extraction be re-run after a parser
    improvement without re-hitting the source -- which is the single biggest
    lever on crawl volume, source load and block risk (spec §17).

    The bytes live on disk under ``EVIDENCE_DIR``; this row is the index.
    ``content_sha256`` is the deduplication key: refetching an unchanged page
    updates ``last_seen_at`` rather than writing a second copy.
    """

    __tablename__ = "raw_documents"

    id: Mapped[uuid.UUID] = uuid_pk()
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("sources.id"), nullable=True, index=True
    )
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )

    url: Mapped[str] = mapped_column(Text, nullable=False)
    url_canonical: Mapped[str] = mapped_column(Text, nullable=False)
    url_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    hostname: Mapped[str] = mapped_column(Str255, nullable=False, index=True)

    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    content_type: Mapped[str | None] = mapped_column(Str128, nullable=True)
    content_encoding: Mapped[str | None] = mapped_column(Str32, nullable=True)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Path relative to EVIDENCE_DIR. Relative so the store can be relocated.
    storage_path: Mapped[str] = mapped_column(Str512, nullable=False)
    is_compressed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetch_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    # Selected response headers, redirect chain, timing. Not the whole header set.
    response_meta: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # --- Retention lifecycle (spec §18) ---
    # hot | compressed | archived | purged
    retention_state: Mapped[str] = mapped_column(
        Str32, nullable=False, default="hot", server_default="'hot'", index=True
    )
    purge_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        # One stored copy per (url, content) pair; refetches of identical bytes
        # increment fetch_count instead of duplicating storage.
        UniqueConstraint("url_sha256", "content_sha256", name="raw_document_dedup"),
        Index("ix_raw_documents_reprocess", "source_id", "fetched_at"),
    )


class Evidence(Base):
    """One observation of one attribute, from one source, at one moment.

    Append-only. This table is the reason any value in ``organizations`` or
    ``people`` can be defended.

    ``attribute`` is a dotted path naming what was observed, e.g.
    ``organization.name``, ``organization.employee_count``,
    ``domain.primary``, ``person.title``, ``person.email``.
    """

    __tablename__ = "evidence"

    id: Mapped[uuid.UUID] = uuid_pk()

    # --- What this is about (polymorphic subject) ---
    # organization | domain | person | email | location | identifier
    subject_type: Mapped[str] = mapped_column(Str32, nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    # Denormalised so every fact is reachable from the organization in one hop.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True, index=True,
    )

    attribute: Mapped[str] = mapped_column(Str128, nullable=False)
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Comparison key: normalised value, so agreement between sources is a
    # string equality test rather than a fuzzy re-derivation at read time.
    value_normalized: Mapped[str | None] = mapped_column(Str512, nullable=True)

    # --- Where it came from ---
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("sources.id"), nullable=True, index=True
    )
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_document_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("raw_documents.id", ondelete="SET NULL"), nullable=True
    )
    # Which code produced it, and which version. Lets a bad extractor's output
    # be found and re-derived after a fix.
    collector: Mapped[str] = mapped_column(Str64, nullable=False)
    collector_version: Mapped[str] = mapped_column(Str32, nullable=False)
    # Where on the page: CSS selector, JSON pointer, or regex name.
    extraction_locator: Mapped[str | None] = mapped_column(Str512, nullable=True)
    # Surrounding text, kept short. Makes a wrong extraction diagnosable.
    context_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- When ---
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Bumped when the identical observation recurs, instead of a new row.
    observation_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )

    # --- How sure ---
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    verification_state: Mapped[VerificationState] = enum_column(
        VerificationState, nullable=False, default=VerificationState.UNVERIFIED, index=True
    )
    # True for the row currently backing the resolved value on the entity.
    is_current: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        # func.now(), never the string "now()". SQLAlchemy renders a plain
        # string server_default as a quoted *literal*, so the DDL froze the
        # migration's own clock into the column default and every row inserted
        # without an explicit value got that same timestamp.
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="evidence_confidence_range"),
        CheckConstraint(
            "value_text IS NOT NULL OR value_json IS NOT NULL", name="evidence_has_value"
        ),
        # The same source asserting the same value for the same attribute is
        # one observation, re-seen. Enforced so re-runs are idempotent.
        UniqueConstraint(
            "subject_type", "subject_id", "attribute", "source_id", "value_normalized",
            name="evidence_observation_identity",
        ),
        Index("ix_evidence_subject", "subject_type", "subject_id", "attribute"),
        Index("ix_evidence_current", "organization_id", "attribute", "is_current"),
    )


class Signal(Base, TimestampMixin):
    """A reason to believe an organization is worth working right now.

    Signals drive discovery and priority (EDR-005, EDR-007) rather than
    describing the organization: "hiring 12 engineers this month" is a signal;
    "has 200 employees" is an attribute.
    """

    __tablename__ = "signals"

    id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # hiring | funding | expansion | tech_adoption | procurement | award |
    # leadership_change | new_domain | press
    signal_type: Mapped[str] = mapped_column(Str32, nullable=False, index=True)
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    strength: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    # Signals decay: a job posting from 8 months ago is not a buying signal.
    decays_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("sources.id"), nullable=True
    )
    evidence_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("evidence.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        CheckConstraint("strength >= 0 AND strength <= 1", name="signal_strength_range"),
        Index("ix_signals_org_type_time", "organization_id", "signal_type", "observed_at"),
    )


class Technology(Base, TimestampMixin):
    """A technology observed in use at an organization."""

    __tablename__ = "technologies"

    id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    technology: Mapped[str] = mapped_column(Str128, nullable=False)
    technology_normalized: Mapped[str] = mapped_column(Str128, nullable=False, index=True)
    category: Mapped[str | None] = mapped_column(Str64, nullable=True)
    # How it was detected: dns | header | html | script_src | job_posting | cookie
    detection_method: Mapped[str] = mapped_column(Str32, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("organization_id", "technology_normalized", name="tech_unique_per_org"),
    )
