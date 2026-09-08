"""Prospect acceptance — the platform's output contract.

The directive's definition: *a qualified decision-maker at a qualified
organization, with usable contact information and evidence supporting both the
relationship and the data quality.* These tests hold that line, and most of
them assert that something is **not** accepted — an unshippable record that
ships is worse than one that does not, because it costs a real outreach
attempt and the operator's trust.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.core.prospect import (
    MIN_CONTACT_CONFIDENCE,
    ProspectInput,
    buyer_relevance,
    contact_confidence,
    evaluate,
)
from app.models.base import Contactability, BuyerTier, EmailStatus, OrgStatus, ProspectStatus


def now() -> datetime:
    return datetime.now(timezone.utc)


def candidate(**overrides) -> ProspectInput:
    base = dict(
        organization_status=OrgStatus.QUALIFIED,
        organization_name="Northwind Analytics",
        icp_score=78.0,
        icp_passed=True,
        has_verified_domain=True,
        domain="northwind-analytics.com",
        full_name="Ada Okonkwo",
        title="Co-Founder & CEO",
        buyer_tier=BuyerTier.TIER_1,
        function=None,
        person_confidence=0.9,
        employment_evidence_count=2,
        role_evidence_count=2,
        person_last_seen_at=now(),
        email_address="ada.okonkwo@northwind-analytics.com",
        email_status=EmailStatus.DELIVERABLE,
        email_acquisition="observed",
        email_confidence=0.7,
        target_functions=["sales", "marketing"],
    )
    base.update(overrides)
    return ProspectInput(**base)


def failures(result) -> set[str]:
    return {c.key for c in result.blocking_failures}


class TestAcceptance:
    def test_a_complete_prospect_is_accepted(self):
        result = evaluate(candidate())
        assert result.status == ProspectStatus.ACCEPTED
        assert result.confidence > 0.5
        assert not result.blocking_failures

    def test_every_decision_carries_its_reasoning(self):
        """An acceptance that cannot be explained is indistinguishable from a guess."""
        reasons = evaluate(candidate()).as_reasons()
        for key in (
            "organization.status", "organization.icp", "organization.domain",
            "person.identity", "person.employment", "person.role",
            "contact.exists", "contact.confidence",
        ):
            assert key in reasons["criteria"]
            assert reasons["criteria"][key]["detail"]

    def test_confidence_is_reported_on_separate_axes(self):
        """One blended number cannot distinguish "unsure they work here" from
        "unsure this address reaches them"."""
        reasons = evaluate(candidate()).as_reasons()["confidence"]
        assert {"overall", "organization", "identity", "role", "contact"} <= set(reasons)


class TestRejection:
    def test_a_non_buyer_is_rejected_outright(self):
        """No amount of enrichment makes an engineer a decision maker."""
        result = evaluate(candidate(buyer_tier=BuyerTier.NON_BUYER, title="Senior Engineer"))
        assert result.status == ProspectStatus.REJECTED
        assert "person.role" in failures(result)

    def test_a_rejected_organization_rejects_its_people(self):
        result = evaluate(candidate(organization_status=OrgStatus.REJECTED))
        assert result.status == ProspectStatus.REJECTED

    def test_a_merged_organization_rejects_its_people(self):
        result = evaluate(candidate(organization_status=OrgStatus.MERGED))
        assert result.status == ProspectStatus.REJECTED

    def test_an_unidentifiable_person_is_rejected(self):
        result = evaluate(candidate(full_name="Ada"))
        assert result.status == ProspectStatus.REJECTED
        assert "person.identity" in failures(result)

    def test_suppression_beats_everything(self):
        result = evaluate(candidate(is_suppressed=True))
        assert result.status == ProspectStatus.SUPPRESSED
        assert result.confidence == 0.0


class TestMissingContact:
    def test_a_qualified_buyer_with_no_contact_is_a_gap_not_a_rejection(self):
        """"Right person, cannot reach them" is closeable work; conflating it
        with rejection throws away the distinction."""
        result = evaluate(candidate(email_address=None, email_status=None, personal_phone=None))
        assert result.status == ProspectStatus.MISSING_CONTACT
        assert "contact.exists" in failures(result)

    def test_a_role_mailbox_alone_does_not_make_a_prospect(self):
        """info@ reaches the company, not this individual."""
        result = evaluate(
            candidate(
                email_address="info@northwind-analytics.com",
                email_status=EmailStatus.ROLE_ACCOUNT,
                email_confidence=0.3,
            )
        )
        assert result.status == ProspectStatus.MISSING_CONTACT

    def test_an_undeliverable_address_does_not_count_as_contact(self):
        result = evaluate(candidate(email_status=EmailStatus.NO_MX, email_confidence=0.1))
        assert result.status == ProspectStatus.MISSING_CONTACT

    def test_a_direct_phone_number_is_a_contact_path(self):
        result = evaluate(
            candidate(
                email_address=None, email_status=None, personal_phone="+442038720620"
            )
        )
        assert result.status == ProspectStatus.ACCEPTED
        assert result.contact_confidence > 0

    def test_a_company_switchboard_alone_does_not_make_a_prospect(self):
        """Observed live: five people at one agency shared the same
        organization number, and one was accepted on it — shipping "call
        reception and ask for Richard" as a qualified contact."""
        result = evaluate(
            candidate(
                email_address=None, email_status=None,
                personal_phone=None, organization_phone="+441273123456",
            )
        )
        # The invariant this test exists for: a switchboard never ships.
        assert result.status != ProspectStatus.ACCEPTED
        assert not result.accepted
        # It is now reported precisely rather than lumped in with buyers about
        # whom nothing is known — the company is reachable, this person is not.
        assert result.status == ProspectStatus.COMPANY_CONTACT_ONLY
        assert result.contactability == Contactability.COMPANY_ONLY
        detail = result.as_reasons()["criteria"]["contact.confidence"]["detail"]
        assert "not this individual" in detail

    def test_a_buyer_with_nothing_at_all_is_still_missing_contact(self):
        """The other half of the split, so the two cannot collapse again."""
        result = evaluate(
            candidate(
                email_address=None, email_status=None,
                personal_phone=None, organization_phone=None,
            )
        )
        assert result.status == ProspectStatus.MISSING_CONTACT
        assert result.contactability == Contactability.NONE

    def test_a_switchboard_is_still_recorded_as_reachability_context(self):
        with_switchboard = evaluate(
            candidate(email_address=None, email_status=None,
                      organization_phone="+441273123456")
        )
        without = evaluate(
            candidate(email_address=None, email_status=None, organization_phone=None)
        )
        assert with_switchboard.contact_confidence > without.contact_confidence


