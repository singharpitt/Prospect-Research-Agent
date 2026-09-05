"""Company facts from schema.org markup — and what must never come from it.

The value of this source is that it is *self-declared and structured*: the
company stating its own headcount in a machine-readable field, rather than a
number scraped out of prose. The rules that keep it that way matter more than
the extraction, because loosening any of them re-creates a defect the project
has already measured and rejected (D-038).
"""

import json

import pytest

from app.core.company_jsonld import (
    CompanyFacts,
    company_facts_from_page,
    is_company_profile,
)


def _page(payload) -> str:
    return (
        "<html><head><script type=\"application/ld+json\">"
        + json.dumps(payload)
        + "</script></head><body><p>hi</p></body></html>"
    )


ORG = {"@context": "https://schema.org", "@type": "Organization", "name": "An Agency"}


class TestWhatItReads:
    def test_a_stated_headcount(self):
        facts = company_facts_from_page(
            _page({**ORG, "numberOfEmployees": {"@type": "QuantitativeValue", "value": 300}}),
            source_url="https://sipgate.de/",
        )
        assert facts.employee_count is not None
        assert facts.employee_count.value == "300"
        assert facts.employee_count.state == "observed"

    def test_a_plain_integer_headcount(self):
        facts = company_facts_from_page(_page({**ORG, "numberOfEmployees": 42}))
        assert facts.employee_count.value == "42"

    def test_founding_year(self):
        facts = company_facts_from_page(_page({**ORG, "foundingDate": "1998-04-01"}))
        assert facts.founded_year.value == "1998"

    def test_a_structured_address(self):
        facts = company_facts_from_page(
            _page({
                **ORG,
                "address": {
                    "@type": "PostalAddress",
                    "streetAddress": "Waldhofer Str. 102",
                    "postalCode": "69123",
                    "addressLocality": "Heidelberg",
                    "addressCountry": "DE",
                },
            })
        )
        assert facts.city.value == "Heidelberg"
        assert facts.postal_code.value == "69123"
        assert facts.country_code.value == "DE"
        assert "Waldhofer" in facts.address.value

    def test_telephone_and_email(self):
        facts = company_facts_from_page(
            _page({**ORG, "telephone": "+44 7900 251832", "email": "mailto:hello@agency.com"})
        )
        assert facts.telephone.value == "+44 7900 251832"
        assert facts.email.value == "hello@agency.com"

    def test_nodes_inside_a_graph_are_read(self):
        facts = company_facts_from_page(
            _page({"@context": "https://schema.org", "@graph": [
                {"@type": "WebPage", "name": "Home"},
                {"@type": "Organization", "name": "An Agency", "telephone": "+44 20 7946 0958"},
            ]})
        )
        assert facts.telephone.value == "+44 20 7946 0958"


class TestSizeSemantics:
    """Headcount only when the source explicitly supports it."""

    @pytest.mark.parametrize(
        "value",
        ["50-200", "over 300", "several hundred", "200,000 users", "", None, True],
    )
    def test_anything_that_is_not_a_number_is_unknown(self, value):
        facts = company_facts_from_page(_page({**ORG, "numberOfEmployees": value}))
        assert facts.employee_count is None

    def test_prose_in_the_description_is_never_a_headcount(self):
        # The measured failure: "30,000+ employees" was a customer count and
        # "200,000 people" a user base (D-038).
        facts = company_facts_from_page(
            _page({**ORG, "description": "We serve 30,000+ employees at 200 companies."})
        )
        assert facts.employee_count is None

    def test_an_absurd_count_is_rejected(self):
        assert company_facts_from_page(
            _page({**ORG, "numberOfEmployees": 99_000_000})
        ).employee_count is None


class TestIndustrySemantics:
    """A stated category, never a slogan, never a guess."""

    def test_a_generic_type_is_not_an_industry(self):
        for kind in ("Organization", "LocalBusiness", "Corporation"):
            facts = company_facts_from_page(_page({**ORG, "@type": kind}))
            assert facts.industry is None, kind

    def test_person_is_not_an_industry(self):
        # Live case: Map Project Office types its node ["Person", "Organization"]
        # and the first non-generic entry stored an industry of "Person".
        facts = company_facts_from_page(
            _page({**ORG, "@type": ["Person", "Organization"]})
        )
        assert facts.industry is None

    def test_an_unrecognised_type_leaves_it_unknown(self):
        facts = company_facts_from_page(_page({**ORG, "@type": ["SomeInventedType"]}))
        assert facts.industry is None

    def test_a_real_business_subtype_is_recorded(self):
        facts = company_facts_from_page(_page({**ORG, "@type": ["ProfessionalService"]}))
        assert facts.industry.value == "Professional Service"

    def test_a_marketing_description_never_becomes_an_industry(self):
        facts = company_facts_from_page(
            _page({**ORG, "description": "The all-in-one small business solution"})
        )
        assert facts.industry is None
        assert facts.description is not None


