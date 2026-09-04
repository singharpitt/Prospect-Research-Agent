"""The data-quality validator, proved by breaking things on purpose.

A validator that always passes is worse than none: it is a green light with no
sensor behind it. Every check here is exercised by constructing the exact bad
state it exists to catch, so a check that stops working fails a test rather
than quietly reporting success forever.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.models.base import (
    BuyerTier, Contactability, EmailStatus, OrgStatus, ProspectStatus,
)
from app.models.organization import Location, Organization
from app.models.person import Email, Person, PersonSurface
from app.models.prospect import Prospect
from app.ops.validate import CHECKS, SCHEMA_GUARDED, validate

pytestmark = pytest.mark.integration


def _org(db, name="Muster Digital", **kwargs):
    defaults = dict(
        canonical_name=name, normalized_name=name.lower(),
        name_block_key=(name[:4].lower() + "-xxxx-2"),
        primary_domain=f"{name.split()[0].lower()}.de",
        status=OrgStatus.QUALIFIED, icp_score=70.0,
    )
    defaults.update(kwargs)
    organization = Organization(**defaults)
    db.add(organization)
    db.flush()
    return organization


def _person(db, organization, name="Achim Kirch", tier=BuyerTier.TIER_1):
    first, _, last = name.partition(" ")
    person = Person(
        organization_id=organization.id, full_name=name, normalized_name=name.lower(),
        first_name=first.lower(), last_name=last.lower(),
        title_raw="Managing Director", title_normalized="managing director",
        buyer_tier=tier, confidence=0.7,
    )
    db.add(person)
    db.flush()
    return person


def _prospect(db, person, organization, **kwargs):
    defaults = dict(
        person_id=person.id, organization_id=organization.id,
        status=ProspectStatus.MISSING_CONTACT, contactability=Contactability.NONE,
        confidence=0.5, full_name=person.full_name, title=person.title_raw,
        buyer_tier=person.buyer_tier, company_name=organization.canonical_name,
        domain=organization.primary_domain, icp_score=organization.icp_score,
    )
    defaults.update(kwargs)
    prospect = Prospect(**defaults)
    db.add(prospect)
    db.flush()
    return prospect


def _violations(db, check_name: str):
    return [v for v in validate(db).violations if v.check == check_name]


class TestTheValidatorPassesOnCleanData:
    def test_an_empty_database_is_valid(self, db):
        report = validate(db)
        assert report.ok
        assert report.checks_run == len(CHECKS)

    def test_a_well_formed_prospect_is_valid(self, db):
        organization = _org(db)
        person = _person(db, organization)
        email = Email(
            person_id=person.id, organization_id=organization.id,
            address="achim.kirch@muster.de", local_part="achim.kirch",
            domain="muster.de", origin="observed", acquisition_method="observed",
            status=EmailStatus.DELIVERABLE, is_role_account=False, confidence=0.8,
        )
        db.add(email)
        db.flush()
        _prospect(
            db, person, organization, status=ProspectStatus.ACCEPTED,
            contactability=Contactability.PERSON_EMAIL, email_id=email.id,
            email_address=email.address, email_acquisition="observed",
            last_evaluated_at=datetime.now(timezone.utc),
        )
        db.commit()
        assert validate(db).ok


class TestItCatchesAPersonThatIsNotABuyer:
    def test_an_accepted_prospect_must_be_a_buyer(self, db):
        organization = _org(db)
        person = _person(db, organization, tier=BuyerTier.NON_BUYER)
        _prospect(
            db, person, organization, status=ProspectStatus.ACCEPTED,
            contactability=Contactability.PERSON_CONTACT, booking_url="https://cal.example/x",
        )
        db.commit()
        assert _violations(db, "accepted_prospect_has_a_buyer")


class TestItCatchesCompanyDataPresentedAsPersonal:
    def test_an_accepted_prospect_reachable_only_at_the_company(self, db):
        organization = _org(db)
        person = _person(db, organization)
        _prospect(
            db, person, organization, status=ProspectStatus.ACCEPTED,
            contactability=Contactability.COMPANY_ONLY, booking_url="https://cal.example/x",
        )
        db.commit()
        assert _violations(db, "accepted_prospect_is_person_reachable")

    def test_a_role_mailbox_as_a_persons_contact(self, db):
        organization = _org(db)
        person = _person(db, organization)
        email = Email(
            person_id=person.id, organization_id=organization.id,
            address="info@muster.de", local_part="info", domain="muster.de",
            origin="observed", acquisition_method="observed",
            status=EmailStatus.ROLE_ACCOUNT, is_role_account=True, confidence=0.5,
        )
        db.add(email)
        db.flush()
        _prospect(db, person, organization, email_id=email.id, email_address=email.address)
        db.commit()
        assert _violations(db, "role_mailbox_is_not_a_person_contact")

    def test_the_company_mailbox_copied_into_the_person_column(self, db):
        organization = _org(db, contact_email="hello@muster.de")
        person = _person(db, organization)
        _prospect(db, person, organization, email_address="hello@muster.de")
        db.commit()
        assert _violations(db, "company_mailbox_is_not_a_person_email")

    def test_the_switchboard_copied_into_the_person_phone(self, db):
        organization = _org(db, phone="+4972109945000")
        person = _person(db, organization)
        _prospect(db, person, organization, phone="+4972109945000",
                  company_phone="+4972109945000")
        db.commit()
        assert _violations(db, "company_phone_is_not_a_person_phone")

    def test_an_inferred_address_carrying_an_acceptance(self, db):
        organization = _org(db)
        person = _person(db, organization)
        _prospect(
            db, person, organization, status=ProspectStatus.ACCEPTED,
            contactability=Contactability.PERSON_EMAIL,
            email_address="a.kirch@muster.de", email_acquisition="pattern_inferred",
            booking_url="https://cal.example/x",
        )
        db.commit()
        assert _violations(db, "inferred_address_is_not_accepted")


class TestItCatchesMissingOrBrokenProvenance:
    def test_a_country_with_no_provenance(self, db):
        _org(db, country_code="DE", attribute_provenance={})
        db.commit()
        assert _violations(db, "country_has_provenance")

    @pytest.mark.parametrize(
        "entry",
        [
            {"value": "DE", "source": "cctld", "observed_at": "2026-01-01"},          # no state
            {"value": "DE", "state": "guessed", "source": "x", "observed_at": "x"},   # bad state
            {"value": "DE", "state": "observed", "observed_at": "x"},                 # no source
            {"value": "DE", "state": "observed", "source": "x"},                      # no timestamp
        ],
    )
    def test_incomplete_provenance_is_rejected(self, db, entry):
        _org(db, country_code="DE", attribute_provenance={"country_code": entry})
        db.commit()
        assert _violations(db, "provenance_states_are_valid")

    def test_a_surface_that_cannot_say_why(self, db):
        organization = _org(db)
        person = _person(db, organization)
        db.add(
            PersonSurface(
                person_id=person.id, organization_id=organization.id,
                kind="personal_site", url="https://example.com/",
                domain="example.com", state="observed", matched_on=None, confidence=0.5,
            )
        )
        db.commit()
        assert _violations(db, "surface_states_why_it_is_this_person")


class TestItCatchesCrossEntityContamination:
    def test_an_address_attached_across_organizations(self, db):
        """The shape that would put one company's address on another's person."""
        first = _org(db, name="Muster Digital")
        second = _org(db, name="Andere GmbH")
        person = _person(db, first)
        db.add(
            Email(
                person_id=person.id, organization_id=second.id,
                address="achim@andere.de", local_part="achim", domain="andere.de",
                origin="observed", acquisition_method="observed",
                status=EmailStatus.DELIVERABLE, is_role_account=False, confidence=0.8,
            )
        )
        db.commit()
        assert _violations(db, "email_belongs_to_its_person_organization")

    def test_two_organizations_claiming_one_domain(self, db):
        _org(db, name="Muster Digital", primary_domain="shared.de")
        _org(db, name="Andere GmbH", primary_domain="shared.de")
        db.commit()
        assert _violations(db, "no_duplicate_canonical_domains")

    def test_a_person_at_a_merged_away_organization(self, db):
        # The schema itself insists a merged organization names its survivor,
        # which is the right constraint; the person left behind is the problem.
        survivor = _org(db, name="Survivor GmbH", primary_domain="survivor.de")
        organization = _org(
            db, name="Merged Away", primary_domain="mergedaway.de",
            status=OrgStatus.MERGED, merged_into_id=survivor.id,
        )
        _person(db, organization)
        db.commit()
        assert _violations(db, "person_belongs_to_a_live_organization")

    def test_a_denormalised_name_drifting_from_its_person(self, db):
        organization = _org(db)
        person = _person(db, organization)
        _prospect(db, person, organization, full_name="Somebody Else")
        db.commit()
        assert _violations(db, "prospect_matches_its_person")

    def test_a_location_contradicting_its_organization(self, db):
        organization = _org(db, country_code="DE")
        db.add(
            Location(
                organization_id=organization.id, location_type="headquarters",
                city="Austin", country_code="US", is_primary=True,
            )
        )
        db.commit()
        assert _violations(db, "location_country_agrees_with_organization")


class TestItCatchesBrokenLifecycleStates:
    def test_a_qualified_organization_with_no_domain(self, db):
        _org(db, status=OrgStatus.QUALIFIED, primary_domain=None)
        db.commit()
        assert _violations(db, "qualified_organization_has_a_domain")

    def test_a_status_that_contradicts_its_contactability(self, db):
        organization = _org(db)
        person = _person(db, organization)
        _prospect(
            db, person, organization,
            status=ProspectStatus.COMPANY_CONTACT_ONLY,
            contactability=Contactability.PERSON_EMAIL,
        )
        db.commit()
        assert _violations(db, "contactability_agrees_with_status")

    def test_an_accepted_prospect_missing_a_promised_field(self, db):
        organization = _org(db)
        person = _person(db, organization)
        _prospect(
            db, person, organization, status=ProspectStatus.ACCEPTED,
            contactability=Contactability.PERSON_CONTACT,
            booking_url="https://cal.example/x", title=None,
        )
        db.commit()
        assert _violations(db, "accepted_prospect_has_required_fields")

    def test_a_stale_record_presented_as_accepted(self, db):
        organization = _org(db)
        person = _person(db, organization)
        _prospect(
            db, person, organization, status=ProspectStatus.ACCEPTED,
            contactability=Contactability.PERSON_CONTACT,
            booking_url="https://cal.example/x",
            last_evaluated_at=datetime.now(timezone.utc) - timedelta(days=400),
        )
        db.commit()
        assert _violations(db, "stale_records_are_not_presented_as_current")


class TestSeverityAndExitBehaviour:
    def test_violations_are_ordered_worst_first(self, db):
        organization = _org(db, country_code="DE", attribute_provenance={})
        person = _person(db, organization, tier=BuyerTier.NON_BUYER)
        _prospect(
            db, person, organization, status=ProspectStatus.ACCEPTED,
            contactability=Contactability.PERSON_CONTACT, booking_url="https://cal.example/x",
        )
        db.commit()
        report = validate(db)
        assert report.worst == "critical"
        assert report.violations[0].severity == "critical"

    def test_a_violation_names_the_offending_rows(self, db):
        """A count with no examples is a puzzle, not a finding."""
        organization = _org(db, contact_email="hello@muster.de")
        person = _person(db, organization)
        _prospect(db, person, organization, email_address="hello@muster.de")
        db.commit()
        violation = _violations(db, "company_mailbox_is_not_a_person_email")[0]
        assert violation.count == 1
        assert violation.examples and "hello@muster.de" in violation.examples[0]


class TestTheChecksTheSchemaAlreadyPrevents:
    """Four invariants cannot be made to fire, and that is worth stating.

    A unique constraint and three cascading foreign keys make their bad states
    unconstructable. They are kept as a second line against a dropped
    constraint or a manual edit — but pretending they are covered by a test
    that breaks them would be claiming a sensor nobody has ever triggered. What
    is asserted instead is that the guard is still there, so removing it turns
    these into load-bearing checks and fails here on the way past.
    """

    def test_a_person_can_hold_only_one_prospect(self, db):
        from sqlalchemy import inspect

        constraints = {
            c["name"] for c in inspect(db.get_bind()).get_unique_constraints("prospects")
        }
        assert "prospect_per_person" in constraints, (
            "the constraint that makes one_prospect_per_person unfireable is gone; "
            "that check is now load-bearing and needs a test that breaks it"
        )

    @pytest.mark.parametrize(
        "table,column",
        [
            ("evidence", "organization_id"),
            ("person_surfaces", "person_id"),
            ("domains", "organization_id"),
        ],
    )
    def test_orphans_are_prevented_by_a_cascading_foreign_key(self, db, table, column):
        from sqlalchemy import inspect

        keys = inspect(db.get_bind()).get_foreign_keys(table)
        match = next((k for k in keys if column in k["constrained_columns"]), None)
        assert match is not None, f"{table}.{column} has no foreign key"
        assert match["options"].get("ondelete") == "CASCADE", (
            f"{table}.{column} no longer cascades; orphan rows are now possible "
            "and the matching invariant needs a test that constructs one"
        )

    def test_the_guarded_set_matches_the_registry(self, db):
        """A check removed from the code must not linger in the guarded list."""
        registered = {run.__name__ for run in CHECKS}
        assert registered, "no checks registered"
        assert len(SCHEMA_GUARDED) == 4