class TestInsufficientEvidence:
    def test_no_employment_evidence_blocks_acceptance(self):
        """We must be able to say why we believe this person works here."""
        result = evaluate(candidate(employment_evidence_count=0))
        assert result.status == ProspectStatus.INSUFFICIENT_EVIDENCE
        assert "person.employment" in failures(result)

    def test_an_unscored_organization_is_upstream_work_not_a_rejection(self):
        result = evaluate(candidate(icp_passed=False, icp_score=None))
        assert result.status == ProspectStatus.INSUFFICIENT_EVIDENCE
        assert "organization.icp" in failures(result)

    def test_an_unverified_domain_blocks_acceptance(self):
        result = evaluate(candidate(has_verified_domain=False, domain=None))
        assert result.status == ProspectStatus.INSUFFICIENT_EVIDENCE

    def test_a_very_low_confidence_person_is_not_shipped(self):
        result = evaluate(candidate(person_confidence=0.2))
        assert result.status == ProspectStatus.INSUFFICIENT_EVIDENCE


class TestUncertaintyIsPreserved:
    """An inferred address must never present as an observed one."""

    def test_an_inferred_address_scores_below_an_observed_one(self):
        observed = evaluate(candidate(email_acquisition="observed"))
        inferred = evaluate(candidate(email_acquisition="pattern_inferred"))
        assert inferred.contact_confidence < observed.contact_confidence
        assert inferred.confidence < observed.confidence

    def test_the_reasoning_says_an_inferred_address_was_not_seen(self):
        result = evaluate(candidate(email_acquisition="pattern_inferred"))
        detail = result.as_reasons()["criteria"]["contact.confidence"]["detail"]
        assert "inferred" in detail and "not seen" in detail

    def test_a_catch_all_domain_says_acceptance_proves_nothing(self):
        result = evaluate(candidate(email_status=EmailStatus.ACCEPT_ALL))
        detail = result.as_reasons()["criteria"]["contact.confidence"]["detail"]
        assert "proves nothing" in detail

    def test_an_inferred_address_on_a_catch_all_domain_is_too_weak_to_ship(self):
        """Neither the address nor the acceptance was observed."""
        result = evaluate(
            candidate(email_acquisition="pattern_inferred", email_status=EmailStatus.ACCEPT_ALL)
        )
        assert result.status == ProspectStatus.MISSING_CONTACT

    def test_a_stale_observation_loses_confidence_but_not_everything(self):
        fresh = evaluate(candidate(person_last_seen_at=now()))
        stale = evaluate(candidate(person_last_seen_at=now() - timedelta(days=900)))
        assert stale.identity_confidence < fresh.identity_confidence
        assert stale.identity_confidence > 0


