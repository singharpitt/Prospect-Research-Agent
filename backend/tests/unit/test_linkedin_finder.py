"""The search-based LinkedIn profile URL finder (no LinkedIn fetching)."""

from __future__ import annotations

from app.core.linkedin_finder import (
    best_linkedin_url,
    build_person_query,
    profile_slug,
    slug_match_score,
)
from app.core.search import SearchResult


def test_query_includes_name_and_company():
    q = build_person_query("Jane Doe", "Acme Corp")
    assert '"Jane Doe"' in q and "Acme Corp" in q and "linkedin" in q


def test_profile_slug():
    assert profile_slug("https://www.linkedin.com/in/jane-doe/") == "jane-doe"
    assert profile_slug("https://linkedin.com/in/janedoe-1a2b?x=1") == "janedoe-1a2b"
    assert profile_slug("https://example.com/about") == ""


def test_slug_match_score():
    assert slug_match_score("Jane Doe", "jane-doe") == 1.0
    assert slug_match_score("Jane Doe", "janedoe-1a2b") == 1.0
    # Shared first name only -> partial, below the default bar.
    assert slug_match_score("Jane Doe", "jane-smith") == 0.5
    assert slug_match_score("Jane Doe", "someone-else") == 0.0


def test_best_url_picks_the_matching_profile():
    results = [
        SearchResult("x", "https://www.linkedin.com/in/jane-smith"),  # wrong person
        SearchResult("y", "https://www.linkedin.com/in/jane-doe"),    # right person
        SearchResult("z", "https://acme.example/team"),               # not linkedin
    ]
    url, score = best_linkedin_url("Jane Doe", results)
    assert url == "https://www.linkedin.com/in/jane-doe"
    assert score == 1.0


def test_best_url_reads_from_snippet():
    results = [
        SearchResult(
            "Acme team", "https://acme.example/about",
            snippet="Jane leads sales. Profile: https://linkedin.com/in/jane-doe here.",
        )
    ]
    url, _ = best_linkedin_url("Jane Doe", results)
    assert url == "https://linkedin.com/in/jane-doe"


def test_no_match_returns_none_with_best_seen():
    results = [SearchResult("x", "https://www.linkedin.com/in/bob-jones")]
    url, score = best_linkedin_url("Jane Doe", results)
    assert url is None
    assert score == 0.0


def test_non_http_scheme_rejected():
    # safe_profile_url must reject a javascript: URL even though it contains /in/.
    results = [SearchResult("x", "javascript:fetch('x')//linkedin.com/in/jane-doe")]
    url, _ = best_linkedin_url("Jane Doe", results)
    assert url is None
