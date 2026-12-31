"""Extracting buyers from real-shaped team pages.

The failure that matters is a *fabricated* buyer: a plausible name attached to
a real title that belongs to no one. Roughly half of these assert that
something is not extracted.
"""

from __future__ import annotations

import pytest

from app.core.buyer import policy_for_size, select_buyers
from app.extraction.people import (
    extract_people,
    find_team_page_urls,
    looks_like_person_name,
)
from app.models.base import BuyerTier

# A conventional card grid, the most common team-page shape.
CARD_GRID = """
<html><body>
  <nav><a href="/about">About</a><a href="/team">Our Team</a><a href="/blog">Blog</a></nav>
  <h1>Meet the team</h1>
  <div class="grid">
    <div class="card">
      <img src="/a.jpg" alt="">
      <h3>Ada Okonkwo</h3>
      <p class="role">Co-Founder &amp; CEO</p>
      <a href="https://www.linkedin.com/in/adaokonkwo">LinkedIn</a>
    </div>
    <div class="card">
      <img src="/b.jpg" alt="">
      <h3>Bruno Keller</h3>
      <p class="role">Chief Technology Officer</p>
    </div>
    <div class="card">
      <h3>Carla Mendes</h3>
      <p class="role">Head of Sales</p>
    </div>
    <div class="card">
      <h3>Dmitri Volkov</h3>
      <p class="role">Senior Software Engineer</p>
    </div>
    <div class="card">
      <h3>Elena Rossi</h3>
      <p class="role">Executive Assistant to the CEO</p>
    </div>
  </div>
  <footer><p>Acme Ltd, New York</p></footer>
</body></html>
"""

JSON_LD_PAGE = """
<html><head>
<script type="application/ld+json">
{"@context":"https://schema.org","@type":"Organization","name":"Acme",
 "employee":[
   {"@type":"Person","name":"Ada Okonkwo","jobTitle":"Chief Executive Officer",
    "sameAs":["https://www.linkedin.com/in/adaokonkwo"]},
   {"@type":"Person","name":"Dmitri Volkov","jobTitle":"Software Engineer"}
 ]}
</script>
</head><body><h1>Acme</h1></body></html>
"""

INLINE_PROSE = """
<html><body>
<p>Acme was founded in 2019. Ada Okonkwo, Chief Executive Officer, leads the
company alongside Bruno Keller, Chief Technology Officer. The office is in
New York, New York.</p>
</body></html>
"""

# The trap: a testimonial quoting someone at a *different* company.
TESTIMONIAL_PAGE = """
<html><body>
  <h2>What our customers say</h2>
  <blockquote>"Acme changed how we work."</blockquote>
  <cite>Frank Miller, Chief Operating Officer, Globex Industries</cite>
</body></html>
"""


class TestCardGrid:
    def test_buyers_are_extracted_with_titles(self):
        people = {p.full_name: p for p in extract_people(CARD_GRID)}
        assert "Ada Okonkwo" in people
        assert "Bruno Keller" in people
        assert "Carla Mendes" in people

    def test_tiers_are_assigned(self):
        people = {p.full_name: p for p in extract_people(CARD_GRID)}
        assert people["Ada Okonkwo"].classification.tier == BuyerTier.TIER_1
        assert people["Bruno Keller"].classification.tier == BuyerTier.TIER_2
        assert people["Carla Mendes"].classification.tier == BuyerTier.TIER_3

    def test_individual_contributors_are_not_extracted(self):
        """An engineer on the team page is not a buyer."""
        names = {p.full_name for p in extract_people(CARD_GRID)}
        assert "Dmitri Volkov" not in names

    def test_an_assistant_is_not_promoted_by_proximity_to_the_ceo(self):
        names = {p.full_name for p in extract_people(CARD_GRID)}
        assert "Elena Rossi" not in names

    def test_linkedin_is_captured_when_present(self):
        people = {p.full_name: p for p in extract_people(CARD_GRID)}
        assert "linkedin.com/in/adaokonkwo" in (people["Ada Okonkwo"].linkedin_url or "")

    def test_nothing_from_the_navigation_or_footer_is_extracted(self):
        names = {p.full_name for p in extract_people(CARD_GRID)}
        assert not {"Our Team", "New York", "Acme Ltd"} & names


