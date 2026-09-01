"""Declarative base, shared mixins and the project's controlled vocabularies.

Design notes
------------
* Enums are stored as VARCHAR + CHECK constraint (``native_enum=False``) rather
  than PostgreSQL ENUM types. Adding a value to a native enum requires a
  migration that cannot run inside a transaction; a CHECK constraint can be
  altered normally. The vocabularies here will grow as sources are added.
* Every table carries ``created_at`` / ``updated_at``. Evidence-bearing tables
  additionally carry observation timestamps, which are semantically different:
  ``created_at`` is when *we* recorded it, ``observed_at`` is when the fact was
  true at the source.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, MetaData, String, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Explicit naming convention so Alembic autogenerate produces stable, readable
# constraint names instead of database-assigned ones.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


# --------------------------------------------------------------------------
# Controlled vocabularies
# --------------------------------------------------------------------------


class StrEnum(str, enum.Enum):
    """Enum whose members compare equal to their string value."""

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.value


class OrgStatus(StrEnum):
    """Organization lifecycle (EDR-011). Drives freshness and resource spend."""

    DISCOVERED = "discovered"      # seen in a signal, nothing verified yet
    ENRICHING = "enriching"        # actively being acquired/extracted
    QUALIFIED = "qualified"        # passed ICP, domain resolved
    ACTIVE = "active"              # qualified + has at least one buyer
    DORMANT = "dormant"            # refreshed rarely; low value or stale
    ARCHIVED = "archived"          # retained for provenance, not worked
    REJECTED = "rejected"          # failed ICP or not a real organization
    MERGED = "merged"              # superseded by another organization


class DomainStatus(StrEnum):
    CANDIDATE = "candidate"        # asserted by a source, not yet checked
    RESOLVING = "resolving"
    VERIFIED = "verified"          # DNS + HTTP confirmed it serves content
    UNRESOLVED = "unresolved"      # no DNS / no response
    REJECTED = "rejected"          # resolved but does not belong to this org
    PARKED = "parked"              # resolves to a parking/for-sale page


class VerificationState(StrEnum):
    UNVERIFIED = "unverified"
    CORROBORATED = "corroborated"  # >=2 independent sources agree
    CONFLICTED = "conflicted"      # sources disagree; needs resolution
    VERIFIED = "verified"          # actively confirmed by us
    REFUTED = "refuted"


class BuyerTier(StrEnum):
    """Buying-authority tiers (spec §24). Lower number = more authority."""

    TIER_1 = "tier_1"  # founder / owner / CEO / MD / partner
    TIER_2 = "tier_2"  # C-suite
    TIER_3 = "tier_3"  # VP / Head of <function>
    TIER_4 = "tier_4"  # director / department head
    NON_BUYER = "non_buyer"


class Contactability(StrEnum):
    """How, specifically, this person can be reached.

    Deliberately separate from :class:`ProspectStatus`. The status answers
    "is this shippable"; this answers "by what means", and collapsing the two
    is what let a company switchboard read as a direct line. Together they give
    the six reporting states without redefining ``accepted``, which the export,
    the metrics and the UI all depend on.
    """

    #: An address belonging to the person, on any domain.
    PERSON_EMAIL = "person_email"
    #: A direct line, a booking link, or a personal site — reachable, no email.
    PERSON_CONTACT = "person_contact"
    #: A shared mailbox, a switchboard, a postal address. The company, not them.
    COMPANY_ONLY = "company_only"
    #: Nothing at all.
    NONE = "none"


class SurfaceKind(StrEnum):
    """Kinds of public web surface that can belong to a person."""

    PERSONAL_SITE = "personal_site"
    PROFESSIONAL_PROFILE = "professional_profile"
    AUTHOR_PAGE = "author_page"
    SPEAKER_PAGE = "speaker_page"
    COMPANY_BIO = "company_bio"
    SIBLING_COMPANY = "sibling_company"
    BOOKING = "booking"
    OTHER = "other"


class ProspectStatus(StrEnum):
    """Lifecycle of the platform's actual output unit.

    A prospect is a *person*: a qualified decision maker at a qualified
    organization, reachable, with evidence behind every part of that claim.
    An organization on its own is an input, not an output.
    """

    PENDING = "pending"                  # not yet evaluated
    ACCEPTED = "accepted"                # shippable: reachable as a person
    # Right person, reachable at the organization but not as an individual.
    # Split out of MISSING_CONTACT, which was reporting a record carrying a
    # company mailbox, a switchboard number, a postal address and a full role
    # evidence trail identically to one about which nothing is known.
    COMPANY_CONTACT_ONLY = "company_contact_only"
    MISSING_CONTACT = "missing_contact"  # right person, nothing to reach them by
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"  # plausible, not defensible
    REJECTED = "rejected"                # wrong person or wrong organization
    SUPPRESSED = "suppressed"            # do-not-contact


class ContactAcquisition(StrEnum):
    """*How* a contact was obtained — deliberately separate from whether it
    validates. An inferred address that passes every DNS check is still an
    inference, and collapsing the two is the overclaim that makes bought lists
    worthless."""

    OBSERVED = "observed"            # seen on a page, verbatim
    STRUCTURED = "structured"        # from schema.org / microdata
    PATTERN_INFERRED = "pattern_inferred"   # generated from a learned pattern
    PROVIDED = "provided"            # supplied by an operator


class EmailStatus(StrEnum):
    UNKNOWN = "unknown"
    INVALID_SYNTAX = "invalid_syntax"
    NO_DOMAIN = "no_domain"
    NO_MX = "no_mx"
    ROLE_ACCOUNT = "role_account"
    DISPOSABLE = "disposable"
    ACCEPT_ALL = "accept_all"      # catch-all domain: deliverable but unproven
    DELIVERABLE = "deliverable"
    UNDELIVERABLE = "undeliverable"


class SourceKind(StrEnum):
    ATS = "ats"                    # applicant tracking / job boards
    REGISTRY = "registry"          # government company registers
    PROCUREMENT = "procurement"
    CERT_TRANSPARENCY = "cert_transparency"
    WEB_CRAWL = "web_crawl"        # the organization's own website
    DATASET = "dataset"            # bulk open datasets
    DNS = "dns"
    MANUAL = "manual"


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    DEAD = "dead"                  # retries exhausted
    CANCELLED = "cancelled"


def enum_column(enum_cls: type[enum.Enum], **kwargs):
    """VARCHAR-backed enum column with a CHECK constraint."""
    from sqlalchemy import Enum as SAEnum

    return mapped_column(
        SAEnum(
            enum_cls,
            native_enum=False,
            length=32,
            values_callable=lambda e: [m.value for m in e],
            validate_strings=True,
        ),
        **kwargs,
    )


# Short, indexable text columns used repeatedly.
Str32 = String(32)
Str64 = String(64)
Str128 = String(128)
Str255 = String(255)
Str512 = String(512)
