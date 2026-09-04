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

from app.models.evidence import RawDocument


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
) -> list[RawDocument]:
    """The best copy of each distinct URL for one organization.

    ``prefer`` moves matching documents to the front without dropping the rest —
    used to put the page about a specific person ahead of the company's largest
    marketing page, which is otherwise what a size ordering selects.

    Ordering is deterministic: preferred first, then largest, then URL.
    """
    rows = session.execute(
        select(RawDocument).where(RawDocument.organization_id == organization_id)
    ).scalars().all()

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
