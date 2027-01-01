"""The person.find_linkedin handler (search-based, opt-in)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.core.search import NullSearchBackend, SearchResult
from app.models.organization import Organization
from app.models.person import Person
from app.workers.handlers import person_linkedin as handler

pytestmark = pytest.mark.integration


class _FakeBackend:
    name = "fake"
    cost_per_query = 0.0

    def __init__(self, results):
        self._results = results

    def search(self, query, *, limit):
        return self._results


def _person(db):
    org = Organization(
        canonical_name="Acme Corp", normalized_name="acme corp", name_block_key="acme"
    )
    db.add(org)
    db.flush()
    person = Person(
        organization_id=org.id, full_name="Jane Doe", normalized_name="jane doe"
    )
    db.add(person)
    db.flush()
    return person


def _job(person_id):
    return SimpleNamespace(payload={"person_id": str(person_id)})


def _settings(enabled=True):
    return SimpleNamespace(linkedin_search_enabled=enabled, search_max_results=10, search_monthly_limit=1000)


def test_disabled_is_a_noop(db, monkeypatch):
    person = _person(db)
    monkeypatch.setattr(handler, "get_settings", lambda: _settings(enabled=False))
    out = handler.find_linkedin(db, _job(person.id))
    assert out["skipped"] == "linkedin_search disabled"
    assert person.linkedin_url is None


def test_null_backend_is_a_noop(db, monkeypatch):
    person = _person(db)
    monkeypatch.setattr(handler, "get_settings", lambda: _settings())
    monkeypatch.setattr(handler, "get_search_backend", lambda _s: NullSearchBackend())
    out = handler.find_linkedin(db, _job(person.id))
    assert out["skipped"] == "no search backend configured"


def test_found_sets_url_and_records_evidence(db, monkeypatch):
    person = _person(db)
    backend = _FakeBackend([
        SearchResult("x", "https://www.linkedin.com/in/jane-smith"),  # wrong person
        SearchResult("y", "https://www.linkedin.com/in/jane-doe"),    # correct
    ])
    monkeypatch.setattr(handler, "get_settings", lambda: _settings())
    monkeypatch.setattr(handler, "get_search_backend", lambda _s: backend)

    out = handler.find_linkedin(db, _job(person.id))
    assert out["found"] is True
    assert person.linkedin_url == "https://www.linkedin.com/in/jane-doe"

    from app.models.evidence import Evidence
    from sqlalchemy import select

    ev_row = db.scalar(
        select(Evidence).where(
            Evidence.subject_id == person.id,
            Evidence.attribute == "person.linkedin_url",
        )
    )
    assert ev_row is not None
    # Found, not verified: heuristic confidence, never a "structured field".
    assert ev_row.confidence < 0.95


def test_no_match_leaves_url_blank(db, monkeypatch):
    person = _person(db)
    backend = _FakeBackend([SearchResult("x", "https://www.linkedin.com/in/bob-jones")])
    monkeypatch.setattr(handler, "get_settings", lambda: _settings())
    monkeypatch.setattr(handler, "get_search_backend", lambda _s: backend)

    out = handler.find_linkedin(db, _job(person.id))
    assert out["found"] is False
    assert person.linkedin_url is None


def test_already_has_url_skips(db, monkeypatch):
    person = _person(db)
    person.linkedin_url = "https://www.linkedin.com/in/jane-doe"
    db.flush()
    monkeypatch.setattr(handler, "get_settings", lambda: _settings())
    out = handler.find_linkedin(db, _job(person.id))
    assert out["skipped"] == "already has a linkedin_url"
