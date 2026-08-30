"""Normalisation is the foundation of entity resolution, so its two structural
invariants -- idempotence and totality -- are tested exhaustively rather than
by example, and the identity-critical behaviours are pinned individually.
"""

from __future__ import annotations

import pytest

from app.core.normalize import (
    canonical_url,
    domain_suffix,
    normalize_country_code,
    normalize_hostname,
    normalize_identifier,
    normalize_org_name,
    normalize_person_name,
    org_blocking_key,
    registrable_domain,
    split_person_name,
    strip_accents,
    strip_www,
)

# Closed normalisers: output is in the same domain as input, so f(f(x)) == f(x).
CLOSED_NORMALIZERS = [
    normalize_org_name,
    normalize_hostname,
    normalize_person_name,
    normalize_identifier,
    canonical_url,
    registrable_domain,
]

# Projections: total, but their output is a different kind of thing from their
# input (a suffix is not a hostname), so idempotence is not meaningful.
PROJECTIONS = [domain_suffix]

ALL_NORMALIZERS = CLOSED_NORMALIZERS + PROJECTIONS

# Inputs chosen to include the shapes that break naive implementations.
HOSTILE_INPUTS = [
    "", " ", None, "\n\t", "...", "-", "@", "://", "a" * 300,
    "Ünïcödé Ltd", "ACME  &  CO", "https://x.com/a?b=1#c", "127.0.0.1",
    "münchen.de", "UPPER.CASE.COM", "trailing.dot.com.", "a..b.com",
    # A base URL concatenated with a non-http href. The authority parses as
    # host:port and the port is not an integer — this raised out of
    # canonical_url in production, from a tel: link on a team page.
    "https://example.comtel:+18779762687",
    "https://example.com:notaport/x",
    "https://example.com:99999999/x",
    "https://example.commailto:a@b.com",
]


class TestInvariants:
    @pytest.mark.parametrize("fn", ALL_NORMALIZERS, ids=lambda f: f.__name__)
    @pytest.mark.parametrize("value", HOSTILE_INPUTS)
    def test_total_and_returns_str(self, fn, value):
        """No normaliser may raise, and all return a string."""
        assert isinstance(fn(value), str)

    @pytest.mark.parametrize("fn", CLOSED_NORMALIZERS, ids=lambda f: f.__name__)
    @pytest.mark.parametrize("value", HOSTILE_INPUTS)
    def test_idempotent(self, fn, value):
        """f(f(x)) == f(x). Without this, re-normalising stored data drifts."""
        once = fn(value)
        assert fn(once) == once


class TestOrgName:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("Acme Inc.", "acme"),
            ("Acme, Inc", "acme"),
            ("Acme Limited", "acme"),
            ("Acme Ltd", "acme"),
            ("ACME LLC", "acme"),
            ("Acme Pty Ltd", "acme"),
            ("Acme GmbH", "acme"),
            ("Acme S.A.R.L.", "acme"),
            ("Acme B.V.", "acme"),
            ("Acme AB", "acme"),
            ("Société Générale", "societe generale"),
            ("Smith & Jones", "smith and jones"),
            ("Smith and Jones", "smith and jones"),
            ("  Multiple   Spaces  ", "multiple spaces"),
        ],
    )
    def test_legal_forms_and_variants_collapse(self, raw, expected):
        assert normalize_org_name(raw) == expected

    @pytest.mark.parametrize(
        "raw,expected",
        [("Acme S.A.R.L.", "acme"), ("Acme B.V.", "acme"), ("Acme S.A.", "acme"),
         ("Acme N.V.", "acme"), ("U.S. Robotics", "us robotics")],
    )
    def test_dotted_legal_acronyms_collapse_before_punctuation_stripping(self, raw, expected):
        """Regression: punctuation stripping used to shatter "S.A.R.L." into
        four single-letter tokens, so the legal suffix was never matched."""
        assert normalize_org_name(raw) == expected

    def test_ampersand_and_and_unify(self):
        assert normalize_org_name("Smith & Jones") == normalize_org_name("Smith and Jones")

    @pytest.mark.parametrize(
        "raw,expected",
        [
            # A suffix word that is part of the name proper must survive.
            ("Group Nine Media", "group nine media"),
            ("The Trade Desk", "the trade desk"),
            ("Limited Run Games", "limited run games"),
            ("Corporation Service Company", "corporation service"),
        ],
    )
    def test_only_trailing_legal_forms_are_stripped(self, raw, expected):
        """Stripping interior matches would merge unrelated companies."""
        assert normalize_org_name(raw) == expected

    def test_name_that_is_only_a_legal_form_is_preserved(self):
        """Never normalise a name down to nothing -- that would block on empty."""
        assert normalize_org_name("Limited") == "limited"

    def test_distinct_companies_do_not_collapse(self):
        assert normalize_org_name("Acme Systems") != normalize_org_name("Acme Solutions")


