"""Turn a validated Brief into a bounded list of web-search queries.

Company discovery searches on *what* (the company's keywords) crossed with
*where* (the most specific geography level the brief pins down). Roles are not
used here — they describe the people to find once a company exists, which is a
later stage. The result is deduplicated and capped, so one brief can never fan
out into an unbounded crawl regardless of how many keywords and cities it names.
"""

from __future__ import annotations

from app.core.brief import ALL, level_is_all


def _locations(geography: dict) -> list[str]:
    """The places to search, most specific level the brief actually pins.

    Cities win over regions win over the bare country, because a narrower
    query returns more relevant companies and burns less budget. ``"all"`` at a
    level means "no filter there", so it falls through to the next level up.
    """
    country = geography["country"]
    cities = geography.get("cities") or []
    regions = geography.get("regions") or []

    if cities and not level_is_all(cities):
        return [f"{c}, {country}" for c in cities if c != ALL]
    if regions and not level_is_all(regions):
        return [f"{r}, {country}" for r in regions if r != ALL]
    return [country]


def build_queries(brief, *, max_queries: int) -> list[str]:
    """Return up to ``max_queries`` deduplicated search strings for the brief."""
    geography = brief.geography or {}
    if not geography.get("country"):
        return []

    filters = brief.company_filters or {}
    keywords = [k for k in (filters.get("keywords") or []) if k.strip()]
    locations = _locations(geography)

    queries: list[str] = []
    seen: set[str] = set()

    def push(text: str) -> None:
        text = " ".join(text.split()).strip()
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            queries.append(text)

    for location in locations:
        if keywords:
            for kw in keywords:
                push(f"{kw} companies in {location}")
        else:
            # No keyword to narrow by: a weak query, but still something the
            # operator can refine once they see the yield.
            push(f"companies in {location}")

    return queries[:max_queries]
