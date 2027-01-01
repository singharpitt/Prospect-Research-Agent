"""Automatic searches: what is searched, what is kept, and when they stop."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core import auto_search, company_search
from app.core.evidence_store import store_fetch_result
from app.acquisition.http import FetchResult
from app.core.search import SearchResult
from app.models.auto_search import AutoSearch
from app.models.base import OrgStatus
from app.models.brief import Brief, BriefRun, BriefRunStatus
from app.models.ops import Job
from app.models.outreach import WebSearch
from tests.integration.test_outreach_day import _brief
from tests.integration.test_reviews_and_ops import _org, api  # noqa: F401

pytestmark = pytest.mark.integration
SETTINGS = SimpleNamespace(search_monthly_limit=1000, search_max_results=20)


class _Backend:
    name = "tavily"

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def ask(self, query, *, limit, country=None):
        self.asked.append(query)
        return [SearchResult(title=t, url=f"https://{d}/", snippet="") for d, t in self.answers.get(query, [])]


@pytest.fixture
def backend(monkeypatch):
    made = _Backend({
        "soap": [("soapyard.co.uk", "Soap Yard"), ("farsoap.com", "Far Soap of Ohio"),
                 ("nearsoap.com", "Near Soap, Leeds"), ("knownsoap.com", "Known Soap Leeds")],
        "tea": [("teabarn.co.uk", "Tea Barn")],
    })
    monkeypatch.setattr(company_search, "get_search_backend", lambda _s: made)
    return made


def _plan(db, **over):
    plan = AutoSearch(**{"name": "UK", "country_code": "GB", "places": ["Leeds"], "done": [],
                         "queries": ["soap", "tea", "jam"], "per_day": 1, **over})
    db.add(plan)
    db.commit()
    return plan


def _close_runs(db):
    for run in db.scalars(select(BriefRun)):
        run.status = BriefRunStatus.SUCCEEDED
    db.commit()


def test_each_day_takes_the_next_searches_and_reads_only_new_websites(db, backend):
    from app.workers.handlers.brief_run import run_brief

    _org(db, "Known Soap", primary_domain="knownsoap.com")
    from app.models.organization import Domain, Organization
    known = db.scalar(select(Organization))
    db.add(Domain(organization_id=known.id, hostname="knownsoap.com", registrable_domain="knownsoap.com"))
    plan = _plan(db)
    auto_search.run(db, SETTINGS, plan)
    brief = db.get(Brief, plan.brief_id)
    assert sorted(brief.company_filters["websites"]) == ["nearsoap.com", "soapyard.co.uk"]
    assert auto_search.run(db, SETTINGS, plan).get("skipped"), "waits for the last reading"
    _close_runs(db)

    assert auto_search.run(db, SETTINGS, plan)["websites_added"] == 1
    assert backend.asked == ["soap", "tea"]
    job = db.scalars(select(Job).where(Job.job_type == "brief.run").order_by(Job.created_at.desc())).first()
    assert job.payload["websites"] == ["teabarn.co.uk"]
    run_brief(db, job)
    from app.models.evidence import Source
    source = db.scalar(select(Source).where(Source.key == f"brief:{brief.id}"))
    assert source.config["domains"] == ["teabarn.co.uk"]
    assert len(brief.company_filters["websites"]) == 3


def test_it_leaves_searches_for_the_operator(db, backend):
    plan = _plan(db)
    db.add(WebSearch(provider="x", query_key="k", results=[], credits=800))
    db.commit()
    result = auto_search.run(db, SETTINGS, plan)
    assert backend.asked == [] and "kept for you" in result["stopped"]
    assert plan.done == []


def test_only_shops_on_shopify_are_kept_when_asked(db, backend, monkeypatch):
    def get(_s, url, **_kw):
        return SimpleNamespace(ok=True, text="cdn.shopify.com" if "soapyard" in url else "wordpress")
    monkeypatch.setattr(auto_search, "fetch", get)
    plan = _plan(db, shopify_only=True)
    auto_search.run(db, SETTINGS, plan)
    assert db.get(Brief, plan.brief_id).company_filters["websites"] == ["soapyard.co.uk"]


def test_it_is_due_once_a_day_while_searches_are_left(db):
    now = datetime.now(timezone.utc)
    plan = _plan(db)
    assert auto_search.enqueue_due(db, now) == 1
    assert auto_search.enqueue_due(db, now) == 0, "one at a time, waiting or running"
    db.query(Job).update({"status": "succeeded"})
    plan.last_run_at = now - timedelta(hours=2)
    db.commit()
    assert auto_search.enqueue_due(db, now) == 0
    plan.last_run_at = now - timedelta(hours=21)
    db.commit()
    assert auto_search.enqueue_due(db, now) == 1
    plan.enabled = False
    db.commit()
    assert auto_search.enqueue_due(db, now) == 0
    plan.enabled, plan.done = True, list(plan.queries)
    db.commit()
    assert auto_search.enqueue_due(db, now) == 0


def _page(db, org, text):
    content = (f"<html><head><title>{org.canonical_name}</title>"
               f"<meta property='og:site_name' content='Soap Yard'></head><body>{text}</body></html>").encode()
    url = f"https://{org.primary_domain}/"
    store_fetch_result(db, FetchResult(
        url=url, final_url=url, status_code=200, content=content, headers={},
        content_type="text/html", elapsed_ms=1, hostname=org.primary_domain), organization_id=org.id)


def test_reading_teaches_names_and_sets_aside_other_places(api, db, tmp_path, monkeypatch):  # noqa: F811
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "evidence_dir", str(tmp_path))
    near = _org(db, "Soapyard", primary_domain="soapyard.co.uk", contact_email="a@soapyard.co.uk", country_code="GB")
    far = _org(db, "Farsoap", primary_domain="farsoap.com", contact_email="a@farsoap.com")
    plan = _plan(db)
    plan.brief_id = _brief(db, "Auto", near, far)
    db.commit()
    _page(db, near, "Made in Leeds. Hi, I'm Jane, founder of Soap Yard. © Soap Yard Ltd")
    _page(db, far, "Made in Ohio")
    db.commit()
    auto_search.after_reading(db, db.get(Brief, plan.brief_id))
    assert far.status == OrgStatus.ARCHIVED
    target = api.get(f"/api/organizations/{near.id}/outreach").json()
    assert (target["company"], target["limited"]) == ("Soap Yard", True)
    assert [c["name"] for c in target["contacts"]] == ["Jane"]


def test_plans_are_edited_over_the_api(api, db):  # noqa: F811
    body = {"name": "UK", "country_code": "GB", "queries": [" soap  uk ", "soap uk", ""], "places": ["UK"]}
    made = api.post("/api/auto-searches", json=body).json()
    assert (made["queries"], made["left"], made["enabled"]) == (["soap uk"], 1, True)
    assert api.post("/api/auto-searches", json=body).status_code == 409
    assert api.post("/api/auto-searches", json={**body, "name": "x", "queries": [" "]}).status_code == 422
    url = f"/api/auto-searches/{made['id']}"
    assert api.put(url, json={**body, "enabled": False}).json()["enabled"] is False
    assert api.post(f"{url}/run").status_code == 202
    assert api.delete(url).status_code == 200 and api.get("/api/auto-searches").json() == []
