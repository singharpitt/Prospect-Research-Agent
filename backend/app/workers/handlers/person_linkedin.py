"""``person.find_linkedin`` -- find a buyer's LinkedIn profile URL via search.

This is the opt-in half of LinkedIn handling. The site-scraping path already
reads a ``/in/`` URL off a company's own pages when it is there; this handler
covers the case where it is not, by searching the web for the person and
reading the profile URL out of the results. It never fetches LinkedIn.

It is gated three ways so it is a strict no-op by default: the feature flag
``linkedin_search_enabled`` must be on, a real search backend must be
configured, and the person must not already have a URL. A URL found here is
recorded at heuristic confidence (found, not verified): we matched a public
URL to the name, we did not read the profile.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.core import company_search
from app.core import evidence as ev
from app.core.linkedin_finder import best_linkedin_url, build_person_query
from app.core.search import NullSearchBackend, SearchError, get_search_backend
from app.logging_setup import get_logger
from app.models.ops import Job
from app.models.organization import Organization
from app.models.person import Person
from app.workers.registry import handler

log = get_logger(__name__)

COLLECTOR = "linkedin.search"
COLLECTOR_VERSION = "1"


@handler("person.find_linkedin")
def find_linkedin(session: Session, job: Job) -> dict[str, Any]:
    person_id = job.payload.get("person_id")
    if not person_id:
        raise ValueError("person.find_linkedin requires a person_id")

    person = session.get(Person, uuid.UUID(str(person_id)))
    if person is None:
        return {"skipped": "person not found"}
    if person.linkedin_url:
        return {"skipped": "already has a linkedin_url"}

    settings = get_settings()
    if not settings.linkedin_search_enabled:
        return {"skipped": "linkedin_search disabled"}

    backend = get_search_backend(settings)
    if isinstance(backend, NullSearchBackend):
        return {"skipped": "no search backend configured"}

    org = session.get(Organization, person.organization_id)
    query = build_person_query(person.full_name, org.canonical_name if org else None)
    try:
        results, _ = company_search.ask(session, backend, settings, query, "")
    except SearchError as exc:
        return {"skipped": str(exc)}

    url, score = best_linkedin_url(person.full_name, results)
    if not url:
        log.info(
            "linkedin.search_no_match",
            person=str(person.id), best_score=round(score, 2),
        )
        return {"found": False, "best_score": round(score, 2)}

    person.linkedin_url = url
    ev.record(
        session,
        subject_type="person",
        subject_id=person.id,
        attribute="person.linkedin_url",
        value=url,
        source_id=None,
        collector=COLLECTOR,
        collector_version=COLLECTOR_VERSION,
        organization_id=person.organization_id,
        # Found, not verified: we matched a public URL to the name but never
        # opened the profile behind it.
        confidence=ev.CONFIDENCE_HEURISTIC,
        source_url=url,
        context_snippet=f"search match score {score:.2f}",
    )
    session.flush()

    log.info("linkedin.search_found", person=str(person.id), score=round(score, 2))
    return {"found": True, "url": url, "score": round(score, 2)}
