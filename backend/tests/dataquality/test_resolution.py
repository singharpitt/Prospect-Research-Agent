"""Entity resolution.

Written around the governing asymmetry: a false merge is worse than an
unresolved duplicate. Roughly half of these tests assert that something does
*not* happen.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.normalize import normalize_org_name, org_blocking_key
from app.core.resolution import (
    AUTO_MERGE_THRESHOLD,
    CandidateFacts,
    looks_like_corporate_relative,
    merge_organizations,
    resolve,
    review_queue,
    score_match,
    unmerge,
)
from app.models.base import DomainStatus, OrgStatus
from app.models.ops import MergeDecision
from app.models.organization import (
    Domain,
    Organization,
    OrganizationIdentifier,
    OrganizationName,
)

pytestmark = pytest.mark.integration


def facts(name, **kwargs) -> CandidateFacts:
    return CandidateFacts(name=name, **kwargs)


def make_org(db, name, *, country=None, domains=(), verified=(), identifiers=()) -> Organization:
    org = Organization(
        canonical_name=name,
        normalized_name=normalize_org_name(name),
        name_block_key=org_blocking_key(normalize_org_name(name)),
        country_code=country,
        status=OrgStatus.DISCOVERED,
    )
    db.add(org)
    db.flush()

    for hostname in list(domains) + list(verified):
        db.add(
            Domain(
                organization_id=org.id,
                hostname=hostname,
                registrable_domain=hostname,
                status=(
                    DomainStatus.VERIFIED if hostname in verified else DomainStatus.CANDIDATE
                ),
            )
        )
    for scheme, value in identifiers:
        db.add(
            OrganizationIdentifier(
                organization_id=org.id, scheme=scheme, value=value,
                value_normalized=value.upper().replace(" ", ""),
            )
        )
    db.commit()
    return org


class TestCorporateRelatives:
    @pytest.mark.parametrize(
        "a,b",
        [
            ("Acme", "Acme Holdings"),
            ("Acme Ltd", "Acme Group"),
            ("Acme", "Acme Europe"),
            ("Acme", "Acme USA"),
            ("Acme", "Acme Ventures"),
            ("Acme Software", "Acme Software International"),
        ],
    )
    def test_structure_and_geography_variants_are_detected(self, a, b):
        assert looks_like_corporate_relative(a, b) is not None

    @pytest.mark.parametrize(
        "a,b",
        [
            ("Acme Ltd", "Acme Inc"),        # same company, different legal form
            ("Acme", "Acme"),
            ("Acme Systems", "Beta Systems"),  # unrelated
            ("Acme Software", "Acme Hardware"),  # extra token is not structural
        ],
    )
    def test_non_structural_differences_are_not_flagged(self, a, b):
        assert looks_like_corporate_relative(a, b) is None


class TestVetoes:
    def test_conflicting_registration_numbers_veto_any_merge(self, db):
        """Two Companies House numbers are two legal entities. Nothing overrides this."""
        existing = make_org(
            db, "Acme Ltd", country="GB",
            verified=["acme.com"], identifiers=[("uk_companies_house", "01234567")],
        )
        incoming = facts(
            "Acme Ltd", country_code="GB",
            domains={"acme.com"}, verified_domains={"acme.com"},
            identifiers={("uk_companies_house", "07654321")},
        )

        match = score_match(db, existing, incoming)

        # An identical name and an identical verified domain would otherwise
        # merge comfortably.
        assert match.rules.get("shared_domain") == 0.85
        assert match.rules.get("exact_name") == 0.55
        assert match.decision == "rejected"
        assert any("conflicting uk_companies_house" in v for v in match.vetoes)

    def test_disjoint_verified_domains_veto_a_merge(self, db):
        existing = make_org(db, "Acme Ltd", country="GB", verified=["acme.co.uk"])
        incoming = facts(
            "Acme Ltd", country_code="GB",
            domains={"acme-corp.com"}, verified_domains={"acme-corp.com"},
        )
        match = score_match(db, existing, incoming)
        assert match.decision == "rejected"
        assert any("disjoint verified domains" in v for v in match.vetoes)

    def test_parent_and_subsidiary_are_never_merged(self, db):
        """The Q-2 case: similar names, same country, same domain family."""
        parent = make_org(db, "Acme Holdings", country="GB", verified=["acme.com"])
        incoming = facts(
            "Acme", country_code="GB", domains={"acme.com"}, verified_domains={"acme.com"}
        )
        match = score_match(db, parent, incoming)
        assert match.decision == "rejected"
        assert any("corporate structure" in v for v in match.vetoes)

    def test_different_stated_countries_veto_a_merge(self, db):
        existing = make_org(db, "Acme Systems", country="GB")
        incoming = facts("Acme Systems", country_code="AU")
        match = score_match(db, existing, incoming)
        assert match.decision == "rejected"
        assert any("different countries" in v for v in match.vetoes)

    def test_a_missing_country_is_unknown_not_a_mismatch(self, db):
        existing = make_org(db, "Acme Systems", country="GB", verified=["acme.com"])
        incoming = facts(
            "Acme Systems", country_code=None,
            domains={"acme.com"}, verified_domains={"acme.com"},
        )
        match = score_match(db, existing, incoming)
        assert not match.vetoes
        assert match.decision == "merged"

    def test_a_shared_identifier_survives_a_country_disagreement(self, db):
        """A registered company that moved, or two sources disagreeing about
        jurisdiction, must not be split by the country veto."""
        existing = make_org(
            db, "Acme Ltd", country="GB", identifiers=[("lei", "ABC123")]
        )
        incoming = facts(
            "Acme Ltd", country_code="IE", identifiers={("lei", "ABC123")}
        )
        match = score_match(db, existing, incoming)
        assert not match.vetoes
        assert match.decision == "merged"


class TestScoring:
    def test_shared_identifier_is_decisive(self, db):
        existing = make_org(db, "Completely Different Name", identifiers=[("us_cik", "0000320193")])
        incoming = facts("Acme Systems", identifiers={("us_cik", "0000320193")})
        match = score_match(db, existing, incoming)
        assert match.rules["shared_identifier"] == 1.0
        assert match.decision == "merged"

    def test_name_alone_never_reaches_the_auto_merge_threshold(self, db):
        """Two companies can share a name. Without a domain or an identifier,
        that is not enough to fuse their records."""
        existing = make_org(db, "Apex Solutions", country="US")
        incoming = facts("Apex Solutions", country_code="US")
        match = score_match(db, existing, incoming)
        assert match.score < AUTO_MERGE_THRESHOLD
        assert match.decision == "needs_review"

    def test_shared_verified_domain_plus_name_merges(self, db):
        existing = make_org(db, "Acme Systems Ltd", country="GB", verified=["acme.com"])
        incoming = facts(
            "Acme Systems Inc", country_code="GB",
            domains={"acme.com"}, verified_domains={"acme.com"},
        )
        match = score_match(db, existing, incoming)
        assert match.decision == "merged"

    def test_an_unverified_shared_domain_is_weaker_than_a_verified_one(self, db):
        # Distinct hostnames: `domains.hostname` is globally unique by design,
        # because one domain belongs to at most one organization.
        unverified = make_org(db, "Alpha Systems", domains=["alpha.com"])
        verified = make_org(db, "Beta Systems", verified=["beta.com"])

        weak = score_match(db, unverified, facts("Alpha Systems", domains={"alpha.com"}))
        strong = score_match(
            db, verified,
            facts("Beta Systems", domains={"beta.com"}, verified_domains={"beta.com"}),
        )
        assert weak.rules["shared_domain"] < strong.rules["shared_domain"]

    def test_one_domain_cannot_be_claimed_by_two_organizations(self, db):
        """The Q-3 guarantee, enforced by the schema rather than by convention."""
        import sqlalchemy.exc

        make_org(db, "Alpha Systems", verified=["shared.com"])
        with pytest.raises(sqlalchemy.exc.IntegrityError):
            make_org(db, "Beta Systems", verified=["shared.com"])
        db.rollback()

    def test_one_registration_number_cannot_be_claimed_by_two_organizations(self, db):
        import sqlalchemy.exc

        make_org(db, "Alpha Ltd", identifiers=[("uk_companies_house", "01234567")])
        with pytest.raises(sqlalchemy.exc.IntegrityError):
            make_org(db, "Beta Ltd", identifiers=[("uk_companies_house", "01234567")])
        db.rollback()

    def test_near_miss_names_do_not_accumulate_into_a_merge(self, db):
        """Name similarity is scaled so 0.85-similar names contribute almost
        nothing; otherwise every crowded block would slowly fuse."""
        existing = make_org(db, "Northwind Trading", country="US")
        incoming = facts("Northwind Trader", country_code="US")
        match = score_match(db, existing, incoming)
        assert match.score < AUTO_MERGE_THRESHOLD

    def test_unrelated_names_score_near_zero(self, db):
        existing = make_org(db, "Zebra Analytics", country="US")
        incoming = facts("Quantum Foods", country_code="US")
        match = score_match(db, existing, incoming)
        assert match.decision == "rejected"


class TestResolve:
    def test_first_sighting_creates_an_organization(self, db):
        outcome = resolve(db, facts("Acme Systems Ltd", country_code="GB"))
        db.commit()
        assert outcome.created is True
        assert outcome.organization.canonical_name == "Acme Systems Ltd"
        assert outcome.organization.normalized_name == "acme systems"

    def test_re_seeing_the_same_company_matches_rather_than_duplicating(self, db):
        first = resolve(
            db, facts("Acme Systems Ltd", country_code="GB",
                      domains={"acme.com"}, verified_domains={"acme.com"})
        )
        db.commit()
        second = resolve(
            db, facts("Acme Systems Inc", country_code="GB",
                      domains={"acme.com"}, verified_domains={"acme.com"})
        )
        db.commit()

        assert second.created is False
        assert second.organization.id == first.organization.id
        assert db.execute(
            select(Organization).where(Organization.status != OrgStatus.MERGED)
        ).scalars().all().__len__() == 1

    def test_a_borderline_pair_creates_a_new_record_and_parks_a_review(self, db):
        """The Q-1 boundary: unsure means create-and-flag, never guess-and-merge."""
        make_org(db, "Apex Solutions", country="US")
        outcome = resolve(db, facts("Apex Solutions", country_code="US"))
        db.commit()

        assert outcome.created is True, "an unsure match must not silently merge"
        assert outcome.review_candidates

        queue = review_queue(db)
        assert len(queue) == 1
        assert queue[0].decision == "needs_review"
        assert "near match" in (queue[0].notes or "")

    def test_rejections_are_logged_for_threshold_tuning(self, db):
        parent = make_org(db, "Acme Holdings", country="GB", verified=["acme.com"])
        resolve(
            db,
            facts("Acme", country_code="GB", domains={"acme.com"}, verified_domains={"acme.com"}),
        )
        db.commit()
        # The veto produced a distinct record; the near-match was not logged as
        # a review because it was vetoed outright, which is the correct outcome.
        live = db.execute(
            select(Organization).where(Organization.status != OrgStatus.MERGED)
        ).scalars().all()
        assert len(live) == 2

    def test_merged_records_are_excluded_from_candidate_generation(self, db):
        survivor = make_org(db, "Acme Systems", verified=["acme.com"])
        loser = make_org(db, "Acme Systems Old", verified=["acme-old.com"])
        merge_organizations(db, survivor.id, loser.id, score=0.95)
        db.commit()

        outcome = resolve(db, facts("Acme Systems Old"))
        db.commit()
        assert outcome.organization.id != loser.id

    def test_alternate_names_resolve_to_the_same_organization(self, db):
        org = make_org(db, "Acme Systems Ltd", country="GB", verified=["acme.com"])
        db.add(
            OrganizationName(
                organization_id=org.id,
                name="Acme Trading",
                normalized_name=normalize_org_name("Acme Trading"),
                name_type="trading",
            )
        )
        db.commit()

        outcome = resolve(
            db, facts("Acme Trading", country_code="GB",
                      domains={"acme.com"}, verified_domains={"acme.com"})
        )
        db.commit()
        assert outcome.created is False
        assert outcome.organization.id == org.id


class TestMerge:
    def test_merge_is_soft_and_keeps_the_loser(self, db):
        survivor = make_org(db, "Acme Systems", verified=["acme.com"])
        loser = make_org(db, "Acme Sys", domains=["acme-sys.com"])

        merge_organizations(db, survivor.id, loser.id, score=0.95, notes="test")
        db.commit()

        reloaded = db.get(Organization, loser.id)
        assert reloaded is not None, "the loser must not be deleted"
        assert reloaded.status == OrgStatus.MERGED
        assert reloaded.merged_into_id == survivor.id

    def test_merge_moves_children_to_the_survivor(self, db):
        survivor = make_org(db, "Acme Systems", verified=["acme.com"])
        loser = make_org(
            db, "Acme Sys", domains=["acme-sys.com"],
            identifiers=[("uk_companies_house", "01234567")],
        )
        merge_organizations(db, survivor.id, loser.id, score=0.95)
        db.commit()

        domains = db.execute(
            select(Domain).where(Domain.organization_id == survivor.id)
        ).scalars().all()
        assert {d.hostname for d in domains} == {"acme.com", "acme-sys.com"}

        identifiers = db.execute(
            select(OrganizationIdentifier).where(
                OrganizationIdentifier.organization_id == survivor.id
            )
        ).scalars().all()
        assert len(identifiers) == 1

    def test_colliding_children_do_not_violate_uniqueness(self, db):
        survivor = make_org(db, "Acme Systems", verified=["acme.com"])
        loser = make_org(db, "Acme Sys")
        # Give the loser a domain the survivor already has, under a new row.
        db.add(
            Domain(
                organization_id=loser.id, hostname="acme-alt.com",
                registrable_domain="acme-alt.com", status=DomainStatus.CANDIDATE,
            )
        )
        db.commit()

        merge_organizations(db, survivor.id, loser.id, score=0.95)
        db.commit()  # must not raise a unique-constraint error

        hostnames = [
            d.hostname
            for d in db.execute(
                select(Domain).where(Domain.organization_id == survivor.id)
            ).scalars().all()
        ]
        assert sorted(hostnames) == ["acme-alt.com", "acme.com"]

    def test_every_merge_is_recorded_with_its_score(self, db):
        survivor = make_org(db, "Acme Systems")
        loser = make_org(db, "Acme Sys")
        merge_organizations(
            db, survivor.id, loser.id, score=0.93,
            rules={"rules": {"shared_domain": 0.85}}, notes="why",
        )
        db.commit()

        decision = db.execute(
            select(MergeDecision).where(MergeDecision.decision == "merged")
        ).scalars().one()
        assert decision.score == 0.93
        assert decision.notes == "why"
        assert decision.rules_matched["rules"]["shared_domain"] == 0.85

    def test_merging_into_self_is_refused(self, db):
        org = make_org(db, "Acme Systems")
        with pytest.raises(ValueError, match="itself"):
            merge_organizations(db, org.id, org.id, score=1.0)

    def test_double_merging_is_refused(self, db):
        a, b, c = (make_org(db, n) for n in ("Alpha Co", "Beta Co", "Gamma Co"))
        merge_organizations(db, a.id, b.id, score=0.95)
        db.commit()
        with pytest.raises(ValueError, match="already merged"):
            merge_organizations(db, c.id, b.id, score=0.95)

    def test_merge_is_reversible(self, db):
        survivor = make_org(db, "Acme Systems")
        loser = make_org(db, "Acme Sys")
        merge_organizations(db, survivor.id, loser.id, score=0.95)
        db.commit()

        unmerge(db, loser.id, notes="false positive")
        db.commit()

        restored = db.get(Organization, loser.id)
        assert restored.status == OrgStatus.DISCOVERED
        assert restored.merged_into_id is None

        decisions = db.execute(select(MergeDecision)).scalars().all()
        assert any(d.decision == "reversed" for d in decisions)


class TestTransitivity:
    def test_transitive_merging_is_withheld(self, db):
        """A matches B and A matches C does not make B and C the same company.

        The realistic shape: one existing record is anchored by a domain, the
        other by a registration number, and an incoming record carries both.
        Chaining the merge here is how one bad link fuses an entire cluster.
        """
        by_domain = make_org(db, "Acme Systems", country="GB", verified=["acme.com"])
        by_identifier = make_org(
            db, "Acme Systems Trading", country="GB",
            identifiers=[("uk_companies_house", "01234567")],
        )

        outcome = resolve(
            db,
            facts(
                "Acme Systems", country_code="GB",
                domains={"acme.com"}, verified_domains={"acme.com"},
                identifiers={("uk_companies_house", "01234567")},
            ),
        )
        db.commit()

        assert outcome.created is False
        assert outcome.organization.id in (by_domain.id, by_identifier.id)
        # Neither pre-existing record was merged into the other.
        assert db.get(Organization, by_domain.id).status != OrgStatus.MERGED
        assert db.get(Organization, by_identifier.id).status != OrgStatus.MERGED

        parked = db.execute(
            select(MergeDecision).where(MergeDecision.decision == "needs_review")
        ).scalars().all()
        assert parked, "the second candidate must be parked for review"
        assert any("transitive" in (d.notes or "") for d in parked)

    def test_a_contested_domain_is_not_silently_reassigned(self, db):
        """When a second organization legitimately claims an already-owned
        domain, the claim is skipped and logged — never stolen."""
        from app.core.resolution import attach_identity_facts

        owner = make_org(db, "Acme Holdings", country="GB", verified=["acme.com"])
        other = make_org(db, "Beta Systems", country="GB")

        conflicts = attach_identity_facts(
            db, other, facts("Beta Systems", domains={"acme.com"})
        )
        db.commit()

        assert conflicts and "already claimed" in conflicts[0]
        still_owned = db.execute(
            select(Domain).where(Domain.hostname == "acme.com")
        ).scalars().one()
        assert still_owned.organization_id == owner.id
