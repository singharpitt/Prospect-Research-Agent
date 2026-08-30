"""Discovery from an operator-supplied list of domains.

Signal-driven discovery finds companies the platform did not know about.
This adapter covers the other half of real practice: an operator already has a
target list — an industry directory, a conference attendee list, a set of
accounts sales asked for — and wants those companies run through the same
pipeline with the same evidence discipline.

It is deliberately the thinnest possible adapter. It asserts nothing except
"this domain was supplied", and every downstream stage treats the result
exactly as it would a discovered one: the domain still has to verify, the
organization still has to pass ICP, and buyers still have to be found and
evidenced. A supplied domain is a *lead*, not a fact.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone

from app.core import evidence as ev
from app.core.domain_inference import DomainHint
from app.core.normalize import normalize_hostname, registrable_domain
from app.logging_setup import get_logger
from app.models.base import SourceKind
from app.sources.base import OrgCandidate, SourceAdapter, register_adapter

log = get_logger(__name__)


@register_adapter
class DomainListAdapter(SourceAdapter):
    key = "web.domain_list"
    kind = SourceKind.MANUAL
    version = "1"

    @property
    def domains(self) -> list[tuple[str, str | None]]:
        """``(domain, optional company name)`` pairs from source config.

        Accepts either a bare list of domains or objects carrying a name, so an
        operator can supply whichever they have. A name is treated as a weak
        hint, not an assertion — the site itself is the authority.
        """
        raw = self.config.get("domains") or []
        pairs: list[tuple[str, str | None]] = []

        for entry in raw:
            if isinstance(entry, str):
                domain, name = entry, None
            elif isinstance(entry, dict):
                domain, name = entry.get("domain", ""), entry.get("name")
            else:
                continue

            normalized = registrable_domain(str(domain)) or normalize_hostname(str(domain))
            if normalized:
                pairs.append((normalized, str(name) if name else None))

        return pairs

    def discover(self) -> Iterator[OrgCandidate]:
        entries = self.domains
        log.info("domain_list.discover_start", count=len(entries))

        for domain, supplied_name in entries:
            self.result.records_seen += 1

            candidate = OrgCandidate(
                # Without a supplied name the domain label is the best starting
                # point; domain verification will read the real name off the
                # page and evidence resolution will prefer it.
                name=supplied_name or domain.split(".")[0].replace("-", " ").title(),
                external_id=domain,
                source_url=f"https://{domain}/",
                observed_at=datetime.now(timezone.utc),
            )

            candidate.add(
                "organization.name",
                candidate.name,
                # An operator-supplied name is a starting label, not an
                # observation, and must lose to anything read from the site.
                confidence=ev.CONFIDENCE_INFERRED if not supplied_name else ev.CONFIDENCE_HEURISTIC,
                locator="operator-supplied list",
            )

            candidate.domain_hints = [
                DomainHint(
                    hostname=domain,
                    registrable=domain,
                    # High weight: the operator is asserting this domain
                    # belongs to a company they care about. Verification still
                    # has to confirm it resolves and corroborates the name.
                    weight=0.95,
                    reason="supplied directly by an operator",
                    occurrences=1,
                )
            ]

            self.result.candidates_yielded += 1
            yield candidate