class TestBlockingKey:
    def test_spelling_variants_share_a_block(self):
        a = org_blocking_key(normalize_org_name("International Business Machines"))
        b = org_blocking_key(normalize_org_name("International Business Machs"))
        assert a == b

    def test_legal_form_variants_share_a_block(self):
        a = org_blocking_key(normalize_org_name("Acme Systems Ltd"))
        b = org_blocking_key(normalize_org_name("Acme Systems Inc"))
        assert a == b

    def test_unrelated_names_land_in_different_blocks(self):
        a = org_blocking_key(normalize_org_name("Zebra Analytics"))
        b = org_blocking_key(normalize_org_name("Acme Systems"))
        assert a != b

    def test_empty_name_has_a_sentinel_block(self):
        assert org_blocking_key("") == "_empty_"

    def test_key_fits_the_column(self):
        assert len(org_blocking_key("a " * 200)) <= 64


class TestHostname:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("Example.COM", "example.com"),
            ("https://example.com/path?q=1", "example.com"),
            ("http://user:pw@example.com:8080/x", "example.com"),
            ("example.com.", "example.com"),
            ("//example.com", "example.com"),
        ],
    )
    def test_extracts_bare_host(self, raw, expected):
        assert normalize_hostname(raw) == expected

    def test_idna_encodes_unicode_domains(self):
        assert normalize_hostname("münchen.de") == "xn--mnchen-3ya.de"

    @pytest.mark.parametrize("raw", ["", "localhost", "not a host", "a..b.com", "-bad.com", "..."])
    def test_rejects_unusable_input(self, raw):
        assert normalize_hostname(raw) == ""

    def test_strip_www(self):
        assert strip_www("www.example.com") == "example.com"
        # Only a leading label, and only the exact "www" label.
        assert strip_www("wwwx.example.com") == "wwwx.example.com"
        assert strip_www("a.www.example.com") == "a.www.example.com"


class TestRegistrableDomain:
    @pytest.mark.parametrize(
        "host,expected",
        [
            ("blog.acme.co.uk", "acme.co.uk"),
            ("www.acme.com", "acme.com"),
            ("acme.com", "acme.com"),
            ("a.b.c.acme.com.au", "acme.com.au"),
            ("careers.acme.fr", "acme.fr"),
        ],
    )
    def test_public_suffix_handling(self, host, expected):
        """Multi-part suffixes are why this cannot be a string split on '.'."""
        assert registrable_domain(host) == expected

    def test_subdomains_of_one_company_share_a_registrable_domain(self):
        assert registrable_domain("careers.acme.co.uk") == registrable_domain("www.acme.co.uk")

    def test_suffix_extraction(self):
        assert domain_suffix("acme.co.uk") == "co.uk"
        assert domain_suffix("acme.com") == "com"