class TestJsonLd:
    def test_structured_people_are_extracted(self):
        people = {p.full_name: p for p in extract_people(JSON_LD_PAGE)}
        assert "Ada Okonkwo" in people
        assert people["Ada Okonkwo"].classification.tier == BuyerTier.TIER_1

    def test_structured_data_carries_the_highest_confidence(self):
        """It is published by the company in machine-readable form."""
        ada = next(p for p in extract_people(JSON_LD_PAGE) if p.full_name == "Ada Okonkwo")
        card = next(p for p in extract_people(CARD_GRID) if p.full_name == "Ada Okonkwo")
        assert ada.confidence > card.confidence

    def test_non_buyers_in_structured_data_are_still_filtered(self):
        names = {p.full_name for p in extract_people(JSON_LD_PAGE)}
        assert "Dmitri Volkov" not in names

    def test_malformed_json_ld_does_not_break_extraction(self):
        html = '<html><script type="application/ld+json">{not json</script>' \
               "<body><h3>Ada Okonkwo</h3><p>CEO</p></body></html>"
        assert isinstance(extract_people(html), list)


class TestInlineProse:
    def test_names_and_titles_in_prose_are_found(self):
        names = {p.full_name for p in extract_people(INLINE_PROSE)}
        assert "Ada Okonkwo" in names
        assert "Bruno Keller" in names

    def test_prose_carries_the_lowest_confidence(self):
        """The same pattern matches testimonials and press quotes."""
        ada = next(p for p in extract_people(INLINE_PROSE) if p.full_name == "Ada Okonkwo")
        assert ada.confidence < 0.5

    def test_a_place_name_is_not_a_person(self):
        names = {p.full_name for p in extract_people(INLINE_PROSE)}
        assert "New York" not in names


class TestFalsePositives:
    def test_a_testimonial_is_extracted_only_at_low_confidence(self):
        """Frank Miller is real but works elsewhere. The extractor cannot tell,
        so the confidence must be low enough that the selector deprioritises
        him behind anyone found on an actual team page."""
        people = extract_people(TESTIMONIAL_PAGE)
        for person in people:
            assert person.confidence <= 0.65

    def test_an_empty_page_yields_nothing(self):
        assert extract_people("") == []
        assert extract_people("<html><body></body></html>") == []

    def test_hostile_markup_does_not_raise(self):
        for html in ["<<<>>>", "<html", "<div" * 5000, "\x00\xff"]:
            assert isinstance(extract_people(html), list)

    def test_a_page_of_titles_with_no_names_yields_nothing(self):
        html = "<html><body><ul><li>CEO</li><li>CTO</li><li>Head of Sales</li></ul></body></html>"
        assert extract_people(html) == []

    @pytest.mark.parametrize(
        "text",
        ["Chief Executive Officer", "Managing Director", "Our Team", "Read More",
         "ACME CORPORATION", "New York", "Contact Us"],
    )
    def test_the_name_validator_rejects_non_names(self, text):
        assert looks_like_person_name(text) is False


