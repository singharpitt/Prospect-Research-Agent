"""Health, metrics, dashboard and operational-control endpoints."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import require_token
from app.api.schemas import (
    DashboardStats,
    HostHealthOut,
    QueueStat,
    SourceOut,
)
from app.config import get_settings
from app.core.evidence import source_scoreboard
from app.core.evidence_store import store_stats
from app.db import get_db
from app.jobq import enqueue, queue_stats
from app.logging_setup import get_logger
from app.models.base import BuyerTier, DomainStatus, EmailStatus, OrgStatus
from app.models.evidence import Evidence, RawDocument, Source
from app.models.ops import HostHealth, MergeDecision
from app.models.organization import Domain, Organization
from app.models.person import Email, Person

log = get_logger(__name__)

health_router = APIRouter(prefix="/health", tags=["health"])
router = APIRouter(prefix="/api", tags=["system"], dependencies=[Depends(require_token)])


# --- Health: deliberately unauthenticated ---------------------------------
# Container orchestrators cannot present a bearer token, and these endpoints
# expose no data — only whether the process is alive and whether it can reach
# its database.


@health_router.get("/live")
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@health_router.get("/ready")
def readiness(db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, f"database unavailable: {type(exc).__name__}") from exc
    return {"status": "ready", "database": "ok"}


# --- Dashboard ------------------------------------------------------------


@router.get("/stats", response_model=DashboardStats)
def dashboard_stats(db: Session = Depends(get_db)) -> DashboardStats:
    def count_orgs(status: OrgStatus) -> int:
        return db.execute(
            select(func.count(Organization.id)).where(Organization.status == status)
        ).scalar_one()

    documents = store_stats(db)
    now = datetime.now(timezone.utc)

    return DashboardStats(
        organizations_total=db.execute(
            select(func.count(Organization.id)).where(
                Organization.status != OrgStatus.MERGED
            )
        ).scalar_one(),
        organizations_qualified=count_orgs(OrgStatus.QUALIFIED),
        organizations_active=count_orgs(OrgStatus.ACTIVE),
        organizations_rejected=count_orgs(OrgStatus.REJECTED),
        organizations_discovered=count_orgs(OrgStatus.DISCOVERED),
        domains_verified=db.execute(
            select(func.count(Domain.id)).where(Domain.status == DomainStatus.VERIFIED)
        ).scalar_one(),
        buyers_total=db.execute(
            select(func.count(Person.id)).where(Person.buyer_tier != BuyerTier.NON_BUYER)
        ).scalar_one(),
        emails_deliverable=db.execute(
            select(func.count(Email.id)).where(Email.status == EmailStatus.DELIVERABLE)
        ).scalar_one(),
        evidence_rows=db.execute(select(func.count(Evidence.id))).scalar_one(),
        raw_documents=documents["documents"],
        raw_bytes=documents["raw_bytes"],
        deduplicated_fetches=documents["deduplicated_fetches"],
        merge_reviews_pending=db.execute(
            select(func.count(MergeDecision.id)).where(
                MergeDecision.decision == "needs_review"
            )
        ).scalar_one(),
        hosts_in_cooldown=db.execute(
            select(func.count(HostHealth.id)).where(HostHealth.cooldown_until > now)
        ).scalar_one(),
        hosts_banned=db.execute(
            select(func.count(HostHealth.id)).where(HostHealth.is_banned.is_(True))
        ).scalar_one(),
        queue=[QueueStat(**s) for s in queue_stats(db)],
    )


# --- Sources --------------------------------------------------------------


@router.get("/sources", response_model=list[SourceOut])
def list_sources(db: Session = Depends(get_db)) -> list[SourceOut]:
    """Measured per-source performance (spec §14), not configured intent."""
    return [SourceOut(**row) for row in source_scoreboard(db)]


@router.post("/sources/{source_key}/run")
def run_source(source_key: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Queue a discovery run. Returns 409 if one is already outstanding."""
    source = db.execute(
        select(Source).where(Source.key == source_key)
    ).scalar_one_or_none()
    if source is None:
        raise HTTPException(404, "source not found")
    if not source.enabled:
        raise HTTPException(409, "source is disabled")

    job_id = enqueue(
        db,
        "source.discover",
        {"source_id": str(source.id)},
        priority=80.0,
        dedup_key=f"source.discover:{source.id}",
    )
    db.commit()

    if job_id is None:
        raise HTTPException(409, "a discovery run for this source is already queued")
    return {"job_id": str(job_id), "source": source_key, "status": "queued"}


