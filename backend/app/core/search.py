"""Pluggable web-search backend for brief discovery.

Discovery needs a way to turn "companies like this, here" into candidate
websites. That means a web-search API. Every usable search API costs money or
needs a key, which collides with the ₹0-recurring constraint — so the backend
is pluggable and defaults to *none*:

- ``NullSearchBackend`` (the default) returns nothing and costs nothing. A
  brief run still completes; it just discovers no new companies through search
  and says so. This keeps the ₹0 promise literally true out of the box.
- ``TavilySearchBackend`` calls Tavily, free up to 1,000 searches a month.
  :mod:`app.core.company_search` counts them and reuses recent answers.
- ``BraveSearchBackend`` calls the Brave Search API, which has a free tier.
  It is used only when ``search_provider="brave"`` and a key are configured.

The host for any real backend is fixed in code (never taken from a brief), so
this is not an SSRF surface: a brief controls the query text, not the endpoint.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import httpx

from app.config import Settings
from app.logging_setup import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class SearchResult:
    """One web-search hit: enough to find a company's own site."""

    title: str
    url: str
    snippet: str = ""


class SearchBackend(Protocol):
    """A source of web-search results. Implementations must be side-effect free
    beyond the network call, and must never raise for an empty result."""

    #: Stable identifier, recorded on the brief run for provenance.
    name: str
    #: Cost charged to the brief budget per ``search()`` call.
    cost_per_query: float

    def search(self, query: str, *, limit: int) -> list[SearchResult]:
        ...


class NullSearchBackend:
    """The ₹0 default: no backend configured, so no results and no cost."""

    name = "none"
    cost_per_query = 0.0

    def search(self, query: str, *, limit: int) -> list[SearchResult]:  # noqa: ARG002
        log.info("search.null_backend", query=query[:120])
        return []