class TestRealWorldRegressions:
    # The shape Dropbox's leadership page actually uses: the title and the
    # opening of the bio are separate text runs inside one element, with no
    # tag or whitespace between them.
    GLUED_BIO = """
    <html><body>
      <div class="exec">
        <h3>Will Yoon</h3>
        <div class="role">Chief Legal Officer<span></span>Will Yoon is our
        Chief Legal Officer and has led legal since 2019.</div>
      </div>
    </body></html>
    """

    # The shape Dropbox's about page actually uses: name and title together in
    # one heading, followed by a bio in a sibling element.
    NAME_AND_TITLE_IN_ONE_ELEMENT = """
    <html><body>
      <div class="exec">
        <h3>Eric Webster, Chief Business Officer</h3>
        <div>Eric Webster has led the business team since 2021.</div>
      </div>
      <div class="exec">
        <h3>Warren Jenson, Former President and CFO of Nielsen</h3>
        <div>Warren serves on the board.</div>
      </div>
    </body></html>
    """

    def test_a_name_and_title_in_one_element_are_split(self):
        people = {p.full_name: p for p in extract_people(self.NAME_AND_TITLE_IN_ONE_ELEMENT)}
        assert "Eric Webster" in people
        assert people["Eric Webster"].title == "Chief Business Officer"

    def test_a_bio_is_not_absorbed_into_the_title(self):
        """Flattening without a separator glued adjacent elements together, so
        the inline pattern captured the bio as part of the title."""
        people = {p.full_name: p for p in extract_people(self.NAME_AND_TITLE_IN_ONE_ELEMENT)}
        for person in people.values():
            assert len(person.title or "") < 60
            assert "has led" not in (person.title or "")

    def test_a_board_members_previous_job_elsewhere_is_not_a_buyer(self):
        """Observed live: "Former President and CFO of Nielsen" survived
        because "Former" and "CFO" landed in different segments."""
        names = {p.full_name for p in extract_people(self.NAME_AND_TITLE_IN_ONE_ELEMENT)}
        assert "Warren Jenson" not in names

    def test_a_title_glued_to_a_bio_does_not_swallow_the_bio(self):
        """Observed live: titles were stored as
        "Chief Legal OfficerWill Yoon is our…" with no separator to split on."""
        people = extract_people(self.GLUED_BIO)
        assert len(people) == 1
        person = people[0]
        assert person.full_name == "Will Yoon"
        assert person.title == "Chief Legal Officer"
        assert "is our" not in (person.title or "")


class TestThirdPartyCredits:
    """A quoted customer is not a buyer at the company quoting them.

    Observed live: Plausible's homepage yielded "Clem Delangue, Co-founder and
    CEO at Hugging Face" and Metabase's yielded "Peer Richelsen, Co-founder,
    Cal.com" — both stored as buyers at the wrong company. Seven of
    thirty-eight buyers were people who work somewhere else.
    """

    TESTIMONIAL = """
    <html><body>
      <div class="testimonials">
        <div class="tweet-card">
          <p>Plausible is exactly what we needed.</p>
          <span>Clem Delangue</span>
          <span>Co-founder and CEO at Hugging Face</span>
        </div>
      </div>
      <div class="team">
        <h3>Marko Saric</h3>
        <p>Co-founder</p>
      </div>
    </body></html>
    """

    def test_a_quoted_customer_is_not_extracted_as_a_buyer(self):
        names = {
            p.full_name
            for p in extract_people(self.TESTIMONIAL, organization_name="Plausible")
        }
        assert "Clem Delangue" not in names

    def test_the_actual_team_member_survives(self):
        names = {
            p.full_name
            for p in extract_people(self.TESTIMONIAL, organization_name="Plausible")
        }
        assert "Marko Saric" in names

    @pytest.mark.parametrize(
        "title,organization,expected",
        [
            ("Co-founder and CEO at Hugging Face", "Plausible", "Hugging Face"),
            ("Co-founder, Cal.com", "Metabase", "Cal.com"),
            ("CTO at Acme", "Acme", None),
            ("Chief Executive Officer, Acme Analytics Ltd", "Acme Analytics", None),
            ("Head of Sales", "Acme", None),
            ("VP of Engineering", "Acme", None),
            ("Head of Sales, EMEA", "Acme", None),
            ("Managing Director, Ltd", "Acme", None),
        ],
    )
    def test_employer_detection(self, title, organization, expected):
        from app.extraction.people import names_a_different_employer

        assert names_a_different_employer(title, organization) == expected

    def test_a_function_is_never_mistaken_for_an_employer(self):
        """"of" is excluded deliberately: "Head of Sales" names a function."""
        from app.extraction.people import names_a_different_employer

        for title in ("Head of Sales", "VP of Engineering", "Director of Finance"):
            assert names_a_different_employer(title, "Acme") is None

    # Plausible's homepage wraps each credit in a link to the tweet it came
    # from, and the widget's class sits on a sibling rather than an ancestor —
    # so nothing but the off-site link identifies it.
    CITED_BY_LINK = """
    <html><body>
      <div class="card">
        <a class="flex" href="https://twitter.com/robhope/status/1351465826109558784">
          <div><div class="font-bold">Rob Hope</div>
               <div class="text-xs">Product designer and founder</div></div>
        </a>
      </div>
      <div class="team">
        <a href="/team/uku"><h3>Uku Taht</h3><p>Co-founder</p></a>
      </div>
    </body></html>
    """

    def test_a_name_wrapped_in_an_off_site_link_is_a_citation(self):
        """A team page links to internal profiles; a quote links to where it
        was said."""
        names = {
            p.full_name
            for p in extract_people(
                self.CITED_BY_LINK,
                source_url="https://plausible.io/",
                organization_name="Plausible",
            )
        }
        assert "Rob Hope" not in names

    def test_an_internal_profile_link_is_not_a_citation(self):
        names = {
            p.full_name
            for p in extract_people(
                self.CITED_BY_LINK,
                source_url="https://plausible.io/",
                organization_name="Plausible",
            )
        }
        assert "Uku Taht" in names

    def test_quote_hosts_are_recognised_without_page_context(self):
        """twitter.com only ever hosts the quote, never the employer, so it is
        safe to treat as a citation even when the page host is unknown."""
        from app.extraction.people import _links_off_site

        assert _links_off_site("https://twitter.com/x/status/1", None) is True
        assert _links_off_site("https://acme.com/team/jane", None) is False

    def test_without_organization_context_nothing_is_dropped(self):
        """The caller may not know whose page it is; that must not silently
        discard everyone."""
        names = {p.full_name for p in extract_people(self.TESTIMONIAL)}
        assert "Clem Delangue" in names

    def test_a_testimonial_widget_demotes_confidence_even_when_kept(self):
        people = {
            p.full_name: p for p in extract_people(self.TESTIMONIAL)
        }
        assert people["Clem Delangue"].confidence < people["Marko Saric"].confidence


