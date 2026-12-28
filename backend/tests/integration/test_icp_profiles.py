"""Database-backed ICP profiles: seeding, the editing API, and that an edited
profile actually reaches the scorer.
"""

from __future__ import annotations

import pytest

from app.core.icp import (
    DEFAULT_PROFILE,
    ensure_default_profile_row,
    get_profile,
    profile_from_definition,
    refresh_profiles_from_db,
    reset_profile_cache,
)
from app.models.icp import IcpProfileRow

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _isolate_icp_cache():
    """The profile cache is process-global; keep these tests from leaking it."""
    reset_profile_cache()
    yield
    reset_profile_cache()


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


class TestDefinitionCoercion:
    def test_json_lists_become_tuples(self):
        definition = DEFAULT_PROFILE.as_dict()
        # as_dict produces lists for the range fields; they must round-trip.
        profile = profile_from_definition(definition)
        assert profile.ideal_open_roles == tuple(definition["ideal_open_roles"])

    def test_unknown_key_is_rejected(self):
        with pytest.raises((TypeError, ValueError)):
            profile_from_definition({"key": "x", "name": "x", "bogus_field": 1})


class TestSeedingAndCache:
    def test_default_is_seeded_once(self, db):
        assert ensure_default_profile_row(db) is True
        db.commit()
        assert ensure_default_profile_row(db) is False
        assert db.query(IcpProfileRow).count() == 1

    def test_a_db_profile_overrides_the_cache(self, db):
        reset_profile_cache()
        definition = DEFAULT_PROFILE.as_dict()
        definition["key"] = "tight_uk"
        definition["name"] = "Tight UK"
        definition["allowed_countries"] = ["GB"]
        db.add(IcpProfileRow(key="tight_uk", name="Tight UK", definition=definition))
        db.commit()

        refresh_profiles_from_db(db)
        profile = get_profile("tight_uk")
        assert profile.allowed_countries == ["GB"]
        reset_profile_cache()


class TestApi:
    def test_create_validate_and_score_reflects_it(self, db):
        client, headers = _client(db)
        definition = DEFAULT_PROFILE.as_dict()
        definition["allowed_countries"] = ["IN"]
        r = client.post(
            "/api/icp/profiles",
            json={"key": "india_only", "name": "India only", "definition": definition},
            headers=headers,
        )
        assert r.status_code == 201, r.text
        assert get_profile("india_only").allowed_countries == ["IN"]
        reset_profile_cache()

    def test_a_broken_definition_is_refused(self, db):
        client, headers = _client(db)
        r = client.post(
            "/api/icp/profiles",
            json={"key": "bad", "name": "bad", "definition": {"nonsense": True}},
            headers=headers,
        )
        assert r.status_code == 400

    def test_duplicate_key_conflicts(self, db):
        client, headers = _client(db)
        payload = {
            "key": "dup", "name": "dup", "definition": DEFAULT_PROFILE.as_dict(),
        }
        assert client.post("/api/icp/profiles", json=payload, headers=headers).status_code == 201
        assert client.post("/api/icp/profiles", json=payload, headers=headers).status_code == 409

    def test_only_one_default(self, db):
        client, headers = _client(db)
        base = DEFAULT_PROFILE.as_dict()
        client.post("/api/icp/profiles",
                    json={"key": "a", "name": "A", "definition": base, "is_default": True},
                    headers=headers)
        client.post("/api/icp/profiles",
                    json={"key": "b", "name": "B", "definition": base, "is_default": True},
                    headers=headers)
        rows = client.get("/api/icp/profiles", headers=headers).json()
        defaults = [r for r in rows if r["is_default"]]
        assert len(defaults) == 1 and defaults[0]["key"] == "b"

    def test_default_profile_row_cannot_be_deleted(self, db):
        client, headers = _client(db)
        ensure_default_profile_row(db)
        db.commit()
        r = client.delete(f"/api/icp/profiles/{DEFAULT_PROFILE.key}", headers=headers)
        assert r.status_code == 409
