"""Every setting on a brief must change what the brief returns.

The settings used to be saved, shown back, and ignored: a brief for India was
scored against a country list without India on it, roles and strictness were
never read, and the run said "succeeded" before a single page was fetched.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core import evidence as ev
from app.core.brief import BriefValidationError, validate_company_filters
from app.core.brief_scope import (
    brief_results,
    role_matches,
    score_for_pipeline,
    source_key,
)
from app.core.search import NullSearchBackend
from app.models.base import (
    BuyerTier,
    DomainStatus,
    JobStatus,
    OrgStatus,
    ProspectStatus,
    SourceKind,
)
from app.models.brief import Brief, BriefRun, BriefRunStatus
from app.models.evidence import Source
from app.models.icp import IcpProfileRow
from app.models.ops import Job
from app.models.organization import Domain, Organization
from app.models.person import Person
from app.models.prospect import Prospect
from app.workers.handlers import brief_run as handler
from app.workers.handlers.buyers import _restore_wanted_roles
from app.workers.handlers.scoring import score_icp

pytestmark = pytest.mark.integration


def _brief(db, **over):
    filters = {"keywords": [], "name_excludes": [], "size_band": None, "websites": []}
    filters.update(over.pop("filters", {}))
    data = dict(
        name="b", status="active",
        geography={"country": "IN", "regions": ["all"], "cities": ["all"]},
        target_roles=[], wanted_fields=["company_email"], field_strictness={},
        company_filters=filters, company_limit=10, budget_cap=0,
    )
    data.update(over)
    brief = Brief(**data)
    db.add(brief)
    db.flush()
    db.add(Source(key=source_key(brief.id), name="s", kind=SourceKind.MANUAL,
                  adapter="web.domain_list", enabled=True))
    db.flush()
    return brief


def _company(db, brief, name, *, country="IN", scored=True, **over):
    slug = name.lower().replace(" ", "")
    org = Organization(
        canonical_name=name, normalized_name=name.lower(), name_block_key=slug[:12],
        country_code=country, primary_domain=f"{slug}.com",
        status=OrgStatus.QUALIFIED, icp_score=50.0,
        icp_evaluated_at=datetime.now(timezone.utc) if scored else None, **over,
    )
    db.add(org)
    db.flush()
    db.add(Domain(organization_id=org.id, hostname=f"{slug}.com",
                  registrable_domain=f"{slug}.com", status=DomainStatus.VERIFIED,
                  is_primary=True, confidence=0.9))
    source = db.scalar(select(Source).where(Source.key == source_key(brief.id)))
    ev.record(db, subject_type="organization", subject_id=org.id, organization_id=org.id,
              attribute="organization.name", value=name, source_id=source.id,
              collector="t", collector_version="1")
    db.flush()
    return org


def _person(db, org, name, title, **over):
    person = Person(organization_id=org.id, full_name=name, normalized_name=name.lower(),
                    title_raw=title, buyer_tier=BuyerTier.TIER_1)
    db.add(person)
    db.flush()
    db.add(Prospect(person_id=person.id, organization_id=org.id, full_name=name, title=title,
                    company_name=org.canonical_name, buyer_tier=BuyerTier.TIER_1,
                    status=over.pop("status", ProspectStatus.MISSING_CONTACT), **over))
    db.flush()
    return person


def _why(db, brief):
    return {c.organization.canonical_name: c.excluded_because
            for c in brief_results(db, brief).companies}


# --- settings -------------------------------------------------------------


@pytest.mark.parametrize("title,roles,expected", [
    ("Co-Founder & CEO", ["founder"], True),
    ("Cofounder", ["founder"], True),
    ("Chief Executive Officer", ["ceo"], True),
    ("CEO", ["chief executive officer"], True),
    ("VP of Marketing", ["vice president marketing"], True),
    ("Head of Sales", ["head of marketing"], False),
    ("Founder", [], True),
    (None, ["founder"], False),
])
def test_roles(title, roles, expected):
    assert role_matches(title, roles) is expected


def test_a_brief_reaches_a_country_the_general_profile_does_not(db):
    """India is not on the bundled list; an India brief must still work."""
    brief = _brief(db)
    org = _company(db, brief, "Nykaa Labs")
    assert score_for_pipeline(db, org).passed

    unrelated = Organization(canonical_name="Stray", normalized_name="stray",
                             name_block_key="stray", country_code="IN")
    db.add(unrelated)
    db.flush()
    assert not score_for_pipeline(db, unrelated).passed


def test_company_outside_the_country_is_left_out_unless_pasted(db):
    brief = _brief(db, filters={"websites": ["chosen.com"]})
    _company(db, brief, "Local")
    _company(db, brief, "Foreign", country="DE")
    _company(db, brief, "Chosen", country="DE")
    why = _why(db, brief)
    assert why["Local"] is None
    assert "country" in why["Foreign"]
    assert why["Chosen"] is None


def test_excluded_names_and_hard_size(db):
    brief = _brief(db, filters={"name_excludes": ["agency"], "size_band": "11-50"},
                   size_is_hard_gate=True)
    _company(db, brief, "Growth Agency", employee_count=20)
    _company(db, brief, "Right Size", employee_count=20)
    _company(db, brief, "Too Big", employee_count=5000)
    _company(db, brief, "Unknown Size")
    why = _why(db, brief)
    assert "agency" in why["Growth Agency"]
    assert why["Right Size"] is None
    assert "11-50" in why["Too Big"]
    assert why["Unknown Size"] is None, "an unknown size is not a wrong size"


def test_size_only_ranks_when_it_is_not_a_rule(db):
    brief = _brief(db, filters={"size_band": "11-50"})
    _company(db, brief, "Aaa Big", employee_count=5000)
    _company(db, brief, "Zzz Right", employee_count=20)
    companies = brief_results(db, brief).companies
    assert [c.excluded_because for c in companies] == [None, None]
    assert companies[0].organization.canonical_name == "Zzz Right"


def test_roles_and_strictness_decide_who_is_a_result(db):
    brief = _brief(
        db, target_roles=["founder"], wanted_fields=["phone", "linkedin_url"],
        field_strictness={"phone": "reject_if_missing", "linkedin_url": "keep_blank"},
    )
    org = _company(db, brief, "Acme")
    _person(db, org, "Has Phone", "Founder", phone="+911234567890")
    _person(db, org, "No Phone", "Founder")
    _person(db, org, "Other Role", "Head of Sales", phone="+911234567891")
    results = brief_results(db, brief)
    assert [p.prospect.full_name for p in results.people] == ["Has Phone"]
    assert results.left_out == {"Missing a required field": 1, "Different role": 1}


def test_a_suppressed_person_is_never_a_result(db):
    brief = _brief(db)
    org = _company(db, brief, "Acme")
    _person(db, org, "Do Not Contact", "Founder", status=ProspectStatus.SUPPRESSED)
    assert brief_results(db, brief).people == []


def test_the_briefs_scoring_profile_is_the_one_used(db):
    db.add(IcpProfileRow(key="strict", name="Strict", definition={
        "key": "strict", "name": "Strict", "excluded_name_patterns": ["acme"]}))
    brief = _brief(db, icp_profile_key="strict")
    _company(db, brief, "Acme")
    assert _why(db, brief)["Acme"] is not None


def test_worker_sees_a_profile_edit_without_a_restart(db):
    """The worker caches nothing: an edit made in the API must reach it."""
    org = Organization(canonical_name="Plain", normalized_name="plain", name_block_key="plain",
                       country_code="US", primary_domain="plain.com")
    db.add(org)
    db.flush()
    db.add(Domain(organization_id=org.id, hostname="plain.com", registrable_domain="plain.com",
                  status=DomainStatus.VERIFIED, is_primary=True, confidence=0.9))
    row = IcpProfileRow(key="mine", name="Mine", is_default=True, definition={
        "key": "mine", "name": "Mine", "allowed_countries": ["US"]})
    db.add(row)
    db.flush()
    job = SimpleNamespace(payload={"organization_id": str(org.id)})
    assert score_icp(db, job)["passed"] is True
    row.definition = {**row.definition, "allowed_countries": ["FR"]}
    db.flush()
    assert score_icp(db, job)["passed"] is False


def test_a_wanted_role_survives_the_size_policy():
    def candidate(name, title, is_buyer=True):
        return SimpleNamespace(full_name=name, title=title,
                               classification=SimpleNamespace(is_buyer=is_buyer))

    founder = candidate("A", "Founder")
    intern = candidate("B", "Founder's Associate", is_buyer=False)
    sales = candidate("C", "Head of Sales")
    kept, rejected = _restore_wanted_roles([], [founder, intern, sales], ["founder"])
    assert kept == [founder]
    assert rejected == [intern, sales]


# --- pasted websites ------------------------------------------------------


def test_pasted_websites_are_cleaned():
    out = validate_company_filters({"websites": [
        "https://www.Acme.com/about", "acme.com", " shop.beta.co.in ", ""]})
    assert out["websites"] == ["acme.com", "beta.co.in"]


@pytest.mark.parametrize("bad", [
    "not a site", "https://www.linkedin.com/company/x", "localhost", "javascript:alert(1)",
    "127.0.0.1",
])
def test_things_that_are_not_company_websites_are_named(bad):
    with pytest.raises(BriefValidationError, match="not company websites"):
        validate_company_filters({"websites": ["fine.com", bad]})


# --- runs -----------------------------------------------------------------


def _run(db, brief):
    run = BriefRun(brief_id=brief.id, status=BriefRunStatus.RUNNING.value)
    db.add(run)
    db.commit()
    return run


def _job(run):
    return SimpleNamespace(
        payload={"brief_run_id": str(run.id), "brief_id": str(run.brief_id)})


def test_pasted_websites_run_without_any_search_service(db, monkeypatch):
    monkeypatch.setattr(handler, "get_search_backend", lambda _s: NullSearchBackend())
    brief = _brief(db, filters={"websites": ["acme.com", "beta.com", "gamma.com"]},
                   company_limit=2)
    run = _run(db, brief)
    handler.run_brief(db, _job(run))

    assert run.status == BriefRunStatus.RUNNING
    source = db.scalar(select(Source).where(Source.key == source_key(brief.id)))
    assert source.config == {"domains": ["acme.com", "beta.com"],
                             "asserted": ["acme.com", "beta.com"]}
    assert run.counters["websites_over_limit"] == 1


def test_a_run_stays_running_until_its_jobs_are_done(db):
    brief = _brief(db)
    org = _company(db, brief, "Acme")
    _person(db, org, "Jane Doe", "Founder")
    run = _run(db, brief)
    waiting = Job(job_type="buyer.discover", payload={"organization_id": str(org.id)})
    db.add(waiting)
    db.commit()

    handler.track_brief(db, _job(run))
    assert run.status == BriefRunStatus.RUNNING
    assert (run.counters["companies_read"], run.counters["companies_total"]) == (0, 1)
    assert db.scalar(select(Job).where(Job.job_type == "brief.track")) is not None

    waiting.status = JobStatus.SUCCEEDED
    db.commit()
    handler.track_brief(db, _job(run))
    assert run.status == BriefRunStatus.SUCCEEDED
    assert run.finished_at is not None
    assert run.counters["companies_read"] == 1
    assert run.counters["buyers_found"] == 1


def test_a_website_that_refused_us_does_not_hold_the_run_open(db):
    brief = _brief(db)
    org = _company(db, brief, "Acme")
    run = _run(db, brief)
    db.add(Job(job_type="buyer.discover", payload={"organization_id": str(org.id)},
               run_after=datetime.now(timezone.utc) + timedelta(hours=5)))
    db.commit()
    handler.track_brief(db, _job(run))
    assert run.status == BriefRunStatus.SUCCEEDED
    assert run.counters["jobs_postponed"] == 1


def test_a_dead_first_job_fails_the_run_with_its_error(db):
    brief = _brief(db)
    run = _run(db, brief)
    db.add(Job(job_type="brief.run", status=JobStatus.DEAD, last_error="search exploded",
               payload={"brief_id": str(brief.id)}))
    db.commit()
    handler.track_brief(db, _job(run))
    assert run.status == BriefRunStatus.FAILED
    assert "search exploded" in run.last_error


def _client(db):
    from tests.integration.test_briefs import _client as make

    return make(db)


def test_api_run_stop_and_results(db):
    client, headers = _client(db)
    brief = _brief(db, filters={"websites": ["acme.com"]}, status="draft")
    org = _company(db, brief, "Acme")
    _person(db, org, "Jane Doe", "Founder")
    db.commit()
    base = f"/api/briefs/{brief.id}"

    assert client.post(f"{base}/run", headers=headers).status_code == 202
    assert client.post(f"{base}/run", headers=headers).status_code == 409
    assert client.get(base, headers=headers).json()["status"] == "active"

    stopped = client.post(f"{base}/stop", headers=headers)
    assert stopped.json()["status"] == "cancelled"
    pending = db.scalars(select(Job).where(Job.status == JobStatus.PENDING)).all()
    assert pending == []
    assert client.post(f"{base}/stop", headers=headers).status_code == 409

    body = client.get(f"{base}/results", headers=headers).json()
    assert body["counts"]["buyers_found"] == 1
    assert body["people"][0]["full_name"] == "Jane Doe"
    assert sum(body["counts"][g] for g in
               ("ready", "more_work", "nothing_published", "no_email")) == 1

    everyone = client.get(f"{base}/export.csv?status=all", headers=headers).text
    assert "Jane Doe" in everyone
    assert client.get(f"{base}/export.csv?status=nope", headers=headers).status_code == 422
    assert client.delete(base, headers=headers).status_code == 200
    db.expire_all()
    assert db.scalar(select(Source).where(Source.key == source_key(brief.id))).enabled is False


def test_api_refuses_an_unknown_scoring_profile(db):
    client, headers = _client(db)
    r = client.post("/api/briefs", headers=headers, json={
        "name": "x", "geography": {"country": "in"}, "wanted_fields": ["phone"],
        "icp_profile_key": f"nope-{uuid.uuid4().hex[:6]}"})
    assert r.status_code == 400


def test_the_company_line_stands_in_for_a_missing_direct_number(db):
    brief = _brief(db, wanted_fields=["phone"])
    org = _company(db, brief, "Acme", phone="+915322686081")
    _person(db, org, "Asha Rao", "Founder")
    _person(db, org, "Ravi Sen", "Founder", phone="+911234567890")
    phones = {p.prospect.full_name: p.fields["phone"] for p in brief_results(db, brief).people}
    assert phones == {
        "Asha Rao": ("+915322686081", "company line"),
        "Ravi Sen": ("+911234567890", "found"),
    }


def test_a_bare_number_is_read_in_the_briefs_country(db):
    from app.extraction.contact import extract_contact_details
    from app.workers.handlers.buyers import _phone_country

    org = _company(db, _brief(db), "Ventura", country=None)
    country = _phone_country(db, org)
    assert country == "IN"
    html = '<a href="tel:8043890266">Call</a>'
    assert [p.e164 for p in extract_contact_details(html, country_hint=country).phones] == [
        "+918043890266"
    ]


def test_a_company_set_aside_leaves_the_results(db):
    brief = _brief(db)
    _company(db, brief, "Keep Works")
    away = _company(db, brief, "Far Works")
    away.status = OrgStatus.ARCHIVED
    db.flush()
    left_out = {c.organization.canonical_name: c.excluded_because
                for c in brief_results(db, brief).companies}
    assert left_out["Keep Works"] is None
    assert "outside the area" in left_out["Far Works"]