class TestTeamPageDiscovery:
    HOMEPAGE = """
    <html><body>
      <a href="/about">About us</a>
      <a href="/our-team">Our team</a>
      <a href="/blog/post-1">A blog post</a>
      <a href="https://linkedin.com/company/acme">LinkedIn</a>
      <a href="https://competitor.example/team">Their team</a>
      <a href="/careers">Careers</a>
    </body></html>
    """

    def test_team_and_about_pages_are_found(self):
        urls = find_team_page_urls(self.HOMEPAGE, "https://acme.com/")
        assert "https://acme.com/our-team" in urls
        assert "https://acme.com/about" in urls

    def test_offsite_links_are_excluded(self):
        """An off-site "team" link is somebody else's team."""
        urls = find_team_page_urls(self.HOMEPAGE, "https://acme.com/")
        assert not any("competitor.example" in u or "linkedin.com" in u for u in urls)

    def test_unrelated_pages_are_excluded(self):
        urls = find_team_page_urls(self.HOMEPAGE, "https://acme.com/")
        assert not any("/blog/" in u for u in urls)

    def test_the_result_is_bounded(self):
        many = "".join(f'<a href="/team-{i}">Team {i}</a>' for i in range(50))
        urls = find_team_page_urls(f"<html><body>{many}</body></html>", "https://acme.com/")
        assert len(urls) <= 4


class TestPolicyIntegration:
    def test_a_tiny_company_keeps_only_the_founder(self):
        kept, _ = select_buyers(extract_people(CARD_GRID), policy_for_size(6))
        assert [p.full_name for p in kept] == ["Ada Okonkwo"]

    def test_a_mid_sized_company_keeps_the_decision_unit(self):
        kept, _ = select_buyers(extract_people(CARD_GRID), policy_for_size(120))
        names = {p.full_name for p in kept}
        assert {"Ada Okonkwo", "Bruno Keller"} <= names
        assert "Dmitri Volkov" not in names


class TestAJobTitleIsNotAPerson:
    """The validator rejected titles that classify as *buyer* titles, so
    "Chief Executive Officer" was caught and "Information Architect" was not —
    it classifies as non_buyer and sailed through. Live consequence: an
    "Information Architect" at Clearleft became a person and then acquired
    info@muz.li, a role mailbox on an unrelated domain, as a personal contact.
    """

    @pytest.mark.parametrize(
        "title",
        [
            "Information Architect", "Project Manager", "Product Owner",
            "Account Executive", "Business Analyst", "Customer Success",
            "Technical Lead", "Delivery Manager", "Senior Consultant",
        ],
    )
    def test_a_role_phrase_is_not_a_name(self, title):
        assert not looks_like_person_name(title)

    @pytest.mark.parametrize(
        "name",
        [
            # Occupation words are common surnames. Rejecting on the trailing
            # word would throw away real people, so only the leading word is
            # tested.
            "Sarah Baker", "Tom Mason", "Grace Hopper", "Alan Turner",
            "Ruth Archer", "Jeremy Keith", "Richard Rutter", "Chris How",
        ],
    )
    def test_a_real_person_with_an_occupation_surname_survives(self, name):
        assert looks_like_person_name(name)


