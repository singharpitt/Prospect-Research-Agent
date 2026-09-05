"""Contact acquisition.

The failure this guards against is not a missing contact — it is a *wrong* one.
An address attributed to the wrong person ships as fact and costs a real
outreach attempt, so most of these tests assert that something is not
attributed rather than that something is found.

The strategy ordering encodes the principle the corpus argued for: prefer a
channel the person published *in order to be contacted*.
"""

from __future__ import annotations

import pytest

from app.core.contact_strategies import (
    SUFFICIENT_CONFIDENCE,
    ContactCandidate,
    DomainPatternStrategy,
    PersonalSiteStrategy,
    PersonPageStrategy,
    StoredPagesStrategy,
    STRATEGIES,
    address_matches_person,
)
from app.models.person import Person


def person(full_name="Jeremy Keith", first="jeremy", last="keith") -> Person:
    return Person(
        full_name=full_name, normalized_name=full_name.lower(),
        first_name=first, last_name=last, organization_id=None,
    )


class TestAddressAttribution:
    """Whether an address belongs to *this* person is the whole question."""

    @pytest.mark.parametrize(
        "address,expected_floor",
        [
            ("jeremy.keith@clearleft.com", 0.99),
            ("jkeith@clearleft.com", 0.6),
            ("keith@clearleft.com", 0.85),
            ("jeremy@adactio.com", 0.8),
        ],
    )
    def test_addresses_carrying_the_name_are_attributed(self, address, expected_floor):
        assert address_matches_person(address, person()) >= expected_floor

    @pytest.mark.parametrize(
        "address",
        [
            "info@clearleft.com", "hello@clearleft.com", "contact@clearleft.com",
            "sales@clearleft.com", "richard.rutter@clearleft.com",
        ],
    )
    def test_other_peoples_and_company_addresses_are_not_attributed(self, address):
        """A role mailbox reaches the company; a colleague's address reaches a
        colleague. Neither is this person's contact."""
        assert address_matches_person(address, person()) == 0.0

    def test_a_two_letter_local_part_is_not_a_match(self):
        """Initials are too weak to attribute an address to a named human."""
        assert address_matches_person("jk@clearleft.com", person()) == 0.0

    def test_attribution_survives_punctuation_and_case(self):
        assert address_matches_person("Jeremy.Keith@Clearleft.com", person()) >= 0.99


class TestStrategyOrdering:
    def test_strategies_run_cheapest_and_strongest_first(self):
        """Stored pages cost nothing and carry observation-grade evidence, so
        they must precede anything that spends a request."""
        assert isinstance(STRATEGIES[0], StoredPagesStrategy)
        assert STRATEGIES[0].request_cost == 0

    def test_inference_is_last_and_capped_below_observation(self):
        """An inferred address cannot outrank one somebody published, however
        well it validates."""
        pattern = STRATEGIES[-1]
        assert isinstance(pattern, DomainPatternStrategy)
        observed = [s for s in STRATEGIES if s.key != pattern.key]
        assert pattern.max_confidence < min(s.max_confidence for s in observed)

    def test_no_observed_strategy_can_be_beaten_by_inference(self):
        assert DomainPatternStrategy.max_confidence < SUFFICIENT_CONFIDENCE


class TestPatternInferenceRestraint:
    """One matching address is a coincidence, not a pattern."""

    def _profile(self, db, domain, pattern, samples, confidence):
        from app.models.person import DomainEmailProfile

        profile = DomainEmailProfile(
            domain=domain, dominant_pattern=pattern,
            pattern_sample_size=samples, pattern_confidence=confidence,
            has_mx=True,
        )
        db.add(profile)
        db.commit()
        return profile

    @pytest.mark.integration
    def test_a_single_observation_does_not_establish_a_pattern(self, db):
        from app.core.contact_strategies import StrategyContext

        self._profile(db, "acme.com", "{first}.{last}", 1, 0.9)
        context = StrategyContext(
            session=db, organization=None, person=person(),
            domain="acme.com", fetch=lambda url: None,
        )
        assert DomainPatternStrategy().applicable(context) is False

    @pytest.mark.integration
    def test_two_agreeing_observations_do(self, db):
        from app.core.contact_strategies import StrategyContext

        self._profile(db, "acme.com", "{first}.{last}", 2, 0.6)
        context = StrategyContext(
            session=db, organization=None, person=person(),
            domain="acme.com", fetch=lambda url: None,
        )
        assert DomainPatternStrategy().applicable(context) is True

    @pytest.mark.integration
    def test_a_generated_address_says_it_was_never_seen(self, db):
        from app.core.contact_strategies import StrategyContext

        self._profile(db, "acme.com", "{first}.{last}", 3, 0.7)
        context = StrategyContext(
            session=db, organization=None, person=person(),
            domain="acme.com", fetch=lambda url: None,
        )
        candidates = DomainPatternStrategy().run(context)

        assert candidates
        candidate = candidates[0]
        assert candidate.address == "jeremy.keith@acme.com"
        assert candidate.acquisition_method == "pattern_inferred"
        assert "never seen directly" in candidate.reasoning
        assert candidate.confidence <= DomainPatternStrategy.max_confidence


