"""``brief.run`` -- execute a Brief: gather candidate companies and feed them
into the existing discovery pipeline. ``brief.track`` follows it to the end.

Companies come from two places: websites the operator pasted into the brief,
which cost nothing and need no search service, and web search when one is
connected.

The handler does the brief-specific part only — expand the brief into queries,
call the (pluggable, budget-governed) search backend, and turn hits into
candidate domains — then hands those domains to the ordinary pipeline by way of
a per-brief ``web.domain_list`` source. From there a brief's companies verify,
score against the brief's ICP, and grow buyers and contacts exactly like any
other discovered company; nothing downstream has to know a brief was involved.

With neither pasted websites nor a search service there is nothing to read, and
the run fails saying exactly that rather than succeeding with nothing.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core import company_search
from app.core.brief_queries import build_queries
from app.core.brief_run import (
    enqueue_tracking,
    finish,
    own_failure,
    refresh_counters,
)
from app.core.budget import BudgetExceeded, BudgetLedger
from app.core.domain_inference import is_plausible_company_domain
from app.core.normalize import normalize_hostname, registrable_domain
from app.core.search import SearchError, get_search_backend
from app.jobq import enqueue
from app.logging_setup import get_logger
from app.models.base import SourceKind
from app.models.brief import Brief, BriefRun, BriefRunStatus
from app.models.evidence import Source
from app.models.ops import Job
from app.workers.registry import handler

log = get_logger(__name__)

NOTHING_TO_READ = (
    "There is nothing to read. Paste company websites into the brief, "
    "or connect a web search service."
)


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


def _brief_source(
    session: Session, brief: Brief, domains: list[str], pasted: list[str]
) -> Source:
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
    source.name = f"Brief: {brief.name}"
    # `asserted` marks the operator's own entries: verification takes their word
    # for which company a website belongs to, and a search hit's word is worth
    # nothing of the kind.
    source.config = {"domains": domains, "asserted": pasted}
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

    if run.status != BriefRunStatus.RUNNING:
        return {"skipped": f"run is {run.status}"}

    settings = get_settings()
    backend = get_search_backend(settings)
    ledger = BudgetLedger(float(brief.budget_cap or 0))

    run.started_at = run.started_at or datetime.now(timezone.utc)
    session.flush()

    max_queries = min(
        settings.search_max_queries_per_run,
        max(1, int(brief.company_limit or 1)),
    )
    filters = brief.company_filters or {}
    company_limit = max(1, int(brief.company_limit or 1))
    all_pasted = list(filters.get("websites") or [])
    pasted = all_pasted[:company_limit]
    # A run may be for some of them only: what an automatic search just added.
    only = job.payload.get("websites")
    if only is not None:
        pasted = [d for d in all_pasted if d in set(only)]

    # Websites in the brief were chosen by the operator, by hand or from a search
    # they approved. Searching again would add websites nobody looked at.
    searching = backend.name != "none" and not pasted
    queries = build_queries(brief, max_queries=max_queries) if searching else []

    if backend.name == "none" and not pasted:
        finish(run, BriefRunStatus.FAILED, NOTHING_TO_READ)
        run.counters = {"backend": "none", "domains_found": 0}
        return {**run.counters, "error": NOTHING_TO_READ}

    queries_run = 0
    results_seen = 0
    budget_stopped = False
    search_stopped: str | None = None
    domains: list[str] = list(pasted)
    seen_domains: set[str] = set(pasted)

    for query in queries:
        if len(domains) >= company_limit:
            break
        if not ledger.can_afford(backend.cost_per_query):
            budget_stopped = True
            break
        try:
            ledger.charge(backend.cost_per_query)
        except BudgetExceeded:
            budget_stopped = True
            break
        try:
            hits, _ = company_search.ask(
                session, backend, settings, query, (brief.geography or {}).get("country") or "")
        except SearchError as exc:
            search_stopped = str(exc)
            break
        queries_run += 1
        results_seen += len(hits)
        for domain in _candidate_domains(hits, company_limit):
            if domain not in seen_domains:
                seen_domains.add(domain)
                domains.append(domain)
    if only is None:
        domains = domains[:company_limit]

    # The search may have taken a while; the operator can have stopped the run.
    session.refresh(run, attribute_names=["status"])
    if run.status != BriefRunStatus.RUNNING:
        return {"skipped": f"run is {run.status}"}

    if domains:
        source = _brief_source(session, brief, domains, pasted)
        enqueue(
            session,
            "source.discover",
            {"source_id": str(source.id), "brief_id": str(brief.id)},
            priority=60.0,
            dedup_key=f"source.discover:brief:{brief.id}:{run.id}",
        )

    run.budget_spent = ledger.spent
    run.counters = {
        "backend": backend.name,
        "websites_pasted": len(pasted),
        "websites_over_limit": 0 if only is not None else len(all_pasted) - len(pasted),
        "queries_built": len(queries),
        "queries_run": queries_run,
        "results_seen": results_seen,
        "domains_found": len(domains),
        "budget_stopped": budget_stopped,
        "search_stopped": search_stopped,
    }
    if domains:
        enqueue_tracking(session, run.id)
    elif search_stopped:
        finish(run, BriefRunStatus.FAILED, search_stopped)
    else:
        # Nothing was handed over, so there is nothing to follow.
        finish(run, BriefRunStatus.SUCCEEDED)
    session.flush()

    log.info(
        "brief.run_handed_over",
        brief=str(brief.id), backend=backend.name,
        queries_run=queries_run, domains_found=len(domains),
        budget_spent=ledger.spent, budget_stopped=budget_stopped,
    )
    return dict(run.counters)


@handler("brief.track")
def track_brief(session: Session, job: Job) -> dict[str, Any]:
    """Recount a running brief, and close it when no work is left."""
    run_id = uuid.UUID(str(job.payload["brief_run_id"]))
    run = session.execute(
        select(BriefRun).where(BriefRun.id == run_id).with_for_update()
    ).scalar_one_or_none()
    if run is None or run.status != BriefRunStatus.RUNNING:
        return {"skipped": "run is over"}
    brief = session.get(Brief, run.brief_id)

    failure = own_failure(session, brief, run)
    due = refresh_counters(session, brief, run)
    if failure:
        finish(run, BriefRunStatus.FAILED, failure[:2000])
    elif due == 0:
        finish(run, BriefRunStatus.SUCCEEDED)
        enqueue(session, "brief.learn", {"brief_id": str(brief.id)}, priority=50.0,
                dedup_key=f"brief.learn:{brief.id}")
        log.info("brief.run_finished", brief=str(brief.id), **run.counters)
    else:
        enqueue_tracking(session, run.id)
    return {"status": str(run.status), "jobs_waiting": due}
