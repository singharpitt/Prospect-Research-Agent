"""The whole world, a few searches a day.

Each day the next industries and countries are searched, new websites that show
the country are added to that country's own brief, and the brief reads them.
Nothing is ever sent to anybody.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core import company_search, site_facts, world
from app.core.auto_search import EVERY, SHARE, brief_for
from app.core.brief_run import is_running, start_run
from app.core.icp import WORLD_PROFILE, ensure_world_profile
from app.core.search import SearchError
from app.jobq import enqueue
from app.logging_setup import get_logger
from app.models.base import JobStatus, OrgStatus
from app.models.brief import Brief
from app.models.ops import Job
from app.models.organization import Organization
from app.models.world import WorldCell, WorldSearch

log = get_logger(__name__)


def settings_row(session: Session) -> WorldSearch:
    """The saved settings, or the defaults, not saved yet."""
    return session.get(WorldSearch, 1) or WorldSearch(
        id=1, enabled=False, per_day=22, industries_off=[], countries_off=[])


def is_searching(session: Session) -> bool:
    """A world job is waiting or running."""
    return session.scalar(select(Job.id).where(
        Job.job_type == "world.search",
        Job.status.in_((JobStatus.PENDING.value, JobStatus.RUNNING.value)),
    ).limit(1)) is not None


def enqueue_world(session: Session, *, by_hand: bool = False) -> bool:
    """False when the world is being searched already."""
    if is_searching(session):
        return False
    enqueue(session, "world.search", {"by_hand": by_hand}, priority=70.0 if by_hand else 40.0,
            dedup_key="world.search", max_attempts=2)
    return True


def enqueue_due_world(session: Session, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    due = session.scalar(select(WorldSearch.id).where(
        WorldSearch.enabled.is_(True),
        or_(WorldSearch.last_run_at.is_(None), WorldSearch.last_run_at <= now - EVERY),
    ))
    return int(due is not None and enqueue_world(session))


def history(session: Session) -> list[tuple[WorldCell, int]]:
    """Each search done, with how many of its companies can be reached."""
    cells = session.scalars(select(WorldCell).order_by(WorldCell.searched_at, WorldCell.id)).all()
    wanted = {d for cell in cells for d in cell.domains}
    # Rejected and merged companies are in no list, so they are not counted either.
    reachable = set(session.scalars(select(Organization.primary_domain).where(
        Organization.primary_domain.in_(wanted),
        Organization.status.not_in((OrgStatus.ARCHIVED, OrgStatus.MERGED, OrgStatus.REJECTED)),
        or_(Organization.phone.is_not(None), Organization.contact_email.is_not(None)),
    ))) if wanted else set()
    return [(cell, sum(d in reachable for d in cell.domains)) for cell in cells]


def industry_of(session: Session) -> dict[str, str]:
    """Each website kept, and the industry whose search found it."""
    return {
        domain: industry
        for industry, domains in session.execute(
            select(WorldCell.industry, WorldCell.domains)
            .order_by(WorldCell.searched_at.desc(), WorldCell.id))
        for domain in domains
    }


def _briefs(session: Session, code: str | None = None) -> list[Brief]:
    """World briefs, newest first."""
    query = select(Brief).where(Brief.notes == world.WORLD_NOTE)
    if code:
        query = query.where(Brief.geography["country"].astext == code)
    return list(session.scalars(query.order_by(Brief.created_at.desc(), Brief.id)))


def _add(session: Session, code: str, fits: list[str]) -> tuple[Brief, list[str]]:
    """Put websites on the country's brief; returns the ones it did not have."""
    ensure_world_profile(session)
    current = next(iter(_briefs(session, code)), None)
    brief = brief_for(
        session, current, f"World: {world.COUNTRY[code].name}", len(fits),
        country=code, icp_profile_key=WORLD_PROFILE, notes=world.WORLD_NOTE,
    )
    old = brief.company_filters.get("websites") or []
    new = [d for d in fits if d not in old]
    brief.company_filters = {**brief.company_filters, "websites": [*old, *new]}
    return brief, new


def run(session: Session, settings: Settings) -> dict:
    """Search the next few cells and start reading what fits."""
    row = settings_row(session)
    session.add(row)
    # Before the first search, so a restart in the middle waits for tomorrow.
    row.last_run_at = datetime.now(timezone.utc)
    session.commit()

    # Websites kept but not handed to a reading yet, by brief. Saved with each
    # search, so that a restart in the middle does not lose them.
    unread: dict[str, list[str]] = dict((row.last_result or {}).get("unread") or {})
    busy = {
        b.geography["country"] for b in _briefs(session) if is_running(session, b.id)
    }
    done = history(session)
    kept = {d for cell, _ in done for d in cell.domains}
    cells = world.next_cells(
        [(c.industry, c.country_code, c.city, got) for c, got in done], row.per_day,
        industries_off=row.industries_off, countries_off={*row.countries_off, *busy},
    )

    result = {"searched": 0, "reused": 0, "websites_seen": 0, "websites_added": 0, "stopped": None}
    for cell in cells:
        if company_search.used_this_month(session) >= settings.search_monthly_limit * SHARE:
            result["stopped"] = (
                "Most of this month's free searches are used. The rest are kept for you.")
            break
        country = world.COUNTRY[cell.country]
        query = world.query_for(cell)
        try:
            found = company_search.find(
                session, settings, queries=[query], industry=world.INDUSTRY[cell.industry].phrase,
                places=country.places, country=cell.country,
            )
        except SearchError as exc:
            result["stopped"] = str(exc)
            break
        # Whole words: "Oman" must not be found in "woman".
        fits = [
            w.domain for w in found["websites"]
            if w.known_as is None and w.domain not in kept and (
                world.ending_matches(country, w.domain)
                or site_facts.mentions(f"{w.title} {w.snippet}", country.places))
        ]
        if fits:
            brief, new = _add(session, cell.country, fits)
            unread[str(brief.id)] = [*unread.get(str(brief.id), []), *new]
            kept.update(fits)
        session.add(WorldCell(
            industry=cell.industry, country_code=cell.country, city=cell.city, query=query,
            searched_at=datetime.now(timezone.utc),
            websites_seen=len(found["websites"]), domains=fits,
        ))
        result["searched"] += found["searches_used"]
        result["reused"] += found["searches_reused"]
        result["websites_seen"] += len(found["websites"])
        result["websites_added"] += len(fits)
        row.last_result = {**result, "unread": dict(unread)}
        session.commit()

    row.last_result = {**result, "unread": unread}
    hand_over(session)
    log.info("world_search.done", **result)
    return result


def hand_over(session: Session) -> int:
    """Start reading the websites kept and not read yet; returns the readings started."""
    row = settings_row(session)
    unread: dict[str, list[str]] = dict((row.last_result or {}).get("unread") or {})
    started = 0
    for brief_id, domains in list(unread.items()):
        brief = session.get(Brief, brief_id)
        if brief is not None and is_running(session, brief.id):
            continue
        if brief is not None and domains:
            start_run(session, brief, websites=domains)
            started += 1
        del unread[brief_id]
    if row.last_result is not None:
        row.last_result = {**row.last_result, "unread": unread}
    return started
