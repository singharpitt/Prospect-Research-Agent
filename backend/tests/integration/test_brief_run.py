"""The brief.run handler: search -> candidate domains -> pipeline hand-off."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.search import SearchResult
from app.models.brief import Brief, BriefRun, BriefRunStatus
from app.models.evidence import Source
from app.models.ops import Job
from app.workers.handlers import brief_run as handler

pytestmark = pytest.mark.integration


class _FakeBackend:
    name = "fake"
    cost_per_query = 0.0

    def __init__(self, results):
        self._results = results
        self.calls: list[str] = []

    def search(self, query, *, limit):
        self.calls.append(query)
        return self._results


def _make_brief(db, **over):
    data = dict(
        name="Fake brief",
        status="active",
        geography={"country": "IN", "regions": ["all"], "cities": ["all"]},
        target_roles=["founder"],
        wanted_fields=["company_email"],
        field_strictness={"company_email": "keep_blank"},
        company_filters={"keywords": ["d2c skincare"], "name_excludes": [], "size_band": None},
        company_limit=10,
        budget_cap=0,
        size_is_hard_gate=False,
    )
    data.update(over)
    brief = Brief(**data)
    db.add(brief)
    db.flush()
    run = BriefRun(brief_id=brief.id, status=BriefRunStatus.RUNNING.value)
    db.add(run)
    db.flush()
    return brief, run


def _job(run_id, brief_id):
    return SimpleNamespace(payload={"brief_run_id": str(run_id), "brief_id": str(brief_id)})


def test_results_become_a_brief_source_and_discovery(db, monkeypatch):
    results = [
        SearchResult("Acme", "https://acme-corp.example/about"),
        SearchResult("Beta", "https://betastartup.io/"),
        SearchResult("A LinkedIn page", "https://www.linkedin.com/company/acme"),
    ]
    backend = _FakeBackend(results)
    monkeypatch.setattr(handler, "get_search_backend", lambda _s: backend)

    brief, run = _make_brief(db)
    out = handler.run_brief(db, _job(run.id, brief.id))
    db.flush()

    # Handing websites over is the start of the work, not the end of it.
    assert run.status == BriefRunStatus.RUNNING.value
    assert run.finished_at is None
    assert db.scalar(select(Job).where(Job.job_type == "brief.track")) is not None
    assert out["backend"] == "fake"
    assert out["queries_run"] == 1
    # linkedin.com filtered out; the two company domains kept.
    source = db.scalar(select(Source).where(Source.key == f"brief:{brief.id}"))
    assert source is not None
    assert "linkedin.com" not in source.config["domains"]
    assert "betastartup.io" in source.config["domains"]
    assert out["domains_found"] == len(source.config["domains"]) >= 1

    # Discovery was enqueued for the brief source.
    discover = db.scalar(
        select(Job).where(Job.job_type == "source.discover")
    )
    assert discover is not None
    assert discover.payload["brief_id"] == str(brief.id)


def test_nothing_to_read_fails_and_says_what_to_do(db, monkeypatch):
    from app.core.search import NullSearchBackend

    monkeypatch.setattr(handler, "get_search_backend", lambda _s: NullSearchBackend())
    brief, run = _make_brief(db)

    out = handler.run_brief(db, _job(run.id, brief.id))

    assert run.status == BriefRunStatus.FAILED.value
    assert run.finished_at is not None
    assert "Paste company websites" in run.last_error
    assert out["domains_found"] == 0
    # No brief source created when nothing was found.
    assert db.scalar(select(Source).where(Source.key == f"brief:{brief.id}")) is None


def test_budget_cap_zero_blocks_a_paid_backend(db, monkeypatch):
    paid = _FakeBackend([SearchResult("Acme", "https://acme-corp.example/")])
    paid.cost_per_query = 1.0  # type: ignore[attr-defined]
    monkeypatch.setattr(handler, "get_search_backend", lambda _s: paid)

    brief, run = _make_brief(db, budget_cap=0)
    out = handler.run_brief(db, _job(run.id, brief.id))

    assert run.status == BriefRunStatus.SUCCEEDED.value
    assert out["queries_run"] == 0  # could not afford a single paid query
    assert out["budget_stopped"] is True
    assert float(run.budget_spent) == 0.0
    assert len(paid.calls) == 0


def test_searches_of_a_brief_count_and_stop_at_the_monthly_limit(db, monkeypatch):
    from app.config import get_settings
    from app.core import company_search
    from app.models.outreach import WebSearch

    backend = _FakeBackend([SearchResult(title="Invented", url="https://invented.example.com/", snippet="")])
    monkeypatch.setattr(handler, "get_search_backend", lambda _s: backend)
    brief, run = _make_brief(db)
    out = handler.run_brief(db, _job(run.id, brief.id))
    assert out["queries_run"] and company_search.used_this_month(db) == len(backend.calls)

    db.query(WebSearch).delete()
    db.add(WebSearch(provider="x", query_key="k", results=[],
                     credits=get_settings().search_monthly_limit))
    backend.calls.clear()
    brief, run = _make_brief(db)
    handler.run_brief(db, _job(run.id, brief.id))
    assert backend.calls == []
    assert run.status == BriefRunStatus.FAILED and "free searches are used" in run.last_error
