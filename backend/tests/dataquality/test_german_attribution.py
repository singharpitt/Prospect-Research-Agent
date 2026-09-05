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
        "title,employer",
        [
            ("Founder of Globex Industries", "Globex Industries"),
            ("Director of Global Partnerships At Viant", "Global Partnerships At Viant"),
            ("VP of Marketing McCain", "Marketing McCain"),
            ("CEO of Axel Springer", "Axel Springer"),
        ],
    )
    def test_a_multi_word_employer_is_caught(self, title, employer):
        """A function is *about* its last word; a company name is not.

        "Talent Acquisition" is about acquisition, "Globex Industries" is about
        Globex. Capitalisation cannot separate them and guessing on the whole
        phrase deleted 312 of 320 real titles in a measured sweep (D-078); the
        head noun separates them cleanly.
        """
        assert names_a_different_employer(title, "Framen") == employer

    @pytest.mark.parametrize(
        "title",
        [
            # Real functions whose head noun is an ordinary business word.
            "VP of Talent Acquisition", "Head of Supply Chain",
            "Director of Investor Relations", "Head of Data Science",
            "Head of Real Estate", "Head of People & Culture",
            "Head of Business Development", "Head of Product Management",
            "VP of Customer Experience", "Head of Public Affairs",
            "Head of Change Management", "Head of Sustainability",
            "Head of Internal Audit", "Head of Brand Strategy",
        ],
    )
    def test_a_multi_word_function_is_not_an_employer(self, title):
        assert names_a_different_employer(title, "Acme") is None

    @pytest.mark.parametrize(
        "title,employer",
        [
            # A company whose name contains function words is still a company,
            # because the legal suffix says so.
            ("CEO of Data Science Ltd", "Data Science Ltd"),
            ("Founder of Supply Chain GmbH", "Supply Chain GmbH"),
            ("CEO of Marketing Solutions GmbH", "Marketing Solutions GmbH"),
        ],
    )
    def test_a_legal_suffix_settles_an_ambiguous_name(self, title, employer):
        assert names_a_different_employer(title, "Framen") == employer

    @pytest.mark.parametrize(
        "title,employer",
        [
            ("Ex-CEO of Initech", "Initech"),
            ("Board Member at Acme Holdings", "Acme Holdings"),
            ("Non-Executive Director at Globex plc", "Globex plc"),
        ],
    )
    def test_former_and_advisory_relationships_still_name_the_employer(
        self, title, employer
    ):
        # Reporting what the title says; suppression is the caller's decision.
        assert names_a_different_employer(title, "Framen") == employer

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


class TestImprintFurnitureIsRemovedByMarkup:
    """Headings and registry labels are stripped before the tree is flattened.

    Two positional heuristics were tried first and each traded one failure for
    another (D-080): a character gap kept "Externe Links", a word gap dropped
    the last member of a real four-person board. The distinction is structural
    and only exists while the DOM does.
    """

    @staticmethod
    def _officers(html):
        from app.extraction.imprint import extract_officers
        from app.workers.handlers.buyers import _officer_to_candidate

        return [
            o.name
            for o in extract_officers(html, source_url="https://x.de/impressum")
            if _officer_to_candidate(o) is not None
        ]

    def test_a_heading_beside_an_imprint_is_not_an_officer(self):
        html = (
            "<p><strong>Vertreten durch den Geschäftsführer</strong>: Olaf Lassalle</p>"
            '<header class="header-2628 h-2"><h2>Externe Links</h2></header>'
        )
        assert self._officers(html) == ["Olaf Lassalle"]

    def test_a_registry_field_label_is_not_an_officer(self):
        # Framen's imprint is a label/value list: the label sits in its own
        # element and flattening put it on a line looking exactly like a name.
        html = (
            '<div class="legal_imprint_list_item">'
            '<div class="c-paragraph u-color-faded-40"><p>Geschäftsführer</p></div>'
            "<div class='c-paragraph'><p>Ingo Rieper</p></div></div>"
            '<div class="legal_imprint_list_item">'
            '<div class="c-paragraph u-color-faded-40"><p>Registered Office</p></div>'
            "<div class='c-paragraph'><p>Berlin</p></div></div>"
        )
        names = self._officers(html)
        assert "Registered Office" not in names

    @pytest.mark.parametrize(
        "label",
        ["Registered Office", "District court", "TAX ID", "HRB ID", "IBAN",
         "Sitz der Gesellschaft", "Handelsregister", "Amtsgericht"],
    )
    def test_every_registry_label_is_recognised(self, label):
        from app.extraction.imprint import _REGISTRY_FIELD_LABEL

        assert _REGISTRY_FIELD_LABEL.fullmatch(label) is not None

    @pytest.mark.parametrize(
        "role",
        ["Managing Director & Founder-CEO", "Geschäftsführer",
         "Vertretungsberechtigte Person", "Vorstand"],
    )
    def test_a_role_label_in_the_same_markup_is_kept(self, role):
        # The same faded class carries role labels, which the extractor matches
        # on. Removing the class wholesale deleted Framen's real officer.
        from app.extraction.imprint import _REGISTRY_FIELD_LABEL

        assert _REGISTRY_FIELD_LABEL.fullmatch(role) is None

    def test_a_multi_officer_board_is_still_read_whole(self):
        html = (
            "<p>Vorstand: Anna Klein, Bernd Groß, Christiane Wagenknecht, "
            "Dietrich Oberländer</p>"
        )
        names = self._officers(html)
        assert "Dietrich Oberländer" in names, "the last member must survive"

    def test_a_name_before_its_label_is_still_read(self):
        assert self._officers("<p>Max Mustermann (Geschäftsführer)</p>") == [
            "Max Mustermann"
        ]