@router.post("/sources/{source_key}/enabled")
def set_source_enabled(
    source_key: str, enabled: bool = Query(...), db: Session = Depends(get_db)
) -> dict[str, Any]:
    source = db.execute(
        select(Source).where(Source.key == source_key)
    ).scalar_one_or_none()
    if source is None:
        raise HTTPException(404, "source not found")
    source.enabled = enabled
    db.commit()
    log.info("source.enabled_changed", source=source_key, enabled=enabled)
    return {"source": source_key, "enabled": enabled}


# --- Crawl health ---------------------------------------------------------


@router.get("/hosts", response_model=list[HostHealthOut])
def list_hosts(
    db: Session = Depends(get_db),
    limit: int = Query(100, ge=1, le=500),
    problems_only: bool = Query(False),
) -> list[HostHealthOut]:
    """Per-host crawl state — the operator's view of IP-safety."""
    stmt = select(HostHealth)
    if problems_only:
        now = datetime.now(timezone.utc)
        stmt = stmt.where(
            (HostHealth.is_banned.is_(True))
            | (HostHealth.cooldown_until > now)
            | (HostHealth.consecutive_failures > 0)
        )
    stmt = stmt.order_by(
        HostHealth.is_banned.desc(),
        HostHealth.total_blocks.desc(),
        HostHealth.total_requests.desc(),
    ).limit(limit)
    return list(db.execute(stmt).scalars().all())


