"""The world search: running it, reading what it found, and looking at the results."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core import auto_search, company_search, world, world_search
from app.core import evidence as ev
from app.core.search import SearchError, SearchResult
from app.models.base import OrgStatus
from app.models.brief import Brief, BriefRun
from app.models.ops import Job
from app.models.outreach import WebSearch
from app.models.world import WorldCell, WorldSearch
from tests.integration.test_auto_search import _close_runs, _page
from tests.integration.test_outreach_day import _brief, _names
from tests.integration.test_reviews_and_ops import _org, api  # noqa: F401

pytestmark = pytest.mark.integration
SETTINGS = SimpleNamespace(search_monthly_limit=1000, search_max_results=20)


class _Backend:
    """Answers every search with one website of the country and one from nowhere."""

    name = "tavily"

    def __init__(self):
        self.asked, self.fail_after = [], None

    def ask(self, query, *, limit, country=None):
        if self.fail_after is not None and len(self.asked) >= self.fail_after:
            raise SearchError("The search service did not answer. Try again.")
        self.asked.append((country, query))
        n, ending = len(self.asked), world.COUNTRY[country].endings[0]
        return [
            SearchResult(title=f"Invented {n}", url=f"https://invented{n}{ending}/", snippet=""),
            SearchResult(title="A woman's shop", url=f"https://nowhere{n}.com/", snippet=""),
        ]


@pytest.fixture
def backend(monkeypatch):
    made = _Backend()
    monkeypatch.setattr(company_search, "get_search_backend", lambda _s: made)
    return made


def _only(db, countries=("DE",), industries=("furniture",), **over):
    row = WorldSearch(**{
        "id": 1, "enabled": True, "per_day": 2,
        "countries_off": [c.code for c in world.COUNTRIES if c.code not in countries],
        "industries_off": [i.key for i in world.INDUSTRIES if i.key not in industries],
        **over,
    })
    db.add(row)
    db.commit()
    return row


def _cells(db):
    return db.scalars(select(WorldCell).order_by(WorldCell.searched_at)).all()


def _read_jobs(db):
    return db.scalars(select(Job).where(Job.job_type == "brief.run")).all()


def test_each_country_gets_its_own_brief_which_reads_only_new_websites(db, backend):
    row = _only(db, countries=("DE", "IN"))
    result = world_search.run(db, SETTINGS)
    assert (result["searched"], result["websites_added"], row.last_result["unread"]) == (2, 2, {})
    assert row.last_run_at is not None
    assert sorted((c.country_code, c.city) for c in _cells(db)) == [("DE", ""), ("IN", "")]
    briefs = {b.name: b for b in db.scalars(select(Brief))}
    assert set(briefs) == {"World: Germany", "World: India"}
    assert briefs["World: Germany"].geography["country"] == "DE"
    assert sorted(j.payload["websites"][0][-3:] for j in _read_jobs(db)) == [".de", ".in"]


def test_a_country_still_being_read_is_left_for_another(db, backend):
    row = _only(db, countries=("DE",), per_day=1)
    world_search.run(db, SETTINGS)
    row.countries_off = [c for c in row.countries_off if c != "IN"]
    db.commit()
    world_search.run(db, SETTINGS)
    assert [c.country_code for c in _cells(db)] == ["DE", "IN"]
    _close_runs(db)
    row.countries_off = [*row.countries_off, "IN"]
    db.commit()
    world_search.run(db, SETTINGS)
    assert [(c.country_code, c.city) for c in _cells(db)][-1] == ("DE", "Berlin")
    brief = db.scalar(select(Brief).where(Brief.name == "World: Germany"))
    assert len(brief.company_filters["websites"]) == 2
    newest = db.scalars(select(Job).where(Job.job_type == "brief.run")
                        .order_by(Job.created_at.desc())).first()
    assert newest.payload["websites"] == brief.company_filters["websites"][1:]


def test_a_full_brief_starts_a_second_part(db, backend, monkeypatch):
    monkeypatch.setattr(auto_search, "MAX_WEBSITES", 1)
    _only(db)
    world_search.run(db, SETTINGS)
    assert sorted(db.scalars(select(Brief.name))) == ["World: Germany", "World: Germany, part 2"]


def test_a_failed_search_stops_and_leaves_the_cell(db, backend):
    backend.fail_after = 1
    row = _only(db, countries=("DE", "IN", "FR"), per_day=3)
    result = world_search.run(db, SETTINGS)
    assert "did not answer" in result["stopped"] and "did not answer" in row.last_result["stopped"]
    assert len(_cells(db)) == 1 and len(_read_jobs(db)) == 1


def test_a_restart_in_the_middle_loses_nothing(db, backend, monkeypatch):
    real = company_search.find
    calls = []

    def dies(*args, **kwargs):
        if calls:
            raise RuntimeError("the worker stopped")
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(company_search, "find", dies)
    _only(db, countries=("DE", "IN"))
    with pytest.raises(RuntimeError):
        world_search.run(db, SETTINGS)
    db.rollback()
    row = db.get(WorldSearch, 1)
    assert row.last_run_at is not None and len(_cells(db)) == 1 and not _read_jobs(db)
    monkeypatch.setattr(company_search, "find", real)
    world_search.run(db, SETTINGS)
    brief_ids = {j.payload["brief_id"] for j in _read_jobs(db)}
    assert len(brief_ids) == 2, "the website kept before the restart is read too"
    assert row.last_result["unread"] == {}


def test_it_stops_at_four_fifths_of_the_month(db, backend):
    _only(db)
    db.add(WebSearch(provider="x", query_key="k", results=[], credits=799))
    db.commit()
    result = world_search.run(db, SETTINGS)
    assert len(backend.asked) == 1 and "kept for you" in result["stopped"]
    assert len(_cells(db)) == 1


def test_it_is_due_once_a_day_and_never_twice_at_once(db):
    now = datetime.now(timezone.utc)
    assert world_search.enqueue_due_world(db, now) == 0, "off until switched on"
    row = _only(db)
    assert world_search.enqueue_due_world(db, now) == 1
    assert world_search.enqueue_due_world(db, now) == 0
    assert not world_search.enqueue_world(db, by_hand=True)
    db.query(Job).update({"status": "succeeded"})
    row.last_run_at = now - timedelta(hours=2)
    db.commit()
    assert world_search.enqueue_due_world(db, now) == 0
    row.last_run_at = now - timedelta(hours=21)
    db.commit()
    assert world_search.enqueue_due_world(db, now) == 1


def test_the_job_does_nothing_when_switched_off(db, backend):
    from app.workers.handlers.auto_search import run_world_search

    assert run_world_search(db, SimpleNamespace(payload={})) == {"skipped": "switched off"}
    assert backend.asked == []


def test_reading_sets_aside_only_what_shows_no_sign_of_the_country(api, db, tmp_path, monkeypatch):  # noqa: F811
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "evidence_dir", str(tmp_path))
    named = _org(db, "Invented One", primary_domain="one.example.com")
    phoned = _org(db, "Invented Two", primary_domain="two.example.com", phone="+4930000000")
    ending = _org(db, "Invented Three", primary_domain="three.de")
    far = _org(db, "Invented Four", primary_domain="four.example.com", phone="+15550000000")
    brief = db.get(Brief, __import__("uuid").UUID(_brief(db, "World: Germany", named, phoned, ending, far)))
    brief.notes, brief.geography = world.WORLD_NOTE, {"country": "DE"}
    db.commit()
    for org, text in ((named, "Workshop in Munich"), (phoned, "Hello"), (ending, "Hello"),
                      (far, "Made in Ohio")):
        _page(db, org, text)
    db.commit()
    assert auto_search.after_reading(db, brief)["set_aside"] == 1
    assert far.status == OrgStatus.ARCHIVED and far.country_code is None
    assert [o.status for o in (named, phoned, ending)] == [OrgStatus.QUALIFIED] * 3
    assert named.country_code == "DE"
    assert named.attribute_provenance["country_code"]["state"] == "inferred"


def test_a_partners_address_is_not_kept_as_a_persons_own(api, db):  # noqa: F811
    from app.models.base import EmailStatus
    from app.models.person import Email, Person
    from app.models.prospect import Prospect
    org = _org(db, "Invented One", primary_domain="one.de")
    person = Person(organization_id=org.id, full_name="Sam Sample", normalized_name="sam sample")
    db.add(person)
    db.flush()
    for address in ("office@one.de", "sam.private@mail.example", "other@partner.example"):
        db.add(Email(person_id=person.id, organization_id=org.id, address=address,
                     local_part=address.split("@")[0], domain=address.split("@")[1],
                     status=EmailStatus.UNKNOWN))
    db.flush()
    partner = db.scalar(select(Email).where(Email.address == "other@partner.example"))
    prospect = Prospect(person_id=person.id, organization_id=org.id, email_id=partner.id,
                        status="accepted", full_name="Sam Sample", company_name="Invented One",
                        email_address=partner.address, contactability="person_email")
    db.add(prospect)
    brief = db.get(Brief, __import__("uuid").UUID(_brief(db, "World: Germany", org)))
    brief.geography = {"country": "DE"}
    db.commit()
    left = lambda: sorted(db.scalars(select(Email.address)))  # noqa: E731
    auto_search.after_reading(db, brief)
    assert len(left()) == 3, "a brief the operator filled is left alone"
    brief.notes = world.WORLD_NOTE
    db.commit()
    auto_search.after_reading(db, brief)
    assert left() == ["office@one.de", "sam.private@mail.example"]
    assert db.scalar(select(Job.id).where(Job.job_type == "prospect.evaluate"))
    db.refresh(prospect)
    assert (prospect.status, prospect.email_address) == ("missing_contact", None)


def _found(db, industry, country, *domains, city=""):
    db.add(WorldCell(industry=industry, country_code=country, city=city, query="q",
                     domains=list(domains)))
    db.commit()


def test_outreach_is_filtered_by_industry_and_country(api, db):  # noqa: F811
    _org(db, "Chair Works", primary_domain="chairs.de", country_code="DE", contact_email="a@chairs.de")
    _org(db, "Pot Works", primary_domain="pots.in", country_code="IN", contact_email="a@pots.in")
    _found(db, "furniture", "DE", "chairs.de")
    _found(db, "ceramics", "IN", "pots.in")
    assert _names(api, industry="furniture") == ["Chair Works"]
    assert _names(api, industry="furniture", country="IN") == []
    page = api.get("/api/outreach", params={"channel": "email", "today": "2027-01-02"}).json()
    assert page["industries"] == [
        {"key": "furniture", "name": "Furniture", "count": 1},
        {"key": "ceramics", "name": "Ceramics and glass", "count": 1},
    ]
    today = api.get("/api/outreach/today", params={
        "today": "2027-01-02", "since": "2027-01-02T00:00:00+00:00", "industry": "ceramics"}).json()
    assert [i["target"]["company"] for i in today["fresh"]] == ["Pot Works"]
    assert today["countries"] == [{"code": "DE", "count": 1}, {"code": "IN", "count": 1}]


def test_where_companies_must_agree_first_a_phone_comes_before_email(api, db):  # noqa: F811
    for country in ("DE", "AT", "CH", "IT", "ES", "PL", "DK", "FR"):
        _org(db, f"{country} Ltd", country_code=country, phone="+10000000000",
             contact_email=f"a@{country.lower()}.example")
    _org(db, "DE mail only", country_code="DE", contact_email="a@only.example")
    db.commit()
    today = api.get("/api/outreach/today", params={
        "today": "2027-01-02", "since": "2027-01-02T00:00:00+00:00"}).json()
    got = {i["target"]["company"]: (i["channel"], i["target"]["check_first"]) for i in today["fresh"]}
    assert got.pop("FR Ltd") == ("email", False)
    assert got.pop("DE mail only") == ("email", True)
    assert set(got.values()) == {("call", True)}


def test_the_world_search_is_read_and_changed_over_the_api(api, db):  # noqa: F811
    start = api.get("/api/world-search").json()
    assert (start["enabled"], start["per_day"], start["searched"], start["next_run_at"]) == (False, 22, 0, None)
    assert start["first_pass_left"] == len(world.INDUSTRIES) * len(world.COUNTRIES)
    assert sum(len(g["industries"]) for g in start["groups"]) == len(world.INDUSTRIES)

    _org(db, "Chair Works", primary_domain="chairs.de", contact_email="a@chairs.de")
    _org(db, "Gone Works", primary_domain="gone.de", contact_email="a@gone.de",
         status=OrgStatus.ARCHIVED)
    _found(db, "furniture", "DE", "chairs.de", "gone.de", "unread.de")
    _found(db, "furniture", "DE", city="Berlin")

    body = {"enabled": True, "per_day": 5, "industries_off": ["hotels"], "countries_off": ["IN"]}
    saved = api.put("/api/world-search", json=body).json()
    assert (saved["enabled"], saved["per_day"], saved["countries_off"]) == (True, 5, ["IN"])
    germany = next(c for c in saved["countries"] if c["key"] == "DE")
    assert (germany["searches"], germany["websites"], germany["companies"]) == (2, 3, 1)
    assert saved["first_pass_left"] == (len(world.INDUSTRIES) - 1) * (len(world.COUNTRIES) - 1) - 1

    for bad in ({"per_day": 0}, {"per_day": 31}, {"industries_off": ["nope"]},
                {"countries_off": ["CN"]}, {"extra": 1}):
        assert api.put("/api/world-search", json={**body, **bad}).status_code == 422, bad
    assert api.post("/api/world-search/run").status_code == 202
    assert api.post("/api/world-search/run").status_code == 409
    assert api.get("/api/world-search").json()["running"] is True


def test_a_second_attempt_reads_what_was_kept_and_searches_nothing(db, backend, monkeypatch):
    from app.workers.handlers.auto_search import run_world_search

    real, calls = company_search.find, []

    def dies(*args, **kwargs):
        if calls:
            raise RuntimeError("the worker stopped")
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(company_search, "find", dies)
    row = _only(db, countries=("DE", "IN"))
    with pytest.raises(RuntimeError):
        run_world_search(db, SimpleNamespace(payload={}, attempts=1))
    db.rollback()
    monkeypatch.setattr(company_search, "find", real)
    assert run_world_search(db, SimpleNamespace(payload={}, attempts=2)) == {
        "retry": True, "readings_started": 1}
    assert len(backend.asked) == 1 and len(_read_jobs(db)) == 1
    assert db.get(WorldSearch, 1).last_result["unread"] == {} and row.last_result["searched"] == 1


def test_a_later_check_does_not_reject_a_country_the_general_profile_leaves_out(db, backend):
    from app.models.base import DomainStatus
    from app.models.evidence import Source
    from app.models.icp import IcpProfileRow
    from app.models.organization import Domain
    from app.workers.handlers.scoring import score_icp

    _only(db, countries=("BR",), per_day=1)
    world_search.run(db, SETTINGS)
    brief = db.scalar(select(Brief))
    assert brief.icp_profile_key == "world_businesses"
    assert db.scalar(select(IcpProfileRow).where(IcpProfileRow.key == "world_businesses"))

    domain = brief.company_filters["websites"][0]
    org = _org(db, "Invented Moveis", primary_domain=domain, country_code="BR",
               status=OrgStatus.DISCOVERED)
    db.add(Domain(organization_id=org.id, hostname=domain, registrable_domain=domain,
                  status=DomainStatus.VERIFIED, confidence=0.9))
    source = Source(key=f"brief:{brief.id}", name="w", kind="manual", adapter="test")
    db.add(source)
    db.flush()
    ev.record(db, subject_type="organization", subject_id=org.id, organization_id=org.id,
              attribute="organization.name", value=org.canonical_name, source_id=source.id,
              collector="test", collector_version="1", confidence=0.9)
    db.commit()
    job = SimpleNamespace(payload={"organization_id": str(org.id)})
    first = score_icp(db, job)
    assert first["passed"], org.icp_reasons
    assert org.icp_profile_key == "world_businesses"

    # The same check again, as the scheduled refresh does it, then without the brief.
    assert score_icp(db, job)["passed"]
    db.delete(brief)
    db.commit()
    assert score_icp(db, job)["passed"] and org.status == OrgStatus.QUALIFIED