class TestCanonicalUrl:
    def test_strips_tracking_params_and_fragment(self):
        assert (
            canonical_url("https://acme.com/jobs?utm_source=x&id=7#top")
            == "https://acme.com/jobs?id=7"
        )

    def test_sorts_query_so_param_order_does_not_split_documents(self):
        assert canonical_url("https://a.com/x?b=2&a=1") == canonical_url("https://a.com/x?a=1&b=2")

    def test_drops_default_ports_but_keeps_others(self):
        assert canonical_url("https://acme.com:443/x") == "https://acme.com/x"
        assert canonical_url("http://acme.com:80/x") == "http://acme.com/x"
        assert canonical_url("https://acme.com:8443/x") == "https://acme.com:8443/x"

    def test_trailing_slash_is_preserved(self):
        """This test asserted the opposite until a live crawl disproved it.

        Stripping the slash deduplicates a little better and costs entire
        hosts: a server that 308s /jobs back to /jobs/ never converges with a
        client that keeps removing it.
        """
        assert canonical_url("https://acme.com/jobs/") == "https://acme.com/jobs/"
        assert canonical_url("https://acme.com/jobs") == "https://acme.com/jobs"
        assert canonical_url("https://acme.com/") == "https://acme.com/"

    def test_bare_host_gets_https(self):
        assert canonical_url("acme.com") == "https://acme.com/"

    @pytest.mark.parametrize("raw", ["javascript:alert(1)", "file:///etc/passwd", "data:text/html,x", ""])
    def test_rejects_non_http_schemes(self, raw):
        """A non-HTTP scheme reaching the fetcher would be an SSRF vector."""
        assert canonical_url(raw) == ""


class TestPersonName:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("Dr. Jane Smith", "jane smith"),
            ("Jane Smith Jr.", "jane smith"),
            ("Jane Smith, PhD", "jane smith"),
            ("Prof. Jane Smith III", "jane smith"),
            ("JANE  SMITH", "jane smith"),
            ("Renée Dupont", "renee dupont"),
        ],
    )
    def test_honorifics_and_postnominals_removed(self, raw, expected):
        assert normalize_person_name(raw) == expected

    def test_split(self):
        assert split_person_name("Dr. Jane Marie Smith") == ("jane", "smith")
        assert split_person_name("Cher") == ("cher", None)
        assert split_person_name("") == (None, None)


class TestIdentifier:
    def test_separators_removed_and_uppercased(self):
        assert normalize_identifier("fr 123 456 789") == "FR123456789"
        assert normalize_identifier("SC-123456") == "SC123456"

    def test_distinct_numbers_never_collapse(self):
        """Identifier equality is the strongest merge signal; it must not lie."""
        assert normalize_identifier("00012345") != normalize_identifier("12345")


class TestCountryCode:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("gb", "GB"), ("United Kingdom", "GB"), ("UK", "GB"), ("England", "GB"),
            ("United States", "US"), ("USA", "US"), ("Suisse", "CH"), ("Schweiz", "CH"),
        ],
    )
    def test_known_names_and_codes(self, raw, expected):
        assert normalize_country_code(raw) == expected

    def test_uk_maps_to_the_iso_code_not_itself(self):
        """Regression: "UK" is not an ISO-3166 code; GB is."""
        assert normalize_country_code("UK") == "GB"
        assert normalize_country_code("uk") == "GB"

    @pytest.mark.parametrize("raw", ["", None, "Atlantis", "XYZ"])
    def test_unknown_country_is_none_not_a_guess(self, raw):
        """A wrong country silently corrupts ICP scoring, so never guess."""
        assert normalize_country_code(raw) is None


def test_strip_accents_preserves_non_latin_without_crashing():
    assert strip_accents("café") == "cafe"
    assert isinstance(strip_accents("東京"), str)


def test_canonical_url_preserves_a_trailing_slash():
    """A slash-canonical server redirects to itself without this.

    scandit.com/company/ answers /company with a 308 back to /company/. If the
    canonicaliser strips the slash on every hop the two never converge, the
    fetch dies on "exceeded 5 redirects", and the site is unreachable for
    reasons that look like the site's fault.
    """
    assert canonical_url("https://scandit.com/company/") == "https://scandit.com/company/"
    assert canonical_url("https://scandit.com/company") == "https://scandit.com/company"
    # The root keeps its single slash rather than growing an empty segment.
    assert canonical_url("https://scandit.com") == "https://scandit.com/"
    assert canonical_url("https://scandit.com/") == "https://scandit.com/"
