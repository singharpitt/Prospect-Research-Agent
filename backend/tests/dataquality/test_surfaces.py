"""Attributing a public web surface to a specific person.

Every test here is about precision, because the failure mode is silent and
severe: attaching a real person's website to a different real person produces a
record that looks complete, exports cleanly, and is wrong.

The first backfill run over the live corpus produced ninety-nine surfaces, of
which the great majority were false. This file is what that run turned into.
"""

import pytest

from app.core.surfaces import (
    EXCLUDED_NETWORKS,
    _classify,
    _domain_names_the_person,
    _is_person_page,
)
from app.models.base import SurfaceKind


class TestASurnameIsNotASearchTerm:
    """The defect that produced twenty-one surfaces for one person.

    Chris How's surname is an ordinary English word. Matched case-insensitively
    on its own it hit every "how" in a Clearleft links page, and every outbound
    link on that page landed inside his window — including Jeremy Keith's
    adactio.com and Richard Rutter's clagnut.com.
    """

    @pytest.mark.parametrize("surname", ["how", "wise", "long", "bell", "young", "may"])
    def test_a_common_word_surname_does_not_stand_alone(self, surname):
        assert not _domain_names_the_person("example.com", "chris", surname)

    def test_a_domain_naming_the_person_is_still_recognised(self):
        assert _domain_names_the_person("chrishow.co.uk", "chris", "how")
        assert _domain_names_the_person("clagnut.com", "richard", "rutter") is False


class TestPersonPages:
    def test_a_slug_carrying_both_name_parts_is_a_person_page(self):
        assert _is_person_page("https://clearleft.com/about/team/jeremy-keith", "jeremy", "keith")

    def test_a_team_index_is_not_a_person_page(self):
        assert not _is_person_page("https://clearleft.com/about/team", "jeremy", "keith")

    def test_another_persons_page_is_not_this_persons(self):
        assert not _is_person_page(
            "https://clearleft.com/about/team/richard-rutter", "jeremy", "keith"
        )

    def test_a_missing_url_is_not_a_person_page(self):
        assert not _is_person_page(None, "jeremy", "keith")


class TestClassification:
    def test_a_self_naming_domain_is_a_personal_site_and_ranks_highest(self):
        kind, why, confidence = _classify("chrishow.co.uk", "https://chrishow.co.uk/", "chris", "how")
        assert kind == SurfaceKind.PERSONAL_SITE
        assert confidence >= 0.8
        assert "contains this person's name" in why

    def test_a_conference_domain_is_a_speaker_page(self):
        kind, _, _ = _classify(
            "passdatacommunitysummit.com", "https://passdatacommunitysummit.com/s/x", "jakub", "lamik"
        )
        assert kind == SurfaceKind.SPEAKER_PAGE

    def test_every_surface_states_why_it_belongs_to_this_person(self):
        """A surface that cannot say why is not evidence, it is a guess."""
        for domain, url in [
            ("chrishow.co.uk", "https://chrishow.co.uk/"),
            ("someconf.com", "https://someconf.com/speakers/x"),
            ("example.org", "https://example.org/x"),
        ]:
            _, why, confidence = _classify(domain, url, "chris", "how")
            assert why and 0 < confidence <= 1


class TestExclusions:
    @pytest.mark.parametrize("network", ["linkedin.com", "xing.com", "facebook.com"])
    def test_profile_networks_are_excluded(self, network):
        """XING is excluded for the same reason as LinkedIn: it is the same
        product in a different market, and the exclusion is about terms."""
        assert network in EXCLUDED_NETWORKS


class TestAddressesAreAddresses:
    """A press headline was stored as a headquarters address.

    Airbnb's page put "Airbnb announces the Airbnb 2022 Summer Release: The
    biggest change..." inside markup the extractor trusted, and the year then
    read as a postcode and "Summer Release" as a city. The structured path
    trusted its container; it now checks the content too.
    """

    @pytest.mark.parametrize(
        "text,expected",
        [
            ("Airbnb announces the Airbnb 2022 Summer Release: The biggest change", False),
            ("© 2026 Acme Ltd. All rights reserved.", False),
            ("Subscribe to our newsletter for more", False),
            ("Discover our new pricing", False),
            ("Clearleft The Biamp Building 68 Middle Street Brighton BN1 1AL", True),
            ("Gladbacher Straße 74, 40219 Düsseldorf", True),
            ("316 W 12th St, Austin, TX 78701", True),
        ],
    )
    def test_prose_is_rejected_and_addresses_are_kept(self, text, expected):
        from app.extraction.contact import _reads_like_an_address

        assert _reads_like_an_address(text) is expected
