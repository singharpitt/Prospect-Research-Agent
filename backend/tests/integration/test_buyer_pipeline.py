"""Buyer discovery and email inference, end to end.

Runs the real handlers against a mocked company website. The assertions are
mostly about restraint: the pipeline's value comes from *not* collecting
everyone, so the tests check who was left out as carefully as who was kept.
"""

from __future__ import annotations

import socket
from unittest.mock import patch

import httpx
import pytest
import respx
from sqlalchemy import select

from app.jobq import claim, complete, enqueue
from app.models.base import (
    BuyerTier,
    DomainStatus,
    EmailStatus,
    OrgStatus,
    SourceKind,
)
from app.models.evidence import Evidence, Source
from app.models.organization import Domain, Organization
from app.models.person import DomainEmailProfile, Email, Person
from app.workers.registry import get_handler

pytestmark = pytest.mark.integration

HOMEPAGE = """
<html><head><title>Northwind Analytics</title></head><body>
  <nav>
    <a href="/about">About</a>
    <a href="/team">Our Team</a>
    <a href="/blog">Blog</a>
    <a href="https://linkedin.com/company/northwind">LinkedIn</a>
  </nav>
  <h1>Northwind Analytics</h1>
  <p>Data tooling for modern teams. Reach us at hello@northwind-analytics.com.</p>
</body></html>
"""

TEAM_PAGE = """
<html><head><title>Team — Northwind Analytics</title></head><body>
  <h1>Our team</h1>
  <div class="people">
    <div class="member">
      <h3>Ada Okonkwo</h3>
      <p class="role">Co-Founder &amp; CEO</p>
      <a href="mailto:ada.okonkwo@northwind-analytics.com">Email</a>
      <a href="https://www.linkedin.com/in/adaokonkwo">LinkedIn</a>
    </div>
    <div class="member">
      <h3>Bruno Keller</h3>
      <p class="role">Chief Technology Officer</p>
      <a href="mailto:bruno.keller@northwind-analytics.com">Email</a>
    </div>
    <div class="member">
      <h3>Carla Mendes</h3>
      <p class="role">Head of Revenue</p>
    </div>
    <div class="member">
      <h3>Dmitri Volkov</h3>
      <p class="role">Senior Data Engineer</p>
    </div>
    <div class="member">
      <h3>Elena Rossi</h3>
      <p class="role">Executive Assistant to the CEO</p>
    </div>
  </div>
  <footer>General enquiries: info@northwind-analytics.com</footer>
</body></html>
"""

_REAL_GETADDRINFO = socket.getaddrinfo


def _dns(host, port, *args, **kwargs):
    mapped = {
        "northwind-analytics.com": "93.184.216.35",
        "www.northwind-analytics.com": "93.184.216.35",
    }
    if host in mapped:
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
                 (mapped[host], port or 443))]
    return _REAL_GETADDRINFO(host, port, *args, **kwargs)


def route(hostname: str, path: str, method: str = "GET"):
    return respx.route(method=method, headers={"Host": hostname}, path=path)



def mock_conventional_paths(hostname: str = "northwind-analytics.com", *, exclude: set[str] | None = None) -> None:
    """Answer the conventional team-page probes with 404.

    Buyer discovery probes /about, /team and friends directly when a site's
    navigation yields nothing — a real behaviour that would otherwise make
    every test fail on an unmocked request.
    """
    from app.extraction.people import CONVENTIONAL_TEAM_PATHS

    skip = exclude or set()
    for candidate_path in CONVENTIONAL_TEAM_PATHS:
        if candidate_path in skip:
            continue
        route(hostname, candidate_path).mock(return_value=httpx.Response(404))


@pytest.fixture
def website():
    with patch("socket.getaddrinfo", _dns), respx.mock:
        route("northwind-analytics.com", "/robots.txt").mock(
            return_value=httpx.Response(404)
        )
        route("northwind-analytics.com", "/").mock(
            return_value=httpx.Response(
                200, text=HOMEPAGE, headers={"content-type": "text/html"}
            )
        )
        route("northwind-analytics.com", "/team").mock(
            return_value=httpx.Response(
                200, text=TEAM_PAGE, headers={"content-type": "text/html"}
            )
        )
        route("northwind-analytics.com", "/about").mock(
            return_value=httpx.Response(
                200, text=HOMEPAGE, headers={"content-type": "text/html"}
            )
        )
        mock_conventional_paths(exclude={"/about", "/team"})
        yield


@pytest.fixture
def org(db):
    source = Source(
        key="company_site", name="Company website",
        kind=SourceKind.WEB_CRAWL, adapter="web.company_site", trust_score=0.85,
    )
    db.add(source)

    organization = Organization(
        canonical_name="Northwind Analytics",
        normalized_name="northwind analytics",
        name_block_key="nort-anal-2",
        country_code="GB",
        primary_domain="northwind-analytics.com",
        status=OrgStatus.QUALIFIED,
        icp_score=80.0,
        priority_score=80.0,
        employee_count=40,
    )
    db.add(organization)
    db.flush()
    db.add(
        Domain(
            organization_id=organization.id,
            hostname="northwind-analytics.com",
            registrable_domain="northwind-analytics.com",
            status=DomainStatus.VERIFIED,
            is_primary=True,
            confidence=0.9,
        )
    )
    db.commit()
    return organization


