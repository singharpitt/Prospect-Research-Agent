"""Finding company websites for an industry and a place, for the operator to pick.

Nothing here is read or stored as a company. The operator ticks websites, those
go into a brief, and the brief reads them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.domain_inference import is_plausible_company_domain
from app.core.normalize import registrable_domain
from app.core.search import DIRECTORY_SITES, SearchError, SearchResult, get_search_backend
from app.models.base import DomainStatus, OrgStatus
from app.models.organization import Domain, Organization
from app.models.outreach import WebSearch

REUSE_FOR = timedelta(days=30)
MAX_QUERIES = 8
#: A search that adds fewer new websites than this says the next will add none.
WORTH_CONTINUING = 3


def suggest(industry: str, place: str) -> list[str]:
    industry, place = " ".join(industry.split()), " ".join(place.split())
    return [
        f"{industry} manufacturers in {place}",
        f"{industry} company {place} contact us",
        f"{industry} supplier and exporter {place}",
        f"{industry} factory {place} about us founder",
    ]


def used_this_month(session: Session, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return int(session.scalar(
        select(func.coalesce(func.sum(WebSearch.credits), 0))
        .where(WebSearch.created_at >= start)
    ) or 0)


def ask(
    session: Session, backend, settings: Settings, query: str, country: str
) -> tuple[list[SearchResult], bool]:
    """One search, from the last 30 days' answers when it was asked before.

    Every search in the app goes through here, because this is what counts it
    against the month (D-102). True means an old answer was used.
    """
    key = f"{country}|{' '.join(query.lower().split())}"[:512]
    kept = session.scalar(
        select(WebSearch).where(
            WebSearch.query_key == key, WebSearch.provider == backend.name,
            WebSearch.created_at >= datetime.now(timezone.utc) - REUSE_FOR,
        ).order_by(WebSearch.created_at.desc()).limit(1)
    )
    if kept is not None:
        return [SearchResult(**r) for r in kept.results], True
    if used_this_month(session) >= settings.search_monthly_limit:
        raise SearchError(
            f"This month's {settings.search_monthly_limit:,} free searches are used. "
            "They start again on the 1st."
        )
    limit = settings.search_max_results
    with_country = getattr(backend, "ask", None)
    results = (
        with_country(query, limit=limit, country=country) if with_country
        else backend.search(query, limit=limit)
    )
    session.add(WebSearch(
        provider=backend.name, query_key=key,
        results=[{"title": r.title, "url": r.url, "snippet": r.snippet} for r in results],
    ))
    session.commit()
    return results, False


@dataclass
class Found:
    domain: str
    title: str
    snippet: str
    query: str
    place_seen: bool
    industry_seen: bool
    known_as: str | None = None


def _words(text: str) -> set[str]:
    # A plural and its singular are one word here: "carpets" must match "carpet".
    return {w.rstrip("s") for w in re.findall(r"[^\W\d_]{3,}", text.lower())}


def find(
    session: Session, settings: Settings, *, queries: list[str], industry: str,
    places: list[str], country: str,
) -> dict:
    backend = get_search_backend(settings)
    if backend.name == "none":
        raise SearchError("No search service is connected.")
    found: dict[str, Found] = {}
    asked = reused = 0
    stopped: str | None = None
    wanted = _words(industry)
    for number, query in enumerate(queries):
        try:
            results, from_store = ask(session, backend, settings, query, country)
        except SearchError as exc:
            # What earlier searches found is still worth showing.
            if not found:
                raise
            stopped = str(exc)
            break
        asked, reused = asked + (not from_store), reused + from_store
        before = len(found)
        for hit in results:
            domain = registrable_domain(urlparse(hit.url).hostname or "")
            if (
                not domain or domain in found or domain in DIRECTORY_SITES
                or not is_plausible_company_domain(domain)
            ):
                continue
            text = f"{hit.title} {hit.snippet}"
            found[domain] = Found(
                domain=domain, title=hit.title[:200], snippet=hit.snippet[:300], query=query,
                place_seen=any(p.lower() in text.lower() for p in places),
                industry_seen=bool(wanted & _words(f"{text} {domain}")),
            )
        if len(found) - before < WORTH_CONTINUING and number < len(queries) - 1:
            stopped = "The last search found almost nothing new, so the rest were not needed."
            break

    if found:
        for domain, name in session.execute(
            select(Domain.registrable_domain, Organization.canonical_name)
            .join(Organization, Organization.id == Domain.organization_id)
            .where(
                Domain.registrable_domain.in_(found), Domain.status != DomainStatus.REJECTED,
                Organization.status != OrgStatus.MERGED,
            )
        ):
            found[domain].known_as = name
    # Best supported first; order within a group is the search service's own.
    ranked = sorted(found.values(), key=lambda f: -(f.place_seen + f.industry_seen))
    return {
        "websites": ranked, "searches_used": asked, "searches_reused": reused,
        "stopped": stopped,
    }
