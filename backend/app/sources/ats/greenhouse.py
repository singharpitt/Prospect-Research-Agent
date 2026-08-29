"""Greenhouse job-board adapter -- the platform's primary discovery source.

Why an ATS board rather than a company registry (D-005): a registry gives a
legal name, a registration number and a postal address, but almost never a
website -- and this platform only outputs domain-resolvable organizations. A
Greenhouse board gives, free and in two requests:

* the company name, as the company writes it;
* office locations, which yield the country without guessing;
* the departments being hired into, which say what the company is investing in;
* posting timestamps, which are a live buying signal rather than a static fact;
* and, in the posting body, links to the company's **own domain** -- its
  privacy notice, legal pages and product pages.

That last point is what makes ATS-first discovery work at all, and it was
verified against the live API rather than assumed.

API shape (verified 2026-08-29, no authentication required):
    GET /v1/boards/{token}            -> {"name": str, "content": str}
    GET /v1/boards/{token}/jobs?content=true
                                      -> {"jobs": [...], "meta": {"total": int}}
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

from app.acquisition.http import FetchError, fetch
from app.core import evidence as ev
from app.core.domain_inference import infer_domains
from app.core.evidence_store import store_synthetic_document
from app.core.geography import country_from_location
from app.core.normalize import normalize_country_code
from app.logging_setup import get_logger
from app.models.base import SourceKind
from app.sources.base import (
    AttributeObservation,
    OrgCandidate,
    SignalObservation,
    SourceAdapter,
    register_adapter,
)

log = get_logger(__name__)

API_BASE = "https://boards-api.greenhouse.io/v1/boards"

# A posting older than this is not a hiring signal any more.
SIGNAL_FRESHNESS = timedelta(days=90)
SIGNAL_DECAY = timedelta(days=120)

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(raw: str | None) -> str:
    """Plain text from a posting body. Never raises on malformed markup."""
    if not raw:
        return ""
    text = html.unescape(raw)
    text = _TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


# Location parsing is shared across sources, so it lives in app.core.geography.
_country_from_location = country_from_location


def _parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


@register_adapter
class GreenhouseAdapter(SourceAdapter):
    key = "ats.greenhouse"
    kind = SourceKind.ATS
    version = "1"

    #: Board tokens come from ``sources.config``. Automatic token discovery
    #: (Common Crawl, certificate logs) is a later slice; seeding by
    #: configuration keeps this adapter useful and testable on its own.
    @property
    def board_tokens(self) -> list[str]:
        tokens = self.config.get("board_tokens") or []
        # Tokens end up in a URL path, so accept only the character class
        # Greenhouse actually uses. This is the injection boundary.
        return [
            t for t in (str(x).strip() for x in tokens)
            if t and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", t)
        ]

    @property
    def max_response_bytes(self) -> int:
        """Response cap for this source's structured API.

        Larger than the default web-page cap on purpose: a board with hundreds
        of postings legitimately returns tens of megabytes of JSON, and the
        default 5 MB silently dropped whole companies (observed live: the
        Databricks board failed outright). A known JSON API is a different risk
        profile from an arbitrary web page, so it gets its own limit rather
        than raising the global one.
        """
        return int(self.config.get("max_response_bytes") or 32 * 1024 * 1024)

    def discover(self) -> Iterator[OrgCandidate]:
        tokens = self.board_tokens
        log.info("greenhouse.discover_start", board_count=len(tokens))

        for token in tokens:
            try:
                candidate = self._discover_board(token)
            except FetchError as exc:
                self.result.fetch_failures += 1
                self.result.errors.append(f"{token}: {exc}")
                log.info("greenhouse.board_failed", token=token, error=str(exc)[:200])
                continue
            except Exception as exc:  # noqa: BLE001 - one bad board must not
                # abort the whole run; the rest of the batch is still valuable.
                self.result.errors.append(f"{token}: unexpected {type(exc).__name__}")
                log.warning(
                    "greenhouse.board_error", token=token,
                    error=type(exc).__name__, detail=str(exc)[:200],
                )
                continue

            if candidate is not None:
                self.result.candidates_yielded += 1
                yield candidate

    def _discover_board(self, token: str) -> OrgCandidate | None:
        board_url = f"{API_BASE}/{token}"
        jobs_url = f"{API_BASE}/{token}/jobs?content=true"

        board = self._fetch_json(board_url)
        company_name = (board.get("name") or "").strip()
        if not company_name:
            log.info("greenhouse.board_unnamed", token=token)
            return None

        jobs_payload = self._fetch_json(jobs_url)
        jobs: list[dict[str, Any]] = jobs_payload.get("jobs") or []
        self.result.records_seen += 1

        # Persist the bytes the extractor actually read, so this run can be
        # re-derived after a parser change without contacting Greenhouse again.
        import json

        document = store_synthetic_document(
            self.session,
            url=jobs_url,
            content=json.dumps(
                {"board": board, "jobs": jobs}, ensure_ascii=False
            ).encode("utf-8"),
            content_type="application/json",
            source_id=self.source.id,
        )

        candidate = OrgCandidate(
            name=company_name,
            external_id=token,
            source_url=f"https://job-boards.greenhouse.io/{token}",
            raw_document_id=document.id,
        )

        candidate.add(
            "organization.name", company_name,
            confidence=ev.CONFIDENCE_STRUCTURED_FIELD, locator="$.name",
        )

        description = _strip_html(board.get("content"))
        if description:
            candidate.add(
                "organization.description", description[:4000],
                confidence=ev.CONFIDENCE_STRUCTURED_FIELD, locator="$.content",
            )

        self._add_locations(candidate, jobs)
        self._add_domain_hints(candidate, company_name, jobs)
        self._add_hiring_signals(candidate, jobs)

        return candidate

    # --- extraction helpers ------------------------------------------------

    def _fetch_json(self, url: str) -> dict[str, Any]:
        """Fetch JSON, counting the outcome for the source scoreboard."""
        from app.acquisition.http import fetch_json

        try:
            payload = fetch_json(
                self.session, url, check_robots=True, max_bytes=self.max_response_bytes
            )
        except FetchError:
            self.result.fetch_failures += 1
            raise
        self.result.fetch_successes += 1
        if not isinstance(payload, dict):
            raise FetchError("expected a JSON object", permanent=True)
        return payload

    def _add_locations(self, candidate: OrgCandidate, jobs: list[dict]) -> None:
        """Derive countries from office labels, ranked by how often they appear.

        The most frequent country is recorded as the organization's own; the
        others are kept as locations. A company hiring in five countries has a
        headquarters, and posting volume is the best free proxy for it.
        """
        from collections import Counter

        country_counts: Counter[str] = Counter()
        location_labels: Counter[str] = Counter()

        for job in jobs:
            labels: list[str] = []
            location = job.get("location") or {}
            if isinstance(location, dict) and location.get("name"):
                labels.append(str(location["name"]))
            for office in job.get("offices") or []:
                if isinstance(office, dict) and office.get("name"):
                    labels.append(str(office["name"]))

            for label in labels:
                cleaned = label.strip()
                if cleaned:
                    location_labels[cleaned] += 1
                country = _country_from_location(cleaned)
                if country:
                    country_counts[country] += 1

        candidate.locations = [label for label, _ in location_labels.most_common(20)]

        if country_counts:
            total_located = sum(country_counts.values())
            top_country, count = country_counts.most_common(1)[0]
            concentration = count / total_located

            # Where a company *hires* is solid evidence and is what a global
            # ICP actually cares about. Where it is *headquartered* is not the
            # same question, and posting volume is a poor proxy for it --
            # observed live, this made Swiss Scandit look American and French
            # Doctolib look German. So operating countries are recorded with
            # full confidence and headquarters only as a weak hint.
            candidate.attributes.append(
                AttributeObservation(
                    attribute="organization.operating_countries",
                    value_json={
                        "countries": dict(country_counts.most_common(10)),
                        "located_postings": total_located,
                    },
                    confidence=ev.CONFIDENCE_STRUCTURED_FIELD,
                    locator="$.jobs[*].offices[*].name",
                )
            )

            if concentration >= 0.7:
                candidate.country_code = top_country
                candidate.add(
                    "organization.country_code", top_country,
                    # A hint from hiring concentration, not a stated fact. A
                    # ccTLD or a registry will outrank this during resolution.
                    confidence=ev.CONFIDENCE_HEURISTIC,
                    locator="$.jobs[*].offices[*].name",
                    context=(
                        f"{count} of {total_located} located postings "
                        f"({concentration:.0%}) are in {top_country}"
                    ),
                )

        if candidate.locations:
            candidate.attributes.append(
                AttributeObservation(
                    attribute="organization.locations",
                    value_json={"labels": candidate.locations},
                    confidence=ev.CONFIDENCE_STRUCTURED_FIELD,
                    locator="$.jobs[*].location.name",
                )
            )

    def _add_domain_hints(
        self, candidate: OrgCandidate, company_name: str, jobs: list[dict]
    ) -> None:
        """Propose the company's own domain from links in its postings."""
        bodies = [
            html.unescape(job.get("content") or "")
            for job in jobs
            if job.get("content")
        ][:50]  # 50 postings is ample evidence; more is wasted parsing.

        if not bodies:
            return

        candidate.domain_hints = infer_domains(company_name, bodies)
        if candidate.domain_hints:
            best = candidate.domain_hints[0]
            log.debug(
                "greenhouse.domain_inferred",
                company=company_name, domain=best.registrable, weight=best.weight,
            )

    def _add_hiring_signals(self, candidate: OrgCandidate, jobs: list[dict]) -> None:
        """Turn open postings into a decaying hiring signal.

        Hiring is a buying trigger, but only while it is current -- so the
        signal counts *recent* postings and carries an explicit decay date
        rather than sitting in the database looking fresh forever.
        """
        now = datetime.now(timezone.utc)
        cutoff = now - SIGNAL_FRESHNESS

        recent = 0
        latest: datetime | None = None
        departments: dict[str, int] = {}

        for job in jobs:
            updated = _parse_timestamp(job.get("updated_at")) or _parse_timestamp(
                job.get("first_published")
            )
            if updated and updated >= cutoff:
                recent += 1
            if updated and (latest is None or updated > latest):
                latest = updated
            for department in job.get("departments") or []:
                if isinstance(department, dict) and department.get("name"):
                    name = str(department["name"])[:64]
                    departments[name] = departments.get(name, 0) + 1

        candidate.add(
            "organization.open_roles", len(jobs),
            confidence=ev.CONFIDENCE_STRUCTURED_FIELD, locator="$.jobs.length",
        )

        if recent > 0:
            # Saturating strength: 20 open roles and 200 open roles are both
            # "hiring hard", and letting the number run away would make large
            # companies dominate priority regardless of fit.
            strength = min(1.0, 0.3 + 0.7 * min(1.0, recent / 20.0))
            candidate.signals.append(
                SignalObservation(
                    signal_type="hiring",
                    strength=round(strength, 3),
                    value_text=f"{recent} roles posted or updated in the last 90 days",
                    value_json={
                        "recent_roles": recent,
                        "total_roles": len(jobs),
                        "departments": dict(
                            sorted(departments.items(), key=lambda kv: -kv[1])[:15]
                        ),
                    },
                    observed_at=latest or now,
                    decays_at=(latest or now) + SIGNAL_DECAY,
                )
            )

        if departments:
            candidate.attributes.append(
                AttributeObservation(
                    attribute="organization.hiring_departments",
                    value_json={"departments": departments},
                    confidence=ev.CONFIDENCE_STRUCTURED_FIELD,
                    locator="$.jobs[*].departments[*].name",
                )
            )
