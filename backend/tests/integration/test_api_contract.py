"""API contract, and the frontend's agreement with it.

Two defects taught this file its shape. The prospect detail endpoint returned
500 on every request and nothing noticed, because no test called it. And the
contact-queue page fetched a path with no `/api` prefix, which the dev server
answers with `index.html` at **200** — so the page failed as "no rows" rather
than as an error, and a status code proved nothing.

Hence: every endpoint the UI depends on is called here, and every path the UI
asks for is checked against the routes the app actually publishes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.models.base import BuyerTier, Contactability, OrgStatus, ProspectStatus
from app.models.organization import Organization
from app.models.person import Person
from app.models.prospect import Prospect

pytestmark = pytest.mark.integration

def _frontend_root() -> Path | None:
    """Where the frontend sources are, in the container or on the host.

    Returns None rather than a path that does not exist. `rglob` on a missing
    directory yields nothing instead of raising, so a wrong path here made both
    substantive assertions below pass vacuously — the check was silently off in
    every container without the bind mount, which is most of them.
    """
    for candidate in (
        Path("/frontend-src"),
        Path(__file__).resolve().parents[3] / "frontend" / "src",
    ):
        if candidate.is_dir():
            return candidate
    return None


FRONTEND = _frontend_root()


def _client(db):
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.db import get_db
    from app.main import create_app

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    token = get_settings().api_token
    return app, TestClient(app), ({"Authorization": f"Bearer {token}"} if token else {})


@pytest.fixture
def seeded(db):
    organization = Organization(
        canonical_name="Muster Digital", normalized_name="muster digital",
        name_block_key="must-digi-2", primary_domain="muster.de",
        status=OrgStatus.QUALIFIED, icp_score=70.0, country_code="DE",
    )
    db.add(organization)
    db.flush()
    person = Person(
        organization_id=organization.id, full_name="Achim Kirch",
        normalized_name="achim kirch", first_name="achim", last_name="kirch",
        title_raw="Managing Director", title_normalized="managing director",
        buyer_tier=BuyerTier.TIER_1, confidence=0.7,
    )
    db.add(person)
    db.flush()
    db.add(
        Prospect(
            person_id=person.id, organization_id=organization.id,
            status=ProspectStatus.COMPANY_CONTACT_ONLY,
            contactability=Contactability.COMPANY_ONLY, confidence=0.5,
            full_name=person.full_name, title=person.title_raw,
            buyer_tier=BuyerTier.TIER_1, company_name=organization.canonical_name,
            domain=organization.primary_domain, country_code="DE",
            icp_score=70.0,
        )
    )
    db.commit()
    return organization, person


#: Every endpoint the operator interface depends on, with the fields it must
#: return. A 200 alone is not evidence that a feature works.
UI_ENDPOINTS = [
    ("/api/stats", ["prospects_accepted", "buyers_total", "contact_candidates",
                    "usable_contacts", "buyer_to_contact_pct"]),
    ("/api/coverage", ["total_buyers", "fields", "contactability",
                       "direct_person_contact_pct"]),
    ("/api/prospects", ["items", "total", "funnel"]),
    ("/api/contact-queue", ["items", "total", "gaps"]),
    ("/api/organizations", ["items", "total"]),
    ("/api/sources", None),
    ("/api/hosts", None),
    ("/api/queue", None),
    ("/api/merge-reviews", None),
]


class TestEveryUiEndpointAnswers:
    @pytest.mark.parametrize("path,required", UI_ENDPOINTS)
    def test_status_content_type_and_schema(self, db, seeded, path, required):
        _, client, headers = _client(db)
        with client:
            response = client.get(path, headers=headers)

        assert response.status_code == 200, f"{path}: {response.text[:200]}"
        assert "application/json" in response.headers["content-type"], (
            f"{path} did not return JSON — HTML at 200 is how a broken route hides"
        )
        body = response.json()
        for field in required or []:
            assert field in body, f"{path} is missing {field}"

    def test_the_prospect_detail_endpoint(self, db, seeded):
        """The endpoint that returned 500 unnoticed for want of a caller."""
        _, client, headers = _client(db)
        with client:
            listing = client.get("/api/prospects?status=company_contact_only",
                                 headers=headers).json()
            assert listing["items"], "fixture produced no prospect"
            detail = client.get(f"/api/prospects/{listing['items'][0]['id']}",
                                headers=headers)

        assert detail.status_code == 200, detail.text
        body = detail.json()
        for field in ("full_name", "title", "company_name", "contactability",
                      "acceptance_reasons", "person_evidence"):
            assert field in body, f"detail is missing {field}"

    def test_the_csv_export_streams_csv(self, db, seeded):
        _, client, headers = _client(db)
        with client:
            response = client.get(
                "/api/export/prospects.csv",
                params={"status": "company_contact_only"}, headers=headers,
            )
        assert response.status_code == 200
        assert "text/csv" in response.headers["content-type"]
        assert "attachment" in response.headers.get("content-disposition", "")


class TestFailureBehaviour:
    def test_an_unknown_prospect_is_404_not_500(self, db):
        _, client, headers = _client(db)
        with client:
            response = client.get(
                "/api/prospects/00000000-0000-0000-0000-000000000000", headers=headers
            )
        assert response.status_code == 404

    def test_an_unknown_api_path_is_404_json_not_html(self, db):
        """If a wrong path could answer 200 with HTML, no test could tell."""
        _, client, headers = _client(db)
        with client:
            response = client.get("/api/nope", headers=headers)
        assert response.status_code == 404
        assert "application/json" in response.headers["content-type"]

    @pytest.mark.parametrize("path", ["/api/prospects", "/api/coverage", "/api/contact-queue"])
    def test_authentication_is_required(self, db, path):
        from app.config import get_settings

        if not get_settings().api_token:
            pytest.skip("no token configured in this environment")
        _, client, _ = _client(db)
        with client:
            assert client.get(path).status_code == 401

    def test_an_empty_result_is_not_a_failure(self, db):
        """An empty list and a broken request must not look the same."""
        _, client, headers = _client(db)
        with client:
            response = client.get("/api/prospects?q=nothingmatchesthis", headers=headers)
        assert response.status_code == 200
        body = response.json()
        assert body["items"] == [] and body["total"] == 0


class TestTheFrontendAndBackendAgree:
    """The contact-queue page asked for a path the API does not publish.

    The dev proxy forwards only `/api` and `/health`; everything else is served
    `index.html` at 200, so `response.ok` was true and the JSON parse failed on
    HTML. Scanning the frontend for its own fetch paths turns that class of
    mistake into a failing test.
    """

    #: The type parameter is optional: `api.post` is declared `<T,>(path)`, so
    #: untyped is the ordinary spelling and requiring `<...>` skipped the entire
    #: write surface — every source run/enable and host unban call.
    CALL = re.compile(r"""api\.(?:get|post)\s*(?:<[^>]*>)?\s*\(\s*[`"']([^`"']+)""")

    @staticmethod
    def _frontend_paths() -> set[str]:
        assert FRONTEND is not None, (
            "frontend sources not found — this check cannot run, and passing "
            "silently is how it stopped protecting anything"
        )
        found: set[str] = set()
        for suffix in ("*.tsx", "*.ts"):
            for file in FRONTEND.rglob(suffix):
                for match in TestTheFrontendAndBackendAgree.CALL.finditer(file.read_text()):
                    # An interpolated segment is a real segment. Truncating at
                    # `${` collapsed /api/sources/${key}/enabled to
                    # /api/sources, so a typo in the tail passed unnoticed.
                    raw = re.sub(r"\$\{[^{}]*\}", "{}", match.group(1))
                    # A nested template literal — `${x ? `?a=${y}` : ""}` — does
                    # not reduce, so everything from that point is a query or a
                    # branch rather than more path. Keep what is certainly path.
                    raw = raw.split("${")[0]
                    found.add(raw.split("?")[0].rstrip("/"))
        return found

    @staticmethod
    def _shape(path: str) -> str:
        """Reduce a path to its shape, so {id} and {prospect_id} compare equal."""
        return re.sub(r"\{[^}]*\}", "{}", path).rstrip("/")

    def test_the_frontend_asks_for_paths_that_exist(self, db):
        app, _, _ = _client(db)
        published = {
            self._shape(route.path) for route in app.routes if hasattr(route, "path")
        }
        missing = [p for p in self._frontend_paths() if self._shape(p) not in published]
        assert not missing, (
            f"frontend requests paths the API does not publish: {sorted(missing)}"
        )

    def test_every_frontend_path_is_under_the_proxied_prefix(self):
        """Vite proxies only /api and /health; anything else silently gets HTML."""
        stray = [
            path for path in self._frontend_paths()
            if not (path.startswith("/api") or path.startswith("/health"))
        ]
        assert not stray, f"paths outside the proxied prefix: {stray}"

    def test_the_scanner_sees_the_whole_call_surface(self):
        """A scanner that matches nothing would pass both tests above.

        The count is a floor rather than a spot check because coverage decays
        quietly: the first version of this matched 8 of roughly 15 call sites
        and its canary was satisfied at 5.
        """
        paths = self._frontend_paths()
        assert len(paths) >= 12, f"only found {sorted(paths)} — coverage has decayed"
        assert "/api/stats" in paths
        # Reads and writes both, and an interpolated path kept whole.
        assert any("{}" in p for p in paths), "no templated path was captured"
        assert any(p.startswith("/api/sources/") for p in paths), "writes not covered"
