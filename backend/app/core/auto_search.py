"""Searches that run by themselves, a few each day.

A plan is a list of search texts. Each day the next few are searched, websites
that fit are added to the plan's own brief, and the brief reads them. Companies
then wait in Outreach like any others. Nothing is ever sent to anybody.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.acquisition.http import FetchError, fetch
from app.config import Settings
from app.core import company_search, site_facts
from app.core.brief import MAX_WEBSITES
from app.core.brief_run import is_running, start_run
from app.core.brief_scope import organization_ids
from app.core.search import SearchError
from app.jobq import enqueue
from app.logging_setup import get_logger
from app.models.auto_search import AutoSearch
from app.models.base import JobStatus, OrgStatus
from app.models.brief import Brief, BriefStatus
from app.models.ops import Job
from app.models.organization import Organization

log = get_logger(__name__)

#: Less than a day, so a laptop opened a little earlier still gets its search.
EVERY = timedelta(hours=20)
#: The rest of the month's free searches stay for the operator.
SHARE = 0.8
#: Home pages opened to see whether a shop runs on Shopify, per run.
MAX_LOOKS = 40
_SHOPIFY = ("cdn.shopify.com", "/cdn/shop/", "Shopify.shop")
_COUNTRY_DOMAIN = {"GB": ".uk", "IN": ".in", "DE": ".de"}


def enqueue_due(session: Session, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    plans = session.scalars(select(AutoSearch).where(
        AutoSearch.enabled.is_(True),
        or_(AutoSearch.last_run_at.is_(None), AutoSearch.last_run_at <= now - EVERY),
    )).all()
    return sum(enqueue_plan(session, p) for p in plans if waiting(p))


def enqueue_plan(session: Session, plan: AutoSearch, *, by_hand: bool = False) -> bool:
    """False when this plan is being searched already."""
    # The dedup key covers waiting jobs only, and one that is running would
    # otherwise get a twin that spends the next day's searches.
    if session.scalar(select(Job.id).where(
        Job.job_type == "auto.search", Job.payload["auto_search_id"].astext == str(plan.id),
        Job.status.in_((JobStatus.PENDING.value, JobStatus.RUNNING.value)),
    ).limit(1)):
        return False
    enqueue(session, "auto.search", {"auto_search_id": str(plan.id), "by_hand": by_hand},
            priority=70.0 if by_hand else 40.0,
            dedup_key=f"auto.search:{plan.id}", max_attempts=2)
    return True


def waiting(plan: AutoSearch) -> list[str]:
    done = set(plan.done)
    return [q for q in plan.queries if q not in done]


def _is_shopify(session: Session, domain: str) -> bool:
    try:
        page = fetch(session, f"https://{domain}/", max_bytes=1024 * 1024)
    except FetchError:
        return False
    return page.ok and any(mark in page.text for mark in _SHOPIFY)


def _brief_for(session: Session, plan: AutoSearch, adding: int) -> Brief:
    brief = session.get(Brief, plan.brief_id) if plan.brief_id else None
    if brief is not None and len(brief.company_filters.get("websites") or []) + adding <= MAX_WEBSITES:
        return brief
    name = f"Auto: {plan.name}"[:110]
    same = session.scalars(select(Brief.name).where(Brief.name.startswith(name, autoescape=True))).all()
    brief = Brief(
        name=f"{name}, part {len(same) + 1}" if same else name,
        status=BriefStatus.ACTIVE, icp_profile_key=plan.icp_profile_key,
        geography={"country": plan.country_code, "regions": ["all"], "cities": ["all"]},
        target_roles=[], wanted_fields=["person_email", "company_email", "phone", "address"],
        field_strictness={}, company_limit=MAX_WEBSITES,
        company_filters={"keywords": [], "websites": [], "size_band": None, "name_excludes": []},
        notes="Filled by an automatic search.",
    )
    session.add(brief)
    session.flush()
    plan.brief_id = brief.id
    return brief


def run(session: Session, settings: Settings, plan: AutoSearch) -> dict:
    """Search the next few texts and start reading what fits."""
    brief = session.get(Brief, plan.brief_id) if plan.brief_id else None
    if brief is not None and is_running(session, brief.id):
        # Tried again on a later sweep; last_run_at stays.
        return {"skipped": "the last websites are still being read"}

    # Before the first search, so a restart in the middle waits for tomorrow.
    plan.last_run_at = datetime.now(timezone.utc)
    session.commit()

    ending = _COUNTRY_DOMAIN.get(plan.country_code, "\0")
    searched = reused = seen = 0
    stopped: str | None = None
    fits: list[str] = []
    for query in waiting(plan)[: plan.per_day]:
        if company_search.used_this_month(session) >= settings.search_monthly_limit * SHARE:
            stopped = "Most of this month's free searches are used. The rest are kept for you."
            break
        try:
            found = company_search.find(
                session, settings, queries=[query], industry=query,
                places=plan.places, country=plan.country_code,
            )
        except SearchError as exc:
            stopped = str(exc)
            break
        searched += found["searches_used"]
        reused += found["searches_reused"]
        seen += len(found["websites"])
        fits += [
            w.domain for w in found["websites"]
            if w.known_as is None and w.domain not in fits
            and (w.place_seen or w.domain.endswith(ending))
        ]
        plan.done = [*plan.done, query]
        session.commit()

    if plan.shopify_only:
        fits = [d for d in fits[:MAX_LOOKS] if _is_shopify(session, d)]
    if fits:
        brief = _brief_for(session, plan, len(fits))
        old = brief.company_filters.get("websites") or []
        fits = [d for d in fits if d not in old]
    if fits:
        brief.company_filters = {**brief.company_filters, "websites": [*old, *fits]}
        start_run(session, brief, websites=fits)

    plan.last_result = {
        "searched": searched, "reused": reused, "websites_seen": seen, "websites_added": len(fits),
        "stopped": stopped,
    }
    log.info("auto_search.done", plan=str(plan.id), **plan.last_result)
    return plan.last_result


def after_reading(session: Session, brief: Brief) -> dict:
    """Learn names from the saved pages; set aside what is outside the plan's area."""
    plan = session.scalar(select(AutoSearch).where(AutoSearch.brief_id == brief.id))
    learned = aside = 0
    for org_id in organization_ids(session, brief.id):
        org = session.get(Organization, org_id)
        if org is None or org.status not in (OrgStatus.QUALIFIED, OrgStatus.ACTIVE):
            continue
        saved = site_facts.pages(session, org)
        if not saved:
            continue
        learned += bool(site_facts.learn(session, org, saved))
        if plan and not site_facts.mentions(" ".join(text for _, text in saved), plan.places):
            org.status = OrgStatus.ARCHIVED
            aside += 1
        session.commit()
    if plan:
        plan.last_result = {**(plan.last_result or {}), "set_aside": aside}
    return {"learned": learned, "set_aside": aside}
