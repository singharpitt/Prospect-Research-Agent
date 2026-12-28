"""The Brief: an operator-defined search the platform runs for itself.

A Brief is the v2 control surface. Instead of the target profile, sources and
acceptance rules living in code, an operator states what they want --
geography, roles, the fields worth collecting, how strict each field is, a
company limit and a spend cap -- and the pipeline runs against that.

Design choices, decided with the operator:

* **Re-runnable.** A prospect list goes stale, so a Brief is not one-shot: each
  execution is a :class:`BriefRun`, which gives history and a place to hang a
  cursor so a re-run does not re-crawl what is already held.
* **ICP is reused, not duplicated.** ``icp_profile_key`` points at an existing
  ICP profile for *company* scoring; the Brief adds only the people/field rules
  on top. Two scoring systems drifting apart is the failure D-059 warns about.
* **Size is a preference by default, never a gate.** ``size_is_hard_gate`` lets
  a Brief opt into a hard size filter, but the default ranks rather than
  rejects -- D-019 recorded a size gate eliminating 12 of 13 real companies
  before buyers were found.
* **Budget defaults to zero.** ``budget_cap`` is the switch that keeps the
  system at the operator's ₹0 rule; a paid call is refused unless the cap and
  the run's ledger allow it. Built now, spent against later -- no rebuild to
  add money.

Everything flexible -- geography, filters, wanted fields, per-field strictness
-- is JSONB rather than columns, because its shape is the operator's to change
and the readers validate it through :mod:`app.core.brief` rather than the
schema.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import (
    Base,
    Str64,
    Str128,
    StrEnum,
    TimestampMixin,
    enum_column,
    uuid_pk,
)


class BriefStatus(StrEnum):
    """Where a Brief is in its own lifecycle (not a run's)."""

    DRAFT = "draft"        # being written; never executed
    ACTIVE = "active"      # may be run and swept
    PAUSED = "paused"      # kept, but not swept
    DONE = "done"          # finished; archived, not deleted


class BriefRunStatus(StrEnum):
    """The outcome of one execution of a Brief."""

    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WantedField(StrEnum):
    """A datum a Brief may ask the pipeline to collect for each prospect.

    The extractor pulls only the fields named here, and each collected value is
    labelled verified / found / guessed with its source -- never asserted.
    """

    COMPANY_EMAIL = "company_email"
    PHONE = "phone"
    LINKEDIN_URL = "linkedin_url"
    SOCIALS = "socials"
    PERSON_EMAIL = "person_email"
    ADDRESS = "address"
    BOOKING_URL = "booking_url"


class FieldStrictness(StrEnum):
    """What to do when a wanted field cannot be found for a prospect."""

    KEEP_BLANK = "keep_blank"              # default: ship the row with a gap
    REJECT_IF_MISSING = "reject_if_missing"  # drop the prospect without it


class Brief(Base, TimestampMixin):
    """One operator-defined search."""

    __tablename__ = "briefs"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(Str128, nullable=False)
    status: Mapped[BriefStatus] = enum_column(
        BriefStatus, default=BriefStatus.DRAFT, nullable=False, index=True
    )

    #: {"country": "IN", "regions": ["all"], "cities": ["all"]} -- see
    #: app.core.brief for the "all" semantics and validation.
    geography: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: Titles / functions worth collecting, e.g. ["founder", "head of marketing"].
    target_roles: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    #: {"keywords": [...], "size_band": "11-50"|null, "name_excludes": [...]}
    company_filters: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    #: A subset of WantedField values.
    wanted_fields: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    #: {field_value: strictness_value}. A field absent here defaults KEEP_BLANK.
    field_strictness: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    company_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, default=50, server_default="50"
    )
    #: Maximum spend per run, in the operator's currency. 0 keeps the run on
    #: free paths only (the ₹0 rule).
    budget_cap: Mapped[float] = mapped_column(
        Numeric(12, 2), nullable=False, default=0, server_default="0"
    )
    #: Which ICP profile scores the companies. Null means the default profile.
    icp_profile_key: Mapped[str | None] = mapped_column(Str64, nullable=True)
    #: When true, company_filters.size_band rejects out-of-band companies
    #: instead of merely ranking them lower. Default false (D-019).
    size_is_hard_gate: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default="false"
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    runs: Mapped[list[BriefRun]] = relationship(
        back_populates="brief",
        cascade="all, delete-orphan",
        order_by="BriefRun.started_at.desc()",
    )


class BriefRun(Base, TimestampMixin):
    """One execution of a Brief, kept so every run is measurable."""

    __tablename__ = "brief_runs"

    id: Mapped[uuid.UUID] = uuid_pk()
    brief_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("briefs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[BriefRunStatus] = enum_column(
        BriefRunStatus, default=BriefRunStatus.RUNNING, nullable=False, index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: Measured outcome: companies_found, people_found, fields_filled, etc.
    counters: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    #: Spend charged to this run, checked against the Brief's budget_cap.
    budget_spent: Mapped[float] = mapped_column(
        Numeric(12, 2), nullable=False, default=0, server_default="0"
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    brief: Mapped[Brief] = relationship(back_populates="runs")
