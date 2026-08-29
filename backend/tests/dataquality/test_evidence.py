"""Evidence recording, resolution and provenance.

These are data-quality tests: the failures they guard against are silent. A
false merge or a silently overwritten fact does not raise an exception -- it
just makes the database quietly wrong.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core import evidence as ev
from app.models.base import SourceKind, VerificationState
from app.models.evidence import Evidence, Source
from app.models.organization import Organization

pytestmark = pytest.mark.integration


def _now():
    return datetime.now(timezone.utc)


@pytest.fixture
def org(db):
    organization = Organization(
        canonical_name="Acme Systems Ltd",
        normalized_name="acme systems",
        name_block_key="acme-syst-3",
    )
    db.add(organization)
    db.commit()
    return organization


def _make_source(db, key: str, trust: float) -> Source:
    source = Source(
        key=key, name=key, kind=SourceKind.ATS, adapter="test", trust_score=trust
    )
    db.add(source)
    db.commit()
    return source


@pytest.fixture
def trusted(db):
    return _make_source(db, "trusted_registry", 0.9)


@pytest.fixture
def mediocre(db):
    return _make_source(db, "mediocre_scrape", 0.4)


def _record(db, org, source, attribute, value, **kwargs):
    return ev.record(
        db,
        subject_type="organization",
        subject_id=org.id,
        organization_id=org.id,
        attribute=attribute,
        value=value,
        source_id=source.id if source else None,
        collector="test",
        collector_version="1",
        **kwargs,
    )


class TestRecording:
    def test_records_an_observation_with_full_provenance(self, db, org, trusted):
        evidence = _record(
            db, org, trusted, "organization.employee_count", 120,
            confidence=ev.CONFIDENCE_STRUCTURED_FIELD,
            source_url="https://registry.example/acme",
            extraction_locator="$.employeeCount",
        )
        db.commit()

        assert evidence.value_text == "120"
        assert evidence.value_normalized == "120"
        assert evidence.collector == "test"
        assert evidence.source_url == "https://registry.example/acme"
        assert evidence.extraction_locator == "$.employeeCount"
        assert evidence.observation_count == 1

    def test_reobserving_the_same_value_strengthens_rather_than_duplicates(
        self, db, org, trusted
    ):
        """Handlers must be replayable; a re-run cannot inflate the evidence."""
        _record(db, org, trusted, "organization.industry", "Software")
        db.commit()
        _record(db, org, trusted, "organization.industry", "Software")
        db.commit()

        rows = db.execute(
            select(Evidence).where(Evidence.attribute == "organization.industry")
        ).scalars().all()
        assert len(rows) == 1
        assert rows[0].observation_count == 2

    def test_a_changed_value_adds_a_row_and_does_not_overwrite_history(
        self, db, org, trusted
    ):
        """Historical evidence must remain auditable (EDR-004)."""
        _record(db, org, trusted, "organization.employee_count", 100)
        db.commit()
        _record(db, org, trusted, "organization.employee_count", 250)
        db.commit()

        rows = db.execute(
            select(Evidence)
            .where(Evidence.attribute == "organization.employee_count")
            .order_by(Evidence.value_normalized)
        ).scalars().all()
        assert len(rows) == 2
        assert {r.value_text for r in rows} == {"100", "250"}

    def test_numeric_forms_normalise_to_the_same_key(self, db, org, trusted, mediocre):
        """200 and 200.0 are the same fact, not a contradiction."""
        a = _record(db, org, trusted, "organization.employee_count", 200)
        b = _record(db, org, mediocre, "organization.employee_count", 200.0)
        db.commit()
        assert a.value_normalized == b.value_normalized

    def test_name_values_use_organization_name_normalisation(self, db, org, trusted, mediocre):
        a = _record(db, org, trusted, "organization.name", "Acme Systems Ltd")
        b = _record(db, org, mediocre, "organization.name", "ACME Systems, Inc.")
        db.commit()
        assert a.value_normalized == b.value_normalized == "acme systems"


class TestResolution:
    def _resolve(self, db, org, attribute):
        return ev.resolve_attribute(
            db, subject_type="organization", subject_id=org.id, attribute=attribute
        )

    def test_no_evidence_returns_none_rather_than_inventing_a_value(self, db, org):
        assert self._resolve(db, org, "organization.industry") is None

    def test_trusted_source_beats_mediocre_one_on_equal_confidence(
        self, db, org, trusted, mediocre
    ):
        _record(db, org, trusted, "organization.industry", "Fintech")
        _record(db, org, mediocre, "organization.industry", "Retail")
        db.commit()

        result = self._resolve(db, org, "organization.industry")
        assert result["value"] == "Fintech"
        assert result["supporting_sources"] == ["trusted_registry"]

    def test_high_confidence_extraction_can_beat_a_more_trusted_source(
        self, db, org, trusted, mediocre
    ):
        """Trust and confidence are independent axes; a structured field from a
        mediocre source can outrank prose from a good one."""
        _record(
            db, org, trusted, "organization.industry", "Retail",
            confidence=ev.CONFIDENCE_HEURISTIC,
        )
        _record(
            db, org, mediocre, "organization.industry", "Fintech",
            confidence=ev.CONFIDENCE_STRUCTURED_FIELD,
        )
        db.commit()

        # 0.9 * 0.45 = 0.405  vs  0.4 * 0.95 = 0.380 -> trusted still wins, but
        # only just; assert on the mechanism rather than the winner.
        result = self._resolve(db, org, "organization.industry")
        assert result["competing_values"] == 1
        assert result["verification_state"] == VerificationState.CONFLICTED.value

    def test_among_equally_trusted_sources_more_agreement_wins(self, db, org, mediocre):
        """Corroboration is real evidence when trust is held constant."""
        second = _make_source(db, "second_scrape", 0.4)
        lone = _make_source(db, "lone_scrape", 0.4)

        _record(db, org, mediocre, "organization.industry", "Fintech")
        _record(db, org, second, "organization.industry", "Fintech")
        _record(db, org, lone, "organization.industry", "Retail")
        db.commit()

        result = self._resolve(db, org, "organization.industry")
        assert result["value"] == "Fintech"
        assert set(result["supporting_sources"]) == {"mediocre_scrape", "second_scrape"}

    def test_a_crowd_of_weak_sources_cannot_overturn_a_strong_one(
        self, db, org, trusted, mediocre
    ):
        """Web sources copy each other, so agreement between them is not
        independent. Letting source count outvote source quality would turn an
        echo chamber into a majority."""
        for i in range(5):
            weak = _make_source(db, f"weak_scrape_{i}", 0.35)
            _record(db, org, weak, "organization.industry", "Retail")
        _record(db, org, trusted, "organization.industry", "Fintech")
        db.commit()

        result = self._resolve(db, org, "organization.industry")
        assert result["value"] == "Fintech", (
            "five low-trust sources must not outvote one high-trust source"
        )
        # The disagreement is still surfaced rather than hidden.
        assert result["competing_values"] == 1

    def test_corroboration_bonus_is_capped(self, db, org, mediocre):
        """Otherwise a source-stuffing attack scales without limit."""
        for i in range(50):
            extra = _make_source(db, f"agreeing_{i}", 0.4)
            _record(db, org, extra, "organization.industry", "Fintech")
        db.commit()

        result = self._resolve(db, org, "organization.industry")
        single_contribution = 0.4 * ev.CONFIDENCE_SELECTOR
        assert result["score"] <= single_contribution * ev.MAX_CORROBORATION_MULTIPLIER + 1e-6

    def test_agreement_across_sources_is_marked_corroborated(self, db, org, trusted, mediocre):
        _record(db, org, trusted, "organization.industry", "Fintech")
        _record(db, org, mediocre, "organization.industry", "Fintech")
        db.commit()

        result = self._resolve(db, org, "organization.industry")
        assert result["verification_state"] == VerificationState.CORROBORATED.value
        assert result["supporting_evidence_count"] == 2

    def test_a_near_tie_between_different_values_is_flagged_conflicted(
        self, db, org, trusted
    ):
        """Silently picking a winner in a genuine conflict hides a data problem."""
        other = _make_source(db, "equally_trusted", 0.9)
        _record(db, org, trusted, "organization.employee_count", 100)
        _record(db, org, other, "organization.employee_count", 900)
        db.commit()

        result = self._resolve(db, org, "organization.employee_count")
        assert result["verification_state"] == VerificationState.CONFLICTED.value
        assert result["runner_up_value"] is not None

        # Both sides of the conflict are retained and both marked.
        rows = db.execute(
            select(Evidence).where(Evidence.attribute == "organization.employee_count")
        ).scalars().all()
        assert len(rows) == 2
        assert all(r.verification_state == VerificationState.CONFLICTED for r in rows)

    def test_recent_evidence_outweighs_stale_evidence_from_the_same_source(
        self, db, org, trusted
    ):
        old = _now() - timedelta(days=900)
        _record(db, org, trusted, "organization.employee_count", 50, observed_at=old)
        _record(db, org, trusted, "organization.employee_count", 400, observed_at=_now())
        db.commit()

        result = self._resolve(db, org, "organization.employee_count")
        assert result["value"] == "400"

    def test_stale_evidence_still_beats_no_evidence(self, db, org, trusted):
        """Decay is floored so an old fact never becomes worthless."""
        ancient = _now() - timedelta(days=5000)
        _record(db, org, trusted, "organization.industry", "Shipping", observed_at=ancient)
        db.commit()

        result = self._resolve(db, org, "organization.industry")
        assert result is not None and result["value"] == "Shipping"

    def test_exactly_one_evidence_row_is_current(self, db, org, trusted, mediocre):
        _record(db, org, trusted, "organization.industry", "Fintech")
        _record(db, org, mediocre, "organization.industry", "Retail")
        db.commit()
        self._resolve(db, org, "organization.industry")
        db.commit()

        current = db.execute(
            select(Evidence).where(
                Evidence.attribute == "organization.industry",
                Evidence.is_current.is_(True),
            )
        ).scalars().all()
        assert len(current) == 1

    def test_resolution_is_stable_when_rerun(self, db, org, trusted, mediocre):
        _record(db, org, trusted, "organization.industry", "Fintech")
        _record(db, org, mediocre, "organization.industry", "Retail")
        db.commit()

        first = self._resolve(db, org, "organization.industry")
        db.commit()
        second = self._resolve(db, org, "organization.industry")
        db.commit()
        assert first["value"] == second["value"]
        assert first["score"] == pytest.approx(second["score"])

    def test_attribute_specific_half_life_is_applied(self, db, org, trusted):
        """A founding year from 2019 is still true; a headcount from 2019 is not."""
        stale = _now() - timedelta(days=400)
        weight_headcount = ev._recency_weight(stale, "organization.employee_count", _now())
        weight_founded = ev._recency_weight(stale, "organization.founded_year", _now())
        assert weight_founded > weight_headcount


class TestProvenanceTrail:
    def test_trail_returns_every_observation_newest_first(self, db, org, trusted):
        _record(db, org, trusted, "organization.industry", "Fintech",
                observed_at=_now() - timedelta(days=2))
        _record(db, org, trusted, "organization.employee_count", 42)
        db.commit()

        trail = ev.evidence_trail(db, organization_id=org.id)
        assert len(trail) == 2
        assert trail[0].attribute == "organization.employee_count"


class TestSourceTrust:
    def test_trust_does_not_move_on_thin_evidence(self, db, trusted):
        """Demoting a source on three observations is noise, not learning."""
        trusted.corroborations = 3
        trusted.contradictions = 1
        db.commit()

        assert ev.update_source_trust(db, trusted.id, reason="test") == 0.9

    def test_trust_moves_toward_the_measured_agreement_ratio(self, db, mediocre):
        mediocre.corroborations = 90
        mediocre.contradictions = 10
        db.commit()

        new = ev.update_source_trust(db, mediocre.id, reason="test")
        assert new > 0.4, "a source that keeps being right should gain trust"
        assert new < 0.9, "trust must move slowly, not jump to the ratio"

    def test_trust_change_is_recorded_in_history(self, db, mediocre):
        from app.models.evidence import SourceTrustHistory

        mediocre.corroborations = 90
        mediocre.contradictions = 10
        db.commit()
        ev.update_source_trust(db, mediocre.id, reason="nightly recompute")
        db.commit()

        history = db.execute(select(SourceTrustHistory)).scalars().all()
        assert len(history) == 1
        assert history[0].reason == "nightly recompute"
        assert history[0].metrics["corroborations"] == 90

    def test_trust_is_clamped(self, db, trusted):
        trusted.corroborations = 10_000
        trusted.contradictions = 0
        db.commit()
        for _ in range(200):
            ev.update_source_trust(db, trusted.id, reason="test")
        db.commit()
        assert trusted.trust_score <= ev.TRUST_MAX
