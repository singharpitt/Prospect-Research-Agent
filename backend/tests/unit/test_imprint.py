"""Tests for the statutory imprint source.

The imprint is the densest false-positive environment the extractor meets: a
street address, a court of registration, a VAT number, a regulator and a
company name all sit within a few lines of the officer's name, and all of them
look like names to a naive reader. An early probe of this idea returned
"Gladbacher Straße" as a person, which is why most of these tests are about
what must *not* come out.
"""

from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from app.core.contact_strategies import ImprintStrategy, StrategyContext
from app.extraction.imprint import (
    conventional_imprint_urls,
    extract_imprint_contacts,
    extract_officers,
    find_imprint_urls,
)

GERMAN_IMPRINT = """
<html><body>
  <h1>Impressum</h1>
  <p>Muster Digital GmbH<br>Gladbacher Stra&szlig;e 74<br>40219 D&uuml;sseldorf</p>
  <p>Vertreten durch:<br>Dr. Max Mustermann und Erika Musterfrau</p>
  <p>Gesch&auml;ftsf&uuml;hrer: Achim Kirch</p>
  <p>Registergericht: Amtsgericht D&uuml;sseldorf<br>Registernummer: HRB 12345</p>
  <p>Umsatzsteuer-ID: DE123456789</p>
  <p>Telefon: +49 211 1234567<br>E-Mail: info@muster-digital.de</p>
</body></html>
"""


class TestOfficerExtraction:
    def test_finds_every_named_representative(self):
        names = {o.name for o in extract_officers(GERMAN_IMPRINT)}
        assert names == {"Max Mustermann", "Erika Musterfrau", "Achim Kirch"}

    def test_strips_academic_titles_from_the_name(self):
        assert "Max Mustermann" in {o.name for o in extract_officers(GERMAN_IMPRINT)}

    def test_splits_several_officers_sharing_one_line(self):
        officers = [o for o in extract_officers(GERMAN_IMPRINT) if o.role_label == "Vertreten durch"]
        assert len(officers) == 2

    @pytest.mark.parametrize(
        "line",
        [
            "Geschäftsführer: Gladbacher Straße 74",
            "Geschäftsführer: Muster Digital GmbH",
            "Geschäftsführer: Amtsgericht Düsseldorf",
            "Geschäftsführer: 40219 Düsseldorf",
            "Geschäftsführer: Umsatzsteuer-ID DE123456789",
            "Vorstand: Postfach 1234",
        ],
    )
    def test_rejects_the_things_that_crowd_around_the_name(self, line):
        """Each of these sits next to the officer on a real imprint."""
        assert extract_officers(f"<html><body><p>{line}</p></body></html>") == []

    def test_records_the_statutory_role_it_read(self):
        by_name = {o.name: o for o in extract_officers(GERMAN_IMPRINT)}
        assert by_name["Achim Kirch"].role_label == "Geschäftsführer"
        assert by_name["Achim Kirch"].buyer_tier == "tier_1"

    def test_french_publication_director(self):
        html = "<html><body><p>Directeur de la publication : Claire Dubois</p></body></html>"
        officers = extract_officers(html)
        assert [o.name for o in officers] == ["Claire Dubois"]

    def test_name_before_the_role_in_parentheses(self):
        html = "<html><body><p>Sabine Klein (Geschäftsführerin)</p></body></html>"
        assert [o.name for o in extract_officers(html)] == ["Sabine Klein"]

    @pytest.mark.parametrize("hostile", ["", "<html>", "not html at all", "<p>" * 500])
    def test_never_raises(self, hostile):
        """Extraction runs inside a job and is not allowed to fail one."""
        assert isinstance(extract_officers(hostile), list)
        assert extract_imprint_contacts(hostile) is not None


class TestImprintContactsStaySeparate:
    def test_company_details_are_returned_apart_from_officers(self):
        contacts = extract_imprint_contacts(GERMAN_IMPRINT)
        assert "info@muster-digital.de" in contacts.emails
        # And no officer carries it.
        for officer in extract_officers(GERMAN_IMPRINT):
            assert "info@muster-digital.de" not in (officer.context or "")


class TestImprintUrls:
    def test_prefers_a_link_the_page_offers(self):
        html = '<a href="/de/impressum">Impressum</a><a href="/blog">Blog</a>'
        assert find_imprint_urls(html, "https://muster.de/") == ["https://muster.de/de/impressum"]

    def test_falls_back_to_conventional_paths(self):
        urls = conventional_imprint_urls("https://muster.de/")
        assert urls[0] == "https://muster.de/impressum"

    def test_ignores_non_page_hrefs(self):
        html = '<a href="mailto:a@b.de">Impressum</a><a href="tel:+49">impressum</a>'
        assert find_imprint_urls(html, "https://muster.de/") == []


def person_factory(full_name="Achim Kirch"):
    """A person is only ever read for its name here, so a stub is honest."""
    first, _, last = full_name.partition(" ")
    return SimpleNamespace(
        id=1, full_name=full_name, first_name=first or None, last_name=last or None
    )


@dataclass
class _Fetched:
    ok: bool
    text: str
    final_url: str