class TestJobTitlesAreNotPeople:
    """A title that reaches the corpus as a person is a fabricated buyer."""

    @pytest.mark.parametrize(
        "title",
        [
            "Social Media Designer",
            "Information Architect",
            "Design Director",
            "Senior Developer",
            "Account Manager",
            "Creative Strategist",
            "Product Owner",
        ],
    )
    def test_a_job_title_is_not_a_person(self, title):
        from app.extraction.people import looks_like_person_name

        assert looks_like_person_name(title) is False

    @pytest.mark.parametrize(
        "name",
        [
            # Occupation surnames: the reason the trailing-word list is short.
            "Sarah Baker", "Tom Mason", "John Cook", "Anna Smith",
            "Emma Taylor", "James Carpenter", "Kate Marshall",
            # Rarer occupational surnames, removed from the list after review
            # for being attested rather than impossible.
            "Mary Editor", "Anne Producer", "Paul Architect", "Kate Planner",
            # Real people already in the corpus.
            "Chris How", "Jeremy Keith", "Richard Rutter", "Gyuri Ruisz",
            "Lewis Woodham", "Chad Pytel", "Ran Craycraft",
        ],
    )
    def test_real_names_survive(self, name):
        from app.extraction.people import looks_like_person_name

        assert looks_like_person_name(name) is True


class TestACompanyQuotingItsOwnOwner:
    """A narrow exemption to testimonial suppression, and its limits.

    A quote credit normally names somebody at another company, so quotation
    context deletes the candidate. A small agency also quotes *itself*:
    r-design.co.uk carries "Dave Richmond: Owner & Creative Director" in a
    blockquote footer, and he is the founder of the company whose page it is.

    The exemption requires all three of: name and title stated in one element,
    no other employer named, and an *ownership*-level title. A quoted customer
    fails the third, which is what keeps the general guard intact.
    """

    @staticmethod
    def _quote(credit, org, url="https://agency.com/about"):
        from app.extraction.people import extract_people_with_stats

        html = (
            "<html><body><blockquote><p>Some words about the work.</p>"
            f"<footer>{credit}</footer></blockquote></body></html>"
        )
        people, _ = extract_people_with_stats(html, source_url=url, organization_name=org)
        return [(p.full_name, p.title) for p in people]

    def test_the_live_case_is_recovered(self):
        assert self._quote(
            "Dave Richmond: Owner &amp; Creative Director", "R Design",
            "https://r-design.co.uk/people/",
        ) == [("Dave Richmond", "Owner & Creative Director")]

    @pytest.mark.parametrize(
        "title",
        ["Owner", "Founder", "Co-Founder", "Owner &amp; Creative Director",
         "Founder and Managing Partner"],
    )
    def test_ownership_titles_are_exempt(self, title):
        assert self._quote(f"Dave Richmond: {title}", "R Design")

    @pytest.mark.parametrize(
        "title",
        [
            # A quoted customer is credited with their own ordinary job.
            "VP Marketing", "Head of Marketing", "Chief Executive Officer",
            "Managing Director", "Chief Technology Officer", "Marketing Director",
        ],
    )
    def test_a_quoted_customer_is_still_rejected(self, title):
        assert self._quote(f"Jane Client: {title}", "Agency") == []

    def test_a_named_other_employer_is_still_rejected(self):
        # The employer check runs first and is untouched by the exemption.
        assert self._quote("Jane Client: Founder, Globex Industries", "Agency") == []

    def test_a_quote_without_a_paired_title_is_still_rejected(self):
        from app.extraction.people import extract_people_with_stats

        html = (
            "<html><body><blockquote><p>Great work.</p>"
            "<footer><span>Jane Client</span><span>Founder</span></footer>"
            "</blockquote></body></html>"
        )
        people, _ = extract_people_with_stats(
            html, source_url="https://agency.com/", organization_name="Agency"
        )
        assert [p.full_name for p in people] == []


