"""Decisions, blocker groups, stopped jobs, company export, merge answers."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.models.base import BuyerTier, JobStatus, OrgStatus, ProspectStatus, SourceKind
from app.models.evidence import Source
from app.models.ops import Job, MergeDecision
from app.models.organization import Domain, Organization
from app.models.person import DomainEmailProfile, Person
from app.models.prospect import Prospect
from app.models.review import PersonReview
from app.workers.handlers.contacts import _close_research_request

pytestmark = pytest.mark.integration

GROUPS = ("ready", "more_work", "nothing_published", "no_email")


@pytest.fixture
def api(db):
    from tests.integration.test_briefs import _client

    client, headers = _client(db)
    client.headers.update(headers)
    return client


def _org(db, name, **over):
    slug = name.lower().replace(" ", "")
    over.setdefault("status", OrgStatus.QUALIFIED)
    over.setdefault("primary_domain", f"{slug}.com")
    org = Organization(canonical_name=name, normalized_name=name.lower(),
                       name_block_key=slug[:12], **over)
    db.add(org)
    db.flush()
    return org


def _person(db, org, name, status=ProspectStatus.MISSING_CONTACT, **over):
    person = Person(organization_id=org.id, full_name=name, normalized_name=name.lower(),
                    title_raw="Founder", buyer_tier=BuyerTier.TIER_1)
    db.add(person)
    db.flush()
    db.add(Prospect(person_id=person.id, organization_id=org.id, full_name=name,
                    title="Founder", company_name=org.canonical_name,
                    buyer_tier=BuyerTier.TIER_1, status=status, **over))
    db.commit()
    return person


# --- groups ---------------------------------------------------------------


def test_every_buyer_is_in_exactly_one_group(api, db):
    org = _org(db, "Acme")
    _person(db, org, "Ready One", ProspectStatus.ACCEPTED, booking_url="https://cal.com/x")
    _person(db, org, "Work One")
    _person(db, org, "Blocked One", ProspectStatus.SUPPRESSED)
    body = api.get("/api/blockers").json()
    assert body["found"] == 2, "a do-not-contact person is not offered at all"
    assert sum(body["groups"].values()) == body["total"] == 2
    assert body["groups"]["ready"] == 1

    page = api.get("/api/prospects?blocker=ready").json()
    assert [p["full_name"] for p in page["items"]] == ["Ready One"]
    assert page["total"] == 1
    assert page["blockers"]["more_work"] == 1, "tabs count the other groups too"
    item = api.get("/api/prospects?blocker=more_work").json()["items"][0]
    assert item["blocker_why"] and item["blocker_next"]
    assert api.get("/api/prospects?blocker=nonsense").status_code == 422


def test_a_domain_without_mail_is_its_own_group(api, db):
    org = _org(db, "Nomail")
    db.add(DomainEmailProfile(domain="nomail.com", has_mx=False))
    _store_page(db, org)
    _person(db, org, "No Mail")
    item = api.get("/api/prospects").json()["items"][0]
    assert item["blocker"] == "no_email"


def _store_page(db, org):
    from app.models.evidence import RawDocument

    db.add(RawDocument(
        organization_id=org.id, url="https://x.com/", url_canonical="https://x.com/",
        url_sha256="a" * 64, hostname="x.com", content_sha256="b" * 64,
        byte_size=1, storage_path="x", http_status=200,
        fetched_at=datetime.now(timezone.utc), last_seen_at=datetime.now(timezone.utc),
    ))
    db.flush()


# --- decisions ------------------------------------------------------------


def test_not_a_fit_leaves_lists_and_exports_and_undo_brings_it_back(api, db):
    org = _org(db, "Acme")
    person = _person(db, org, "Jane Doe", ProspectStatus.ACCEPTED,
                     booking_url="https://cal.com/x")
    url = f"/api/people/{person.id}/review"
    assert api.post(url, json={"decision": "not_fit"}).status_code == 201
    assert api.get("/api/prospects?review=active").json()["total"] == 0
    assert api.get("/api/prospects?review=not_fit").json()["total"] == 1
    assert api.get("/api/blockers").json()["total"] == 0
    assert "Jane Doe" not in api.get("/api/export/prospects.csv").text
    # A decision about fit is not a do-not-contact entry.
    assert api.get("/api/suppressions").json() == []

    assert api.post("/api/reviews/undo").json()["full_name"] == "Jane Doe"
    assert api.get("/api/prospects?review=undecided").json()["total"] == 1
    assert "Jane Doe" in api.get("/api/export/prospects.csv").text
    assert api.post("/api/reviews/undo").status_code == 404


def test_undo_restores_the_decision_that_was_replaced(api, db):
    person = _person(db, _org(db, "Acme"), "Jane Doe")
    url = f"/api/people/{person.id}/review"
    api.post(url, json={"decision": "keep"})
    api.post(url, json={"decision": "not_fit"})
    api.post(f"{url}/undo")
    assert api.get("/api/prospects").json()["items"][0]["review"] == "keep"


def test_research_queues_a_search_and_returns_the_person_after_it(api, db):
    person = _person(db, _org(db, "Acme"), "Jane Doe")
    api.post(f"/api/people/{person.id}/review", json={"decision": "research"})
    jobs = {j.job_type: j for j in db.scalars(select(Job))}
    assert jobs["contact.acquire"].payload["person_id"] == str(person.id)
    # No page was ever stored for this company, so the site is read first.
    assert jobs["buyer.discover"].priority > jobs["contact.acquire"].priority

    _close_research_request(db, jobs["contact.acquire"].payload["review_id"])
    db.commit()
    assert api.get("/api/prospects?review=undecided").json()["total"] == 1
    assert db.scalar(select(PersonReview)).closed_reason == "researched"


def test_undoing_research_cancels_the_search(api, db):
    person = _person(db, _org(db, "Acme"), "Jane Doe")
    api.post(f"/api/people/{person.id}/review", json={"decision": "research"})
    api.post("/api/reviews/undo")
    job = db.scalar(select(Job).where(Job.job_type == "contact.acquire"))
    db.refresh(job)
    assert job.status == JobStatus.CANCELLED


def test_review_input_is_checked(api, db):
    person = _person(db, _org(db, "Acme"), "Jane Doe")
    assert api.post(f"/api/people/{person.id}/review",
                    json={"decision": "delete"}).status_code == 422
    assert api.post(f"/api/people/{uuid.uuid4()}/review",
                    json={"decision": "keep"}).status_code == 404


def test_people_export_follows_the_screen_filters(api, db):
    org = _org(db, "Acme")
    _person(db, org, "Ready One", ProspectStatus.ACCEPTED, booking_url="https://cal.com/x")
    _person(db, org, "Work One")

    def names(query):
        text = api.get(f"/api/export/prospects.csv?{query}").text
        return {r["full_name"] for r in csv.DictReader(io.StringIO(text))}

    assert names("") == {"Ready One"}
    assert names("status=all") == {"Ready One", "Work One"}
    assert names("status=all&blocker=more_work") == {"Work One"}
    assert names("status=all&q=ready") == {"Ready One"}
    assert api.get("/api/export/prospects.csv?blocker=x").status_code == 422
    assert api.get("/api/export/prospects.csv?review=x").status_code == 422


# --- jobs and sources -----------------------------------------------------


def test_stopped_jobs_show_their_reason_and_can_be_retried(api, db):
    org = _org(db, "Acme")
    first = Job(job_type="buyer.discover", status=JobStatus.DEAD, last_error="boom",
                payload={"organization_id": str(org.id)}, dedup_key="k")
    second = Job(job_type="maintenance.reap", status=JobStatus.DEAD, last_error="bang",
                 payload={})
    db.add_all([first, second])
    db.commit()
    body = api.get("/api/jobs").json()
    assert body["counts"]["dead"] == body["total"] == 2
    assert {(j["last_error"], j["subject"]) for j in body["items"]} == {
        ("boom", "Acme"), ("bang", None)}

    assert api.post(f"/api/jobs/{first.id}/retry").status_code == 200
    assert api.post(f"/api/jobs/{first.id}/retry").status_code == 409
    assert db.scalar(select(Job).where(Job.status == JobStatus.PENDING)).payload == first.payload
    assert api.post("/api/jobs/dismiss-stopped").json() == {"dismissed": 1}
    assert api.get("/api/jobs").json()["total"] == 0


def test_a_label_only_source_cannot_be_run(api, db):
    db.add(Source(key="company_site", name="Company website", kind=SourceKind.WEB_CRAWL,
                  adapter="web.company_site", enabled=True))
    db.commit()
    assert api.get("/api/sources").json()[0]["runnable"] is False
    assert api.post("/api/sources/company_site/run").status_code == 409
    assert db.scalar(select(Job)) is None


def test_usable_contacts_never_exceed_all_contacts(api, db):
    person = _person(db, _org(db, "Acme"), "Jane Doe")
    person.booking_url = "https://cal.com/jane"
    db.commit()
    stats = api.get("/api/stats").json()
    assert stats["usable_contacts"] == 1
    assert stats["contact_candidates"] >= stats["usable_contacts"]


# --- companies ------------------------------------------------------------


def test_company_export_counts_buyers_and_disarms_formulas(api, db):
    org = _org(db, "=cmd()")
    _person(db, org, "Jane Doe")
    _org(db, "Turned Away", status=OrgStatus.REJECTED,
         icp_reasons={"gates": {"country": "failed: BR not in profile"}})
    db.commit()
    rows = list(csv.DictReader(io.StringIO(api.get("/api/export/companies.csv").text)))
    assert len(rows) == 1
    assert rows[0]["company"] == "'=cmd()"
    assert rows[0]["buyers"] == "1"

    every = list(csv.DictReader(io.StringIO(
        api.get("/api/export/companies.csv?status=all").text)))
    assert len(every) == 2
    assert any("Country" in r["rejected_because"] for r in every)
    assert api.get("/api/export/companies.csv?status=accepted").status_code == 422

    listed = api.get("/api/organizations?status=qualified").json()["items"][0]
    assert sum(listed["buyers_by_blocker"].values()) == 1


def _pair(db):
    a, b = _org(db, "Acme"), _org(db, "Acme Ltd")
    for org in (a, b):
        db.add(Domain(organization_id=org.id, hostname=org.primary_domain,
                      registrable_domain=org.primary_domain, is_primary=True))
    review = MergeDecision(survivor_id=a.id, candidate_id=b.id,
                           decision="needs_review", score=0.7)
    db.add(review)
    db.commit()
    return a, b, review


def test_merging_moves_people_and_leaves_one_primary_website(api, db):
    a, b, review = _pair(db)
    person = _person(db, a, "Jane Doe")
    r = api.post(f"/api/merge-reviews/{review.id}", json={"action": "merge", "keep_id": str(b.id)})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Organization, a.id).status == OrgStatus.MERGED
    assert db.get(Person, person.id).organization_id == b.id
    prospect = db.scalar(select(Prospect))
    assert (prospect.organization_id, prospect.company_name) == (b.id, "Acme Ltd")
    primaries = db.scalars(select(Domain.hostname).where(Domain.is_primary)).all()
    assert primaries == ["acmeltd.com"]
    assert api.get("/api/merge-reviews").json() == []
    assert api.get("/api/stats").json()["merge_reviews_pending"] == 0


def test_keeping_separate_closes_the_question(api, db):
    a, _b, review = _pair(db)
    url = f"/api/merge-reviews/{review.id}"
    assert api.post(url, json={"action": "merge", "keep_id": str(uuid.uuid4())}).status_code == 422
    assert api.post(url, json={"action": "separate"}).json()["decision"] == "rejected"
    assert api.post(url, json={"action": "merge"}).status_code == 409
    assert api.get("/api/merge-reviews").json() == []
    assert db.get(Organization, a.id).status == OrgStatus.QUALIFIED


# --- list details the screens rely on -------------------------------------

def test_people_can_be_listed_for_one_company(api, db):
    ours, theirs = _org(db, "Ours"), _org(db, "Theirs")
    _person(db, ours, "Ada Byron")
    _person(db, theirs, "Grace Hopper")
    items = api.get(f"/api/prospects?organization_id={ours.id}").json()["items"]
    assert [i["full_name"] for i in items] == ["Ada Byron"]


def test_a_reworded_title_is_not_a_second_person(db):
    from app.extraction.people import BuyerCandidate
    from app.core.buyer import classify_title
    from app.workers.handlers.buyers import _persist

    org = _org(db, "Getsafe")
    for title in ("Head of Marketing", "CTO and co-founder", "CTO and co-founder of Getsafe"):
        _persist(db, org, None, BuyerCandidate(
            full_name="Marius Example", title=title, classification=classify_title(title),
            confidence=0.6, source_url="https://getsafe.com/team",
        ))
    db.commit()
    person = db.execute(select(Person).where(Person.organization_id == org.id)).scalar_one()
    # The more senior title wins, whichever page was read last.
    assert "founder" in person.title_raw.lower()


def test_form_hints_are_not_addresses():
    from app.extraction.emails import extract_emails

    assert extract_emails("<p>email@gmail.com email@address.com email@studio.co.uk</p>") == {
        "email@studio.co.uk"
    }
