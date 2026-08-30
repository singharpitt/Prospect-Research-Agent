"""Buyer classification and the size-based collection policy.

The expensive failure here is not misclassifying one title — it is
systematically collecting the wrong people, which turns a buyer database into
an employee directory at full crawl cost. So the tests weight heavily toward
the titles that *look* senior and are not.
"""

from __future__ import annotations

import pytest

from app.core.buyer import (
    BuyerCandidate,
    classify_title,
    detect_function,
    normalize_title,
    policy_for_size,
    select_buyers,
)
from app.models.base import BuyerTier


def candidate(name: str, title: str, confidence: float = 0.7) -> BuyerCandidate:
    return BuyerCandidate(
        full_name=name, title=title,
        classification=classify_title(title), confidence=confidence,
    )


class TestTierAssignment:
    @pytest.mark.parametrize(
        "title",
        [
            "Founder", "Co-Founder", "CoFounder", "Co founder",
            "CEO", "Chief Executive Officer", "Chief Executive",
            "Owner", "Proprietor", "Managing Director", "Managing Partner",
            "President", "Partner", "Principal",
        ],
    )
    def test_tier_1_owners(self, title):
        assert classify_title(title).tier == BuyerTier.TIER_1

    @pytest.mark.parametrize(
        "title",
        [
            "CTO", "CFO", "COO", "CMO", "CRO", "CISO", "CHRO",
            "Chief Technology Officer", "Chief Financial Officer",
            "Chief People Officer", "Chief Revenue Officer",
            "Chief Commercial Officer", "General Manager",
        ],
    )
    def test_tier_2_c_suite(self, title):
        assert classify_title(title).tier == BuyerTier.TIER_2

    @pytest.mark.parametrize(
        "title",
        [
            "VP Sales", "VP of Marketing", "Vice President, Engineering",
            "SVP Operations", "EVP", "Senior Vice President",
            "Head of Growth", "Head of Product", "Global Head of Sales",
            "Director of Engineering", "Director of Finance",
        ],
    )
    def test_tier_3_functional_leaders(self, title):
        assert classify_title(title).tier == BuyerTier.TIER_3

    @pytest.mark.parametrize(
        "title",
        ["Director", "Senior Director", "Executive Director", "Country Manager",
         "Regional Director", "Business Unit Head"],
    )
    def test_tier_4_senior_management(self, title):
        assert classify_title(title).tier == BuyerTier.TIER_4

    def test_seniority_orders_tiers_correctly(self):
        founder = classify_title("Founder").seniority
        cto = classify_title("CTO").seniority
        vp = classify_title("VP of Sales").seniority
        head = classify_title("Head of Sales").seniority
        director = classify_title("Director").seniority
        assert founder < cto < vp < head < director


class TestDisqualifiers:
    """Titles containing a senior word that describe someone who is not senior."""

    @pytest.mark.parametrize(
        "title",
        [
            "Executive Assistant to the CEO",
            "Personal Assistant to the Managing Director",
            "Assistant to the Founder",
            "Chief of Staff",
            "Office Manager",
        ],
    )
    def test_support_roles_are_not_buyers(self, title):
        assert classify_title(title).tier == BuyerTier.NON_BUYER

    @pytest.mark.parametrize(
        "title",
        ["Former CEO", "Ex-CTO", "Interim CFO", "Acting Managing Director",
         "Retired Founder", "Deputy Director", "CEO Designate"],
    )
    def test_non_current_holders_are_not_buyers(self, title):
        """A former CEO cannot authorise anything."""
        assert classify_title(title).tier == BuyerTier.NON_BUYER

    @pytest.mark.parametrize(
        "title",
        ["Non-Executive Director", "Advisor", "Board Observer",
         "Advisory Board Member", "Mentor"],
    )
    def test_advisory_roles_are_not_buyers(self, title):
        assert classify_title(title).tier == BuyerTier.NON_BUYER

    @pytest.mark.parametrize(
        "title",
        ["Senior Software Engineer", "Staff Engineer", "Product Designer",
         "Data Analyst", "Research Scientist", "Account Executive",
         "Sales Executive", "Customer Success Manager", "Support Specialist",
         "Marketing Coordinator", "Marketing Intern", "Graduate Developer"],
    )
    def test_individual_contributors_are_not_buyers(self, title):
        """Collecting these is what turns a buyer database into a directory."""
        assert classify_title(title).tier == BuyerTier.NON_BUYER

    @pytest.mark.parametrize("title", ["", None, "   ", "-"])
    def test_empty_titles_are_not_buyers(self, title):
        assert classify_title(title).tier == BuyerTier.NON_BUYER


