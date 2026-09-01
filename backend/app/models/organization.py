"""The organization-centric core of the graph (EDR-001, EDR-003).

The organization is the canonical entity. Domains, names, identifiers,
locations and people all *resolve to* an organization -- never the reverse.
An organization is never deleted or overwritten when a duplicate is found:
the loser of a merge is retained with ``status = merged`` and
``merged_into_id`` pointing at the survivor, so provenance survives and a
merge can be undone.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    Base,
    DomainStatus,
    OrgStatus,
    Str32,
    Str64,
    Str128,
    Str255,
    Str512,
    TimestampMixin,
    enum_column,
    uuid_pk,
)


class Organization(Base, TimestampMixin):
    __tablename__ = "organizations"

    id: Mapped[uuid.UUID] = uuid_pk()

    # --- Identity ---
    canonical_name: Mapped[str] = mapped_column(Str512, nullable=False)
    # Aggressively normalised form used for display-independent comparison.
    normalized_name: Mapped[str] = mapped_column(Str512, nullable=False, index=True)
    # Coarse blocking key: candidate pairs are only compared within a block.
    # Keeping it a stored column lets the database do the blocking join.
    name_block_key: Mapped[str] = mapped_column(Str64, nullable=False, index=True)

    # --- Lifecycle (EDR-011) ---
    status: Mapped[OrgStatus] = enum_column(
        OrgStatus, nullable=False, default=OrgStatus.DISCOVERED, index=True
    )
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id"), nullable=True, index=True
    )

    # --- Resolved attributes (each backed by evidence rows) ---
    primary_domain: Mapped[str | None] = mapped_column(Str255, nullable=True, index=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True, index=True)
    industry: Mapped[str | None] = mapped_column(Str128, nullable=True)
    industry_code: Mapped[str | None] = mapped_column(Str32, nullable=True)
    employee_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    employee_range: Mapped[str | None] = mapped_column(Str32, nullable=True)
    founded_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    legal_form: Mapped[str | None] = mapped_column(Str64, nullable=True)

    # --- Contact points ---
    # Resolved values, each backed by evidence like every other attribute.
    phone: Mapped[str | None] = mapped_column(Str64, nullable=True)
    phone_country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(Str255, nullable=True)
    headquarters_address: Mapped[str | None] = mapped_column(Text, nullable=True)

    # --- ICP / prioritisation (EDR-005, EDR-007) ---
    #: Per-attribute provenance for the ICP inputs, keyed by attribute name:
    #: ``{"country_code": {"value": "DE", "source": "cctld",
    #:   "state": "inferred", "confidence": 0.8, "observed_at": "..."}}``.
    #:
    #: The evidence graph remains the record of every observation; this is the
    #: resolved answer denormalised beside the value it explains, so that a
    #: reader of ``country_code`` can always see whether it was observed or
    #: inferred without a second query. An ICP gate acting on an inferred value
    #: as though it were observed is exactly the failure this prevents.
    attribute_provenance: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="'{}'::jsonb"
    )

    icp_score: Mapped[float | None] = mapped_column(Float, nullable=True, index=True)
    icp_profile_key: Mapped[str | None] = mapped_column(Str64, nullable=True)
    icp_evaluated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    icp_reasons: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    priority_score: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )

    # --- Confidence / freshness (EDR-010, EDR-011) ---
    identity_confidence: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    first_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    last_enriched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    refresh_due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    refresh_interval_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=30, server_default="30"
    )
    dormancy_level: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    # --- Relationships ---
    names: Mapped[list["OrganizationName"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )
    domains: Mapped[list["Domain"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )
    identifiers: Mapped[list["OrganizationIdentifier"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )
    locations: Mapped[list["Location"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "icp_score IS NULL OR (icp_score >= 0 AND icp_score <= 100)",
            name="icp_score_range",
        ),
        CheckConstraint(
            "identity_confidence >= 0 AND identity_confidence <= 1",
            name="identity_confidence_range",
        ),
        CheckConstraint("dormancy_level >= 0", name="dormancy_non_negative"),
        # A merged organization must point somewhere; a live one must not.
        CheckConstraint(
            "(status = 'merged') = (merged_into_id IS NOT NULL)",
            name="merged_requires_target",
        ),
        CheckConstraint("merged_into_id IS NULL OR merged_into_id <> id", name="no_self_merge"),
        Index("ix_organizations_work_queue", "status", "priority_score", "refresh_due_at"),
        # Declared here, not only in raw migration SQL. An index Alembic cannot
        # see in the metadata is an index autogenerate will happily DROP — which
        # is exactly what happened, silently removing the trigram support that
        # entity-resolution candidate generation depends on.
        Index(
            "ix_organizations_normalized_name_trgm", "normalized_name",
            postgresql_using="gin",
            postgresql_ops={"normalized_name": "gin_trgm_ops"},
        ),
    )


class OrganizationName(Base, TimestampMixin):
    """Every name an organization has ever been observed under.

    Legal names, trading names, former names and source-supplied variants all
    live here. Nothing is overwritten -- a rename adds a row.
    """

    __tablename__ = "organization_names"

    id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(Str512, nullable=False)
    normalized_name: Mapped[str] = mapped_column(Str512, nullable=False, index=True)
    # legal | trading | former | brand | source_variant
    name_type: Mapped[str] = mapped_column(Str32, nullable=False, default="source_variant")
    is_primary: Mapped[bool] = mapped_column(nullable=False, default=False)
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    organization: Mapped[Organization] = relationship(back_populates="names")

    __table_args__ = (
        UniqueConstraint("organization_id", "normalized_name", "name_type"),
        Index(
            "ix_organization_names_normalized_name_trgm", "normalized_name",
            postgresql_using="gin",
            postgresql_ops={"normalized_name": "gin_trgm_ops"},
        ),
    )


class Domain(Base, TimestampMixin):
    """A domain that resolves to an organization.

    Domains are attributes of an organization, not identities in their own
    right (EDR-003). One organization may legitimately hold many domains
    (country sites, brands, redirects); one domain belongs to at most one
    organization at a time.
    """

    __tablename__ = "domains"

    id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # Full hostname as observed, lowercased and IDNA-encoded.
    hostname: Mapped[str] = mapped_column(Str255, nullable=False, unique=True)
    # eTLD+1 via the Public Suffix List. Blocking and dedup key.
    registrable_domain: Mapped[str] = mapped_column(Str255, nullable=False, index=True)
    suffix: Mapped[str | None] = mapped_column(Str64, nullable=True)

    status: Mapped[DomainStatus] = enum_column(
        DomainStatus, nullable=False, default=DomainStatus.CANDIDATE, index=True
    )
    is_primary: Mapped[bool] = mapped_column(nullable=False, default=False)

    # --- Resolution facts ---
    resolves: Mapped[bool | None] = mapped_column(nullable=True)
    has_mx: Mapped[bool | None] = mapped_column(nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    final_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    redirects_to_hostname: Mapped[str | None] = mapped_column(Str255, nullable=True)
    is_parked: Mapped[bool | None] = mapped_column(nullable=True)
    title: Mapped[str | None] = mapped_column(Str512, nullable=True)

    confidence: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )

    organization: Mapped[Organization | None] = relationship(back_populates="domains")

    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="domain_confidence_range"),
        Index("ix_domains_registrable_status", "registrable_domain", "status"),
    )


class OrganizationIdentifier(Base, TimestampMixin):
    """Strong external identifiers.

    These are the highest-value evidence for entity resolution: two records
    sharing a company registration number are the same legal entity, which no
    amount of name similarity can establish on its own.

    ``scheme`` examples: ``uk_companies_house``, ``us_cik``, ``us_ein``,
    ``fr_siren``, ``fr_siret``, ``au_abn``, ``au_acn``, ``ch_uid``,
    ``eu_vat``, ``lei``, ``ca_corp``.
    """

    __tablename__ = "organization_identifiers"

    id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scheme: Mapped[str] = mapped_column(Str64, nullable=False)
    value: Mapped[str] = mapped_column(Str128, nullable=False)
    # Normalised form (case/punctuation stripped) used for exact matching.
    value_normalized: Mapped[str] = mapped_column(Str128, nullable=False)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    confidence: Mapped[float] = mapped_column(
        Float, nullable=False, default=1.0, server_default="1"
    )

    organization: Mapped[Organization] = relationship(back_populates="identifiers")

    __table_args__ = (
        # The same registration number must not be claimed by two organizations.
        # A violation here is an entity-resolution defect, so surface it loudly.
        UniqueConstraint("scheme", "value_normalized", name="identifier_globally_unique"),
        Index("ix_organization_identifiers_lookup", "scheme", "value_normalized"),
    )


class Location(Base, TimestampMixin):
    __tablename__ = "locations"

    id: Mapped[uuid.UUID] = uuid_pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # headquarters | registered | office | branch | unknown
    location_type: Mapped[str] = mapped_column(Str32, nullable=False, default="unknown")
    address_raw: Mapped[str | None] = mapped_column(Text, nullable=True)
    street: Mapped[str | None] = mapped_column(Str255, nullable=True)
    city: Mapped[str | None] = mapped_column(Str128, nullable=True, index=True)
    region: Mapped[str | None] = mapped_column(Str128, nullable=True)
    postal_code: Mapped[str | None] = mapped_column(Str32, nullable=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True, index=True)
    latitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Numeric(9, 6), nullable=True)
    is_primary: Mapped[bool] = mapped_column(nullable=False, default=False)

    organization: Mapped[Organization] = relationship(back_populates="locations")


class OrganizationRelationship(Base, TimestampMixin):
    """Parent/subsidiary and other inter-organization links.

    Modelled as an explicit edge rather than a merge: a parent and its
    subsidiary are distinct organizations with distinct buyers (spec §23).
    """

    __tablename__ = "organization_relationships"

    id: Mapped[uuid.UUID] = uuid_pk()
    from_organization_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    to_organization_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    # parent_of | subsidiary_of | acquired | rebranded_to | affiliate_of
    relationship_type: Mapped[str] = mapped_column(Str32, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint(
            "from_organization_id", "to_organization_id", "relationship_type"
        ),
        CheckConstraint(
            "from_organization_id <> to_organization_id", name="no_self_relationship"
        ),
    )