class BraveSearchBackend:
    """Brave Search API backend (has a free tier). Key required."""

    name = "brave"
    _ENDPOINT = "https://api.search.brave.com/res/v1/web/search"

    def __init__(self, api_key: str, cost_per_query: float, timeout: float = 15.0) -> None:
        if not api_key:
            raise ValueError("BraveSearchBackend requires an API key")
        self._api_key = api_key
        self.cost_per_query = float(cost_per_query)
        self._timeout = timeout

    def search(self, query: str, *, limit: int) -> list[SearchResult]:
        headers = {
            "Accept": "application/json",
            "X-Subscription-Token": self._api_key,
        }
        params = {"q": query, "count": max(1, min(20, limit))}
        try:
            resp = httpx.get(
                self._ENDPOINT, headers=headers, params=params, timeout=self._timeout
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:  # noqa: BLE001
            # A search failure must not kill the whole run; log and yield none.
            log.warning("search.brave_failed", error=str(exc)[:300], query=query[:120])
            return []

        hits = (data.get("web") or {}).get("results") or []
        out: list[SearchResult] = []
        for hit in hits:
            url = hit.get("url")
            if not url:
                continue
            out.append(
                SearchResult(
                    title=str(hit.get("title") or ""),
                    url=str(url),
                    snippet=str(hit.get("description") or ""),
                )
            )
        return out


#: Directories, marketplaces and social sites. Named to the search service so
#: they do not use up places in the answer.
DIRECTORY_SITES = (
    "indiamart.com", "tradeindia.com", "exportersindia.com", "justdial.com",
    "indianyellowpages.com", "dial4trade.com", "sulekha.com", "textileinfomedia.com",
    "zaubacorp.com", "tofler.in", "thecompanycheck.com", "indiafilings.com",
    "findglocal.com", "indianbusinessportal.in", "kompass.com", "alibaba.com",
    "aliexpress.com", "amazon.com", "amazon.in", "flipkart.com", "yelp.com",
    "yellowpages.com", "europages.com", "dnb.com", "crunchbase.com", "zoominfo.com",
    "clutch.co", "goodfirms.co", "facebook.com", "linkedin.com", "instagram.com",
    "youtube.com", "x.com", "twitter.com", "pinterest.com", "quora.com", "reddit.com",
    "wikipedia.org", "scribd.com", "slideshare.net", "issuu.com", "about.me",
    "tistory.com", "substack.com", "medium.com", "hackmd.io", "glassdoor.com",
    "seair.co.in", "infoisinfo.co.in", "leenkup.com", "bloomberg.com", "tracxn.com",
    "rocketreach.co", "b2bmap.com", "sourceready.com", "tradoi.com", "site123.me",
    "odoo.com", "real-estate.net.in", "messefrankfurt.com", "cepc.co.in",
    "ihgfdelhifair.in", "indiabusinesstoday.in", "newclothmarketonline.com",
    "ambitionbox.com", "indeed.com", "naukri.com",
)

#: Country names as Tavily spells them, for the countries most often searched.
#: Any other country is still named in the query text.
_TAVILY_COUNTRY = {
    "IN": "india", "US": "united states", "GB": "united kingdom", "DE": "germany",
    "FR": "france", "NL": "netherlands", "AU": "australia", "CA": "canada",
    "AE": "united arab emirates", "SG": "singapore", "NP": "nepal", "BD": "bangladesh",
    "LK": "sri lanka", "IT": "italy", "ES": "spain", "CH": "switzerland",
    "AT": "austria", "IE": "ireland", "ZA": "south africa", "NZ": "new zealand",
}


class SearchError(Exception):
    """The search service refused; the message is for the operator."""


class TavilySearchBackend:
    """Tavily search. The free plan allows 1,000 basic searches a month."""

    name = "tavily"
    _ENDPOINT = "https://api.tavily.com/search"

    def __init__(self, api_key: str, cost_per_query: float, timeout: float = 25.0) -> None:
        if not api_key:
            raise ValueError("TavilySearchBackend requires an API key")
        self._api_key = api_key
        self.cost_per_query = float(cost_per_query)
        self._timeout = timeout

    def ask(self, query: str, *, limit: int, country: str | None = None) -> list[SearchResult]:
        """Search, or raise SearchError saying what the operator can do."""
        payload = {
            "query": query[:400], "max_results": max(1, min(20, limit)),
            # One credit. "advanced" costs two.
            "search_depth": "basic", "exclude_domains": list(DIRECTORY_SITES),
        }
        if country in _TAVILY_COUNTRY:
            payload["country"] = _TAVILY_COUNTRY[country]
        try:
            resp = httpx.post(
                self._ENDPOINT, json=payload, timeout=self._timeout,
                headers={"Authorization": f"Bearer {self._api_key}"},
            )
        except httpx.HTTPError as exc:
            raise SearchError("The search service did not answer. Try again.") from exc
        if resp.status_code in (429, 432, 433):
            raise SearchError("The search service says its limit is reached. Try again later.")
        if resp.status_code in (401, 403):
            raise SearchError("The search service refused the key. Check SEARCH_API_KEY in .env.")
        if resp.status_code != 200:
            raise SearchError(f"The search service failed (code {resp.status_code}).")
        return [
            SearchResult(
                title=str(hit.get("title") or ""), url=str(hit["url"]),
                snippet=str(hit.get("content") or "")[:1000],
            )
            for hit in resp.json().get("results") or [] if hit.get("url")
        ]

    def search(self, query: str, *, limit: int) -> list[SearchResult]:
        try:
            return self.ask(query, limit=limit)
        except SearchError as exc:
            log.warning("search.tavily_failed", error=str(exc))
            return []


def get_search_backend(settings: Settings) -> SearchBackend:
    """Return the configured backend, or the null backend when none is set."""
    provider = (settings.search_provider or "").strip().lower()
    if provider in ("", "none", "null"):
        return NullSearchBackend()
    if provider == "tavily":
        if not settings.search_api_key:
            log.warning("search.tavily_no_key")
            return NullSearchBackend()
        return TavilySearchBackend(settings.search_api_key, settings.search_cost_per_query)
    if provider == "brave":
        if not settings.search_api_key:
            log.warning("search.brave_no_key")
            return NullSearchBackend()
        return BraveSearchBackend(settings.search_api_key, settings.search_cost_per_query)
    log.warning("search.unknown_provider", provider=provider)
    return NullSearchBackend()
