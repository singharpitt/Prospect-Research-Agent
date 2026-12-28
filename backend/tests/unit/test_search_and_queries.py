"""The pluggable search backend selection and brief query building."""

from __future__ import annotations

from types import SimpleNamespace

from app.core.brief_queries import build_queries
from app.core.search import (
    BraveSearchBackend,
    NullSearchBackend,
    get_search_backend,
)


def _settings(**over):
    base = dict(
        search_provider="",
        search_api_key="",
        search_cost_per_query=0.0,
        search_max_results=10,
        search_max_queries_per_run=40,
    )
    base.update(over)
    return SimpleNamespace(**base)


class TestBackendSelection:
    def test_default_is_null(self):
        backend = get_search_backend(_settings())
        assert isinstance(backend, NullSearchBackend)
        assert backend.search("anything", limit=10) == []
        assert backend.cost_per_query == 0.0

    def test_brave_without_key_falls_back_to_null(self):
        backend = get_search_backend(_settings(search_provider="brave"))
        assert isinstance(backend, NullSearchBackend)

    def test_brave_with_key(self):
        backend = get_search_backend(
            _settings(search_provider="brave", search_api_key="k", search_cost_per_query=0.5)
        )
        assert isinstance(backend, BraveSearchBackend)
        assert backend.cost_per_query == 0.5

    def test_unknown_provider_falls_back_to_null(self):
        backend = get_search_backend(_settings(search_provider="nope"))
        assert isinstance(backend, NullSearchBackend)


class TestQueryBuilding:
    def _brief(self, **over):
        base = dict(
            geography={"country": "IN", "regions": ["all"], "cities": ["all"]},
            company_filters={"keywords": ["d2c skincare"], "name_excludes": [], "size_band": None},
            company_limit=50,
        )
        base.update(over)
        return SimpleNamespace(**base)

    def test_cities_win_over_regions_and_country(self):
        brief = self._brief(
            geography={"country": "IN", "regions": ["Maharashtra"], "cities": ["Mumbai", "Pune"]}
        )
        qs = build_queries(brief, max_queries=40)
        assert qs == ["d2c skincare companies in Mumbai, IN", "d2c skincare companies in Pune, IN"]

    def test_regions_when_no_cities(self):
        brief = self._brief(
            geography={"country": "IN", "regions": ["Karnataka"], "cities": ["all"]}
        )
        qs = build_queries(brief, max_queries=40)
        assert qs == ["d2c skincare companies in Karnataka, IN"]

    def test_country_when_all(self):
        brief = self._brief()
        qs = build_queries(brief, max_queries=40)
        assert qs == ["d2c skincare companies in IN"]

    def test_no_keywords_uses_generic(self):
        brief = self._brief(company_filters={"keywords": [], "name_excludes": [], "size_band": None})
        qs = build_queries(brief, max_queries=40)
        assert qs == ["companies in IN"]

    def test_cap_and_dedup(self):
        brief = self._brief(
            geography={"country": "IN", "regions": ["all"], "cities": ["Mumbai", "Mumbai"]},
            company_filters={"keywords": ["a", "b", "c"], "name_excludes": [], "size_band": None},
        )
        qs = build_queries(brief, max_queries=2)
        assert len(qs) == 2  # capped