class TestBuyerRelevance:
    def test_a_relevant_functional_head_beats_an_irrelevant_executive(self):
        """Seniority alone is the wrong ranking for most offers."""
        relevant_head = buyer_relevance(BuyerTier.TIER_3, "sales", ["sales", "marketing"])
        irrelevant_exec = buyer_relevance(BuyerTier.TIER_2, "legal", ["sales", "marketing"])
        assert relevant_head > irrelevant_exec

    def test_tier_1_is_barely_penalised_for_function_mismatch(self):
        """A founder runs the whole company, so function matters less."""
        founder = buyer_relevance(BuyerTier.TIER_1, "technology", ["sales"])
        head = buyer_relevance(BuyerTier.TIER_3, "technology", ["sales"])
        assert founder > head * 1.5

    def test_a_non_buyer_has_no_relevance(self):
        assert buyer_relevance(BuyerTier.NON_BUYER, "sales", ["sales"]) == 0.0

    def test_without_a_stated_preference_seniority_decides(self):
        assert buyer_relevance(BuyerTier.TIER_1, None, []) > buyer_relevance(
            BuyerTier.TIER_4, None, []
        )

    def test_relevance_moves_the_overall_confidence(self):
        relevant = evaluate(candidate(buyer_tier=BuyerTier.TIER_3, function="sales"))
        irrelevant = evaluate(candidate(buyer_tier=BuyerTier.TIER_3, function="legal"))
        assert relevant.confidence > irrelevant.confidence


class TestContactConfidence:
    @pytest.mark.parametrize(
        "status",
        [EmailStatus.INVALID_SYNTAX, EmailStatus.NO_MX, EmailStatus.DISPOSABLE,
         EmailStatus.UNDELIVERABLE, EmailStatus.NO_DOMAIN],
    )
    def test_unusable_statuses_score_zero(self, status):
        score, _ = contact_confidence(
            email_status=status, acquisition="observed", base_confidence=0.9
        )
        assert score == 0.0

    def test_no_contact_at_all_scores_zero(self):
        score, detail = contact_confidence(
            email_status=None, acquisition=None, base_confidence=0.0
        )
        assert score == 0.0 and "no contact path" in detail

    def test_a_direct_number_clears_the_minimum(self):
        score, _ = contact_confidence(
            email_status=None, acquisition=None, base_confidence=0.0,
            has_personal_phone=True,
        )
        assert score >= MIN_CONTACT_CONFIDENCE

    def test_a_switchboard_does_not_clear_the_minimum(self):
        score, _ = contact_confidence(
            email_status=None, acquisition=None, base_confidence=0.0,
            has_organization_phone=True,
        )
        assert 0 < score < MIN_CONTACT_CONFIDENCE


class TestSwitchboardIsNeverAPersonPhone:
    """A company number in a person's column is "call reception and ask for
    Anna" shipped as a direct line (D-095).

    Found live: Anna Ball, Client Services Director, carried
    +441179106050 -- byte-identical to her employer's switchboard. Structured
    person data (JSON-LD) prints the company number inside the person's block,
    and it was stored without comparison.
    """

    def test_the_company_number_is_rejected_for_a_person(self, db):
        from app.models.base import OrgStatus
        from app.models.organization import Organization
        from app.models.person import Person
        from app.workers.handlers.buyers import _store_contact_details
        from app.extraction.contact import ContactDetails, PhoneCandidate

        org = Organization(
            canonical_name="Village Design", normalized_name="village design",
            name_block_key="vill-desi-2", status=OrgStatus.QUALIFIED,
            country_code="GB",
        )
        db.add(org)
        db.flush()

        person = Person(
            organization_id=org.id, full_name="Anna Ball",
            normalized_name="anna ball", title_raw="Client Services Director",
            phone="+441179106050",
        )
        db.add(person)
        db.flush()

        details = ContactDetails()
        details.phones.append(
            PhoneCandidate(
                e164="+441179106050", display="0117 910 6050", country_code="GB",
                number_type="fixed_line", confidence=0.8, locator="footer",
            )
        )
        _store_contact_details(db, org, None, details)
        db.flush()
        db.refresh(person)

        assert org.phone == "+441179106050"
        assert person.phone is None, "the switchboard must not remain on the person"

    def test_a_genuine_direct_line_survives(self, db):
        from app.models.base import OrgStatus
        from app.models.organization import Organization
        from app.models.person import Person
        from app.workers.handlers.buyers import _store_contact_details
        from app.extraction.contact import ContactDetails, PhoneCandidate

        org = Organization(
            canonical_name="Village Design Two", normalized_name="village design two",
            name_block_key="vill-desi-3", status=OrgStatus.QUALIFIED,
            country_code="GB",
        )
        db.add(org)
        db.flush()

        person = Person(
            organization_id=org.id, full_name="Bea Cole",
            normalized_name="bea cole", title_raw="Founder",
            phone="+441179106099",
        )
        db.add(person)
        db.flush()

        details = ContactDetails()
        details.phones.append(
            PhoneCandidate(
                e164="+441179106050", display="0117 910 6050", country_code="GB",
                number_type="fixed_line", confidence=0.8, locator="footer",
            )
        )
        _store_contact_details(db, org, None, details)
        db.flush()
        db.refresh(person)

        assert person.phone == "+441179106099", "a distinct number is a real direct line"