class TestRealWorldRegressions:
    """Cases that a live run against real company sites got wrong."""

    @pytest.mark.parametrize(
        "title",
        ["Product Owner", "Senior Product Owner", "Technical Product Owner",
         "Process Owner", "Service Owner", "Scrum Owner", "Platform Owner"],
    )
    def test_a_delivery_owner_is_not_a_business_owner(self, title):
        """Observed on Scandit's team page: "Senior Product Owner" classified
        as a Tier 1 owner because it contains the word."""
        assert classify_title(title).tier == BuyerTier.NON_BUYER

    @pytest.mark.parametrize(
        "title",
        ["Principal Product Designer", "Principal Engineer", "Principal Consultant",
         "Lead Software Engineer", "Staff Designer", "Senior Data Scientist"],
    )
    def test_a_seniority_prefix_is_not_ownership(self, title):
        """Observed live on a consultancy's team page: "Principal Product
        Designer" classified as a Tier 1 owner. Same shape as the
        product-owner problem — a word that means ownership only alone."""
        assert classify_title(title).tier == BuyerTier.NON_BUYER

    @pytest.mark.parametrize(
        "title", ["Principal", "Managing Principal", "Founder and Principal"]
    )
    def test_a_real_principal_still_classifies(self, title):
        assert classify_title(title).tier == BuyerTier.TIER_1

    @pytest.mark.parametrize(
        "title",
        ["Owner", "Business Owner", "Owner and Director", "Founder and Owner"],
    )
    def test_a_real_owner_still_classifies(self, title):
        assert classify_title(title).tier == BuyerTier.TIER_1

    @pytest.mark.parametrize(
        "title,expected_tier",
        [
            ("VP Engineering, CIO and Co-founder", BuyerTier.TIER_1),
            ("VP Product, CTO and Co-founder", BuyerTier.TIER_1),
            ("CEO and Co-founder", BuyerTier.TIER_1),
            ("Head of Sales and Marketing", BuyerTier.TIER_3),
            ("CTO & Co-Founder", BuyerTier.TIER_1),
        ],
    )
    def test_a_compound_title_keeps_its_most_senior_role(self, title, expected_tier):
        """Observed on Scandit's team page: two co-founders were filed as VPs
        because only the leading segment was classified, losing the single most
        valuable fact about them."""
        assert classify_title(title).tier == expected_tier

    def test_a_trailing_company_name_is_still_dropped(self):
        """The same segmentation must not mistake a company for a role."""
        result = classify_title("Managing Director, Northwind Analytics Ltd")
        assert result.tier == BuyerTier.TIER_1
        assert result.normalized == "Managing Director"

    def test_a_function_is_borrowed_across_segments(self):
        """"VP Engineering, CIO" is a technology buyer even when the winning
        segment is the bare CIO."""
        assert classify_title("VP Engineering, CIO and Co-founder").function == "technology"


class TestRegistryContext:
    def test_director_is_a_board_director_on_a_registry(self):
        """Companies House "Director" means an owner-level decision maker."""
        result = classify_title("Director", source_is_registry=True)
        assert result.tier == BuyerTier.TIER_1

    def test_director_is_a_department_head_on_a_website(self):
        assert classify_title("Director").tier == BuyerTier.TIER_4

    def test_registry_context_does_not_promote_a_functional_director(self):
        """"Director of Engineering" is a department head in either context."""
        result = classify_title("Director of Engineering", source_is_registry=True)
        assert result.tier == BuyerTier.TIER_3


class TestFunction:
    @pytest.mark.parametrize(
        "title,expected",
        [
            ("VP of Sales", "sales"),
            ("Head of Marketing", "marketing"),
            ("Chief Financial Officer", "finance"),
            ("Director of Engineering", "technology"),
            ("Head of People", "people"),
            ("Head of Procurement", "procurement"),
            ("General Counsel", "legal"),
            ("Head of Customer Success", "customer"),
        ],
    )
    def test_function_detection(self, title, expected):
        assert detect_function(title) == expected

    def test_no_function_is_none_not_a_guess(self):
        assert detect_function("Chief Executive Officer") is None


