"""The do-not-contact writer, and the one thing that makes it work: the stored
value must equal what the pipeline readers compare against.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.normalize import (
    normalize_hostname,
    normalize_person_name,
    registrable_domain,
)
from app.core.suppression import (
    SuppressionError,
    add_suppression,
    list_suppressions,
    normalize_suppression_value,
    remove_suppression,
)
from app.models.person import SuppressionEntry


class TestNormalisation:
    def test_email_is_lowercased_like_the_reader(self):
        # emails._is_suppressed compares against value.lower().
        assert normalize_suppression_value("email", "  Jane.DOE@Example.COM ") == (
            "jane.doe@example.com"
        )

    def test_domain_matches_stored_primary_domain_form(self):
        # The readers compare against organization.primary_domain, which is a
        # registrable domain. A URL or a host with www must reduce to the same.
        expected = registrable_domain(normalize_hostname("https://www.Example.co.uk/x"))
        assert normalize_suppression_value("domain", "https://www.Example.co.uk/x") == expected
        assert expected == "example.co.uk"

    def test_person_matches_normalized_name(self):
        assert normalize_suppression_value("person", "  Ada  Okonkwo ") == (
            normalize_person_name("Ada Okonkwo")
        )

    def test_organization_requires_a_uuid(self):
        oid = uuid.uuid4()
        assert normalize_suppression_value("organization", str(oid)) == str(oid)
        with pytest.raises(SuppressionError):
            normalize_suppression_value("organization", "acme-corp")

    def test_unknown_type_is_refused(self):
        with pytest.raises(SuppressionError):
            normalize_suppression_value("phone", "123")

    def test_blank_value_is_refused(self):
        with pytest.raises(SuppressionError):
            normalize_suppression_value("email", "   ")


class TestWritePath:
    def test_add_then_list_and_remove(self, db):
        add_suppression(db, "email", "No.Reply@Example.com", reason="asked")
        db.commit()

        rows = list_suppressions(db, "email")
        assert len(rows) == 1
        assert rows[0].value_normalized == "no.reply@example.com"
        assert rows[0].reason == "asked"

        assert remove_suppression(db, "email", "noreply@EXAMPLE.com") is False
        assert remove_suppression(db, "email", "no.reply@example.com") is True
        db.commit()
        assert list_suppressions(db) == []

    def test_add_is_idempotent(self, db):
        a = add_suppression(db, "domain", "example.com")
        db.commit()
        b = add_suppression(db, "domain", "https://example.com/careers")
        db.commit()
        assert a.id == b.id
        assert db.query(SuppressionEntry).count() == 1

    def test_reason_is_filled_in_on_a_later_add(self, db):
        add_suppression(db, "person", "Ada Okonkwo")
        db.commit()
        entry = add_suppression(db, "person", "ada okonkwo", reason="GDPR erasure")
        db.commit()
        assert entry.reason == "GDPR erasure"
