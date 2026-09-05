"""German extraction, and prepositional employers.

Two failure classes from the BVDW pilot, both measured on live pages.

The German one matters because the language defeats every guard built for
English: **every German noun is capitalised**, so "Sitz der Gesellschaft"
(registered office) and "Externe Links" (external links) are shaped exactly like
"Andreas Lang". Word lists cannot close that -- a new page produces a new noun --
so the rules here are grammatical and structural.
"""

import pytest

from app.extraction.people import (
    extract_people_with_stats,
    names_a_different_employer,
    reads_as_prose,
)


class TestPrepositionalEmployers:
    """"CEO of Aligent" names an employer. "Head of Marketing" names a job."""

    @pytest.mark.parametrize(
        "title,employer",
        [
            ("CEO of Aligent", "Aligent"),
            ("CTO and co-founder of Getsafe", "Getsafe"),
            ("Co-founder and CEO at Hugging Face", "Hugging Face"),
            ("Co-founder, Cal.com", "Cal.com"),
            ("Founder & owner of Seidenfadenknits", "Seidenfadenknits"),
            # German prepositions.
            ("Geschäftsführer bei Acme GmbH", "Acme GmbH"),
            ("Director von Globex", "Globex"),
        ],
    )
    def test_an_employer_is_detected(self, title, employer):
        assert names_a_different_employer(title, "Framen") == employer

    @pytest.mark.parametrize(
        "title",
        [
            "Founder of Globex Industries",
            "Director of Global Partnerships At Viant",
            "VP of Marketing McCain",
        ],
    )
    def test_a_multi_word_tail_after_of_is_deliberately_not_caught(self, title):
        """The cost of failing toward keeping the buyer, stated as a test.

        After "of", a multi-word tail with no legal suffix is not treated as a
        company, because "Globex Industries" and "Talent Acquisition" are the
        same shape and guessing between them deleted 312 of 320 real titles in
        a measured sweep (D-078). These three are uncaught false attributions;
        the alternative was roughly forty silently deleted real buyers.
        """
        assert names_a_different_employer(title, "Framen") is None

    @pytest.mark.parametrize(
        "title",
        [
            # Every one of these is a real title in the live corpus.
            "Head of Marketing", "Director of Technology", "Head of Customer Success",
            "Head of Experience Design", "Head of Digital Product for Retail",
            "Director of Logistics and Warehouse Operations",
            "Head of Communications & Policy", "VP of Engineering", "Head of Events",
            "Director of Fintech", "Head of Leading Design", "Head of product",
            "Head of Customer Service", "Director of Fintech",
        ],
    )
    def test_a_function_is_not_an_employer(self, title):
        assert names_a_different_employer(title, "Framen") is None

    @pytest.mark.parametrize(
        "title,org",
        [
            ("CEO of Acme", "Acme"),
            ("CEO of Acme Analytics Ltd", "Acme"),
            ("Founder of Framen", "Framen GmbH"),
            ("Geschäftsführer bei Studio Gong", "Studio Gong"),
        ],
    )
    def test_the_same_company_is_not_a_different_employer(self, title, org):
        assert names_a_different_employer(title, org) is None

    @pytest.mark.parametrize(
        "title",
        ["VP Marketing, EMEA", "CTO, Europe", "Head of Sales, APAC",
         "Managing Director, Ltd", "Director, Global", "Head of Sales, DACH"],
    )
    def test_a_region_or_legal_form_is_not_an_employer(self, title):
        # A past defect deleted these as testimonial credits.
        assert names_a_different_employer(title, "Framen") is None

    def test_the_last_employer_wins_when_several_are_named(self):
        assert names_a_different_employer(
            "Advisor at Acme and Board Member at Globex", "Framen"
        ) == "Globex"

    def test_a_former_employer_is_still_a_different_employer(self):
        # Suppression is the caller's job; this reports what the title says.
        assert names_a_different_employer(
            "Formerly CEO of Initech, now Founder of Acme", "Framen"
        ) == "Acme"

    def test_the_employer_evidence_is_returned_not_just_a_boolean(self):
        assert names_a_different_employer("CEO of Aligent", "Framen") == "Aligent"


