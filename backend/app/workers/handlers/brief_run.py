"""``brief.run`` -- execute a Brief: search the web for candidate companies and
feed them into the existing discovery pipeline.

The handler does the brief-specific part only — expand the brief into queries,
call the (pluggable, budget-governed) search backend, and turn hits into
candidate domains — then hands those domains to the ordinary pipeline by way of
a per-brief ``web.domain_list`` source. From there a brief's companies verify,
score against the brief's ICP, and grow buyers and contacts exactly like any
other discovered company; nothing downstream has to know a brief was involved.

At ₹0 with no search backend configured the run still completes cleanly: it
issues no paid calls, finds no domains, and records that honestly.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.brief_queries import build_queries
from app.core.budget import BudgetExceeded, BudgetLedger
from app.core.domain_inference import is_plausible_company_domain
from app.core.normalize import normalize_hostname, registrable_domain
from app.core.search import get_search_backend
from app.jobq import enqueue
from app.logging_setup import get_logger
from app.models.base import SourceKind
from app.models.brief import Brief, BriefRun, BriefRunStatus
from app.models.evidence import Source
from app.models.ops import Job
from app.workers.registry import handler

log = get_logger(__name__)


def _candidate_domains(results, limit: int) -> list[str]:
    """Registrable company domains from search hits, deduplicated and capped.

    Aggregators, social networks and shared hosts are dropped: a brief wants
    companies' own sites, not a directory page that lists them.
    """
    out: list[str] = []
    seen: set[str] = set()
    for hit in results:
        host = urlparse(hit.url).hostname
        if not host:
            continue
        registrable = registrable_domain(host) or normalize_hostname(host)
        if not registrable or registrable in seen:
            continue
        if not is_plausible_company_domain(registrable):
            continue
        seen.add(registrable)
        out.append(registrable)
        if len(out) >= limit:
            break
    return out


def _brief_source(session: Session, brief: Brief, domains: list[str]) -> Source:
    """Upsert the per-brief domain-list source that carries the found domains."""
    key = f"brief:{brief.id}"
    source = session.scalar(select(Source).where(Source.key == key))
    if source is None:
        source = Source(
            key=key,
            name=f"Brief: {brief.name}",
            kind=SourceKind.MANUAL,
            adapter="web.domain_list",
            enabled=True,
        )
        session.add(source)
    source.config = {"domains": domains}
    source.enabled = True
    session.flush()
    return source


@handler("brief.run")
def run_brief(session: Session, job: Job) -> dict[str, Any]:
    run_id = job.payload.get("brief_run_id")
    if not run_id:
        raise ValueError("brief.run requires a brief_run_id")

    run = session.get(BriefRun, uuid.UUID(str(run_id)))
    if run is None:
        raise ValueError(f"brief_run {run_id} not found")
    brief = session.get(Brief, run.brief_id)
    if brief is None:
        raise ValueError(f"brief {run.brief_id} not found")

    settings = get_settings()
    backend = get_search_backend(settings)
    ledger = BudgetLedger(float(brief.budget_cap or 0))

    run.status = BriefRunStatus.RUNNING.value
    run.started_at = run.started_at or datetime.now(timezone.utc)
    session.flush()

    max_queries = min(
        settings.search_max_queries_per_run,
        max(1, int(brief.company_limit or 1)),
    )
    queries = build_queries(brief, max_queries=max_queries)

    queries_run = 0
    results_seen = 0
    budget_stopped = False
    domains: list[str] = []
    seen_domains: set[str] = set()
    company_limit = max(1, int(brief.company_limit or 1))

    for query in queries:
        if not ledger.can_afford(backend.cost_per_query):
            budget_stopped = True
            break
        try:
            ledger.charge(backend.cost_per_query)
        except BudgetExceeded:
            budget_stopped = True
            break
        queries_run += 1
        hits = backend.search(query, limit=settings.search_max_results)
        results_seen += len(hits)
        for domain in _candidate_domains(hits, company_limit):
            if domain not in seen_domains:
                seen_domains.add(domain)
                domains.append(domain)
        if len(domains) >= company_limit:
            domains = domains[:company_limit]
            break

    if domains:
        source = _brief_source(session, brief, domains)
        enqueue(
            session,
            "source.discover",
            {"source_id": str(source.id), "brief_id": str(brief.id)},
            priority=60.0,
            dedup_key=f"source.discover:brief:{brief.id}:{run.id}",
        )

    run.status = BriefRunStatus.SUCCEEDED.value
    run.finished_at = datetime.now(timezone.utc)
    run.budget_spent = ledger.spent
    run.counters = {
        "backend": backend.name,
        "queries_built": len(queries),
        "queries_run": queries_run,
        "results_seen": results_seen,
        "domains_found": len(domains),
        "budget_stopped": budget_stopped,
        "note": (
            "no search backend configured; configure search_provider to discover"
            if backend.name == "none"
            else None
        ),
    }
    session.flush()

    log.info(
        "brief.run_completed",
        brief=str(brief.id), backend=backend.name,
        queries_run=queries_run, domains_found=len(domains),
        budget_spent=ledger.spent, budget_stopped=budget_stopped,
    )
    return dict(run.counters)