class TestPersonalSiteSelection:
    """Following the wrong outbound link attributes a stranger's address."""

    def _context(self, html, **kwargs):
        from app.core.contact_strategies import StrategyContext

        context = StrategyContext(
            session=None, organization=None, person=kwargs.pop("person", person()),
            domain=kwargs.pop("domain", "clearleft.com"), fetch=lambda url: None,
        )
        context.person_page_html = html
        context.person_page_url = "https://clearleft.com/about/team/jeremy-keith"
        return context

    def test_a_personal_domain_carrying_the_name_ranks_first(self):
        html = """
        <a href="https://adactio.com">My site</a>
        <a href="https://someconference.com/talks/x">A talk</a>
        """
        sites = PersonalSiteStrategy()._candidate_sites(self._context(html))
        assert sites[0][0] == "adactio.com"

    def test_social_profiles_are_not_personal_sites(self):
        html = """
        <a href="https://twitter.com/adactio">Twitter</a>
        <a href="https://github.com/adactio">GitHub</a>
        <a href="https://linkedin.com/in/adactio">LinkedIn</a>
        """
        assert PersonalSiteStrategy()._candidate_sites(self._context(html)) == []

    def test_the_company_itself_is_not_a_personal_site(self):
        html = '<a href="https://clearleft.com/about">About us</a>'
        assert PersonalSiteStrategy()._candidate_sites(self._context(html)) == []

    def test_the_candidate_list_is_bounded(self):
        """Bounded against the strategy's own limit, not a copy of it — a test
        restating a constant just goes stale when the constant moves."""
        html = "".join(f'<a href="https://site{i}.com">x</a>' for i in range(40))
        sites = PersonalSiteStrategy()._candidate_sites(self._context(html))
        assert len(sites) <= PersonalSiteStrategy.MAX_SITES

    def test_it_does_not_run_without_a_person_page(self):
        from app.core.contact_strategies import StrategyContext

        context = StrategyContext(
            session=None, organization=None, person=person(),
            domain="clearleft.com", fetch=lambda url: None,
        )
        assert PersonalSiteStrategy().applicable(context) is False


class TestBudget:
    def test_a_strategy_cannot_exceed_its_budget(self):
        from app.core.contact_strategies import StrategyContext

        context = StrategyContext(
            session=None, organization=None, person=person(),
            domain="acme.com", fetch=lambda url: None, budget_requests=2,
        )
        assert context.spend() is True
        assert context.spend() is True
        assert context.spend() is False, "budget must be enforced, not advisory"

    def test_person_page_slugs_follow_one_convention(self):
        """A company uses one URL shape; probing every combination would spend
        requests against a host for no extra information."""
        slugs = PersonPageStrategy()._slugs(person())
        assert slugs[0] == "jeremy-keith"

    def test_a_person_without_a_surname_yields_no_slug_guesses(self):
        assert PersonPageStrategy()._slugs(person("Cher", "cher", None)) == ["cher"]


class TestCandidateSemantics:
    def test_a_role_mailbox_is_recognised_as_one(self):
        candidate = ContactCandidate(
            address="info@acme.com", person_id=None, strategy="x",
            acquisition_method="observed", confidence=0.8,
        )
        assert candidate.is_role_account is True

    def test_a_personal_address_is_not_a_role_mailbox(self):
        candidate = ContactCandidate(
            address="jeremy.keith@acme.com", person_id=None, strategy="x",
            acquisition_method="observed", confidence=0.8,
        )
        assert candidate.is_role_account is False

    def test_every_candidate_can_explain_its_chain(self):
        """An operator asking "how do you know this reaches them?" needs the
        route, not a score."""
        candidate = ContactCandidate(
            address="jeremy@adactio.com", person_id=None, strategy="personal_site",
            acquisition_method="observed", confidence=0.8,
            chain=["company page X", "links to adactio.com", "address at Y"],
        )
        assert len(candidate.chain) == 3