class TestFabricatedBuyersFromPageFurniture:
    """Three live fabrications, each fixed by context rather than a blacklist.

    All three passed `looks_like_person_name` -- they are correctly-shaped
    capitalised strings -- so the fix has to come from what surrounds them.
    """

    def test_an_imprint_label_is_not_a_person(self):
        # Getsafe: "<strong>Managing Directors</strong>: Christian Wiens …
        # <strong>VAT ID No</strong>.: DE29 4955 956". The real directors sit in
        # plain text, so proximity walked past them to the next bold element.
        from app.extraction.people import extract_people_with_stats

        html = (
            "<p><strong>Managing Directors</strong>: Christian Wiens, Marius Simon<br/>"
            "<strong>Commercial register</strong>: Mannheim Local Court HRB 725674<br/>"
            "<strong>VAT ID No</strong>.: DE29 4955 956</p>"
        )
        people, _ = extract_people_with_stats(
            html, source_url="https://x.de/imprint", organization_name="Getsafe"
        )
        assert "VAT ID No" not in [p.full_name for p in people]

    @pytest.mark.parametrize(
        "label", ["Commercial register", "Registered office", "Company No"]
    )
    def test_the_rule_is_the_colon_not_the_words(self, label):
        # Structural, so it holds for labels nobody has seen yet.
        from app.extraction.people import _is_a_field_label
        from selectolax.parser import HTMLParser

        tree = HTMLParser(f"<p><strong>{label}</strong>: some value</p>")
        assert _is_a_field_label(tree.css_first("strong")) is True

    def test_a_label_is_told_from_a_name_by_the_name_check(self):
        # The label rule defers to the name check, or it would drop the ordinary
        # "<strong>Jane Smith</strong>: CEO" team card, which it did. "VAT ID
        # No" used to pass that check; "vat" is now known not to be a name.
        from app.extraction.people import _is_a_field_label, extract_people_with_stats
        from selectolax.parser import HTMLParser

        tree = HTMLParser("<p><strong>VAT ID No</strong>: DE29 4955 956</p>")
        assert _is_a_field_label(tree.css_first("strong")) is True
        tree = HTMLParser("<p><strong>Jane Smith</strong>: CEO</p>")
        assert _is_a_field_label(tree.css_first("strong")) is False

        html = (
            "<p><strong>Managing Directors</strong>: Christian Wiens<br/>"
            "<strong>VAT ID No</strong>.: DE29 4955 956</p>"
        )
        people, _ = extract_people_with_stats(
            html, source_url="https://x.de/imprint", organization_name="Getsafe"
        )
        assert "VAT ID No" not in [p.full_name for p in people]

    def test_an_ordinary_colon_team_card_still_yields_its_person(self):
        # The regression the name check exists to prevent.
        from app.extraction.people import extract_people_with_stats

        people, _ = extract_people_with_stats(
            "<div><strong>Jane Smith</strong>: Chief Executive Officer</div>",
            source_url="https://agency.com/team",
            organization_name="Agency",
        )
        assert [(p.full_name, p.title) for p in people] == [
            ("Jane Smith", "Chief Executive Officer")
        ]

    def test_a_name_followed_by_a_colon_is_not_treated_as_a_label(self):
        # "Dave Richmond: Owner & Creative Director" -- the colon belongs to the
        # pair split, and the element is the value, not a label for one.
        from app.extraction.people import extract_people_with_stats

        html = "<footer>Dave Richmond: Owner &amp; Creative Director</footer>"
        people, _ = extract_people_with_stats(
            html, source_url="https://r-design.co.uk/", organization_name="R Design"
        )
        assert [p.full_name for p in people] == ["Dave Richmond"]

    def test_prose_that_swallowed_the_page_is_not_a_title(self):
        # Osborne Pike's portfolio: a client name with the surrounding marketing
        # copy captured as their title.
        from app.extraction.people import extract_people_with_stats

        html = (
            "<div>FrieslandCampina Ingredients, Biotis See more work "
            "A true partner who understood the brief</div>"
        )
        people, _ = extract_people_with_stats(
            html, source_url="https://osbornepike.co.uk/", organization_name="Osborne Pike Ltd"
        )
        assert people == []

    @pytest.mark.parametrize(
        "title",
        [
            "Co-founder & CEO", "Head of Events", "Head of Experience Design",
            "Managing Director", "Owner & Creative Director", "Cofounder",
            "Chief Financial Officer", "Head of Leading Design",
        ],
    )
    def test_every_real_title_in_the_corpus_survives_the_cap(self, title):
        from app.extraction.people import extract_people_with_stats

        people, _ = extract_people_with_stats(
            f"<p>Jane Smith, {title}</p>",
            source_url="https://agency.com/",
            organization_name="Agency",
        )
        assert [p.full_name for p in people] == ["Jane Smith"]


