"""Per-brief CSV export: only wanted fields, each with a provenance label."""

from __future__ import annotations

import csv
import io

import pytest

from app.core import evidence as ev
from app.models.base import BuyerTier, SourceKind
from app.models.brief import Brief, BriefRunStatus
from app.models.evidence import Source
from app.models.organization import Organization
from app.models.person import Person
from app.models.prospect import Prospect

pytestmark = pytest.mark.integration


def _client(db):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.db import get_db
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    token = get_settings().api_token
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return TestClient(app), headers


def _setup(db, wanted):
    brief = Brief(
        name="export brief",
        status="active",
        geography={"country": "IN", "regions": ["all"], "cities": ["all"]},
        target_roles=["founder"],
        wanted_fields=wanted,
        field_strictness={f: "keep_blank" for f in wanted},
        company_filters={"keywords": ["x"], "name_excludes": [], "size_band": None},
        company_limit=10,
        budget_cap=0,
    )
    db.add(brief)
    db.flush()

    source = Source(
        key=f"brief:{brief.id}", name="s", kind=SourceKind.MANUAL,
        adapter="web.domain_list", enabled=True,
    )
    db.add(source)
    org = Organization(canonical_name="Acme", normalized_name="acme", name_block_key="acme")
    db.add(org)
    db.flush()

    # Link the org to the brief source through evidence (how export finds it).
    ev.record(
        db, subject_type="organization", subject_id=org.id,
        attribute="organization.name", value="Acme",
        source_id=source.id, collector="web.domain_list", collector_version="1",
        organization_id=org.id,
    )
    person = Person(organization_id=org.id, full_name="Jane Doe",
                    normalized_name="jane doe", buyer_tier=BuyerTier.TIER_1,
                    linkedin_url="https://linkedin.com/in/jane-doe")
    db.add(person)
    db.flush()
    prospect = Prospect(
        person_id=person.id, organization_id=org.id, full_name="Jane Doe", title="Founder",
        company_name="Acme", status="accepted",
        email_address="jane@acme.example", email_status="deliverable",
        phone="+911234567890",
    )
    db.add(prospect)
    db.commit()
    return brief


def _parse(text):
    return list(csv.reader(io.StringIO(text)))


def test_export_only_contains_wanted_fields(db):
    brief = _setup(db, ["person_email", "linkedin_url"])
    client, headers = _client(db)
    r = client.get(f"/api/briefs/{brief.id}/export.csv", headers=headers)
    assert r.status_code == 200, r.text
    rows = _parse(r.text)
    header = rows[0]
    assert header == [
        "company", "domain", "full_name", "title",
        "person_email", "person_email_source",
        "linkedin_url", "linkedin_url_source",
    ]
    # phone was not wanted, so no phone column.
    assert "phone" not in header


def test_labels_are_correct(db):
    brief = _setup(db, ["person_email", "linkedin_url", "phone"])
    client, headers = _client(db)
    r = client.get(f"/api/briefs/{brief.id}/export.csv", headers=headers)
    rows = _parse(r.text)
    header, data = rows[0], rows[1]
    record = dict(zip(header, data))
    # Deliverable email -> verified.
    assert record["person_email"] == "jane@acme.example"
    assert record["person_email_source"] == "verified"
    # LinkedIn found on a page / via search -> found.
    assert record["linkedin_url_source"] == "found"
    # Phone present -> found.
    assert record["phone_source"] == "found"


def test_empty_when_no_source_yet(db):
    # A brief that has never produced anything exports just the header.
    brief = Brief(
        name="unused", status="draft",
        geography={"country": "IN", "regions": ["all"], "cities": ["all"]},
        target_roles=[], wanted_fields=["person_email"],
        field_strictness={"person_email": "keep_blank"},
        company_filters={"keywords": [], "name_excludes": [], "size_band": None},
        company_limit=10, budget_cap=0,
    )
    db.add(brief)
    db.commit()
    client, headers = _client(db)
    r = client.get(f"/api/briefs/{brief.id}/export.csv", headers=headers)
    assert r.status_code == 200
    rows = _parse(r.text)
    assert len(rows) == 1  # header only
