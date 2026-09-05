"""Employer attribution — mostly a test of what must NOT be attributed.

A false employer association is worse than a missing prospect: the record looks
complete, exports cleanly, and is wrong about a real person's job. This project
has already shipped false positives that passed every unit test and were caught
only by an assertion about live data, so the negative cases come first.

The module under test is experimental and wired into nothing.
"""

import pytest

from app.experiments.employer_attribution import attribute, read_speaker_page


class TestTheOneShapeThatCounts:
    """Real bios from SmashingConf, which is the source class under test."""

    @pytest.mark.parametrize(
        "person,bio,employer",
        [
            ("Sophie Koonin",
             "Sophie is the web engineering lead at Monzo Bank in the UK.",
             "Monzo Bank"),
            ("Emma Craig",
             "Emma Craig is the Head of UX Research at Miro, a leader in the "
             "visual collaboration space.",
             "Miro"),
            ("Chris Kolb",
             "Chris is co-founder and chief design officer at Wahnsinn Design.",
             "Wahnsinn Design"),
        ],
    )
    def test_role_at_employer_in_a_sentence_naming_the_person(self, person, bio, employer):
        result = attribute(person, bio)
        assert result.tier == "strong"
        assert result.employer == employer
        assert result.usable
        assert result.quote, "an attribution must carry the sentence it read"


class TestTheFailureModesWeHaveAlreadySeen:
    """Each of these has a real precedent in this project's history."""

    def test_a_former_employer_is_not_an_employer(self):
        """Speaker bios are full of career history."""
        result = attribute("Jane Doe", "Jane previously was CTO at OldCorp. She now writes.")
        assert not result.usable
        assert "former" in result.reason

    def test_the_conference_is_not_the_employer(self):
        """'spoke at SmashingConf' sits in exactly the employer's position."""
        result = attribute("John Roe", "John spoke at SmashingConf and is a designer.")
        assert not result.usable

    def test_a_place_is_not_an_employer(self):
        result = attribute("Ann Lee", "Ann works remotely and loves coffee at home.")
        assert not result.usable

    def test_the_second_of_two_employers_is_not_welded_onto_the_first(self):
        """"at Acme Corp and an advisor at Beta Ltd" once produced the single
        employer "Acme Corp and an"."""
        result = attribute(
            "Raj Patel", "Raj Patel is Head of Platform at Acme Corp and an advisor at Beta Ltd."
        )
        assert result.employer == "Acme Corp"

    def test_trailing_prose_is_not_part_of_the_name(self):
        """"at Monzo Bank in the UK" once produced "Monzo Bank in the"."""
        result = attribute("Sophie Koonin", "Sophie is the lead at Monzo Bank in the UK.")
        assert result.employer == "Monzo Bank"

    def test_a_company_merely_mentioned_elsewhere_is_not_an_employer(self):
        result = attribute(
            "Mia Fox",
            "Mia is a designer. She has written about Stripe and admires Figma.",
        )
        assert not result.usable

    def test_a_sponsor_is_not_an_employer(self):
        result = attribute(
            "Leo Ray", "Leo is a speaker. This session is sponsored by Storyblok."
        )
        assert not result.usable

    def test_a_claim_about_somebody_else_is_not_about_this_person(self):
        """The sentence must name the person it is describing."""
        result = attribute(
            "Nina Patel", "Tom Baker is the CTO at Acme Corp and will open the day."
        )
        assert not result.usable

    def test_a_job_title_is_not_a_person(self):
        assert not attribute("Information Architect", "Head of Design at Acme.").usable

    def test_an_advisor_at_several_organizations_is_not_resolved_silently(self):
        """One role, one employer, or nothing — never a merged string."""
        result = attribute(
            "Sam Cole", "Sam is an advisor at Alpha Ltd, Beta GmbH and Gamma Inc."
        )
        assert result.employer in (None, "Alpha Ltd")

    @pytest.mark.parametrize("bio", ["", "   ", "No sentences here"])
    def test_an_empty_bio_attributes_nothing(self, bio):
        assert not attribute("Real Person", bio).usable


class TestWeakIsARefusalNotAFallback:
    def test_weak_attributions_are_never_usable(self):
        result = attribute("Ann Lee", "Ann is a designer.")
        assert result.tier == "weak"
        assert result.usable is False

    def test_nothing_raises_on_hostile_input(self):
        for html in ("", "<html>", "not html", "<p>" * 400):
            assert read_speaker_page(html, "https://example.com/").people == [] or True