class TestSameAsIsCompanyLevel:
    """A company's LinkedIn page is not a person's professional URL."""

    def test_profiles_are_collected_as_company_level(self):
        facts = company_facts_from_page(
            _page({**ORG, "sameAs": [
                "https://www.linkedin.com/company/an-agency",
                "https://twitter.com/anagency",
            ]})
        )
        assert len(facts.company_profiles) == 2

    def test_company_facts_has_no_person_field_at_all(self):
        # Structural: there is no field on CompanyFacts that a person's
        # professional URL could be written into by accident.
        assert not any(
            "person" in name or "professional" in name
            for name in CompanyFacts.__dataclass_fields__
        )

    @pytest.mark.parametrize(
        "url",
        ["https://linkedin.com/company/x", "https://twitter.com/x",
         "https://www.instagram.com/x", "https://github.com/x"],
    )
    def test_social_hosts_are_recognised_as_company_profiles(self, url):
        assert is_company_profile(url) is True

    def test_a_personal_domain_is_not_a_social_profile(self):
        assert is_company_profile("https://adactio.com") is False


class TestProvenance:
    def test_every_value_records_its_source_url(self):
        facts = company_facts_from_page(
            _page({**ORG, "telephone": "+44 20 7946 0958"}),
            source_url="https://agency.com/contact",
        )
        assert "https://agency.com/contact" in facts.telephone.detail
        assert facts.telephone.source == "json_ld"

    def test_values_are_observed_not_inferred(self):
        facts = company_facts_from_page(
            _page({**ORG, "foundingDate": "2011"}), source_url="https://agency.com/"
        )
        assert facts.founded_year.state == "observed"


class TestFailingSafely:
    @pytest.mark.parametrize(
        "html",
        ["", "<html><body>nothing</body></html>",
         '<script type="application/ld+json">{not json</script>',
         '<script type="application/ld+json">[]</script>',
         '<script type="application/ld+json">"a string"</script>'],
    )
    def test_hostile_or_absent_markup_yields_nothing(self, html):
        assert company_facts_from_page(html).populated() == []

    def test_a_non_company_node_is_ignored(self):
        facts = company_facts_from_page(
            _page({"@type": "WebPage", "name": "Home", "telephone": "+44 20 7946 0958"})
        )
        assert facts.telephone is None


class TestReviewFindings:
    """Defects found by independent review, each with the payload that found it."""

    def test_a_declared_unit_that_is_not_people_is_not_a_headcount(self):
        # The docstring claimed the structured field made this impossible.
        # Reading only the structured field does not make the number a headcount.
        facts = company_facts_from_page(
            _page({**ORG, "numberOfEmployees": {
                "@type": "QuantitativeValue", "value": 300000, "unitText": "customers"}})
        )
        assert facts.employee_count is None

    def test_a_declared_employee_unit_is_accepted(self):
        facts = company_facts_from_page(
            _page({**ORG, "numberOfEmployees": {"value": 300, "unitText": "employees"}})
        )
        assert facts.employee_count.value == "300"

    def test_min_value_is_not_a_count(self):
        # The string branch refuses "50-200" as invented precision; the dict
        # branch was doing exactly that via minValue.
        facts = company_facts_from_page(
            _page({**ORG, "numberOfEmployees": {"minValue": 50, "maxValue": 200}})
        )
        assert facts.employee_count is None

    @pytest.mark.parametrize("digits", ["٣٠٠", "３００"])
    def test_non_ascii_digits_are_not_a_count(self, digits):
        # str.isdigit() is Unicode-aware and int() parses these happily.
        facts = company_facts_from_page(_page({**ORG, "numberOfEmployees": digits}))
        assert facts.employee_count is None

    @pytest.mark.parametrize(
        "kind",
        ["OrganizationRole", "LocalBusinessReview", "FakeOrganizationScam"],
    )
    def test_a_type_that_merely_contains_a_company_word_is_not_a_company(self, kind):
        # OrganizationRole is schema.org's *role* wrapper: its name is a job
        # title and its telephone is role-scoped. A substring match let both
        # be written onto the organization.
        facts = company_facts_from_page(
            _page({"@type": kind, "name": "Board Member", "telephone": "+1 555 0000"})
        )
        assert facts.populated() == []

    def test_a_nested_publisher_organization_is_found(self):
        # One of the commonest real shapes, and previously missed entirely.
        facts = company_facts_from_page(
            _page({"@type": "WebPage", "name": "Home", "publisher": {
                "@type": "Organization", "name": "An Agency",
                "telephone": "+44 20 7946 0958"}}),
            source_url="https://agency.com/",
        )
        assert facts.telephone.value == "+44 20 7946 0958"

    def test_thousands_of_unterminated_script_tags_are_cheap(self):
        # The regex form was quadratic: 16,000 opens took 47 seconds against a
        # 5 MB response cap, which is a worker stall on one hostile page.
        import time

        start = time.monotonic()
        company_facts_from_page("<script type=\"application/ld+json\">" * 16_000)
        assert time.monotonic() - start < 2.0
