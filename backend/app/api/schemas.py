"""API response models.

Explicit schemas rather than serialising ORM rows directly: the database has
columns the API has no business exposing, and pinning the wire format here
means a model change cannot silently alter the contract the UI depends on.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DomainOut(ORMModel):
    id: uuid.UUID
    hostname: str
    registrable_domain: str
    status: str
    is_primary: bool
    resolves: bool | None = None
    http_status: int | None = None
    title: str | None = None
    is_parked: bool | None = None
    confidence: float
    last_checked_at: datetime | None = None


class SignalOut(ORMModel):
    id: uuid.UUID
    signal_type: str
    value_text: str | None = None
    value_json: dict[str, Any] | None = None
    strength: float
    observed_at: datetime
    decays_at: datetime | None = None
    is_active: bool = True


class EvidenceOut(ORMModel):
    id: uuid.UUID
    attribute: str
    subject_type: str
    value_text: str | None = None
    value_json: dict[str, Any] | None = None
    source_key: str | None = None
    source_trust: float | None = None
    source_url: str | None = None
    collector: str
    collector_version: str
    extraction_locator: str | None = None
    context_snippet: str | None = None
    confidence: float
    verification_state: str
    is_current: bool
    observation_count: int
    observed_at: datetime
    last_seen_at: datetime
    has_raw_document: bool = False


class PersonOut(ORMModel):
    id: uuid.UUID
    full_name: str
    title_raw: str | None = None
    buyer_tier: str
    function: str | None = None
    seniority_rank: int
    confidence: float
    verification_state: str
    linkedin_url: str | None = None
    phone: str | None = None
    emails: list["EmailOut"] = Field(default_factory=list)


class EmailOut(ORMModel):
    id: uuid.UUID
    address: str
    status: str
    origin: str
    pattern_used: str | None = None
    has_mx: bool | None = None
    is_role_account: bool | None = None
    confidence: float
    last_validated_at: datetime | None = None


class OrganizationSummary(ORMModel):
    """The prospect-table row. Kept narrow — this endpoint is the hot path."""

    id: uuid.UUID
    canonical_name: str
    primary_domain: str | None = None
    country_code: str | None = None
    industry: str | None = None
    employee_count: int | None = None
    status: str
    icp_score: float | None = None
    icp_tier: str | None = None
    priority_score: float
    buyer_count: int = 0
    evidence_count: int = 0
    top_signal: str | None = None
    phone: str | None = None
    contact_email: str | None = None
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None
    refresh_due_at: datetime | None = None


class OrganizationDetail(OrganizationSummary):
    """Everything needed to answer "why do we believe this?"."""

    description: str | None = None
    legal_form: str | None = None
    founded_year: int | None = None
    icp_profile_key: str | None = None
    icp_reasons: dict[str, Any] | None = None
    icp_evaluated_at: datetime | None = None
    phone_country: str | None = None
    headquarters_address: str | None = None
    identity_confidence: float = 0.0
    refresh_interval_days: int = 30
    dormancy_level: int = 0
    merged_into_id: uuid.UUID | None = None

    names: list[dict[str, Any]] = Field(default_factory=list)
    domains: list[DomainOut] = Field(default_factory=list)
    identifiers: list[dict[str, Any]] = Field(default_factory=list)
    locations: list[dict[str, Any]] = Field(default_factory=list)
    signals: list[SignalOut] = Field(default_factory=list)
    people: list[PersonOut] = Field(default_factory=list)
    technologies: list[dict[str, Any]] = Field(default_factory=list)
    resolved_attributes: dict[str, Any] = Field(default_factory=dict)


class Paginated(BaseModel):
    total: int
    limit: int
    offset: int


class OrganizationListResponse(Paginated):
    items: list[OrganizationSummary]


class EvidenceListResponse(Paginated):
    items: list[EvidenceOut]


class SourceOut(BaseModel):
    key: str
    name: str
    kind: str
    enabled: bool
    trust_score: float
    records_seen: int
    organizations_created: int
    organizations_qualified: int
    domains_resolved: int
    buyers_found: int
    qualification_rate: float | None = None
    creation_rate: float | None = None
    fetch_success_rate: float | None = None
    corroborations: int
    contradictions: int
    last_run_at: datetime | None = None
    last_success_at: datetime | None = None


class QueueStat(BaseModel):
    job_type: str
    pending: int = 0
    running: int = 0
    succeeded: int = 0
    failed: int = 0
    dead: int = 0
    cancelled: int = 0
    oldest_pending_age_seconds: int | None = None


class HostHealthOut(ORMModel):
    hostname: str
    total_requests: int
    total_failures: int
    total_blocks: int
    consecutive_failures: int
    consecutive_blocks: int
    min_interval_ms: int
    avg_latency_ms: float | None = None
    cooldown_until: datetime | None = None
    is_banned: bool
    ban_reason: str | None = None
    last_request_at: datetime | None = None


class MergeReviewOut(ORMModel):
    id: uuid.UUID
    survivor_id: uuid.UUID
    candidate_id: uuid.UUID
    survivor_name: str | None = None
    candidate_name: str | None = None
    decision: str
    score: float
    rules_matched: dict[str, Any] | None = None
    notes: str | None = None
    decided_at: datetime


class DashboardStats(BaseModel):
    organizations_total: int
    organizations_qualified: int
    organizations_active: int
    organizations_rejected: int
    organizations_discovered: int
    domains_verified: int
    buyers_total: int
    emails_deliverable: int
    evidence_rows: int
    raw_documents: int
    raw_bytes: int
    deduplicated_fetches: int
    merge_reviews_pending: int
    hosts_in_cooldown: int
    hosts_banned: int
    queue: list[QueueStat]


PersonOut.model_rebuild()