def run_job(db, job_type: str, payload: dict):
    enqueue(db, job_type, payload)
    db.commit()
    jobs = claim(db, "test", job_types=[job_type], limit=1)
    db.commit()
    assert jobs, f"no {job_type} job was claimable"
    result = get_handler(job_type)(db, jobs[0])
    complete(db, jobs[0].id, result if isinstance(result, dict) else None)
    db.commit()
    return result


class TestBuyerDiscovery:
    def test_buyers_are_found_and_classified(self, db, org, website):
        result = run_job(db, "buyer.discover", {"organization_id": str(org.id)})

        assert result["stored"] >= 3
        people = {
            p.full_name: p
            for p in db.execute(select(Person)).scalars().all()
        }
        assert people["Ada Okonkwo"].buyer_tier == BuyerTier.TIER_1
        assert people["Bruno Keller"].buyer_tier == BuyerTier.TIER_2
        assert people["Carla Mendes"].buyer_tier == BuyerTier.TIER_3
        assert people["Carla Mendes"].function == "sales"

    def test_non_buyers_are_not_stored(self, db, org, website):
        """An engineer and an assistant on the team page are not buyers."""
        run_job(db, "buyer.discover", {"organization_id": str(org.id)})
        names = {p.full_name for p in db.execute(select(Person)).scalars().all()}
        assert "Dmitri Volkov" not in names
        assert "Elena Rossi" not in names

    def test_discovery_alone_does_not_make_an_organization_active(self, db, org, website):
        """Storing a buyer is not the same as having someone an operator can
        act on. An earlier version promoted here and marked ICP-rejected
        organizations active, leaving the record contradicting its own scoring.
        Only an accepted prospect earns ACTIVE, and prospect.evaluate owns it."""
        run_job(db, "buyer.discover", {"organization_id": str(org.id)})
        db.refresh(org)
        assert org.status == OrgStatus.QUALIFIED
        assert org.last_enriched_at is not None

    def test_an_accepted_prospect_makes_the_organization_active(self, db, org, website):
        run_job(db, "buyer.discover", {"organization_id": str(org.id)})
        with patch(
            "app.workers.handlers.emails.lookup_mx", return_value=(True, ["mx.example.com"])
        ):
            run_job(db, "email.infer", {"organization_id": str(org.id)})
        run_job(db, "prospect.evaluate", {"organization_id": str(org.id)})

        db.refresh(org)
        from app.models.prospect import Prospect
        from app.models.base import ProspectStatus

        accepted = db.execute(
            select(Prospect).where(Prospect.status == ProspectStatus.ACCEPTED)
        ).scalars().all()
        assert accepted, "the pipeline must produce at least one accepted prospect"
        assert org.status == OrgStatus.ACTIVE

    def test_the_attempt_itself_is_recorded(self, db, org, website):
        """"No buyers found" must be distinguishable from "never looked"."""
        run_job(db, "buyer.discover", {"organization_id": str(org.id)})
        record = db.execute(
            select(Evidence).where(
                Evidence.attribute == "organization.buyer_discovery"
            )
        ).scalars().one()
        assert record.value_json["pages_fetched"] >= 1
        assert record.value_json["policy_band"] == "11-50"
        assert record.value_json["rejected"] >= 1
        assert record.value_json["buyers_identified"] >= 3

    def test_every_buyer_carries_its_provenance(self, db, org, website):
        run_job(db, "buyer.discover", {"organization_id": str(org.id)})
        title_evidence = db.execute(
            select(Evidence).where(Evidence.attribute == "person.title")
        ).scalars().all()
        assert title_evidence
        for record in title_evidence:
            assert record.source_url
            assert record.collector == "people_extractor"
            assert record.value_json["tier"]

    def test_rerunning_does_not_duplicate_people(self, db, org, website):
        run_job(db, "buyer.discover", {"organization_id": str(org.id)})
        first = len(db.execute(select(Person)).scalars().all())
        run_job(db, "buyer.discover", {"organization_id": str(org.id)})
        assert len(db.execute(select(Person)).scalars().all()) == first

    def test_an_organization_with_no_verified_domain_is_skipped(self, db, org):
        db.execute(
            Domain.__table__.update().values(status=DomainStatus.UNRESOLVED.value)
        )
        db.commit()
        result = run_job(db, "buyer.discover", {"organization_id": str(org.id)})
        assert "skipped" in result

    def test_a_rejected_organization_is_not_crawled(self, db, org, website):
        org.status = OrgStatus.REJECTED
        db.commit()
        result = run_job(db, "buyer.discover", {"organization_id": str(org.id)})
        assert "skipped" in result


