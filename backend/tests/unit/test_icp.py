"""ICP scoring.

Gates are pass/fail and decide whether budget is spent at all; weights only
rank the survivors. The tests are split the same way, because a bug in a gate
silently discards real prospects while a bug in a weight only mis-orders them.
"""

from __future__ import annotations

import pytest

from app.core.icp import (
    DEFAULT_PROFILE,
    ICPProfile,
    ScoringInput,
    get_profile,
    score,
)


def candidate(**kwargs) -> ScoringInput:
    base = dict(
        name="Northwind Analytics",
        country_code="GB",
        has_verified_domain=True,
        open_roles=8,
        hiring_signal_strength=0.7,
        hiring_signal_age_days=10,
        hiring_departments={"Sales": 2, "Marketing": 1, "Engineering": 3},
        known_attributes=7,
    )
    base.update(kwargs)
    return ScoringInput(**base)


class TestSizeCeiling:
    """The ICP targets companies of at most 200 employees."""

    def test_a_company_within_the_ceiling_passes(self):
        result = score(candidate(employee_count=180))
        assert result.passed
        assert "180 employees" in result.reasons["gates"]["size"]

    def test_a_company_over_the_ceiling_is_rejected_outright(self):
        result = score(candidate(employee_count=201))
        assert result.passed is False
        assert result.score == 0.0
        assert "exceeds the 200 ceiling" in result.reasons["gates"]["size"]

    def test_the_ceiling_beats_every_other_attraction(self):
        """A perfect fit on every other axis must not buy its way past the gate."""
        result = score(
            candidate(
                employee_count=5000,
                country_code="GB",
                hiring_signal_strength=1.0,
                hiring_signal_age_days=0,
                known_attributes=20,
            )
        )
        assert result.passed is False

    def test_open_roles_stand_in_when_headcount_is_unknown(self):
        result = score(candidate(employee_count=None, open_roles=400))
        assert result.passed is False
        assert "open roles implies well over 200" in result.reasons["gates"]["size"]

    def test_a_modest_board_passes_when_headcount_is_unknown(self):
        result = score(candidate(employee_count=None, open_roles=8))
        assert result.passed
        assert "headcount unknown" in result.reasons["gates"]["size"]

    def test_a_known_headcount_overrides_the_proxy(self):
        """A small company hiring hard must not be rejected by the proxy."""
        result = score(candidate(employee_count=150, open_roles=400))
        assert result.passed, "an explicit headcount is better evidence than the proxy"

    def test_unverified_headcount_scores_below_a_verified_one(self):
        """The proxy is weak in both directions, so it should not rank equally."""
        known = score(candidate(employee_count=60, open_roles=8))
        proxied = score(candidate(employee_count=None, open_roles=8))
        assert known.score > proxied.score

    def test_size_unknown_entirely_still_passes_but_scores_low(self):
        result = score(candidate(employee_count=None, open_roles=None))
        assert result.passed
        assert result.reasons["weights"]["size"]["factor"] < 0.5


class TestDomainGate:
    def test_no_verified_domain_is_rejected(self):
        """A domain-unresolvable organization cannot become a prospect."""
        result = score(candidate(has_verified_domain=False))
        assert result.passed is False
        assert result.reasons["gates"]["domain"].startswith("failed")

    def test_the_gate_can_be_disabled_per_profile(self):
        profile = ICPProfile(key="t", name="t", require_domain=False, allowed_countries=[])
        assert score(candidate(has_verified_domain=False), profile).passed


