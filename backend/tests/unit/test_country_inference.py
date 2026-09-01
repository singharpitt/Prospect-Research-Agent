"""Inferring a country from signals already on disk.

Country coverage was 0% across every organization while the ICP is explicitly
geography-scoped — the scoring was running on a field it did not have. These
signals cost no network at all, which is why they are worth getting exactly
right: an unknown country is a gap, a wrong one silently mis-scores the
organization and never announces itself.
"""

import pytest

from app.core.geography import CountryInference, infer_country, phone_country


class TestPrecedence:
    def test_a_postal_address_beats_everything(self):
        """It states the country; the others only imply it."""
        result = infer_country(
            address="Gladbacher Straße 74, 40219 Düsseldorf, Germany",
            domain="example.com",
            phone="+14155550100",
        )
        assert result.country == "DE"
        assert result.source == "address"

    def test_a_national_tld_beats_a_phone_number(self):
        result = infer_country(domain="sipgate.de", phone="+14155550100")
        assert (result.country, result.source) == ("DE", "cctld")

    def test_confidence_falls_with_the_directness_of_the_signal(self):
        address = infer_country(address="Berlin, Germany")
        tld = infer_country(domain="acme.de")
        assert address.confidence > tld.confidence


class TestAPhoneNumberIsNeverEnoughOnItsOwn:
    """Measured on the live corpus: wrong three times in nine.

    A German agency published a Bulgarian mobile, a Swiss company a Finnish
    number, and a Cambridge company its Austin office line. A dialling code
    says where a line is registered, which is not where the company is.
    """

    def test_a_phone_number_alone_yields_nothing(self):
        assert infer_country(phone="+493012345678") is None
        assert infer_country(domain="acme.com", phone="+493012345678") is None

    def test_the_weak_signal_is_still_available_but_must_be_asked_for(self):
        assert phone_country("+493012345678") == "DE"
        assert phone_country("not a phone") is None

    def test_the_bulgarian_mobile_on_a_german_agency(self):
        """diva-e: the address says Berlin, the published mobile says +359."""
        result = infer_country(
            address="diva-e NEXT GmbH (Berlin)Heidestrasse 8",
            domain="diva-e.com",
            phone="+359886315302",
        )
        assert result.country == "DE"

    def test_an_address_whose_newlines_were_stripped_is_still_read(self):
        """Scandit stored "Moor Place1 Fore St AveLondon EC2Y 9DT"."""
        result = infer_country(
            address="Moor Place1 Fore St AveLondon EC2Y 9DT",
            domain="scandit.com",
            phone="+358341092966",
        )
        assert result is not None and result.country == "GB"


class TestRefusalToGuess:
    @pytest.mark.parametrize("domain", ["acme.io", "acme.ai", "acme.co", "acme.tv", "acme.me"])
    def test_a_generic_cctld_is_not_a_country(self, domain):
        """.io says nothing about the British Indian Ocean Territory."""
        assert infer_country(domain=domain) is None

    def test_a_generic_tld_is_not_a_country(self):
        assert infer_country(domain="acme.com") is None
        assert infer_country(domain="acme.org") is None

    def test_nothing_in_nothing_out(self):
        assert infer_country() is None
        assert infer_country(address="", domain="", phone="") is None

    def test_an_unparseable_phone_is_absorbed(self):
        """A malformed stored number must not fail the job that reads it."""
        assert infer_country(phone="not a phone") is None
        assert infer_country(phone="+9999999999999999") is None

    def test_an_ambiguous_address_is_refused_not_guessed(self):
        """"CA" is California and Canada; guessing wrong is unrecoverable."""
        assert infer_country(address="Springfield, CA") is None


class TestRealSignalsFromTheCorpus:
    """Shapes actually present in the database when this was written."""

    @pytest.mark.parametrize(
        "phone,expected",
        [
            ("+492116355550", "DE"),
            ("+41442001000", "CH"),
            ("+441223437900", "GB"),
            ("+14155550100", "US"),
        ],
    )
    def test_stored_e164_numbers_resolve(self, phone, expected):
        """The weak signal still parses; it just no longer sets the field."""
        assert phone_country(phone) == expected
        assert infer_country(phone=phone) is None

    def test_the_result_carries_its_reason(self):
        result = infer_country(domain="scandit.ch")
        assert isinstance(result, CountryInference)
        assert "national top-level domain" in result.detail