class TestEmailInference:
    def _discover_then_infer(self, db, org):
        run_job(db, "buyer.discover", {"organization_id": str(org.id)})
        with patch("app.workers.handlers.emails.lookup_mx", return_value=(True, ["mx.example.com"])):
            return run_job(db, "email.infer", {"organization_id": str(org.id)})

    def test_observed_addresses_are_stored(self, db, org, website):
        self._discover_then_infer(db, org)
        addresses = {e.address for e in db.execute(select(Email)).scalars().all()}
        assert "ada.okonkwo@northwind-analytics.com" in addresses
        assert "bruno.keller@northwind-analytics.com" in addresses

    def test_role_mailboxes_are_labelled_not_treated_as_buyers(self, db, org, website):
        self._discover_then_infer(db, org)
        role = db.execute(
            select(Email).where(Email.address == "info@northwind-analytics.com")
        ).scalar_one_or_none()
        if role is not None:
            assert role.status == EmailStatus.ROLE_ACCOUNT
            assert role.person_id is None

    def test_the_pattern_is_learned_and_applied(self, db, org, website):
        """Two observed addresses establish {first}.{last}, which then supplies
        an address for the buyer whose own was never published."""
        result = self._discover_then_infer(db, org)
        assert result["pattern"] == "{first}.{last}"

        carla = db.execute(
            select(Email).where(Email.address == "carla.mendes@northwind-analytics.com")
        ).scalar_one_or_none()
        assert carla is not None
        assert carla.origin == "pattern_inferred"
        assert carla.pattern_used == "{first}.{last}"

    def test_a_generated_address_is_less_confident_than_an_observed_one(
        self, db, org, website
    ):
        """It is an inference, and the record has to say so."""
        self._discover_then_infer(db, org)
        observed = db.execute(
            select(Email).where(Email.origin == "observed", Email.person_id.isnot(None))
        ).scalars().first()
        generated = db.execute(
            select(Email).where(Email.origin == "pattern_inferred")
        ).scalars().first()
        assert observed and generated
        assert generated.confidence < observed.confidence

    def test_addresses_attach_to_the_right_person(self, db, org, website):
        self._discover_then_infer(db, org)
        ada = db.execute(
            select(Person).where(Person.full_name == "Ada Okonkwo")
        ).scalar_one()
        ada_email = db.execute(
            select(Email).where(Email.person_id == ada.id)
        ).scalars().first()
        assert ada_email.address.startswith("ada.okonkwo@")

    def test_the_domain_mail_profile_is_cached(self, db, org, website):
        """One MX lookup per domain, not one per address."""
        self._discover_then_infer(db, org)
        profile = db.execute(select(DomainEmailProfile)).scalars().one()
        assert profile.domain == "northwind-analytics.com"
        assert profile.has_mx is True
        assert profile.dominant_pattern == "{first}.{last}"

    def test_inference_reads_stored_documents_without_refetching(self, db, org, website):
        """The pages were already stored during buyer discovery; re-reading
        them is the whole argument for keeping raw evidence."""
        run_job(db, "buyer.discover", {"organization_id": str(org.id)})

        with respx.mock(assert_all_called=False) as blocked, patch(
            "app.workers.handlers.emails.lookup_mx", return_value=(True, ["mx.example.com"])
        ):
            # No routes registered: any outbound request would raise here.
            result = run_job(db, "email.infer", {"organization_id": str(org.id)})

        assert result["observed"] >= 2

    def test_a_suppressed_domain_is_skipped(self, db, org, website):
        from app.models.person import SuppressionEntry

        run_job(db, "buyer.discover", {"organization_id": str(org.id)})
        db.add(
            SuppressionEntry(
                entry_type="domain", value_normalized="northwind-analytics.com",
                reason="requested removal",
            )
        )
        db.commit()

        result = run_job(db, "email.infer", {"organization_id": str(org.id)})
        assert "skipped" in result


class TestARoleMailboxBesideANameIsTheCompanys:
    """The contact strategies have refused these for a while; this path had not.

    A shared mailbox standing next to a person on a team page is the company's
    address, not that person's, and storing it against them is the
    company-mailbox-to-person-email promotion the product forbids. It is kept —
    as the organization's.
    """

    def test_it_is_not_attached_to_the_person(self, db):
        from app.core.email_validation import assess
        from app.models.person import Email
        from app.workers.handlers.buyers import _store_organization_email

        organization = Organization(
            canonical_name="Muster Digital", normalized_name="muster digital",
            name_block_key="must-digi-2", primary_domain="muster.de",
            status=OrgStatus.QUALIFIED,
        )
        db.add(organization)
        db.flush()

        _store_organization_email(db, organization, None, assess("info@muster.de", skip_dns=True))
        db.commit()

        stored = db.execute(select(Email).where(Email.address == "info@muster.de")).scalar_one()
        assert stored.person_id is None, "a role mailbox must not belong to a person"
        assert stored.is_role_account is True
        assert stored.organization_id == organization.id
