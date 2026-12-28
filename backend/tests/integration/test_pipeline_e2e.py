"""Slice 1 acceptance test: source -> organization -> domain -> ICP.

Runs the real handlers against a mocked internet, so the assertions cover the
actual pipeline rather than a simulation of it. The mocked upstream is shaped
exactly like the live Greenhouse payload verified in
``test_greenhouse_live.py``.
"""

from __future__ import annotations

import json
import socket
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import httpx
import pytest
import respx
from sqlalchemy import select

from app.jobq import claim, complete, enqueue
from app.models.base import DomainStatus, OrgStatus, SourceKind
from app.models.evidence import Evidence, RawDocument, Signal, Source
from app.models.organization import Domain, Organization
from app.workers.registry import get_handler

pytestmark = pytest.mark.integration

BOARD = {"name": "Northwind Analytics", "content": "<p>We build data tooling.</p>"}


def _days_ago(days: int) -> str:
    """A Greenhouse-shaped ``updated_at`` relative to today.

    The posting dates must stay inside ``greenhouse.SIGNAL_FRESHNESS`` (90 days)
    or the adapter drops the hiring signal and the ``Signal`` assertion below
    fails. Hard-coded 2026-08 dates made this test expire silently once the
    wall-clock crossed that window, so the dates are computed instead.
    """
    moment = datetime.now(timezone.utc) - timedelta(days=days)
    return moment.strftime("%Y-%m-%dT%H:%M:%S-04:00")

JOBS = {
    "jobs": [
        {
            "id": 1, "title": "Account Executive",
            "absolute_url": "https://boards.greenhouse.io/northwind/jobs/1",
            "location": {"name": "London, United Kingdom"},
            "offices": [{"name": "London, United Kingdom"}],
            "departments": [{"name": "Sales"}],
            "updated_at": _days_ago(5),
            "content": (
                "<p>Northwind Analytics is hiring. See our privacy notice at "
                "https://www.northwind-analytics.com/legal/privacy and our "
                "product at https://www.northwind-analytics.com/product. "
                "EEOC: https://www.eeoc.gov/notice</p>"
            ),
        },
        {
            "id": 2, "title": "Head of Marketing",
            "absolute_url": "https://boards.greenhouse.io/northwind/jobs/2",
            "location": {"name": "London, United Kingdom"},
            "offices": [{"name": "London, United Kingdom"}],
            "departments": [{"name": "Marketing"}],
            "updated_at": _days_ago(10),
            "content": (
                "<p>Join us. Privacy: https://www.northwind-analytics.com/legal/privacy "
                "Apply at https://boards.greenhouse.io/northwind</p>"
            ),
        },
        {
            "id": 3, "title": "Data Engineer",
            "absolute_url": "https://boards.greenhouse.io/northwind/jobs/3",
            "location": {"name": "Manchester, United Kingdom"},
            "offices": [{"name": "Manchester, United Kingdom"}],
            "departments": [{"name": "Engineering"}],
            "updated_at": _days_ago(15),
            "content": "<p>See https://www.northwind-analytics.com/careers</p>",
        },
    ],
    "meta": {"total": 3},
}

COMPANY_HTML = (
    "<html><head><title>Northwind Analytics — Data tooling for teams</title></head>"
    "<body><h1>Northwind Analytics</h1>"
    '<nav><a href="/team">Our team</a></nav>'
    + "<p>We build analytics infrastructure for modern data teams.</p>" * 40
    + "</body></html>"
)

TEAM_HTML = (
    "<html><head><title>Team — Northwind Analytics</title></head><body>"
    "<h1>Northwind Analytics team</h1>"
    '<div class="m"><h3>Ada Okonkwo</h3><p>Co-Founder &amp; CEO</p>'
    '<a href="mailto:ada.okonkwo@northwind-analytics.com">Email</a></div>'
    '<div class="m"><h3>Bruno Keller</h3><p>Chief Technology Officer</p>'
    '<a href="mailto:bruno.keller@northwind-analytics.com">Email</a></div>'
    '<div class="m"><h3>Dmitri Volkov</h3><p>Senior Data Engineer</p></div>'
    + "<p>Northwind Analytics builds data tooling.</p>" * 20
    + "</body></html>"
)

