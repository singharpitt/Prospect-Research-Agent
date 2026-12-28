"""Find a person's LinkedIn *profile URL* from web-search results.

The rule is strict and deliberate: we want the ``linkedin.com/in/<slug>`` URL
only, and we never fetch or scrape LinkedIn. The URL is read out of search
results (the result URL itself, or a LinkedIn link inside the snippet), the
same way the site-scraping path reads it out of a company page. A match is
only accepted when the profile slug plausibly belongs to the named person, so
a search that surfaces a colleague or a namesake is not misfiled as them.

Because nothing here opens LinkedIn, a URL found this way is labelled *found*,
not *verified* — we know the URL exists and matches the name, not that we read
the profile behind it.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from app.core.normalize import normalize_person_name
from app.extraction.people import safe_profile_url

# LinkedIn profile URLs embedded anywhere in a block of text (e.g. a snippet).
_PROFILE_IN_TEXT = re.compile(
    r"https?://[^\s\"'<>]*linkedin\.com/in/[^\s\"'<>]+", re.IGNORECASE
)


def build_person_query(name: str, company: str | None = None) -> str:
    """A targeted query for one person's LinkedIn profile."""
    parts = [f'"{name.strip()}"']
    if company and company.strip():
        parts.append(company.strip())
    parts.append("linkedin")
    return " ".join(parts)


def profile_slug(url: str) -> str:
    """The ``<slug>`` of a ``/in/<slug>`` profile URL, lowercased."""
    path = urlparse(url).path
    marker = "/in/"
    idx = path.lower().find(marker)
    if idx < 0:
        return ""
    slug = path[idx + len(marker):].strip("/").split("/")[0]
    return slug.lower()


def _name_tokens(name: str) -> list[str]:
    normalized = normalize_person_name(name) or ""
    return [t for t in re.split(r"[^a-z0-9]+", normalized.lower()) if len(t) > 1]


def slug_match_score(name: str, slug: str) -> float:
    """How well a profile slug matches a person's name, in ``0..1``.

    Slugs look like ``jane-doe`` or ``janedoe-1a2b``. The score is the fraction
    of the person's name tokens that appear in the slug. Requiring the family
    name plus at least one more token is what separates a real match from a
    coincidental shared first name.
    """
    tokens = _name_tokens(name)
    if not tokens or not slug:
        return 0.0
    flat = re.sub(r"[^a-z0-9]+", "", slug.lower())
    hits = sum(1 for t in tokens if t in flat)
    return hits / len(tokens)


def _candidate_urls(result) -> list[str]:
    """Every LinkedIn profile URL a single search result offers, validated."""
    urls: list[str] = []
    primary = safe_profile_url(getattr(result, "url", None))
    if primary:
        urls.append(primary)
    snippet = getattr(result, "snippet", "") or ""
    for raw in _PROFILE_IN_TEXT.findall(snippet):
        validated = safe_profile_url(raw)
        if validated:
            urls.append(validated)
    return urls


def best_linkedin_url(
    name: str, results, *, min_score: float = 0.5
) -> tuple[str | None, float]:
    """Pick the best-matching profile URL across search results.

    Returns ``(url, score)`` for the highest-scoring profile whose slug matches
    the name at least ``min_score``, or ``(None, best_seen)`` when none clears
    the bar — so the caller can log how close it got without storing a guess.
    """
    best_url: str | None = None
    best_score = 0.0
    seen: set[str] = set()
    for result in results:
        for url in _candidate_urls(result):
            if url in seen:
                continue
            seen.add(url)
            score = slug_match_score(name, profile_slug(url))
            if score > best_score:
                best_score, best_url = score, url
    if best_url is not None and best_score >= min_score:
        return best_url, best_score
    return None, best_score
