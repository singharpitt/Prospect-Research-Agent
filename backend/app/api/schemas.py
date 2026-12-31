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
    #: Buyers per blocker group, so a company row says whether it is workable.
    buyers_by_blocker: dict[str, int] = Field(default_factory=dict)
    #: Which scoring rule turned the company away, in plain words.
    rejected_because: str | None = None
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


class ProspectSummary(ORMModel):
    """One row of the prospect table — a person, with their company as context."""

    id: uuid.UUID
    person_id: uuid.UUID
    organization_id: uuid.UUID
    full_name: str
    title: str | None = None
    buyer_tier: str
    function: str | None = None
    company_name: str
    domain: str | None = None
    country_code: str | None = None
    city: str | None = None
    industry: str | None = None
    size_band: str | None = None
    #: The organization's contact points. Never merged with the person's.
    company_email: str | None = None
    company_phone: str | None = None
    professional_url: str | None = None
    personal_site: str | None = None
    #: person_email | person_contact | company_only | none
    contactability: str = "none"
    email_address: str | None = None
    email_status: str | None = None
    #: How the address was obtained — kept separate from whether it validates.
    email_acquisition: str | None = None
    phone: str | None = None
    #: A scheduling link the person published — a real channel for buyers
    #: whose companies publish no addresses at all.
    booking_url: str | None = None
    icp_score: float | None = None
    status: str
    confidence: float
    buyer_relevance: float
    evidence_count: int = 0
    origin_source_key: str | None = None
    first_accepted_at: datetime | None = None
    last_evaluated_at: datetime | None = None
    last_verified_at: datetime | None = None
    refresh_due_at: datetime | None = None

    #: ready | more_work | nothing_published | no_email; None when suppressed.
    blocker: str | None = None
    blocker_why: str | None = None
    blocker_next: str | None = None
    #: Searches already run for this person, in order.
    tried: list[str] = Field(default_factory=list)
    #: The operator's standing decision: keep | research | not_fit.
    review: str | None = None


class ProspectDetail(ProspectSummary):
    """Everything needed to follow the chain from person to evidence."""

    acceptance_reasons: dict[str, Any] | None = None
    organization_confidence: float = 0.0
    identity_confidence: float = 0.0
    role_confidence: float = 0.0
    contact_confidence: float = 0.0
    linkedin_url: str | None = None
    company_address: str | None = None
    company_email: str | None = None
    industry: str | None = None
    employee_count: int | None = None
    emails: list[dict[str, Any]] = Field(default_factory=list)
    domains: list[dict[str, Any]] = Field(default_factory=list)
    person_evidence: list[dict[str, Any]] = Field(default_factory=list)
    organization_evidence: list[dict[str, Any]] = Field(default_factory=list)


class Paginated(BaseModel):
    total: int
    limit: int
    offset: int


class OrganizationListResponse(Paginated):
    items: list[OrganizationSummary]


class ProspectListResponse(Paginated):
    items: list[ProspectSummary]
    #: The real business funnel, returned alongside the page so the UI can show
    #: where prospects are being lost without a second request.
    funnel: dict[str, int] = Field(default_factory=dict)
    #: People per blocker group under the same filters, ignoring the blocker
    #: filter itself — what each tab would show if it were opened.
    blockers: dict[str, int] = Field(default_factory=dict)


class EvidenceListResponse(Paginated):
    items: list[EvidenceOut]


class SourceOut(BaseModel):
    key: str
    name: str
    kind: str
    enabled: bool
    #: False for a source that only labels where evidence came from. It has no
    #: discovery adapter, so there is nothing to run.
    runnable: bool = True
    trust_score: float
    records_seen: int
    organizations_created: int
    organizations_qualified: int
    domains_resolved: int
    buyers_found: int
    contacts_found: int = 0
    prospects: int = 0
    prospects_accepted: int = 0
    #: The metric the scoreboard exists for: what share of what this source
    #: discovered became someone an operator can actually act on.
    accepted_per_organization: float | None = None
    qualification_rate: float | None = None
    buyer_rate: float | None = None
    contact_rate: float | None = None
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


class ContactQueueItem(BaseModel):
    """One buyer we cannot reach yet, and what would change that."""

    person_id: str
    full_name: str
    title: str | None = None
    buyer_tier: str
    organization: str
    domain: str | None = None
    gap: str
    #: Plain-language reason, specific to this person.
    detail: str
    #: What the operator or the platform could do next.
    next_action: str
    #: Strategies the waterfall has already run, in order.
    strategies_attempted: list[str] = []
    requests_spent: int = 0
    evidence_count: int = 0
    confidence: float = 0.0
    pages_stored: int = 0
    profile_url: str | None = None
    linkedin_url: str | None = None


class ContactQueueResponse(BaseModel):
    items: list[ContactQueueItem]
    total: int
    #: Counts per gap, most common first.
    gaps: list[dict] = []


class JobOut(ORMModel):
    id: uuid.UUID
    job_type: str
    status: str
    attempts: int
    max_attempts: int
    last_error: str | None = None
    target_host: str | None = None
    created_at: datetime
    finished_at: datetime | None = None
    #: The company or person the job was about, when it named one.
    subject: str | None = None


class JobListResponse(BaseModel):
    total: int
    counts: dict[str, int] = Field(default_factory=dict)
    items: list[JobOut] = Field(default_factory=list)


class DashboardStats(BaseModel):
    # The funnel's real end. Listed first because it is the product; the
    # organization counts below are inputs to it.
    prospects_total: int = 0
    prospects_accepted: int = 0
    prospects_missing_contact: int = 0
    prospects_insufficient_evidence: int = 0
    prospects_rejected: int = 0

    organizations_total: int
    organizations_qualified: int
    organizations_active: int
    organizations_rejected: int
    organizations_discovered: int
    #: On a list the operator imported, and those of them still only listed.
    organizations_imported: int
    organizations_imported_waiting: int
    domains_verified: int
    buyers_total: int
    emails_deliverable: int
    #: Any contact detail at all, however weak — the top of the contact funnel.
    contact_candidates: int = 0
    #: Contacts strong enough to act on. The gap between this and
    #: contact_candidates is the work the acquisition layer still owes.
    usable_contacts: int = 0
    buyer_to_contact_pct: float = 0.0
    buyer_to_accepted_pct: float = 0.0
    evidence_rows: int
    raw_documents: int
    raw_bytes: int
    deduplicated_fetches: int
    merge_reviews_pending: int
    hosts_in_cooldown: int
    hosts_banned: int
    queue: list[QueueStat]


PersonOut.model_rebuild()
