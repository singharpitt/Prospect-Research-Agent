"""Importing a list, calling and writing to it, and searching for companies."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.core import company_search, email_writer
from app.core.brief_scope import score_for_pipeline
from app.core.search import SearchError, SearchResult
from app.models.base import DomainStatus, OrgStatus
from app.models.organization import Domain, Organization
from app.models.outreach import ContactEvent, WebSearch
from app.models.person import Person
from app.ops.validate import validate
from tests.integration.test_reviews_and_ops import _org, _person, api  # noqa: F401

pytestmark = pytest.mark.integration

TODAY = date(2027, 1, 1)
CSV = """No.,Area,Company,What they do,Person,Role,Phone,Other phone,Email,Website,Address,Where found,How sure
1,Naini (Prayagraj),Ganga Castings,Steel castings,"Ram Gupta, Shyam Gupta",Partner,'+91 98390 11111,,ganga@example.in,,Naini,Chamber list,Listed
2,Prayagraj,Acme Pvt Ltd,Pumps,Anil Rao,Owner,+91 98390 22222,,,acme.com,,Search,Confirm
3,Prayagraj,Sister Firm,Pipes,Ram Gupta,Owner,+91 98390 11111,,,,,Chamber list,Listed
4,Prayagraj,Ganga Castings,Steel castings,Mohan,Manager,+91 98390 33333,,,,,Chamber list,Listed
5,Prayagraj,(firm not given),Nothing,Hari Lal,Owner,+91 98390 44444,,,,,,
6,Prayagraj,No Way In,Nothing,Y,Owner,12,,bad@,,,,
"""


def _file(text=CSV):
    return {"filename": "My list.csv", "country": "IN", "text": text}


def _find(api, name, channel="call", **params):  # noqa: F811
    query = {"channel": channel, "today": TODAY.isoformat(), **params}
    items = api.get("/api/outreach", params=query).json()["items"]
    return next((i for i in items if i["company"] == name), None)


def test_preview_writes_nothing_and_import_does_what_it_said(api, db):  # noqa: F811
    acme = _org(db, "Acme", phone="+911111111111")
    db.add(Domain(organization_id=acme.id, hostname="acme.com", registrable_domain="acme.com",
                  status=DomainStatus.VERIFIED))
    db.commit()

    seen = api.post("/api/import/preview", json=_file()).json()
    assert seen["counts"] == {"new": 3, "matched": 1, "repeat": 1, "problem": 1}
    rows = {r["line"]: r for r in seen["rows"]}
    assert rows[3]["match_name"] == "Acme"
    assert "Same phone as Ganga Castings" in rows[4]["notes"], "one owner, two firms"
    assert db.scalar(select(func.count(Organization.id))) == 1

    assert api.post("/api/import/confirm", json=_file()).status_code == 201
    assert db.scalar(select(func.count(Organization.id))) == 4
    db.refresh(acme)
    assert acme.phone == "+911111111111", "a list never replaces what is known"
    assert acme.industry == "Pumps"

    ganga = db.scalar(select(Organization).where(Organization.canonical_name == "Ganga Castings"))
    assert ganga.status == OrgStatus.DISCOVERED and ganga.icp_score > 0
    assert db.scalar(select(func.count(Person.id))) == 0, "a listed name is not a found buyer"
    assert not [v.check for v in validate(db).violations if v.check == "country_has_provenance"
                or v.check == "provenance_states_are_valid"]

    # The same file again finds every company and adds none.
    again = api.post("/api/import/confirm", json=_file()).json()
    assert again["new"] == 0
    assert db.scalar(select(func.count(Organization.id))) == 4


def test_imported_companies_can_be_called_and_listed(api, db):  # noqa: F811
    api.post("/api/import/confirm", json=_file())
    item = _find(api, "Ganga Castings")
    assert [c["name"] for c in item["contacts"]] == ["Ram Gupta", "Shyam Gupta", "Mohan"]
    assert item["phones"][-1] == "+919839011111" and "+919839033333" in item["phones"]
    assert (item["city"], item["product"], item["found_in"]) == ("Naini", "Steel castings", "Chamber list")
    assert _find(api, "Ganga Castings", q="shyam")
    assert _find(api, "Ganga Castings", q="98390 11111")
    assert not _find(api, "Ganga Castings", city="Prayagraj")
    listed = api.get("/api/organizations?imported=true").json()
    assert listed["total"] == 4
    assert api.get("/api/organizations?imported=false").json()["total"] == 0


def test_an_imported_company_without_a_website_is_not_rejected_or_qualified(api, db):  # noqa: F811
    from app.workers.handlers.scoring import score_icp

    api.post("/api/import/confirm", json=_file())
    org = db.scalar(select(Organization).where(Organization.canonical_name == "Ganga Castings"))
    assert score_for_pipeline(db, org).passed
    score_icp(db, SimpleNamespace(payload={"organization_id": str(org.id)}))
    assert org.status == OrgStatus.DISCOVERED


def test_bad_files_are_refused(api, db):  # noqa: F811
    for text in ("", "Name,Phone\nA,1\n"):
        assert api.post("/api/import/preview", json=_file(text)).status_code == 422
    assert api.post("/api/import/preview", json={**_file(), "country": "12"}).status_code == 422


@pytest.mark.parametrize(("outcome", "days", "view"), [
    ("no_answer", None, "due"), ("call_back", 0, "due"), ("call_back", 3, "later"),
    ("interested", None, "interested"), ("interested", -1, "due"),
    ("not_interested", None, "done"), ("wrong_number", None, "done"),
])
def test_a_call_moves_the_company_to_one_tab_and_undo_returns_it(api, db, outcome, days, view):  # noqa: F811
    org = _org(db, "Acme", phone="+919839011111")
    db.commit()
    follow = None if days is None else (TODAY + timedelta(days=days)).isoformat()
    event = api.post("/api/outreach/calls", json={
        "organization_id": str(org.id), "outcome": outcome, "follow_up_on": follow}).json()
    page = api.get("/api/outreach", params={"channel": "call", "today": TODAY.isoformat()}).json()
    assert {k: v for k, v in page["counts"].items() if v} == {view: 1}
    assert api.post(f"/api/outreach/events/{event['id']}/undo").status_code == 200
    assert _find(api, "Acme", view="new")
    assert api.post(f"/api/outreach/events/{event['id']}/undo").status_code == 404
    assert db.scalar(select(func.count(ContactEvent.id))) == 1, "kept, but counts for nothing"


def test_do_not_contact_is_kept_out_and_refused(api, db):  # noqa: F811
    org = _org(db, "Acme", phone="+919839011111", contact_email="info@acme.com")
    db.commit()
    api.post("/api/suppressions", json={"entry_type": "email", "value": "info@acme.com"})
    assert _find(api, "Acme") and not _find(api, "Acme", "email")
    mail = {"organization_id": str(org.id), "to": "INFO@acme.com", "subject": "s", "body": "b"}
    assert api.post("/api/outreach/emails", json=mail).status_code == 409
    api.post("/api/suppressions", json={"entry_type": "organization", "value": str(org.id)})
    assert not _find(api, "Acme")
    one = api.get(f"/api/organizations/{org.id}/outreach").json()
    assert one["off_limits"] and one["phones"] == one["emails"] == []
    call = {"organization_id": str(org.id), "outcome": "interested"}
    assert api.post("/api/outreach/calls", json=call).status_code == 409


def test_template_draft_and_the_exact_text_is_kept(api, db):  # noqa: F811
    org = _org(db, "Acme", contact_email="info@acme.com")
    _person(db, org, "Jane Doe")
    made = api.post("/api/email-templates", json={
        "name": "First", "subject": "Hello {company}", "signature": "Sender Name",
        "body": "Hello {name}, you make {product}."}).json()
    draft = api.post("/api/outreach/draft", json={
        "organization_id": str(org.id), "template_id": made["id"], "person_name": "Jane Doe"}).json()
    assert draft["subject"] == "Hello Acme"
    assert draft["body"] == "Hello Jane Doe, you make your products.\n\nSender Name"
    assert draft["missing"] == ["product"]
    api.post("/api/outreach/emails", json={
        "organization_id": str(org.id), "to": "info@acme.com", "subject": "x", "body": "edited"})
    one = api.get(f"/api/organizations/{org.id}/outreach").json()
    assert (one["events"][0]["body"], one["events"][0]["address"]) == ("edited", "info@acme.com")
    assert api.post("/api/email-templates", json={
        "name": "Bad", "subject": "a", "body": "{phone}"}).status_code == 422
    assert api.post("/api/email-templates", json={
        "name": "First", "subject": "a", "body": "b"}).status_code == 409


def test_the_ai_never_receives_the_person_or_the_signature(api, db, monkeypatch):  # noqa: F811
    org = _org(db, "Acme", contact_email="info@acme.com", industry="Pumps", phone="+919839011111")
    db.commit()
    made = api.post("/api/email-templates", json={
        "name": "First", "subject": "Hi", "body": "Hello {name}", "signature": "Sender Name"}).json()
    sent = {}

    def post(url, **kw):
        sent.update(kw["json"])
        text = '{"subject": "Pumps", "body": "Hello {name}, about pumps."}'
        return SimpleNamespace(status_code=200, json=lambda: {
            "choices": [{"message": {"content": text}}]})

    settings = SimpleNamespace(ai_provider="groq", ai_api_key="k", ai_models="a,b")
    monkeypatch.setattr("app.api.outreach.get_settings", lambda: settings)
    monkeypatch.setattr(email_writer.httpx, "post", post)
    body = {"organization_id": str(org.id), "template_id": made["id"],
            "person_name": "Jane Doe", "use_ai": True}
    draft = api.post("/api/outreach/draft", json=body).json()
    assert draft["body"] == "Hello Jane Doe, about pumps.\n\nSender Name"
    for private in ("Jane", "Sender Name", "info@acme.com", "98390"):
        assert private not in str(sent)

    monkeypatch.setattr(email_writer.httpx, "post", lambda *a, **k: SimpleNamespace(status_code=429))
    assert api.post("/api/outreach/draft", json=body).status_code == 429


class _Backend:
    name = "tavily"

    def __init__(self, *pages):
        self.pages, self.asked = list(pages), []

    def ask(self, query, *, limit, country=None):
        self.asked.append(query)
        return self.pages.pop(0) if self.pages else []


def _search(db, monkeypatch, backend, limit=1000, queries=("a", "b", "c")):
    monkeypatch.setattr(company_search, "get_search_backend", lambda _s: backend)
    settings = SimpleNamespace(search_monthly_limit=limit, search_max_results=20)
    return company_search.find(db, settings, queries=list(queries), industry="carpets",
                               places=["Bhadohi"], country="IN")


def test_search_drops_directories_stops_early_and_reuses_answers(db, monkeypatch):
    known = _org(db, "Rugs", primary_domain="rugs.in")
    db.add(Domain(organization_id=known.id, hostname="rugs.in", registrable_domain="rugs.in",
                  status=DomainStatus.VERIFIED))
    page = [SearchResult("Carpet maker, Bhadohi", "https://www.rugs.in/a"),
            SearchResult("Pumps", "https://pumps.com/"),
            SearchResult("List", "https://dir.indiamart.com/x"),
            SearchResult("Carpets", "https://looms.in/"), SearchResult("C", "https://c1.in/")]
    backend = _Backend(page, page[:1])
    out = _search(db, monkeypatch, backend)
    assert [w.domain for w in out["websites"]][:2] == ["rugs.in", "looms.in"]
    assert out["websites"][0].known_as == "Rugs"
    pumps = next(w for w in out["websites"] if w.domain == "pumps.com")
    assert not pumps.place_seen and not pumps.industry_seen
    assert backend.asked == ["a", "b"], "the third search was not worth its credit"
    again = _search(db, monkeypatch, _Backend())
    assert (again["searches_used"], again["searches_reused"]) == (0, 2)


def test_search_stops_at_the_monthly_limit(db, monkeypatch):
    db.add(WebSearch(provider="tavily", query_key="x", results=[], credits=5))
    db.flush()
    backend = _Backend()
    with pytest.raises(SearchError, match="free searches are used"):
        _search(db, monkeypatch, backend, limit=5)
    assert not backend.asked


def test_suggested_searches_cost_nothing(api, db):  # noqa: F811
    out = api.post("/api/company-search", json={
        "industry": "carpets", "country": "IN", "country_name": "India", "city": "Bhadohi"}).json()
    assert len(out["queries"]) == 4 and "Bhadohi, India" in out["queries"][0]
    assert db.scalar(select(func.count(WebSearch.id))) == 0


def test_tidy_repairs_people(db):
    from app.models.person import Email
    from app.ops import tidy

    org = _org(db, "Acme", contact_email="tarun.testwala@gmail.com")
    one, two = _person(db, org, "Jane Doe"), _person(db, org, "Jane Doe")
    two.linkedin_url = "https://www.linkedin.com/in/jane"
    _person(db, org, "Features Julia Sampleton")
    _person(db, org, "Registered Address")
    owner = _person(db, org, "Tarun Testwala")
    db.add(Email(person_id=owner.id, organization_id=org.id, address="tarun.testwala@gmail.com",
                 local_part="tarun.testwala", domain="gmail.com"))
    db.flush()
    assert tidy.merge_duplicate_people(db) == ["Jane Doe"]
    renamed, gone = tidy.repair_false_people(db)
    assert renamed == ["Features Julia Sampleton -> Julia Sampleton"]
    assert gone == ["Registered Address"]
    assert tidy.fix_shared_mailboxes(db) and org.contact_email is None
    people = db.scalars(select(Person).order_by(Person.full_name)).all()
    assert [p.full_name for p in people] == ["Jane Doe", "Julia Sampleton", "Tarun Testwala"]
    assert people[0].linkedin_url
