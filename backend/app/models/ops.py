"""Operational tables: the job queue, crawl health, and merge audit.

The queue lives in PostgreSQL rather than a dedicated broker. With
``SELECT ... FOR UPDATE SKIP LOCKED`` Postgres gives exactly the semantics
this workload needs -- priority ordering, delayed jobs, atomic claim,
transactional enqueue alongside the data change that caused it -- with zero
extra processes and zero extra RAM. See DECISIONS.md (D-004).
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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    JobStatus,
    Str32,
    Str64,
    Str128,
    Str255,
    TimestampMixin,
    enum_column,
    uuid_pk,
)


class Job(Base, TimestampMixin):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = uuid_pk()
    job_type: Mapped[str] = mapped_column(Str64, nullable=False, index=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="'{}'")

    # Higher runs first (EDR-007). Not FIFO by design.
    priority: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, server_default="0"
    )
    status: Mapped[JobStatus] = enum_column(
        JobStatus, nullable=False, default=JobStatus.PENDING
    )

    # --- Scheduling ---
    run_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5, server_default="5")

    # --- Claim / lease ---
    locked_by: Mapped[str | None] = mapped_column(Str64, nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A crashed worker leaves a stale lease; the reaper reclaims jobs past this.
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )

    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Idempotency key. Enqueuing the same logical work twice while it is still
    # outstanding is a no-op rather than a duplicate crawl.
    dedup_key: Mapped[str | None] = mapped_column(Str255, nullable=True)

    # Host this job will contact, if any. Lets the claimer avoid handing two
    # workers jobs for the same host at the same instant.
    target_host: Mapped[str | None] = mapped_column(Str255, nullable=True)

    __table_args__ = (
        CheckConstraint("attempts >= 0", name="job_attempts_non_negative"),
        CheckConstraint("max_attempts > 0", name="job_max_attempts_positive"),
        # The claim query's supporting index: filter on status, order by
        # priority then run_after.
        Index(
            "ix_jobs_claim",
            "status",
            text("priority DESC"),
            "run_after",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "uq_jobs_dedup_outstanding",
            "dedup_key",
            unique=True,
            # Pending only, deliberately. Deduplication means "this work is
            # already queued and has not started"; once a job is *running* it
            # has already read its inputs, so a later request represents data
            # it cannot have seen. Suppressing against a running job silently
            # dropped exactly the follow-ups that matter: contact acquisition
            # finding a deliverable address while an evaluation was mid-flight
            # left every buyer at that organization reported unreachable with
            # the address sitting on disk. Doing the work twice is cheap;
            # not doing it is invisible.
            postgresql_where=text("dedup_key IS NOT NULL AND status = 'pending'"),
        ),
        Index("ix_jobs_type_status", "job_type", "status"),
    )


class HostHealth(Base, TimestampMixin):
    """Per-host crawl state: politeness, robots cache and block detection.

    This table is what keeps the operator's single residential IP usable
    (spec §16). Every outbound request consults it, and every response updates
    it. A host that returns 429/403 enters a cooldown rather than being
    retried harder.
    """

    __tablename__ = "host_health"

    id: Mapped[uuid.UUID] = uuid_pk()
    hostname: Mapped[str] = mapped_column(Str255, nullable=False, unique=True)

    # --- Politeness ---
    last_request_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    min_interval_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1500, server_default="1500"
    )
    max_concurrency: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )

    # --- Robots cache ---
    robots_txt: Mapped[str | None] = mapped_column(Text, nullable=True)
    robots_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    robots_crawl_delay_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    robots_fetch_failed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    # --- Health / blocking ---
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    consecutive_blocks: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    cooldown_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    total_requests: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    total_failures: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    total_blocks: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    # Requests avoided by serving a recently stored copy. Counted so that
    # amplification stays measurable rather than being merely fixed once
    # (D-091): requests/(requests+cache_hits) is the live reuse rate.
    total_cache_hits: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    avg_latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Set when a host has repeatedly blocked us: stop contacting it entirely.
    is_banned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false", index=True
    )
    ban_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("min_interval_ms >= 0", name="min_interval_non_negative"),
        CheckConstraint("max_concurrency > 0", name="max_concurrency_positive"),
    )


class MergeDecision(Base):
    """Audit record for every entity-resolution merge, and every near-miss.

    A false merge silently destroys two organizations' provenance and is far
    more damaging than leaving a duplicate unresolved (spec §23), so every
    decision -- including the rejections and the borderline cases parked for
    review -- is written down and is reversible.
    """

    __tablename__ = "merge_decisions"

    id: Mapped[uuid.UUID] = uuid_pk()
    survivor_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # merged | rejected | needs_review | reversed
    decision: Mapped[str] = mapped_column(Str32, nullable=False, index=True)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    # Which rules fired, with their individual contributions.
    rules_matched: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    blocking_key: Mapped[str | None] = mapped_column(Str64, nullable=True)
    # auto | operator | reverted
    decided_by: Mapped[str] = mapped_column(Str32, nullable=False, default="auto")
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_merge_decisions_review", "decision", "score"),
        CheckConstraint("survivor_id <> candidate_id", name="merge_distinct_orgs"),
    )


class SystemMetric(Base):
    """Point-in-time operational counters, for dashboard trend lines.

    Prometheus holds live gauges; this table holds the coarse daily history
    the UI needs without running a second time-series database.
    """

    __tablename__ = "system_metrics"

    id: Mapped[uuid.UUID] = uuid_pk()
    metric_key: Mapped[str] = mapped_column(Str64, nullable=False, index=True)
    metric_value: Mapped[float] = mapped_column(Float, nullable=False)
    dimensions: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()"), index=True
    )

    __table_args__ = (Index("ix_system_metrics_key_time", "metric_key", "recorded_at"),)


class BackupRecord(Base):
    """Backup catalogue, including whether a restore has actually been proven.

    A backup that has never been restored is not a verified backup (spec §19),
    so ``restore_verified_at`` is tracked explicitly and surfaced in the UI.
    """

    __tablename__ = "backup_records"

    id: Mapped[uuid.UUID] = uuid_pk()
    # database | evidence
    backup_type: Mapped[str] = mapped_column(Str32, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # pending | succeeded | failed
    status: Mapped[str] = mapped_column(Str32, nullable=False, default="pending", index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    restore_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    restore_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