@router.post("/hosts/{hostname}/unban")
def unban_host(hostname: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Clear a ban after the operator has decided it is safe to resume."""
    host = db.execute(
        select(HostHealth).where(HostHealth.hostname == hostname)
    ).scalar_one_or_none()
    if host is None:
        raise HTTPException(404, "host not found")

    host.is_banned = False
    host.ban_reason = None
    host.cooldown_until = None
    host.consecutive_blocks = 0
    host.consecutive_failures = 0
    db.commit()
    log.warning("host.unbanned", hostname=hostname)
    return {"hostname": hostname, "is_banned": False}


# --- Queue ----------------------------------------------------------------


@router.get("/queue", response_model=list[QueueStat])
def get_queue(db: Session = Depends(get_db)) -> list[QueueStat]:
    return [QueueStat(**s) for s in queue_stats(db)]


# --- Export ---------------------------------------------------------------

EXPORT_COLUMNS = [
    "organization_id", "company", "domain", "country", "industry",
    "employee_count", "icp_score", "icp_tier", "status",
    "buyer_name", "buyer_title", "buyer_tier", "buyer_function",
    "email", "email_status", "email_origin",
    "phone", "phone_source", "company_email", "company_address",
    "linkedin_url", "top_signal", "confidence", "evidence_count",
    "first_seen_at", "last_seen_at", "evidence_url",
]


@router.get("/export/prospects.csv")
def export_prospects(
    db: Session = Depends(get_db),
    limit: int = Query(10_000, ge=1, le=100_000),
    min_icp: float = Query(0.0, ge=0, le=100),
    status: str = Query("qualified,active"),
) -> StreamingResponse:
    """Export prospects as CSV.

    Every row carries an ``evidence_url`` pointing back at the provenance for
    that organization, so an exported record remains traceable to what it was
    derived from (spec §46) rather than becoming an unattributed list.

    Suppressed organizations and domains are excluded here rather than at
    ingest, so a suppression added later still takes effect on export.
    """
    from app.models.person import SuppressionEntry

    statuses = [s.strip() for s in status.split(",") if s.strip()]
    suppressed_domains = set(
        db.execute(
            select(SuppressionEntry.value_normalized).where(
                SuppressionEntry.entry_type == "domain"
            )
        ).scalars().all()
    )
    suppressed_orgs = set(
        db.execute(
            select(SuppressionEntry.value_normalized).where(
                SuppressionEntry.entry_type == "organization"
            )
        ).scalars().all()
    )

    organizations = db.execute(
        select(Organization)
        .where(
            Organization.status.in_(statuses),
            Organization.icp_score >= min_icp,
        )
        .order_by(Organization.priority_score.desc().nullslast())
        .limit(limit)
    ).scalars().all()

    def rows():
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(EXPORT_COLUMNS)
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)

        for org in organizations:
            if org.primary_domain in suppressed_domains:
                continue
            if str(org.id) in suppressed_orgs:
                continue

            evidence_count = db.execute(
                select(func.count(Evidence.id)).where(Evidence.organization_id == org.id)
            ).scalar_one()
            signal_text = db.execute(
                select(Evidence.value_text)
                .where(
                    Evidence.organization_id == org.id,
                    Evidence.attribute == "organization.open_roles",
                )
                .limit(1)
            ).scalar_one_or_none()

            people = db.execute(
                select(Person)
                .where(
                    Person.organization_id == org.id,
                    Person.buyer_tier != BuyerTier.NON_BUYER,
                )
                .order_by(Person.seniority_rank.asc())
            ).scalars().all()

            evidence_url = f"/api/organizations/{org.id}/evidence"
            base = [
                str(org.id), org.canonical_name, org.primary_domain or "",
                org.country_code or "", org.industry or "",
                org.employee_count or "", org.icp_score or "",
                _tier(org.icp_score), str(org.status),
            ]
            tail = [
                org.contact_email or "",
                (org.headquarters_address or "").replace("\n", " "),
            ]
            trailer = [
                signal_text or "", evidence_count,
                org.first_seen_at or "", org.last_seen_at or "", evidence_url,
            ]

            if not people:
                # An organization with no buyer yet is still a real prospect
                # record; omitting it would hide qualified companies from the
                # export purely because enrichment has not caught up.
                writer.writerow(
                    base
                    + ["", "", "", "", "", "", ""]
                    + [org.phone or "", "organization" if org.phone else ""]
                    + tail
                    + [""]
                    + [trailer[0], org.identity_confidence, *trailer[1:]]
                )
            for person in people:
                email = person.emails[0] if person.emails else None
                if email and email.address in suppressed_domains:
                    continue
                # A buyer with no direct line still gets the company's number:
                # a prospect you cannot reach is not a prospect, and the column
                # records which of the two it is.
                phone = person.phone or org.phone or ""
                phone_source = (
                    "person" if person.phone else "organization" if org.phone else ""
                )
                writer.writerow(
                    base
                    + [
                        person.full_name, person.title_raw or "",
                        str(person.buyer_tier), person.function or "",
                        email.address if email else "",
                        str(email.status) if email else "",
                        email.origin if email else "",
                    ]
                    + [phone, phone_source]
                    + tail
                    + [person.linkedin_url or ""]
                    + [trailer[0], round(person.confidence, 3), *trailer[1:]]
                )

            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    return StreamingResponse(
        rows(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="prospects-{stamp}.csv"'},
    )


def _tier(score: float | None) -> str:
    if score is None:
        return ""
    return "a" if score >= 75 else "b" if score >= 50 else "c" if score >= 30 else "d"


# --- Prometheus -----------------------------------------------------------


@router.get("/metrics", response_class=PlainTextResponse)
def metrics(db: Session = Depends(get_db)) -> str:
    """Prometheus exposition.

    Generated on demand from the database rather than kept in process memory:
    the API runs as several workers, and per-process counters would each report
    a different fraction of the truth.
    """
    lines: list[str] = []

    def gauge(name: str, value: float, help_text: str, labels: str = "") -> None:
        if not any(line.startswith(f"# TYPE {name} ") for line in lines):
            lines.append(f"# HELP {name} {help_text}")
            lines.append(f"# TYPE {name} gauge")
        lines.append(f"{name}{labels} {value}")

    for status_value in OrgStatus:
        count = db.execute(
            select(func.count(Organization.id)).where(Organization.status == status_value)
        ).scalar_one()
        gauge(
            "pra_organizations", count, "Organizations by lifecycle status",
            f'{{status="{status_value.value}"}}',
        )

    for stat in queue_stats(db):
        for state in ("pending", "running", "dead"):
            gauge(
                "pra_queue_jobs", stat[state], "Queued jobs by type and state",
                f'{{job_type="{stat["job_type"]}",state="{state}"}}',
            )
        if stat["oldest_pending_age_seconds"] is not None:
            gauge(
                "pra_queue_oldest_pending_seconds",
                stat["oldest_pending_age_seconds"],
                "Age of the oldest pending job",
                f'{{job_type="{stat["job_type"]}"}}',
            )

    gauge(
        "pra_hosts_banned",
        db.execute(
            select(func.count(HostHealth.id)).where(HostHealth.is_banned.is_(True))
        ).scalar_one(),
        "Hosts banned after repeated blocking",
    )
    gauge(
        "pra_evidence_rows",
        db.execute(select(func.count(Evidence.id))).scalar_one(),
        "Total evidence observations",
    )
    documents = store_stats(db)
    gauge("pra_raw_documents", documents["documents"], "Stored raw documents")
    gauge("pra_raw_bytes", documents["raw_bytes"], "Bytes of stored raw evidence")

    return "\n".join(lines) + "\n"
