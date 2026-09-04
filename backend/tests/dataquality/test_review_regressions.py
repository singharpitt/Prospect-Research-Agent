"""Defects found by independent review, each pinned by a test.

Every case here was verified against the running system before being fixed, and
every one of them was silent: nothing failed, nothing logged, and the data was
wrong or the work simply never happened.
"""

import pytest

from app.core.contact_strategies import ROLE_LOCAL_PARTS, address_matches_person
from app.core.geography import _country_from_dense_address, country_from_location
from app.extraction.people import extract_people


class TestACityNameDoesNotOutrankAStatedCountry:
    """The gazetteer holds one country per city name, and cities repeat.

    Consulting it before the label's own trailing country turned
    "Cambridge, MA, United States" into a British company. The value is written
    at 0.9 confidence and then scored, gated and exported on.
    """

    @pytest.mark.parametrize(
        "label,expected",
        [
            ("Cambridge, MA, United States", "US"),
            ("Geelong, Victoria, Australia", "AU"),
            ("Berlin, Germany", "DE"),
            ("London, UK", "GB"),
            ("Zurich, Switzerland", "CH"),
        ],
    )
    def test_an_explicit_country_wins(self, label, expected):
        assert country_from_location(label) == expected

    @pytest.mark.parametrize("label", ["Birmingham, AL", "Reading, PA", "Cambridge, MA"])
    def test_a_subdivision_code_makes_the_gazetteer_untrustworthy(self, label):
        """Alabama is not England. Unknown is a gap; wrong is a silent defect."""
        assert country_from_location(label) is None

    @pytest.mark.parametrize("label,expected", [("Berlin", "DE"), ("Munich", "DE")])
    def test_a_bare_city_still_resolves(self, label, expected):
        assert country_from_location(label) == expected


class TestTheCityNearestTheEndWins:
    """A street can borrow another city's name; the city sits at the end."""

    def test_a_street_named_after_another_city(self):
        result = _country_from_dense_address("Boston Manor Road, London")
        assert result is not None and result[0] == "GB"

    def test_the_live_shapes_still_resolve(self):
        assert _country_from_dense_address("Moor Place1 Fore St AveLondon EC2Y 9DT")[0] == "GB"
        assert _country_from_dense_address("Gladbacher Straße 74, 40219 Düsseldorf")[0] == "DE"


class TestARoleMailboxIsNeverAPersonsContact:
    """`marketing@` scores 0.6 against "Mark Chen" on the substring rule.

    That reached 0.76, cleared the sufficiency threshold, and stopped the
    waterfall — so the company's marketing inbox was stored as his personal
    contact and no later strategy ever ran for him.
    """

    @pytest.mark.parametrize(
        "name,address",
        [("Mark Chen", "marketing@acme.com"), ("Alice Press", "press@acme.com"),
         ("Sam Info", "info@acme.com"), ("Sally Sales", "sales@acme.com")],
    )
    def test_the_local_part_is_recognised_as_a_role(self, name, address):
        assert address.partition("@")[0].lower() in ROLE_LOCAL_PARTS

    def test_the_affinity_rule_alone_would_have_accepted_it(self):
        """Kept as evidence for why the guard exists rather than the threshold
        being nudged: the affinity is genuinely high, and still wrong."""
        from types import SimpleNamespace

        person = SimpleNamespace(full_name="Alice Press", first_name="Alice", last_name="Press")
        assert address_matches_person("press@acme.com", person) >= 0.6


class TestRegionalTitlesAreNotThirdPartyCredits:
    """The comma heuristic never consulted the region vocabulary sitting
    beside it, so ordinary buyers were deleted as quoted outsiders."""

    TEAM = "<html><body><div><h3>{name}</h3><p>{title}</p></div></body></html>"

    @pytest.mark.parametrize(
        "title",
        ["VP Marketing, EMEA", "CTO, Europe", "Head of Sales, APAC",
         "Head of People, Remote", "Director of Engineering, North America"],
    )
    def test_a_region_after_the_comma_keeps_the_buyer(self, title):
        found = extract_people(
            self.TEAM.format(name="Jane Doe", title=title),
            source_url="https://acme.com/team", organization_name="Acme",
        )
        assert found, f"{title} was dropped"

    def test_a_real_employer_after_the_comma_still_drops_the_credit(self):
        """The behaviour the heuristic exists for must survive the fix."""
        found = extract_people(
            self.TEAM.format(name="Clem Delangue", title="CEO, Hugging Face"),
            source_url="https://plausible.io/", organization_name="Plausible",
        )
        assert not found