class TestQuotedCustomersStayRejected:
    """The own-owner exemption must not open a door for testimonials.

    The first version tested only for a comma, so every other separator that
    `_split_name_and_title` accepts walked straight through and produced the
    wrong-employer prospect the quotation rule exists to prevent.
    """

    @staticmethod
    def _quote(credit, org="Acme Design"):
        from app.extraction.people import extract_people_with_stats

        html = (
            '<blockquote class="testimonial"><p>Working with them was a joy.</p>'
            f"<cite>{credit}</cite></blockquote>"
        )
        people, _ = extract_people_with_stats(
            html, source_url="https://acme.com/", organization_name=org
        )
        return [(p.full_name, p.title) for p in people]

    @pytest.mark.parametrize(
        "credit",
        [
            "Jane Client, Founder of Globex Industries",
            "Jane Client - Founder of Globex Industries",
            "Jane Client – Founder of Globex Industries",
            "Jane Client | Owner Northwind Traders",
            "Jane Client: Founder of Globex Industries",
            "Robert Buyer - Co-Founder, Initech",
        ],
    )
    def test_an_employer_in_the_credit_is_rejected_whatever_the_separator(self, credit):
        assert self._quote(credit) == []

    @pytest.mark.parametrize(
        "title", ["Owner", "Founder", "Co-Founder", "Owner & Creative Director"],
    )
    def test_a_bare_ownership_title_is_still_exempt(self, title):
        assert self._quote(f"Dave Richmond: {title}", "R Design")

    def test_the_live_case_still_works(self):
        assert self._quote(
            "Dave Richmond: Owner &amp; Creative Director", "R Design"
        ) == [("Dave Richmond", "Owner & Creative Director")]


class TestAbbreviationsSurviveTheSentenceTrim:
    """"Sr. Director of Engineering" is a title, not two sentences."""

    @pytest.mark.parametrize(
        "title",
        [
            "Sr. Director of Engineering",
            "Dr. Med. Director",
            "Jr. VP Sales",
            "Founder u. Geschäftsführer",
        ],
    )
    def test_an_abbreviation_is_not_a_sentence_boundary(self, title):
        from app.extraction.people import _TRAILING_SENTENCE

        assert _TRAILING_SENTENCE.split(title, 1)[0].strip() == title

    def test_a_real_sentence_is_still_trimmed_without_losing_the_last_word(self):
        from app.extraction.people import _TRAILING_SENTENCE

        trimmed = _TRAILING_SENTENCE.split(
            "Chief Technology Officer. The office is in New York", 1
        )[0].strip()
        assert trimmed == "Chief Technology Officer"


class TestHtmlEntitiesAreDecoded:
    """selectolax resolves entities in element text but not in attributes.

    A role read from an ``alt`` or ``title`` attribute shipped literally --
    "President, Global Supply Chain &amp; Procurement" reached a stored
    prospect and tripped the a_title_is_not_prose invariant (D-093).
    """

    def test_ampersand_entity_is_decoded(self):
        from app.extraction.people import _clean

        assert _clean("Head of Sales &amp; Marketing") == "Head of Sales & Marketing"

    def test_numeric_entity_is_decoded(self):
        from app.extraction.people import _clean

        assert _clean("Caf&#233; Manager") == "Café Manager"

    def test_decoding_happens_before_whitespace_collapse(self):
        from app.extraction.people import _clean

        assert _clean("Chief&nbsp;&nbsp;Executive") == "Chief Executive"

    def test_a_plain_title_is_unchanged(self):
        from app.extraction.people import _clean

        assert _clean("Managing Director") == "Managing Director"