_REAL_GETADDRINFO = socket.getaddrinfo


def _dns(host, port, *args, **kwargs):
    """Resolve the fixture hosts to a public address; pass everything else
    (notably the test database's "db") through to the real resolver."""
    mapped = {
        "boards-api.greenhouse.io": "93.184.216.34",
        "northwind-analytics.com": "93.184.216.35",
        "www.northwind-analytics.com": "93.184.216.35",
        # Derived from the company name. The pipeline proposes it even though
        # nothing links it, because one cheap probe beats leaving a company
        # domain-unresolved.
        "northwindanalytics.com": "93.184.216.36",
        "www.northwindanalytics.com": "93.184.216.36",
    }
    if host in mapped:
        family = socket.AF_INET
        return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (mapped[host], port or 443))]
    return _REAL_GETADDRINFO(host, port, *args, **kwargs)


def route(hostname: str, path: str, method: str = "GET"):
    """Match on Host + path, because the fetcher pins connections to an IP."""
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
def internet():
    """A small, complete mock of everything the pipeline will contact."""
    with patch("socket.getaddrinfo", _dns), respx.mock:
        route("boards-api.greenhouse.io", "/robots.txt").mock(
            return_value=httpx.Response(200, text="User-agent: *\nAllow: /")
        )
        route("boards-api.greenhouse.io", "/v1/boards/northwind").mock(
            return_value=httpx.Response(200, json=BOARD)
        )
        route("boards-api.greenhouse.io", "/v1/boards/northwind/jobs").mock(
            return_value=httpx.Response(200, json=JOBS)
        )
        route("northwind-analytics.com", "/robots.txt").mock(
            return_value=httpx.Response(404)
        )
        # The name-derived candidate does not exist for this company.
        route("northwindanalytics.com", "/robots.txt").mock(
            return_value=httpx.Response(404)
        )
        route("northwindanalytics.com", "/").mock(
            side_effect=httpx.ConnectError("no such host")
        )
        route("www.northwindanalytics.com", "/robots.txt").mock(
            return_value=httpx.Response(404)
        )
        route("www.northwindanalytics.com", "/").mock(
            side_effect=httpx.ConnectError("no such host")
        )
        route("northwind-analytics.com", "/").mock(
            return_value=httpx.Response(
                200, text=COMPANY_HTML, headers={"content-type": "text/html"}
            )
        )
        route("northwind-analytics.com", "/team").mock(
            return_value=httpx.Response(
                200, text=TEAM_HTML, headers={"content-type": "text/html"}
            )
        )
        mock_conventional_paths(exclude={"/team"})
        yield


@pytest.fixture
def source(db):
    row = Source(
        key="greenhouse_test",
        name="Greenhouse (test)",
        kind=SourceKind.ATS,
        adapter="ats.greenhouse",
        base_url="https://boards-api.greenhouse.io",
        trust_score=0.8,
        config={"board_tokens": ["northwind"]},
    )
    db.add(row)
    db.commit()
    return row


def drain(db, worker_id="test-worker", max_jobs=50) -> list[dict]:
    """Run queued jobs to completion, the way the worker loop does."""
    results = []
    for _ in range(max_jobs):
        jobs = claim(db, worker_id, limit=1)
        db.commit()
        if not jobs:
            break
        job = jobs[0]
        handler_fn = get_handler(job.job_type)
        assert handler_fn is not None, f"no handler for {job.job_type}"
        result = handler_fn(db, job)
        complete(db, job.id, result if isinstance(result, dict) else None)
        db.commit()
        results.append({"job_type": job.job_type, "result": result})
    return results


