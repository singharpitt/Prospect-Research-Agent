"""Filters, the day's list, replies, results and deals."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core import evidence as ev
from app.core.outreach import NEW_PER_DAY
from app.core.resolution import merge_organizations
from app.models.base import SourceKind
from app.models.brief import Brief
from app.models.evidence import Source
from tests.integration.test_reviews_and_ops import _org, _person, api  # noqa: F401

pytestmark = pytest.mark.integration

TODAY = date(2027, 1, 2)
SINCE = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()


def _brief(db, name, *orgs):
    brief = Brief(id=uuid.uuid4(), name=name)
    source = Source(key=f"brief:{brief.id}", name=name, kind=SourceKind.MANUAL, adapter="test")
    db.add_all([brief, source])
    db.flush()
    for org in orgs:
        ev.record(db, subject_type="organization", subject_id=org.id, organization_id=org.id,
                  attribute="organization.name", value=org.canonical_name, source_id=source.id,
                  collector="test", collector_version="1", confidence=0.9)
    db.commit()
    return str(brief.id)


def _names(api, channel="email", **params):  # noqa: F811
    page = api.get("/api/outreach", params={
        "channel": channel, "today": TODAY.isoformat(), **params}).json()
    return sorted(i["company"] for i in page["items"])


def _day(api, **params):  # noqa: F811
    return api.get("/api/outreach/today", params={
        "today": TODAY.isoformat(), "since": SINCE, **params}).json()


def _mail(api, org, **over):  # noqa: F811
    return api.post("/api/outreach/emails", json={
        "organization_id": str(org.id), "to": org.contact_email, "subject": "s", "body": "b", **over})


def _reply(api, org, outcome, **over):  # noqa: F811
    return api.post("/api/outreach/replies", json={
        "organization_id": str(org.id), "outcome": outcome, **over})


def test_filters_narrow_the_queue(api, db):  # noqa: F811
    shop = _org(db, "Candle Shop", country_code="GB", contact_email="a@candle.example")
    firm = _org(db, "Soap Ltd", country_code="GB", contact_email="a@soap.example")
    plant = _org(db, "Steel Works", country_code="IN", contact_email="a@steel.example")
    _person(db, shop, "Jane Doe")
    uk = _brief(db, "UK shops", shop, firm)
    _brief(db, "Plants", plant)
    assert _names(api, list=uk) == ["Candle Shop", "Soap Ltd"]
    assert _names(api, country="IN") == ["Steel Works"]
    assert _names(api, named=True) == ["Candle Shop"]
    assert _names(api, limited=True, list=uk) == ["Soap Ltd"]
    page = api.get("/api/outreach", params={"channel": "email", "today": "2027-01-02"}).json()
    assert {x["name"]: x["count"] for x in page["lists"]} == {"UK shops": 2, "Plants": 1}
    assert page["countries"] == [{"code": "GB", "count": 2}, {"code": "IN", "count": 1}]
    first = {i["company"]: i["check_first"] for i in page["items"]}
    assert first == {"Candle Shop": True, "Soap Ltd": False, "Steel Works": False}


def test_the_days_list_puts_due_first_and_runs_out(api, db):  # noqa: F811
    for n in range(NEW_PER_DAY + 5):
        _org(db, f"Firm {n:02}", phone="+919839011111", contact_email=f"a@f{n}.example", country_code="IN")
    named = _org(db, "Zed Works", phone="+919839011112", country_code="IN")
    _person(db, named, "Jane Doe")
    day = _day(api)
    assert (len(day["fresh"]), day["begun"], day["due"]) == (NEW_PER_DAY, 0, [])
    first = day["fresh"][0]
    assert (first["target"]["company"], first["channel"]) == ("Zed Works", "call")

    api.post("/api/outreach/calls", json={
        "organization_id": str(named.id), "outcome": "call_back", "follow_up_on": "2027-01-02"})
    day = _day(api)
    assert [d["target"]["company"] for d in day["due"]] == ["Zed Works"]
    assert (len(day["fresh"]), day["begun"]) == (NEW_PER_DAY - 1, 1)
    assert api.get("/api/outreach/today?today=2027-01-02&since=2027-01-02T00:00:00").status_code == 422


def test_an_unconfirmed_uk_shop_is_called_before_it_is_written_to(api, db):  # noqa: F811
    _org(db, "Candle Shop", country_code="GB", contact_email="a@c.example", phone="+441134960000")
    _org(db, "Soap Ltd", country_code="GB", contact_email="a@s.example", phone="+441134960001")
    db.commit()
    assert {i["target"]["company"]: i["channel"] for i in _day(api)["fresh"]} == {
        "Candle Shop": "call", "Soap Ltd": "email"}


def test_replies_move_the_company_and_a_no_ends_both_channels(api, db):  # noqa: F811
    org = _org(db, "Acme", contact_email="a@acme.example", phone="+919839011111")
    db.commit()
    assert _reply(api, org, "replied").status_code == 409, "nothing was sent"
    _mail(api, org, follow_up_on="2027-01-09")
    assert _names(api, view="later") == ["Acme"]
    _reply(api, org, "replied")
    assert _names(api, view="due") == ["Acme"]
    _reply(api, org, "interested", follow_up_on="2027-01-05")
    assert _names(api, view="interested") == ["Acme"]
    _reply(api, org, "not_interested")
    assert _names(api, view="done") == _names(api, "call", view="done") == ["Acme"]
    assert _day(api)["due"] == _day(api)["fresh"] == []


def test_results_credit_the_template_that_was_answered(api, db):  # noqa: F811
    a = _org(db, "Acme", contact_email="a@acme.example", phone="+919839011111")
    b = _org(db, "Bolt", contact_email="a@bolt.example")
    brief = _brief(db, "Plants", a, b)
    _mail(api, a, template_name="First")
    _mail(api, a, template_name="Second")
    _reply(api, a, "interested")
    _mail(api, b, template_name="First")
    api.post("/api/outreach/calls", json={"organization_id": str(a.id), "outcome": "no_answer"})
    api.put(f"/api/organizations/{a.id}/deal", json={"stage": "won", "amount": 5000})
    got = api.get("/api/outreach/results").json()

    def row(group, name):
        r = next(x for x in got[group] if x["name"] == name)
        return r["contacted"], r["answered"], r["interested"], r["won"]

    assert row("template", "First") == (2, 0, 0, 0)
    assert row("template", "Second") == (1, 1, 1, 1)
    assert row("channel", "email") == (2, 1, 1, 1) and row("channel", "call")[:2] == (1, 0)
    assert row("list", "Plants") == row("total", "") == (2, 1, 1, 1)
    assert brief


def test_an_interested_company_is_a_deal_until_saved_or_refused(api, db):  # noqa: F811
    org = _org(db, "Acme", phone="+441134960000", country_code="GB")
    db.commit()
    event = api.post("/api/outreach/calls", json={
        "organization_id": str(org.id), "outcome": "interested"}).json()
    deal, = api.get("/api/deals").json()
    assert (deal["stage"], deal["currency"], deal["saved"]) == ("interested", "GBP", False)
    url = f"/api/organizations/{org.id}/deal"
    api.put(url, json={"stage": "quote", "amount": 250.5, "currency": "GBP", "note": " call Monday "})
    api.post(f"/api/outreach/events/{event['id']}/undo")
    deal, = api.get("/api/deals").json()
    assert (deal["stage"], deal["amount"], deal["note"], deal["saved"]) == (
        "quote", 250.5, "call Monday", True)
    assert api.put(url, json={"stage": "maybe"}).status_code == 422
    assert api.put(url, json={"stage": "won", "amount": -1}).status_code == 422
    assert api.delete(url).status_code == 200 and api.delete(url).status_code == 404
    assert api.get("/api/deals").json() == []


def test_merging_keeps_calls_and_the_deal(api, db):  # noqa: F811
    keep, lose = _org(db, "Acme", phone="+919839011111"), _org(db, "Acme Two", phone="+919839011112")
    db.commit()
    api.post("/api/outreach/calls", json={"organization_id": str(lose.id), "outcome": "interested"})
    api.put(f"/api/organizations/{lose.id}/deal", json={"stage": "meeting"})
    merge_organizations(db, keep.id, lose.id, score=1.0)
    db.commit()
    deal, = api.get("/api/deals").json()
    assert (deal["company"], deal["stage"]) == ("Acme", "meeting")
    assert len(api.get(f"/api/organizations/{keep.id}/outreach").json()["events"]) == 1


def test_a_finding_and_a_country_reach_the_draft(api, db):  # noqa: F811
    org = _org(db, "Acme", contact_email="a@acme.example")
    db.commit()
    made = api.post("/api/email-templates", json={
        "name": "UK", "subject": "Hi", "body": "Hello {name},\n\n{finding}\n\nBye", "country_code": "GB"}).json()
    assert made["country_code"] == "GB"
    body = {"organization_id": str(org.id), "template_id": made["id"]}
    plain = api.post("/api/outreach/draft", json=body).json()
    assert (plain["body"], plain["missing"]) == ("Hello Sir/Madam,\n\nBye", ["name"])
    full = api.post("/api/outreach/draft", json={**body, "finding": "A link is broken."}).json()
    assert full["body"] == "Hello Sir/Madam,\n\nA link is broken.\n\nBye"
    site = api.get(f"/api/organizations/{org.id}/site-check").json()
    assert site == {"read_at": None, "live": False, "findings": []}


def test_whatsapp_goes_to_mobiles_and_counts_unanswered_messages(api, db):  # noqa: F811
    org = _org(db, "Acme", phone="+919839011111", country_code="IN")
    _org(db, "Land Line", phone="+915322400000", country_code="IN")
    db.commit()
    day = {i["target"]["company"]: i["target"]["mobiles"] for i in _day(api)["fresh"]}
    assert day == {"Acme": ["+919839011111"], "Land Line": []}

    def send(follow):
        return api.post("/api/outreach/whatsapp", json={
            "organization_id": str(org.id), "phone": "+919839011111", "body": "Hello",
            "template_name": "WA", "follow_up_on": follow})

    send("2027-01-02")
    due, = _day(api)["due"]
    assert (due["channel"], due["target"]["unanswered"]) == ("whatsapp", {"email": 0, "whatsapp": 1})
    send("2027-01-09")
    assert _day(api)["due"] == []
    assert _reply(api, org, "interested").status_code == 409, "no email was sent"
    assert _reply(api, org, "interested", channel="whatsapp").status_code == 201
    assert api.get(f"/api/organizations/{org.id}/outreach").json()["unanswered"]["whatsapp"] == 0
    got = api.get("/api/outreach/results").json()
    assert [r["name"] for r in got["channel"]] == ["whatsapp"]
    assert (got["template"][0]["name"], got["template"][0]["interested"]) == ("WA", 1)


def test_a_script_needs_no_subject_but_an_email_does(api, db):  # noqa: F811
    body = {"name": "Script", "body": "Hello {name}", "channel": "call"}
    assert api.post("/api/email-templates", json=body).status_code == 201
    assert api.post("/api/email-templates", json={**body, "name": "x", "channel": "email"}).status_code == 422
    assert api.post("/api/email-templates", json={**body, "name": "y", "step": 4}).status_code == 422


def test_a_quote_gets_a_number_and_moves_the_deal(api, db):  # noqa: F811
    a, b = _org(db, "Acme"), _org(db, "Bolt")
    db.commit()
    quote = {"made_on": "2027-01-02", "sender": "Me", "receiver": "Acme", "currency": "INR",
             "items": [{"what": "Stock sheet", "amount": 4000}, {"what": "Training", "amount": 999.5}]}
    one = api.put(f"/api/organizations/{a.id}/quote", json=quote).json()
    assert (one["stage"], one["amount"], one["quote"]["number"]) == ("quote", 4999.5, "Q-2027-001")
    assert api.put(f"/api/organizations/{b.id}/quote", json=quote).json()["quote"]["number"] == "Q-2027-002"
    api.put(f"/api/organizations/{a.id}/deal", json={"stage": "won", "amount": 4999.5})
    again = api.put(f"/api/organizations/{a.id}/quote", json=quote).json()
    assert (again["stage"], again["quote"]["number"]) == ("won", "Q-2027-001")
    assert api.put(f"/api/organizations/{a.id}/quote", json={**quote, "items": []}).status_code == 422
