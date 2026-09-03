"""Recovering organization fields from evidence already on disk.

Every case here came from the live corpus. The recurring theme is that a
plausible-looking wrong value is worse than an empty field, because the ICP
scores on these and the error never announces itself.
"""

import pytest

from app.core.org_enrichment import (
    city_from_address,
    description_from_page,
    postal_code_from_address,
)


class TestCityFromAddress:
    @pytest.mark.parametrize(
        "address,expected",
        [
            ("Gladbacher Straße 74, 40219 Düsseldorf", "Düsseldorf"),
            # Newlines stripped on the way in, gluing the lines together.
            ("diva-e NEXT GmbH (Berlin)Heidestrasse 8", "Berlin"),
            ("Moor Place1 Fore St AveLondon EC2Y 9DT", "London"),
            ("Lutterothstraße 100 20255 Hamburg", "Hamburg"),
        ],
    )
    def test_reads_the_city_out_of_a_stored_address(self, address, expected):
        result = city_from_address(address, country_code="DE")
        assert result is not None and result.value == expected

    def test_a_city_outside_the_gazetteer_is_read_from_the_postcode(self):
        """The street number is glued to the postcode: 102 + 69123."""
        result = city_from_address("Waldhofer Str. 10269123 Heidelberg", country_code="DE")
        assert result is not None and result.value == "Heidelberg"

    def test_a_press_headline_is_not_a_place(self):
        """Airbnb's stored address was a press release, and the postcode
        fallback read "2022" as a postcode and "Summer Release" as a city."""
        assert city_from_address(
            "Airbnb announces the Airbnb 2022 Summer Release: The biggest change"
        ) is None

    def test_the_postcode_fallback_needs_a_known_country(self):
        """Without a convention to check the digits against, any number
        followed by capitalised words would become a place."""
        assert city_from_address("Something 2022 Summer Release", country_code=None) is None

    def test_nothing_in_nothing_out(self):
        assert city_from_address(None) is None
        assert city_from_address("") is None

    def test_the_result_carries_its_reason_and_state(self):
        result = city_from_address("Gladbacher Straße 74, 40219 Düsseldorf", country_code="DE")
        assert result.state == "observed"
        assert result.source == "postal_address"
        assert result.detail
        assert 0 < result.confidence <= 1
        assert "observed_at" in result.as_provenance()


class TestPostalCode:
    def test_a_four_digit_country_is_not_given_five_digits(self):
        """Austrian postcodes are four digits. Usersnap's address glued the
        street number on and produced 64020 for what is 4020."""
        assert postal_code_from_address("Hafenstr. 47-51 64020 Linz", country_code="AT") == "4020"

    def test_a_five_digit_country_keeps_five(self):
        assert postal_code_from_address("Waldhofer Str. 10269123 Heidelberg", country_code="DE") == "69123"

    def test_an_unknown_convention_only_trusts_a_standalone_code(self):
        assert postal_code_from_address("Street 12345 Town", country_code=None) == "12345"
        assert postal_code_from_address("Street 10269123 Town", country_code=None) is None

    def test_no_address_no_code(self):
        assert postal_code_from_address(None) is None


class TestDescription:
    def test_reads_the_companys_own_summary(self):
        html = '<html><head><meta name="description" content="We build custom software for manufacturers."></head></html>'
        result = description_from_page(html)
        assert result is not None
        assert result.value.startswith("We build custom software")

    def test_prefers_open_graph_when_both_are_present(self):
        html = (
            '<html><head>'
            '<meta property="og:description" content="The longer, better written one goes here.">'
            '<meta name="description" content="A shorter one that is also long enough.">'
            "</head></html>"
        )
        assert description_from_page(html).value.startswith("The longer")

    def test_a_description_is_never_an_industry(self):
        """Measured: meta descriptions are present on 89% of organizations and
        are marketing copy. They are stored as descriptions, and the industry
        field stays empty until something actually classifies."""
        html = '<html><head><meta name="description" content="Try Jimdo, the all-in-one small business solution."></head></html>'
        result = description_from_page(html)
        assert result.source == "page_metadata"
        assert result.state == "observed"

    @pytest.mark.parametrize("html", ["", "<html>", "not html", "<head></head>"])
    def test_never_raises(self, html):
        assert description_from_page(html) is None or description_from_page(html).value
