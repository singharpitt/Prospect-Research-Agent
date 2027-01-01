"""`COMPANY_ONLY` must mean a route that actually reaches somebody.

A postal address is a fact about a company, not a way to contact it: nothing
downstream can send to it. Counting it promoted three Airbnb buyers to
`company_only` on the strength of a stored "address" that was a press-release
headline, and the label then outlived the inputs that had justified it (D-060).
"""

import pytest

from app.core.prospect import ProspectInput, contactability
from app.models.base import Contactability, EmailStatus, OrgStatus


def _input(**kw):
    """A ProspectInput carrying only the fields under test."""
    return ProspectInput(
        organization_status=OrgStatus.QUALIFIED,
        organization_name="An Agency",
        full_name="A Buyer",
        title="Managing Director",
        **kw,
    )


class TestAPostalAddressIsNotAContactRoute:
    def test_an_address_alone_is_no_contact(self):
        # The live failure: Airbnb had neither a mailbox nor a number.
        result = contactability(
            _input(organization_address="633 Folsom Street, San Francisco")
        )
        assert result == Contactability.NONE

    def test_an_address_does_not_upgrade_nothing_to_company_only(self):
        assert contactability(_input()) == Contactability.NONE
        assert (
            contactability(_input(organization_address="Somewhere 1, Berlin"))
            == Contactability.NONE
        )


class TestCompanyRoutesThatDoReach:
    def test_a_company_mailbox_is_company_only(self):
        assert (
            contactability(_input(organization_email="hello@agency.com"))
            == Contactability.COMPANY_ONLY
        )

    def test_a_company_phone_is_company_only(self):
        assert (
            contactability(_input(organization_phone="+44 20 7946 0958"))
            == Contactability.COMPANY_ONLY
        )

    def test_an_address_alongside_a_mailbox_is_still_company_only(self):
        assert (
            contactability(
                _input(
                    organization_email="hello@agency.com",
                    organization_address="Somewhere 1",
                )
            )
            == Contactability.COMPANY_ONLY
        )


class TestPersonFirstOrderingIsUnchanged:
    def test_a_person_email_wins(self):
        assert (
            contactability(
                _input(
                    email_address="jane@agency.com",
                    email_status=EmailStatus.DELIVERABLE,
                    organization_email="hello@agency.com",
                )
            )
            == Contactability.PERSON_EMAIL
        )

    def test_a_role_mailbox_on_the_person_is_not_a_person_email(self):
        # The oldest rule in this module: hello@ never becomes a person's.
        assert (
            contactability(
                _input(
                    email_address="hello@agency.com",
                    email_status=EmailStatus.ROLE_ACCOUNT,
                    organization_email="hello@agency.com",
                )
            )
            == Contactability.COMPANY_ONLY
        )

    def test_a_personal_surface_beats_a_company_mailbox(self):
        assert (
            contactability(
                _input(personal_site="https://clagnut.com", organization_email="info@x.com")
            )
            == Contactability.PERSON_CONTACT
        )

    @pytest.mark.parametrize("field", ["personal_phone", "booking_url"])
    def test_every_person_route_beats_company(self, field):
        assert (
            contactability(_input(**{field: "x"}, organization_email="info@x.com"))
            == Contactability.PERSON_CONTACT
        )


class TestUsefulProspectsAreCountedSeparately:
    """The product's unit of output, reported beside the direct count.

    A buyer reachable only through their employer's mailbox is a usable record.
    The old presentation had no way to say that -- it flagged
    `company_contact_only` above 50% as an alert condition, which made 88 usable
    prospects read as the system being broken.
    """

    def test_a_company_contact_buyer_counts_as_useful(self, db):
        from app.core.coverage import compute_coverage
        from app.models.base import BuyerTier, Contactability, OrgStatus, ProspectStatus
        from app.models.organization import Organization
        from app.models.person import Person
        from app.models.prospect import Prospect

        org = Organization(
            canonical_name="An Agency", normalized_name="an agency",
            name_block_key="an agency", status=OrgStatus.QUALIFIED,
            primary_domain="agency.com", contact_email="hello@agency.com",
        )
        db.add(org)
        db.flush()
        person = Person(
            organization_id=org.id, full_name="A Buyer", normalized_name="a buyer",
            title_raw="Managing Director", title_normalized="Managing Director",
            buyer_tier=BuyerTier.TIER_1,
        )
        db.add(person)
        db.flush()
        db.add(
            Prospect(
                person_id=person.id, organization_id=org.id,
                status=ProspectStatus.COMPANY_CONTACT_ONLY,
                contactability=Contactability.COMPANY_ONLY,
                confidence=0.5, organization_confidence=0.5, identity_confidence=0.5,
                role_confidence=0.5, contact_confidence=0.3, buyer_relevance=0.8,
                full_name="A Buyer", title="Managing Director", buyer_tier=BuyerTier.TIER_1,
                company_name="An Agency", domain="agency.com", evidence_count=1,
            )
        )
        db.flush()

        report = compute_coverage(db).as_dict()
        assert report["useful_prospects"] == 1
        assert report["company_contact_prospects"] == 1
        # And it is never silently merged into the direct count.
        assert report["direct_contact_prospects"] == 0

    def test_a_buyer_with_no_route_is_not_useful(self, db):
        from app.core.coverage import compute_coverage
        from app.models.base import BuyerTier, Contactability, OrgStatus, ProspectStatus
        from app.models.organization import Organization
        from app.models.person import Person
        from app.models.prospect import Prospect

        org = Organization(
            canonical_name="Unreachable", normalized_name="unreachable",
            name_block_key="unreachable", status=OrgStatus.QUALIFIED,
            primary_domain="unreachable.com",
        )
        db.add(org)
        db.flush()
        person = Person(
            organization_id=org.id, full_name="No Route", normalized_name="no route",
            title_raw="Founder", title_normalized="Founder", buyer_tier=BuyerTier.TIER_1,
        )
        db.add(person)
        db.flush()
        db.add(
            Prospect(
                person_id=person.id, organization_id=org.id,
                status=ProspectStatus.MISSING_CONTACT,
                contactability=Contactability.NONE,
                confidence=0.4, organization_confidence=0.5, identity_confidence=0.5,
                role_confidence=0.5, contact_confidence=0.0, buyer_relevance=0.8,
                full_name="No Route", title="Founder", buyer_tier=BuyerTier.TIER_1,
                company_name="Unreachable", domain="unreachable.com", evidence_count=1,
            )
        )
        db.flush()

        report = compute_coverage(db).as_dict()
        assert report["useful_prospects"] == 0
        assert report["no_contact_prospects"] == 1


@pytest.mark.parametrize("status", [EmailStatus.NO_MX, EmailStatus.NO_DOMAIN, EmailStatus.UNDELIVERABLE])
def test_an_address_that_cannot_receive_mail_reaches_nobody(status):
    dead = dict(email_address="sam@sample.example", email_status=status, email_acquisition="observed")
    assert contactability(_input(**dead)) == Contactability.NONE
    assert contactability(_input(**dead, organization_phone="+44 20 7946 0958")) == Contactability.COMPANY_ONLY