class TestGermanPageFurniture:
    """Five live false buyers, each rejected by grammar rather than a list."""

    @pytest.mark.parametrize(
        "text",
        [
            "dem Chief Digital Officer im Mittelstand",   # a clause from a paragraph
            "Dein Partner für Data-driven Advertising",   # a flip-box heading
            "AWS Partner",                                # a feature-list item
            "Eine neue Art von Partner",                  # marketing copy
            "Stripe Partner ecosystem",                   # a product name
            "der Studio Gong",                            # an article fragment
            "Sitz der Gesellschaft",                      # an imprint label
            "Geschäftsführer der Studio Gong",            # a title, not a name
        ],
    )
    def test_prose_and_labels_are_recognised(self, text):
        assert reads_as_prose(text) is True

    @pytest.mark.parametrize(
        "text",
        [
            # Real German and English titles from the live corpus.
            "Managing Director", "Geschäftsführer", "Chief Executive Officer",
            "Head of Marketing", "Owner & Creative Director", "Managing Partner",
            "Founder & Managing Partner", "Founder & Active Partner",
            "Chief Growth Officer & Mitglied der Geschäftsleitung",
            "Co-founder & CEO", "Board Director", "CEO",
            # Real people, including middle initials.
            "David A. Yovanno", "David A. Steinberg", "Prof. Dr. Julia Schlösser",
            "Andreas Lang", "Dimitri Gärtner", "Maik Kühn",
        ],
    )
    def test_real_titles_and_names_survive(self, text):
        assert reads_as_prose(text) is False

    @pytest.mark.parametrize(
        "title", ["Partner", "Managing Partner", "Founder & Active Partner",
                  "Partner & Creative Director"],
    )
    def test_partner_is_a_real_title_when_nothing_qualifies_it(self, title):
        # Rejecting the bare form deleted a real buyer: Imogen Woodham at
        # WOOD&HAM is a "Partner". What marks a commercial relationship is a
        # company or product name attached to the word.
        assert reads_as_prose(title) is False

    @pytest.mark.parametrize(
        "text", ["AWS Partner", "Stripe Partner ecosystem",
                 "Dein Partner für Data-driven Advertising",
                 "Eine neue Art von Partner"],
    )
    def test_a_qualified_partner_is_a_relationship_not_a_person(self, text):
        assert reads_as_prose(text) is True

    def test_german_capitalisation_alone_does_not_make_a_name(self):
        # The whole reason the English guards do not transfer.
        assert reads_as_prose("Externe Links") is False, (
            "two capitalised nouns are structurally identical to a name; "
            "this one is caught by the heading and label rules instead"
        )
        assert reads_as_prose("Sitz der Gesellschaft") is True


class TestTheLivePagesThatProducedThem:
    """End-to-end, on the markup shapes the pilot actually hit."""

    @pytest.mark.parametrize(
        "html,org",
        [
            (
                '<div class="feature-item"><span>✓</span>'
                "<span>Power BI Integration</span></div>"
                "<p>AWS Partner</p>",
                "Mediacoders",
            ),
            (
                '<div class="elementor-flip-box__layer__inner">'
                '<h3 class="elementor-flip-box__layer__title">'
                "Omnichannel Zielgruppenansprache</h3></div>"
                "<p>Dein Partner für Data-driven Advertising</p>",
                "Osdatasolutions",
            ),
            (
                "<p>dem Marketing- und Vertriebsverantwortlichen, den Leitern im "
                "Kundenservice und New Business Development, dem Chief Digital "
                "Officer im Mittelstand, sowie dem Entscheider</p>",
                "Hightext",
            ),
        ],
    )
    def test_no_person_is_extracted(self, html, org):
        people, _ = extract_people_with_stats(
            html, source_url="https://example.de/", organization_name=org
        )
        assert [p.full_name for p in people] == []

    def test_a_real_german_director_is_still_extractable(self):
        # The rules must not cost the buyers the source exists to find.
        html = (
            "<div><h3>Andreas Lang</h3><p>Managing Director</p></div>"
        )
        people, _ = extract_people_with_stats(
            html, source_url="https://studio-gong.de/kontakt/team",
            organization_name="Studio Gong",
        )
        assert [(p.full_name, p.title) for p in people] == [
            ("Andreas Lang", "Managing Director")
        ]