def _context(person, domain, *, html=GERMAN_IMPRINT, country=None, budget=5):
    fetched = []

    def fetch(url):
        fetched.append(url)
        return _Fetched(ok=True, text=html, final_url=url)

    context = StrategyContext(
        session=None,
        organization=SimpleNamespace(country_code=country, canonical_name="Muster"),
        person=person,
        domain=domain,
        fetch=fetch,
        stored_documents=[],
        budget_requests=budget,
    )
    context.fetched = fetched
    return context


class TestImprintStrategyNeverPromotesACompanyMailbox:
    def test_the_imprint_mailbox_is_not_offered_as_the_officers_address(self):
        """The forbidden promotion, stated as a test.

        An imprint always carries a company mailbox, published so the *company*
        is reachable. Attaching it to the officer named three lines above would
        manufacture a personal address nobody ever published.
        """
        person = person_factory(full_name="Achim Kirch")
        candidates = ImprintStrategy().run(_context(person, "muster-digital.de"))
        assert [c.address for c in candidates] == []

    def test_an_address_that_matches_the_person_is_returned(self):
        html = GERMAN_IMPRINT.replace(
            "info@muster-digital.de", "achim.kirch@muster-digital.de"
        )
        person = person_factory(full_name="Achim Kirch")
        candidates = ImprintStrategy().run(_context(person, "muster-digital.de", html=html))
        assert [c.address for c in candidates] == ["achim.kirch@muster-digital.de"]
        assert candidates[0].acquisition_method == "observed"
        assert candidates[0].confidence <= ImprintStrategy.max_confidence

    def test_spends_no_more_than_one_request_on_one_imprint(self):
        person = person_factory(full_name="Achim Kirch")
        context = _context(person, "muster-digital.de")
        ImprintStrategy().run(context)
        assert len(context.fetched) == 1


class TestImprintStrategyApplicability:
    @pytest.mark.parametrize("domain", ["muster.de", "muster.at", "muster.ch", "muster.fr"])
    def test_applies_where_the_law_compels_an_imprint(self, domain):
        assert ImprintStrategy().applicable(_context(person_factory(), domain))

    def test_applies_to_a_dotcom_whose_country_is_germany(self):
        assert ImprintStrategy().applicable(
            _context(person_factory(), "muster.com", country="DE")
        )

    def test_does_not_guess_at_a_us_company(self):
        """Two requests spent proving a 404 are two the next strategy loses."""
        assert not ImprintStrategy().applicable(
            _context(person_factory(), "example.com", country="US")
        )


class TestDefectsFoundOnRealImprints:
    """Each of these silently produced *no* person, which is the hard failure
    to notice: a wrong name is visible in the UI, a missing one is not."""

    def test_a_name_containing_ek_is_not_read_as_a_legal_form(self):
        """`e\\.?k\\.?` with both dots optional matches a bare "ek" anywhere.

        Tourlane's managing director is Julian Weselek. He was rejected as a
        company because his surname ends in the German legal form for a sole
        trader, unanchored.
        """
        html = "<html><body><p>Geschäftsführer:</p><p>Julian Weselek</p></body></html>"
        assert [o.name for o in extract_officers(html)] == ["Julian Weselek"]

    def test_soft_hyphens_inside_a_name_are_stripped(self):
        """exxeta publishes "Achim Kirch­gäs­ner" — invisible when rendered."""
        html = (
            "<html><body><p>Vorstand</p><p>Dr. Pe­ter Hei­ne</p>"
            "<p>Achim Kirch­gäs­ner</p></body></html>"
        )
        assert [o.name for o in extract_officers(html)] == ["Peter Heine", "Achim Kirchgäsner"]

    def test_a_vertical_board_list_yields_every_member(self):
        """One heading, one officer per line. Stopping at the first name lost two."""
        html = (
            "<html><body><p>Vorstand</p><p>Peter Heine</p><p>Achim Kirch</p>"
            "<p>Andreas Ritter</p><p>Aufsichtsratsvorsitzender</p></body></html>"
        )
        assert len(extract_officers(html)) == 3

    def test_a_middle_dot_separates_two_officers(self):
        """sipgate writes "Thilo Salmon · Tim Mois" on one line."""
        html = "<html><body><p>Geschäftsführung</p><p>Thilo Salmon · Tim Mois</p></body></html>"
        assert [o.name for o in extract_officers(html)] == ["Thilo Salmon", "Tim Mois"]

    def test_an_english_imprint_is_read_too(self):
        """A German company with an international audience publishes the same
        statutory page in English, and three pilot companies did."""
        html = "<html><body><p>Represented by:</p><p>Jan Hase</p></body></html>"
        officers = extract_officers(html)
        assert [o.name for o in officers] == ["Jan Hase"]
        assert officers[0].buyer_tier == "tier_1"

    def test_the_list_stops_before_unrelated_content(self):
        html = (
            "<html><body><p>Geschäftsführer: Frank Schmitz</p>"
            "<p>Registergericht: Amtsgericht Hamburg</p>"
            "<p>Max Mustermann</p></body></html>"
        )
        assert [o.name for o in extract_officers(html)] == ["Frank Schmitz"]