class TestFullSlice:
    def test_source_to_qualified_organization(self, db, source, internet):
        enqueue(db, "source.discover", {"source_id": str(source.id)}, priority=10.0)
        db.commit()

        executed = drain(db)
        job_types = [r["job_type"] for r in executed]

        # The pipeline drove itself all the way from a source key to a
        # contactable buyer. Every stage after the first was enqueued by the
        # stage before it; nothing here was scheduled by the test.
        assert job_types[0] == "source.discover"
        assert job_types.count("domain.verify") >= 1
        assert "org.score_icp" in job_types
        assert "buyer.discover" in job_types
        assert "prospect.evaluate" in job_types
        assert job_types.index("org.score_icp") < job_types.index("buyer.discover")
        assert job_types.index("buyer.discover") < job_types.index("prospect.evaluate")

        organization = db.execute(select(Organization)).scalars().one()

        # --- Identity ---
        assert organization.canonical_name == "Northwind Analytics"
        assert organization.normalized_name == "northwind analytics"

        # --- Geography, derived without guessing ---
        assert organization.country_code == "GB"

        # --- Domain resolved from posting content, then verified over HTTP ---
        assert organization.primary_domain == "northwind-analytics.com"
        primary = db.execute(
            select(Domain).where(Domain.is_primary.is_(True))
        ).scalars().one()
        assert primary.hostname == "northwind-analytics.com"
        assert primary.status == DomainStatus.VERIFIED
        assert primary.is_parked is False
        assert "Northwind Analytics" in (primary.title or "")
        # The page corroborated the company name, so confidence is the high band.
        assert primary.confidence >= 0.9

        # --- ICP ---
        assert organization.icp_score > 0
        assert organization.icp_reasons["gates"]["domain"] == "passed"
        assert organization.priority_score > 0
        assert organization.refresh_due_at is not None

        # --- Signals ---
        signal = db.execute(select(Signal)).scalars().one()
        assert signal.signal_type == "hiring"
        assert signal.decays_at is not None

        # --- Buyers: the point of the whole pipeline ---
        from app.models.base import BuyerTier
        from app.models.person import Person

        buyers = {
            p.full_name: p for p in db.execute(select(Person)).scalars().all()
        }
        assert "Ada Okonkwo" in buyers
        assert buyers["Ada Okonkwo"].buyer_tier == BuyerTier.TIER_1
        assert "Bruno Keller" in buyers
        # The engineer on the same page is not a buyer.
        assert "Dmitri Volkov" not in buyers

        # ACTIVE is earned by an accepted prospect, which prospect.evaluate
        # decides — not by buyer discovery merely storing a row.
        from app.models.prospect import Prospect

        prospects = db.execute(select(Prospect)).scalars().all()
        assert prospects, "the pipeline must produce prospect records"
        assert organization.status in (OrgStatus.QUALIFIED, OrgStatus.ACTIVE)

    def test_every_stored_fact_has_provenance(self, db, source, internet):
        enqueue(db, "source.discover", {"source_id": str(source.id)})
        db.commit()
        drain(db)

        evidence = db.execute(select(Evidence)).scalars().all()
        assert evidence, "the pipeline must produce evidence"

        for row in evidence:
            assert row.collector, "every fact must name the code that produced it"
            assert row.collector_version
            assert row.observed_at is not None

        attributes = {e.attribute for e in evidence}
        assert "organization.name" in attributes
        assert "domain.candidate" in attributes
        assert "domain.verification" in attributes

        # The bytes behind the facts are recoverable, so extraction can be
        # re-run without contacting the source again.
        from app.core.evidence_store import read_document

        documents = db.execute(select(RawDocument)).scalars().all()
        assert len(documents) >= 2  # the board payload and the company homepage
        for document in documents:
            assert read_document(document)

    def test_rerunning_the_pipeline_is_idempotent(self, db, source, internet):
        enqueue(db, "source.discover", {"source_id": str(source.id)})
        db.commit()
        drain(db)

        orgs_before = db.execute(select(Organization)).scalars().all().__len__()
        evidence_before = db.execute(select(Evidence)).scalars().all().__len__()

        enqueue(db, "source.discover", {"source_id": str(source.id)})
        db.commit()
        drain(db)

        orgs_after = db.execute(select(Organization)).scalars().all().__len__()
        evidence_after = db.execute(select(Evidence)).scalars().all().__len__()

        assert orgs_after == orgs_before == 1, "a re-run must not duplicate the company"
        assert evidence_after == evidence_before, (
            "a re-run must strengthen existing evidence, not duplicate it"
        )

        # Re-observation is recorded as a repeat, which is what makes the
        # corroboration signal meaningful.
        name_evidence = db.execute(
            select(Evidence).where(Evidence.attribute == "organization.name")
        ).scalars().one()
        assert name_evidence.observation_count == 2

    def test_source_scoreboard_is_updated(self, db, source, internet):
        enqueue(db, "source.discover", {"source_id": str(source.id)})
        db.commit()
        drain(db)

        db.refresh(source)
        assert source.records_seen == 1
        assert source.organizations_created == 1
        assert source.fetch_successes >= 2
        assert source.last_success_at is not None


