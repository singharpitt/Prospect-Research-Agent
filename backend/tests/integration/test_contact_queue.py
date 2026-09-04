"""The contact queue endpoint — the product's real work list.

A buyer with no contact is not a failure to be hidden; it is a specific task,
and the queue exists so an operator can tell a closeable one from a finished
one. These tests exercise the route rather than the diagnosis function, because
the thing that would break silently is the wiring: a queue that returns 200 and
an empty list looks exactly like a queue with nothing to do.
"""

from __future__ import annotations

import pytest

from app.models.base import BuyerTier, EmailStatus, OrgStatus, ProspectStatus
from app.models.organization import Organization
from app.models.person import Email, Person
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
    return TestClient(app), ({"Authorization": f"Bearer {token}"} if token else {})


@pytest.fixture
def unreachable_buyer(db):
    organization = Organization(
        canonical_name="Muster Digital",
        normalized_name="muster digital",
        name_block_key="must-digi-2",
        country_code="DE",
        primary_domain="muster-digital.de",
        status=OrgStatus.QUALIFIED,
        icp_score=72.0,
    )
    db.add(organization)
    db.flush()

    person = Person(
        organization_id=organization.id,
        full_name="Achim Kirch",
        normalized_name="achim kirch",
        first_name="achim",
        last_name="kirch",
        title_raw="Managing Director",
        title_normalized="managing director",
        buyer_tier=BuyerTier.TIER_1,
    )
    db.add(person)
    db.flush()

    # The company mailbox the imprint is legally obliged to publish. It belongs
    # to the organization, not to Achim.
    db.add(
        Email(
            organization_id=organization.id,
            address="info@muster-digital.de",
            local_part="info",
            domain="muster-digital.de",
            origin="observed",
            acquisition_method="observed",
            status=EmailStatus.ROLE_ACCOUNT,
            is_role_account=True,
        )
    )
    db.add(
        Prospect(
            person_id=person.id,
            organization_id=organization.id,
            status=ProspectStatus.MISSING_CONTACT,
            confidence=0.4,
            full_name=person.full_name,
            title=person.title_raw,
            buyer_tier=BuyerTier.TIER_1,
            company_name=organization.canonical_name,
            domain=organization.primary_domain,
            country_code=organization.country_code,
            icp_score=organization.icp_score,
        )
    )
    db.commit()
    return person


def test_an_unreachable_buyer_appears_with_a_reason(db, unreachable_buyer):
    client, headers = _client(db)
    with client:
        response = client.get("/api/contact-queue", headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    item = next(i for i in body["items"] if i["full_name"] == "Achim Kirch")

    assert item["organization"] == "Muster Digital"
    assert item["title"] == "Managing Director"
    assert item["buyer_tier"] == "tier_1"
    # A gap without a reason is a shrug, which is what this replaces.
    assert item["detail"]
    assert item["next_action"]


def test_the_company_mailbox_is_not_reported_as_this_persons_contact(db, unreachable_buyer):
    """The whole point. Achim is unreachable *even though* the org has an address."""
    client, headers = _client(db)
    with client:
        body = client.get("/api/contact-queue", headers=headers).json()

    item = next(i for i in body["items"] if i["full_name"] == "Achim Kirch")
    assert "info@muster-digital.de" not in str(item)


def test_gaps_are_summarised_for_the_filter_strip(db, unreachable_buyer):
    client, headers = _client(db)
    with client:
        body = client.get("/api/contact-queue", headers=headers).json()

    assert body["gaps"], "the queue must say why, in aggregate, not only per person"
    assert sum(g["count"] for g in body["gaps"]) == body["total"]


def test_filtering_to_one_gap_narrows_the_list(db, unreachable_buyer):
    client, headers = _client(db)
    with client:
        everything = client.get("/api/contact-queue", headers=headers).json()
        gap = everything["gaps"][0]["gap"]
        filtered = client.get(f"/api/contact-queue?gap={gap}", headers=headers).json()

    assert filtered["items"]
    assert {i["gap"] for i in filtered["items"]} == {gap}


def test_the_queue_requires_authentication(db, unreachable_buyer):
    from app.config import get_settings

    if not get_settings().api_token:
        pytest.skip("no token configured in this environment")
    client, _ = _client(db)
    with client:
        assert client.get("/api/contact-queue").status_code == 401


def test_the_prospect_detail_endpoint_returns_a_prospect(db, unreachable_buyer):
    """A field added to the summary schema collided with an explicit keyword
    in the detail constructor, so every click on a row returned 500. Nothing
    exercised this endpoint, so nothing caught it."""
    client, headers = _client(db)
    with client:
        listing = client.get("/api/prospects", headers=headers).json()
        prospect_id = listing["items"][0]["id"]
        response = client.get(f"/api/prospects/{prospect_id}", headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["full_name"]
    # The two views must agree: both read the denormalised copy on the row.
    assert body["company_email"] == listing["items"][0]["company_email"]
    assert body["industry"] == listing["items"][0]["industry"]
