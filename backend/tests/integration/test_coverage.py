"""Field coverage, and the separations it exists to preserve.

The platform used to answer one question — "does this buyer have a contact?" —
and a single number hid everything behind it. These tests assert that
completeness, contactability and confidence stay three different answers.
"""

from __future__ import annotations

import pytest

from app.core.coverage import compute_coverage
from app.models.base import BuyerTier, Contactability, EmailStatus, OrgStatus, ProspectStatus
from app.models.organization import Location, Organization
from app.models.person import Email, Person
from app.models.prospect import Prospect

pytestmark = pytest.mark.integration


def _org(db, **kwargs):
    defaults = dict(
        canonical_name="Muster Digital", normalized_name="muster digital",
        name_block_key="must-digi-2", primary_domain="muster-digital.de",
        status=OrgStatus.QUALIFIED, icp_score=70.0,
    )
    defaults.update(kwargs)
    organization = Organization(**defaults)
    db.add(organization)
    db.flush()
    return organization


def _buyer(db, organization, name="Achim Kirch", **kwargs):
    first, _, last = name.partition(" ")
    person = Person(
        organization_id=organization.id, full_name=name,
        normalized_name=name.lower(), first_name=first.lower(), last_name=last.lower(),
        title_raw="Managing Director", title_normalized="managing director",
        buyer_tier=BuyerTier.TIER_1, confidence=0.7, **kwargs,
    )
    db.add(person)
    db.flush()
    return person


def _prospect(db, person, organization, status, contactability, **kwargs):
    prospect = Prospect(
        person_id=person.id, organization_id=organization.id,
        status=status, contactability=contactability, confidence=0.5,
        full_name=person.full_name, title=person.title_raw,
        buyer_tier=BuyerTier.TIER_1, company_name=organization.canonical_name,
        domain=organization.primary_domain, country_code=organization.country_code,
        icp_score=organization.icp_score, **kwargs,
    )
    db.add(prospect)
    db.flush()
    return prospect


class TestTheThreeSplitsAreNeverCollapsed:
    def test_company_contact_is_not_counted_as_direct_person_contact(self, db):
        organization = _org(db, contact_email="info@muster-digital.de", phone="+4972109945000")
        person = _buyer(db, organization)
        _prospect(
            db, person, organization,
            ProspectStatus.COMPANY_CONTACT_ONLY, Contactability.COMPANY_ONLY,
        )
        db.commit()

        report = compute_coverage(db).as_dict()

        assert report["direct_person_contact_pct"] == 0.0
        assert report["company_contact_only_pct"] == 100.0
        by_field = {f["field"]: f for f in report["fields"]}
        # The company's details are counted — as the company's.
        assert by_field["company_email"]["populated"] == 1
        assert by_field["company_phone"]["populated"] == 1
        # And the person's are honestly zero.
        assert by_field["person_email"]["populated"] == 0
        assert by_field["person_phone"]["populated"] == 0

    def test_a_person_email_counts_as_direct(self, db):
        organization = _org(db, contact_email="info@muster-digital.de")
        person = _buyer(db, organization)
        email = Email(
            person_id=person.id, organization_id=organization.id,
            address="achim.kirch@muster-digital.de", local_part="achim.kirch",
            domain="muster-digital.de", origin="observed",
            acquisition_method="observed", status=EmailStatus.DELIVERABLE,
            is_role_account=False, confidence=0.8,
        )
        db.add(email)
        db.flush()
        # The database enforces that an accepted prospect is genuinely
        # reachable, and it keys on the foreign key rather than the
        # denormalised copy — a copied string is not a contact.
        _prospect(
            db, person, organization, ProspectStatus.ACCEPTED, Contactability.PERSON_EMAIL,
            email_id=email.id, email_address=email.address,
            email_status=EmailStatus.DELIVERABLE, email_acquisition="observed",
        )
        db.commit()

        report = compute_coverage(db).as_dict()
        by_field = {f["field"]: f for f in report["fields"]}

        assert report["direct_person_contact_pct"] == 100.0
        assert by_field["person_email"]["populated"] == 1
        assert by_field["company_email"]["populated"] == 1  # both, separately

    def test_a_role_mailbox_attached_to_a_person_is_not_a_person_email(self, db):
        """The address exists on the person row and is still not theirs."""
        organization = _org(db)
        person = _buyer(db, organization)
        db.add(
            Email(
                person_id=person.id, organization_id=organization.id,
                address="info@muster-digital.de", local_part="info",
                domain="muster-digital.de", origin="observed",
                acquisition_method="observed", status=EmailStatus.ROLE_ACCOUNT,
                is_role_account=True, confidence=0.5,
            )
        )
        _prospect(
            db, person, organization,
            ProspectStatus.COMPANY_CONTACT_ONLY, Contactability.COMPANY_ONLY,
        )
        db.commit()

        by_field = {f["field"]: f for f in compute_coverage(db).as_dict()["fields"]}
        assert by_field["person_email"]["populated"] == 0


class TestObservedVersusInferred:
    def test_an_inferred_country_is_counted_as_inferred(self, db):
        organization = _org(
            db, country_code="DE",
            attribute_provenance={
                "country_code": {
                    "value": "DE", "source": "cctld", "state": "inferred",
                    "confidence": 0.8, "detail": ".de is a national top-level domain",
                }
            },
        )
        person = _buyer(db, organization)
        _prospect(db, person, organization, ProspectStatus.MISSING_CONTACT, Contactability.NONE)
        db.commit()

        by_field = {f["field"]: f for f in compute_coverage(db).as_dict()["fields"]}
        assert by_field["country"]["populated"] == 1
        assert by_field["country"]["inferred"] == 1
        assert by_field["country"]["observed"] == 0

    def test_an_observed_city_is_counted_as_observed(self, db):
        organization = _org(
            db, headquarters_address="Gladbacher Straße 74, 40219 Düsseldorf",
            attribute_provenance={
                "city": {
                    "value": "Düsseldorf", "source": "postal_address",
                    "state": "observed", "confidence": 0.85, "detail": "…",
                }
            },
        )
        db.add(
            Location(
                organization_id=organization.id, location_type="headquarters",
                city="Düsseldorf", is_primary=True,
            )
        )
        person = _buyer(db, organization)
        _prospect(db, person, organization, ProspectStatus.MISSING_CONTACT, Contactability.NONE)
        db.commit()

        by_field = {f["field"]: f for f in compute_coverage(db).as_dict()["fields"]}
        assert by_field["city"]["observed"] == 1
        assert by_field["city"]["inferred"] == 0


class TestMissingIsReported:
    def test_a_field_nobody_has_reads_zero_rather_than_being_absent(self, db):
        """Silence and zero are different, and the dashboard must show zero."""
        organization = _org(db)
        person = _buyer(db, organization)
        _prospect(db, person, organization, ProspectStatus.MISSING_CONTACT, Contactability.NONE)
        db.commit()

        by_field = {f["field"]: f for f in compute_coverage(db).as_dict()["fields"]}
        assert by_field["industry"]["populated"] == 0
        assert by_field["industry"]["missing"] == 1
        assert by_field["industry"]["coverage_pct"] == 0.0

    def test_an_empty_corpus_does_not_divide_by_zero(self, db):
        report = compute_coverage(db).as_dict()
        assert report["total_buyers"] == 0
        assert report["direct_person_contact_pct"] == 0.0
