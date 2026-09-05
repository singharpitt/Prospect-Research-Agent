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
