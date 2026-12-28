"""The Brief CRUD API."""

from __future__ import annotations

import pytest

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


MINIMAL = {
    "name": "D2C skincare India",
    "geography": {"country": "in", "cities": ["Mumbai", "all"]},
    "wanted_fields": ["company_email", "linkedin_url"],
    "target_roles": ["Founder", "Head of Marketing"],
}


class TestCrud:
    def test_create_normalises_and_defaults(self, db):
        client, headers = _client(db)
        r = client.post("/api/briefs", json=MINIMAL, headers=headers)
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["status"] == "draft"
        assert body["geography"]["country"] == "IN"
        # "all" present in the level collapses it.
        assert body["geography"]["cities"] == ["all"]
        assert body["target_roles"] == ["founder", "head of marketing"]
        # Strictness defaulted for every wanted field.
        assert body["field_strictness"] == {
            "company_email": "keep_blank", "linkedin_url": "keep_blank"
        }
        assert body["budget_cap"] == 0.0

    def test_create_rejects_a_bad_field(self, db):
        client, headers = _client(db)
        bad = {**MINIMAL, "wanted_fields": ["company_email", "ssn"]}
        r = client.post("/api/briefs", json=bad, headers=headers)
        assert r.status_code == 400

    def test_list_get_patch_delete(self, db):
        client, headers = _client(db)
        created = client.post("/api/briefs", json=MINIMAL, headers=headers).json()
        bid = created["id"]

        assert len(client.get("/api/briefs", headers=headers).json()) == 1

        got = client.get(f"/api/briefs/{bid}", headers=headers)
        assert got.status_code == 200
        assert got.json()["name"] == MINIMAL["name"]

        patched = client.patch(
            f"/api/briefs/{bid}",
            json={"name": "renamed", "status": "active", "company_limit": 200},
            headers=headers,
        )
        assert patched.status_code == 200
        assert patched.json()["name"] == "renamed"
        assert patched.json()["status"] == "active"
        assert patched.json()["company_limit"] == 200

        deleted = client.delete(f"/api/briefs/{bid}", headers=headers)
        assert deleted.status_code == 200
        assert client.get(f"/api/briefs/{bid}", headers=headers).status_code == 404

    def test_patch_revalidates_the_merged_config(self, db):
        client, headers = _client(db)
        bid = client.post("/api/briefs", json=MINIMAL, headers=headers).json()["id"]
        # Patching one level must not escape validation.
        r = client.patch(
            f"/api/briefs/{bid}",
            json={"geography": {"country": "nowhere"}},
            headers=headers,
        )
        assert r.status_code == 400

    def test_run_creates_a_run_and_enqueues(self, db):
        client, headers = _client(db)
        bid = client.post("/api/briefs", json=MINIMAL, headers=headers).json()["id"]
        r = client.post(f"/api/briefs/{bid}/run", headers=headers)
        # Phase 2: a run is created and the job enqueued (202), not 501.
        assert r.status_code == 202, r.text
        assert r.json()["status"] == "running"
        runs = client.get(f"/api/briefs/{bid}/runs", headers=headers).json()
        assert len(runs) == 1

    def test_auth_is_required(self, db):
        client, _ = _client(db)
        from app.config import get_settings

        if not get_settings().api_token:
            pytest.skip("no token configured in this environment")
        assert client.get("/api/briefs").status_code == 401
