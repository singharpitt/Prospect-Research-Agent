"""The www fallback, and why it was unreachable for the life of the project.

`_probe` returns None only when the request could not be *made*. A 404 is a
perfectly successful request that establishes nothing, and it returned a dict —
so `if outcome is None` never fired, the www probe never ran, and a company
serving a default vhost at the apex and its real site on www was marked
unresolved forever. The job returned success, so it never retried, and buyer
discovery skipped that organization permanently.
"""

from __future__ import annotations

import socket
from unittest.mock import patch

import httpx
import pytest
import respx
from sqlalchemy import select

from app.jobq import enqueue
from app.models.base import DomainStatus, OrgStatus
from app.models.organization import Domain, Organization
from app.workers.handlers.domains import ESTABLISHED_STATUSES, _established
from app.workers.registry import get_handler

pytestmark = pytest.mark.integration

PUBLIC_IP = "93.184.216.34"


_real_getaddrinfo = socket.getaddrinfo


def _dns(host, port, *args, **kwargs):
    """Resolve the hosts under test; leave everything else alone.

    Patching socket.getaddrinfo globally and answering for *every* name means
    the test also intercepts the database's own hostname, so a connection
    opened while the patch is active goes to a public IP. The tests pass today
    only because the pool is already warm.
    """
    if isinstance(host, str) and host.endswith("northwind.com"):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, port or 443))]
    return _real_getaddrinfo(host, port, *args, **kwargs)


def _route(host: str, path: str):
    return respx.get(f"https://{PUBLIC_IP}{path}", headers={"Host": host})


class TestEstablishedIsNotTheSameAsReachable:
    @pytest.mark.parametrize(
        "status,expected",
        [
            ("verified", True),
            # Scored 0.5, below the bar to become a primary domain — so
            # treating it as established stopped the www probe at the one
            # outcome that leaves the organization with no usable domain.
            ("verified_unconfirmed", False),
            ("verified_dns_only", True),
            ("http_404", False),
            ("http_500", False),
            ("parked", False),
            ("empty", False),
        ],
    )
    def test_only_a_real_site_counts_as_established(self, status, expected):
        assert _established({"status": status}) is expected

    def test_a_transport_failure_is_not_established(self):
        assert _established(None) is False

    def test_the_vocabulary_is_explicit(self):
        """Kept as a list so adding a status is a deliberate decision."""
        assert "http_404" not in ESTABLISHED_STATUSES
        assert "parked" not in ESTABLISHED_STATUSES
        assert "verified_unconfirmed" not in ESTABLISHED_STATUSES


def _organization(db, name="Northwind Analytics", hostname="northwind.com"):
    organization = Organization(
        canonical_name=name, normalized_name=name.lower(),
        name_block_key="nort-anal-2", status=OrgStatus.DISCOVERED,
    )
    db.add(organization)
    db.flush()
    return organization


def _verify(db, organization, hostname):
    enqueue(db, "domain.verify", {
        "organization_id": str(organization.id), "hostname": hostname,
    })
    db.commit()
    from app.models.ops import Job

    job = db.execute(select(Job).where(Job.job_type == "domain.verify")).scalars().first()
    return get_handler("domain.verify")(db, job)


class TestTheApexFailsAndWwwAnswers:
    @respx.mock
    def test_a_404_at_the_apex_reaches_the_www_fallback(self, db):
        """The exact shape that was silently losing companies."""
        organization = _organization(db)
        with patch("socket.getaddrinfo", _dns):
            _route("northwind.com", "/robots.txt").mock(return_value=httpx.Response(404))
            _route("www.northwind.com", "/robots.txt").mock(return_value=httpx.Response(404))
            # A default virtual host answering the bare name.
            _route("northwind.com", "/").mock(
                return_value=httpx.Response(404, text="Not Found")
            )
            _route("www.northwind.com", "/").mock(
                return_value=httpx.Response(
                    200,
                    text="<html><title>Northwind Analytics</title><body>"
                         + "Northwind Analytics " * 60 + "</body></html>",
                    headers={"content-type": "text/html"},
                )
            )
            result = _verify(db, organization, "northwind.com")

        assert result["status"] in ESTABLISHED_STATUSES, result
        domain = db.execute(select(Domain)).scalars().one()
        assert domain.status == DomainStatus.VERIFIED

    @respx.mock
    def test_a_404_on_both_leaves_it_unresolved(self, db):
        organization = _organization(db)
        with patch("socket.getaddrinfo", _dns):
            for host in ("northwind.com", "www.northwind.com"):
                _route(host, "/robots.txt").mock(return_value=httpx.Response(404))
                _route(host, "/").mock(return_value=httpx.Response(404, text="Not Found"))
            result = _verify(db, organization, "northwind.com")

        assert result["status"] not in ESTABLISHED_STATUSES
        domain = db.execute(select(Domain)).scalars().one()
        assert domain.status == DomainStatus.UNRESOLVED