class TestNormalisation:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("CEO & Co-Founder, Acme Ltd", "CEO & Co-Founder"),
            ("Head of Sales - EMEA", "Head of Sales"),
            ("CTO | Acme", "CTO"),
            ("  VP   Marketing  ", "VP Marketing"),
        ],
    )
    def test_company_and_region_suffixes_are_stripped(self, raw, expected):
        assert normalize_title(raw) == expected

    def test_a_compound_title_keeps_its_most_senior_part(self):
        """"CEO & Co-Founder" must classify as a founder, not be lost."""
        assert classify_title("CEO & Co-Founder, Acme Ltd").tier == BuyerTier.TIER_1


class TestSizePolicy:
    def test_a_tiny_company_collects_only_owners(self):
        policy = policy_for_size(6)
        assert policy.band == "1-10"
        assert policy.accepted_tiers == {BuyerTier.TIER_1}
        assert policy.max_buyers <= 3

    def test_a_small_company_collects_founders_and_heads(self):
        policy = policy_for_size(30)
        assert policy.band == "11-50"
        assert BuyerTier.TIER_3 in policy.accepted_tiers
        assert BuyerTier.TIER_4 not in policy.accepted_tiers
        assert 3 <= policy.max_buyers <= 8

    def test_a_mid_company_collects_the_full_decision_unit(self):
        policy = policy_for_size(150)
        assert policy.band == "51-200"
        assert BuyerTier.TIER_4 in policy.accepted_tiers
        assert 8 <= policy.max_buyers <= 15

    def test_a_large_company_excludes_the_ceo(self):
        """At scale the founder does not evaluate tools; the function lead does."""
        policy = policy_for_size(5000)
        assert BuyerTier.TIER_1 not in policy.accepted_tiers

    def test_unknown_size_is_conservative(self):
        policy = policy_for_size(None)
        assert BuyerTier.TIER_4 not in policy.accepted_tiers

    def test_open_roles_stand_in_for_unknown_headcount(self):
        assert policy_for_size(None, open_roles=1).band == "11-50"


class TestSelection:
    def test_only_accepted_tiers_are_kept(self):
        kept, rejected = select_buyers(
            [
                candidate("Ada Founder", "Founder"),
                candidate("Bob Head", "Head of Sales"),
                candidate("Cy Coder", "Senior Engineer"),
            ],
            policy_for_size(6),
        )
        assert [c.full_name for c in kept] == ["Ada Founder"]
        assert len(rejected) == 2

    def test_the_most_senior_are_kept_when_the_cap_binds(self):
        people = [
            candidate("D Director", "Director"),
            candidate("C CTO", "CTO"),
            candidate("F Founder", "Founder"),
            candidate("V VP", "VP of Sales"),
        ]
        kept, _ = select_buyers(people, policy_for_size(150))
        assert [c.full_name for c in kept][:2] == ["F Founder", "C CTO"]

    def test_the_cap_is_enforced(self):
        people = [candidate(f"Person {i}", "Head of Sales") for i in range(50)]
        kept, rejected = select_buyers(people, policy_for_size(150))
        assert len(kept) <= 15
        assert rejected

    def test_enough_senior_coverage_stops_mid_tier_collection(self):
        """Once the decision unit is covered, more names cost without adding."""
        people = [candidate(f"Exec {i}", "Chief Financial Officer") for i in range(10)]
        people += [candidate(f"Head {i}", "Head of Sales") for i in range(10)]
        kept, _ = select_buyers(people, policy_for_size(150))
        assert all(
            c.classification.tier in (BuyerTier.TIER_1, BuyerTier.TIER_2)
            for c in kept
        ), "mid-tier names should stop once senior coverage is sufficient"

    def test_duplicates_are_dropped(self):
        kept, _ = select_buyers(
            [candidate("Ada Lovelace", "Founder"), candidate("ada lovelace", "CEO")],
            policy_for_size(30),
        )
        assert len(kept) == 1

    def test_rejections_are_returned_not_discarded(self):
        """The rejections distinguish "we found no buyers" from "we never looked"."""
        _, rejected = select_buyers(
            [candidate("Cy Coder", "Senior Engineer")], policy_for_size(30)
        )
        assert len(rejected) == 1