class TestPipelineFailureHandling:
    def test_a_parked_domain_is_not_verified(self, db, source):
        with patch("socket.getaddrinfo", _dns), respx.mock:
            route("boards-api.greenhouse.io", "/robots.txt").mock(
                return_value=httpx.Response(200, text="User-agent: *\nAllow: /")
            )
            route("boards-api.greenhouse.io", "/v1/boards/northwind").mock(
                return_value=httpx.Response(200, json=BOARD)
            )
            route("boards-api.greenhouse.io", "/v1/boards/northwind/jobs").mock(
                return_value=httpx.Response(200, json=JOBS)
            )
            route("northwind-analytics.com", "/robots.txt").mock(
                return_value=httpx.Response(404)
            )
            route("northwindanalytics.com", "/robots.txt").mock(
                return_value=httpx.Response(404)
            )
            route("northwindanalytics.com", "/").mock(
                side_effect=httpx.ConnectError("no such host")
            )
            route("www.northwindanalytics.com", "/robots.txt").mock(
                return_value=httpx.Response(404)
            )
            route("www.northwindanalytics.com", "/").mock(
                side_effect=httpx.ConnectError("no such host")
            )
            mock_conventional_paths()
            route("northwind-analytics.com", "/").mock(
                return_value=httpx.Response(
                    200,
                    text="<html><title>northwind-analytics.com</title><body>"
                         "This domain is for sale. Buy this domain." + "x" * 900
                         + "</body></html>",
                    headers={"content-type": "text/html"},
                )
            )
            # A parked apex is now a reason to try www — plenty of companies
            # park the bare name and serve the real site on the subdomain. Here
            # there is nothing there, so the parked finding must survive.
            route("www.northwind-analytics.com", "/robots.txt").mock(
                return_value=httpx.Response(404)
            )
            route("www.northwind-analytics.com", "/").mock(
                side_effect=httpx.ConnectError("no such host")
            )

            enqueue(db, "source.discover", {"source_id": str(source.id)})
            db.commit()
            drain(db)

        domain = db.execute(
            select(Domain).where(Domain.hostname == "northwind-analytics.com")
        ).scalars().one()
        assert domain.status == DomainStatus.PARKED
        assert domain.is_parked is True

        organization = db.execute(select(Organization)).scalars().one()
        # A parking page is not a company website, so the ICP domain gate fails.
        assert organization.status == OrgStatus.REJECTED
        assert organization.icp_score == 0

    def test_an_unreachable_domain_leaves_the_organization_unqualified(self, db, source):
        with patch("socket.getaddrinfo", _dns), respx.mock:
            route("boards-api.greenhouse.io", "/robots.txt").mock(
                return_value=httpx.Response(200, text="User-agent: *\nAllow: /")
            )
            route("boards-api.greenhouse.io", "/v1/boards/northwind").mock(
                return_value=httpx.Response(200, json=BOARD)
            )
            route("boards-api.greenhouse.io", "/v1/boards/northwind/jobs").mock(
                return_value=httpx.Response(200, json=JOBS)
            )
            route("northwind-analytics.com", "/robots.txt").mock(
                return_value=httpx.Response(404)
            )
            route("northwindanalytics.com", "/robots.txt").mock(
                return_value=httpx.Response(404)
            )
            route("northwindanalytics.com", "/").mock(
                side_effect=httpx.ConnectError("no such host")
            )
            route("www.northwindanalytics.com", "/robots.txt").mock(
                return_value=httpx.Response(404)
            )
            route("www.northwindanalytics.com", "/").mock(
                side_effect=httpx.ConnectError("no such host")
            )
            mock_conventional_paths()
            route("northwind-analytics.com", "/").mock(
                side_effect=httpx.ConnectError("refused")
            )
            # The verifier falls back to the www variant when the apex fails,
            # so both must be unreachable for the domain to be unresolved.
            route("www.northwind-analytics.com", "/robots.txt").mock(
                return_value=httpx.Response(404)
            )
            route("www.northwind-analytics.com", "/").mock(
                side_effect=httpx.ConnectError("refused")
            )

            enqueue(db, "source.discover", {"source_id": str(source.id)})
            db.commit()
            drain(db)

        domain = db.execute(
            select(Domain).where(Domain.hostname == "northwind-analytics.com")
        ).scalars().one()
        assert domain.status == DomainStatus.UNRESOLVED

        organization = db.execute(select(Organization)).scalars().one()
        assert organization.status == OrgStatus.REJECTED

    def test_a_recruitment_agency_is_gated_out(self, db, source):
        agency_board = {"name": "Bright Recruitment Ltd", "content": ""}
        with patch("socket.getaddrinfo", _dns), respx.mock:
            route("boards-api.greenhouse.io", "/robots.txt").mock(
                return_value=httpx.Response(200, text="User-agent: *\nAllow: /")
            )
            route("boards-api.greenhouse.io", "/v1/boards/northwind").mock(
                return_value=httpx.Response(200, json=agency_board)
            )
            route("boards-api.greenhouse.io", "/v1/boards/northwind/jobs").mock(
                return_value=httpx.Response(200, json=JOBS)
            )
            route("northwind-analytics.com", "/robots.txt").mock(
                return_value=httpx.Response(404)
            )
            route("northwindanalytics.com", "/robots.txt").mock(
                return_value=httpx.Response(404)
            )
            route("northwindanalytics.com", "/").mock(
                side_effect=httpx.ConnectError("no such host")
            )
            route("www.northwindanalytics.com", "/robots.txt").mock(
                return_value=httpx.Response(404)
            )
            route("www.northwindanalytics.com", "/").mock(
                side_effect=httpx.ConnectError("no such host")
            )
            mock_conventional_paths()
            route("northwind-analytics.com", "/").mock(
                return_value=httpx.Response(
                    200, text=COMPANY_HTML, headers={"content-type": "text/html"}
                )
            )
            # A page that does not corroborate the company name scores 0.5,
            # below the bar to represent it, so the www probe now runs rather
            # than stopping there. Nothing is served on www here.
            route("www.northwind-analytics.com", "/robots.txt").mock(
                return_value=httpx.Response(404)
            )
            route("www.northwind-analytics.com", "/").mock(
                side_effect=httpx.ConnectError("no such host")
            )

            enqueue(db, "source.discover", {"source_id": str(source.id)})
            db.commit()
            drain(db)

        organization = db.execute(select(Organization)).scalars().one()
        assert organization.status == OrgStatus.REJECTED
        assert "exclusion" in organization.icp_reasons["gates"]
        assert "failed" in organization.icp_reasons["gates"]["exclusion"]