class TestCountryGate:
    def test_a_country_in_the_profile_passes(self):
        assert score(candidate(country_code="GB")).passed

    def test_a_country_outside_the_profile_is_rejected(self):
        result = score(candidate(country_code="BR", operating_countries=[]))
        assert result.passed is False
        assert "not in profile" in result.reasons["gates"]["country"]

    def test_operating_in_a_target_country_passes_regardless_of_headquarters(self):
        """Where a company operates is the question this gate actually asks,
        and it is far better evidence than a headquarters guessed from
        posting volume."""
        result = score(
            candidate(country_code=None, operating_countries=["BR", "GB"])
        )
        assert result.passed
        assert "operates in GB" in result.reasons["gates"]["country"]

    def test_unknown_country_is_not_a_rejection(self):
        """Absence of a country means enrichment has not caught up, not that
        the company is out of scope."""
        result = score(candidate(country_code=None, operating_countries=[]))
        assert result.passed
        assert "unknown" in result.reasons["gates"]["country"]

    def test_scoring_uses_the_best_country_present(self):
        weak_only = score(candidate(country_code=None, operating_countries=["ES"]))
        with_strong = score(candidate(country_code=None, operating_countries=["ES", "GB"]))
        assert with_strong.score > weak_only.score


class TestExclusions:
    @pytest.mark.parametrize(
        "name",
        [
            "Bright Recruitment Ltd",
            "Apex Staffing Solutions",
            "Global Talent Acquisition Partners",
            "Premier Headhunting",
            "Acme Outsourcing",
            "Manpower Services",
        ],
    )
    def test_recruitment_firms_are_excluded(self, name):
        """Agencies post enormous volumes on behalf of others and would
        dominate an ATS-driven pipeline while being its least useful records."""
        result = score(candidate(name=name))
        assert result.passed is False
        assert result.reasons["gates"]["exclusion"].startswith("failed")

    def test_a_normal_company_is_not_excluded(self):
        assert score(candidate(name="Northwind Analytics")).passed

    def test_exclusion_matches_the_description_too(self):
        result = score(
            candidate(name="Apex Group", description="We are a staffing partner.")
        )
        assert result.passed is False

    def test_exclusion_is_evaluated_before_the_expensive_gates(self):
        """A rejection should report the most useful reason, not whichever
        check happened to run first."""
        result = score(candidate(name="Acme Recruitment", has_verified_domain=False))
        assert result.reasons["gates"]["exclusion"].startswith("failed")
        assert "domain" not in result.reasons["gates"]


class TestScoring:
    def test_score_is_bounded(self):
        result = score(
            candidate(
                employee_count=120,
                hiring_signal_strength=1.0,
                hiring_signal_age_days=0,
                known_attributes=100,
            )
        )
        assert 0.0 <= result.score <= 100.0

    def test_a_stale_hiring_signal_is_worth_less_than_a_fresh_one(self):
        fresh = score(candidate(hiring_signal_age_days=2))
        stale = score(candidate(hiring_signal_age_days=150))
        assert fresh.score > stale.score

    def test_tiers_track_the_score(self):
        assert score(candidate(employee_count=100)).tier in ("a", "b")
        rejected = score(candidate(has_verified_domain=False))
        assert rejected.tier == "rejected"

    def test_every_score_carries_its_reasons(self):
        """A number with no explanation cannot be tuned."""
        result = score(candidate(employee_count=90))
        assert result.reasons["gates"]
        assert result.reasons["weights"]
        total = sum(w["points"] for w in result.reasons["weights"].values())
        assert total == pytest.approx(result.score, abs=0.02)

    def test_weights_sum_to_one_hundred(self):
        profile = DEFAULT_PROFILE
        total = (
            profile.weight_country + profile.weight_size
            + profile.weight_hiring_signal + profile.weight_function_fit
            + profile.weight_completeness
        )
        assert total == pytest.approx(100.0)


class TestProfiles:
    def test_the_default_profile_encodes_the_locked_scope(self):
        profile = get_profile()
        assert profile.max_employee_count == 200
        for country in ("US", "GB", "FR", "AU", "CH"):
            assert country in profile.allowed_countries

    def test_an_unknown_profile_key_falls_back_rather_than_failing(self):
        assert get_profile("does-not-exist").key == "global_default"
