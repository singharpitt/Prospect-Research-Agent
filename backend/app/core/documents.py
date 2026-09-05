"""Choosing which stored pages an extractor should read.

`raw_documents` keeps a row per *fetch*, which is what an append-only evidence
store should do: re-running discovery must not erase what an earlier crawl saw.
The consequence is that the table is mostly duplicates — measured on the live
corpus, 1072 rows over 143 distinct URLs, seven and a half copies of each.

Every extractor reads a bounded window of that table, and the duplicates ate the
window. Thoughtbot has seven distinct URLs on disk and the contact strategies
saw one of them; Clearleft has thirteen and they saw four. The pages were
downloaded, paid for, and never read.

This module fixes the *read* path only. Nothing is deleted, no timestamp is
rewritten, and every provenance link on the rows that are skipped remains
exactly where it was — they are simply not the copy an extractor is handed.

**Which copy wins.** The largest, with the newest as the tiebreaker. Not simply
the newest: Dropbox once served a 477 KB about page and then a 142 KB one, and
reading only the latest lost eight buyers. A short copy is usually a truncation,
an error page, or a consent wall; among copies of comparable size the newest is
the current one.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.normalize import registrable_domain
from app.models.evidence import RawDocument
from app.models.organization import Domain, Organization


def company_hosts(session: Session, organization_id: Any) -> set[str]:
    """The registrable domains an organization actually speaks for.

    Its primary domain plus every domain row pointing at it. A company legitimately
    holds several — country sites, brands, a product domain that outlived the
    company name — so this is a set, not one string.

    Candidate domains count. A domain earns its row by being evidenced against
    the organization, and requiring `verified` here would silently strip the
    company's own pages from enrichment whenever verification had not run yet.
    What is excluded is everything with no domain row at all, which is exactly
    the third-party and personal hosts this guard exists to stop.
    """
    hosts: set[str] = set()

    primary = session.execute(
        select(Organization.primary_domain).where(Organization.id == organization_id)
    ).scalar_one_or_none()
    if primary:
        hosts.add(registrable_domain(primary) or primary.lower())

    for hostname, registrable in session.execute(
        select(Domain.hostname, Domain.registrable_domain).where(
            Domain.organization_id == organization_id
        )
    ).all():
        if registrable:
            hosts.add(registrable.lower())
        elif hostname:
            hosts.add(registrable_domain(hostname) or hostname.lower())

    return {h for h in hosts if h}


def speaks_for_company(document: RawDocument, hosts: set[str]) -> bool:
    """Is this page the company talking about itself?

    A second-hop page — a founder's personal site, a conference profile, a
    third-party write-up — is attached to the organization that led us to it,
    because that link is a real and useful fact. It is not the company speaking,
    so it cannot supply the company's own attributes.

    Measured cost of not having this: Thoughtbot's description was Twitch's and
    Clearleft's was Adactio's, each stored with provenance reading "the company's
    own meta description" (D-050).
    """
    if not hosts:
        # No known domain means nothing can be shown to belong to the company.
        # Refuse rather than guess: an unattributable description is the exact
        # failure this guard exists to prevent.
        return False

    # Both ends of the fetch count. `hostname` is where the response came from,
    # `url` is what we asked for -- and a company's own domain redirecting to
    # another host is that company saying the host speaks for it. Judging only
    # the landing host would have discarded the true descriptions of Redgate
    # (redgate.com -> red-gate.com), Getsafe (getsafe.de -> hellogetsafe.com)
    # and 37Signals (37signals.com -> basecamp.com), none of which is a second
    # hop: nothing was followed except the company's own redirect.
    for candidate in (document.hostname, _hostname_of(document.url)):
        host = (candidate or "").lower()
        if host and (registrable_domain(host) or host) in hosts:
            return True
    return False


def _hostname_of(url: str | None) -> str | None:
    """The host of a URL, or None if it has none."""
    if not url:
        return None
    from urllib.parse import urlsplit

    try:
        return urlsplit(url).hostname
    except ValueError:
        return None


def _quality(document: RawDocument) -> tuple:
    """Sort key for choosing between copies of one URL. Higher is better."""
    return (
        document.byte_size or 0,
        document.fetched_at or document.created_at,
        # A final, total tiebreaker so the choice is deterministic across runs
        # rather than depending on row order.
        str(document.id),
    )


def pick_best_per_url(documents: Iterable[RawDocument]) -> list[RawDocument]:
    """One document per distinct URL: the best copy of each."""
    best: dict[str, RawDocument] = {}
    for document in documents:
        key = document.url_canonical or str(document.id)
        current = best.get(key)
        if current is None or _quality(document) > _quality(current):
            best[key] = document
    return list(best.values())


def distinct_documents(
    session: Session,
    organization_id: Any,
    *,
    limit: int,
    html_only: bool = True,
    prefer: Callable[[RawDocument], bool] | None = None,
    company_owned_only: bool = False,
) -> list[RawDocument]:
    """The best copy of each distinct URL for one organization.

    ``prefer`` moves matching documents to the front without dropping the rest —
    used to put the page about a specific person ahead of the company's largest
    marketing page, which is otherwise what a size ordering selects.

    ``company_owned_only`` restricts the result to pages the company itself
    published. Required by anything deriving a *company* attribute; wrong for
    contact discovery, which exists precisely to follow the second hop.

    Ordering is deterministic: preferred first, then largest, then URL.
    """
    rows = session.execute(
        select(RawDocument).where(RawDocument.organization_id == organization_id)
    ).scalars().all()

    if company_owned_only:
        hosts = company_hosts(session, organization_id)
        rows = [d for d in rows if speaks_for_company(d, hosts)]

    if html_only:
        rows = [
            d for d in rows
            if not d.content_type or "html" in (d.content_type or "").lower()
        ]

    chosen = pick_best_per_url(rows)
    chosen.sort(
        key=lambda d: (
            0 if (prefer and prefer(d)) else 1,
            -(d.byte_size or 0),
            d.url_canonical or "",
        )
    )
    return chosen[:limit]


def distinct_url_count(session: Session, organization_id: Any) -> int:
    """How many distinct pages we hold for an organization."""
    from sqlalchemy import func

    return session.execute(
        select(func.count(func.distinct(RawDocument.url_canonical))).where(
            RawDocument.organization_id == organization_id
        )
    ).scalar_one()
