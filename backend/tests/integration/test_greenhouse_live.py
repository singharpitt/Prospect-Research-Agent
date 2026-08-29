"""Live Greenhouse adapter test.

Marked ``network``. Runs the real adapter against the real API and asserts the
shape the pipeline depends on. Its purpose is to catch the failure mode unit
tests structurally cannot: the upstream API changing under us.

Run explicitly:  pytest -m network
"""

from __future__ import annotations

import pytest

from app.models.base import SourceKind
from app.models.evidence import RawDocument, Source
from app.sources import get_adapter

pytestmark = [pytest.mark.integration, pytest.mark.network]


@pytest.fixture
def greenhouse_source(db):
    source = Source(
        key="greenhouse_live",
        name="Greenhouse (live test)",
        kind=SourceKind.ATS,
        adapter="ats.greenhouse",
        base_url="https://boards-api.greenhouse.io",
        trust_score=0.8,
        config={"board_tokens": ["figma"]},
    )
    db.add(source)
    db.commit()
    return source


def test_adapter_yields_a_usable_candidate_from_the_live_api(db, greenhouse_source):
    adapter = get_adapter(db, greenhouse_source)
    candidates = list(adapter.discover())
    db.commit()

    assert len(candidates) == 1, f"errors: {adapter.result.errors}"
    candidate = candidates[0]

    # Identity
    assert candidate.name.lower() == "figma"
    assert candidate.external_id == "figma"

    # The whole reason ATS-first discovery works: a resolvable domain.
    assert candidate.domain_hints, "no domain could be inferred from postings"
    best = candidate.domain_hints[0]
    assert best.registrable == "figma.com", f"got {best.registrable}"
    assert best.weight > 0.5

    # Geography, without guessing. A company hiring across several countries
    # has no single headquarters the postings can prove, so country_code is
    # deliberately left unset; what *is* recorded is where it demonstrably
    # operates, which is the question a global ICP actually asks.
    assert candidate.locations
    operating = [
        a for a in candidate.attributes
        if a.attribute == "organization.operating_countries"
    ]
    assert operating, "office locations must yield operating countries"
    countries = operating[0].value_json["countries"]
    assert countries, "at least one country must be resolved from office labels"
    assert all(len(c) == 2 and c.isupper() for c in countries), countries

    # A live buying signal, not a static fact.
    hiring = [s for s in candidate.signals if s.signal_type == "hiring"]
    assert hiring, "an actively hiring company must produce a hiring signal"
    assert 0 < hiring[0].strength <= 1.0
    assert hiring[0].decays_at is not None, "signals must expire"

    # Provenance: the bytes the extractor read are recoverable.
    assert candidate.raw_document_id is not None
    document = db.get(RawDocument, candidate.raw_document_id)
    assert document.byte_size > 0

    from app.core.evidence_store import read_document

    assert b"figma" in read_document(document).lower()


def test_rerunning_the_adapter_does_not_duplicate_stored_documents(db, greenhouse_source):
    """Content-hash dedup is what keeps a monthly refresh cheap."""
    from sqlalchemy import func, select

    list(get_adapter(db, greenhouse_source).discover())
    db.commit()
    first = db.execute(select(func.count(RawDocument.id))).scalar_one()

    list(get_adapter(db, greenhouse_source).discover())
    db.commit()
    second = db.execute(select(func.count(RawDocument.id))).scalar_one()

    # Greenhouse may legitimately change between the two calls; what must not
    # happen is unbounded growth from identical content.
    assert second - first <= 1


def test_an_unknown_board_token_fails_softly(db, greenhouse_source):
    """One dead board must not abort a batch of thousands."""
    greenhouse_source.config = {
        "board_tokens": ["figma", "definitely-not-a-real-board-xyzzy-9987"]
    }
    db.commit()

    adapter = get_adapter(db, greenhouse_source)
    candidates = list(adapter.discover())
    db.commit()

    assert len(candidates) == 1
    assert adapter.result.errors, "the failure should be reported, not silent"
