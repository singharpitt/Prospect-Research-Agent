"""Organizations listed in an industry association's public member directory.

**Why this source class.** Measured across the whole corpus, the companies that
produce accepted prospects are small, practitioner-led agencies whose own site
names individual people. Nothing about a job board selects for that shape --
thirteen of thirteen ATS-discovered organizations were late-stage tech companies
with role inboxes and no reachable individuals. An association's member roll
selects for it directly: membership is the association's whole product, and the
member list is published for prospective clients to browse.

**What this adapter asserts.** That an organization was listed, with the name,
website, region and contact details the directory printed beside it. That is a
lead, not company truth: the site itself is the authority, domain verification
still has to confirm the domain resolves and corroborates the name, ICP still
has to score it, and buyers still have to be found and evidenced. Directory
contact details are recorded as *organization* contacts and can never become a
person's -- a `hello@` in a member listing is a company mailbox and nothing
downstream may promote it.

**Structure, not guesswork.** Entries are read from the directory's own member
markup rather than by scanning the page for links. A page-wide link scan would
have collected the association's sponsors, its award partners, its own social
accounts and the plugin vendor's site, each of which would then have become an
organization. Anything outside a member block is not a member.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.acquisition.http import FetchError, fetch
from app.core import evidence as ev
from app.core.domain_inference import DomainHint
from app.core.evidence_store import store_fetch_result
from app.core.normalize import normalize_hostname, registrable_domain
from app.logging_setup import get_logger
from app.models.base import SourceKind
from app.sources.base import OrgCandidate, SourceAdapter, register_adapter

log = get_logger(__name__)

#: Hosts that appear inside member markup but never belong to a member: the
#: association itself, the directory plugin's assets, social profiles and map
#: links. Each of these would otherwise become an organization.
_NEVER_A_MEMBER = frozenset(
    {
        "dba.org.uk", "outseta.com", "google.com", "goo.gl", "maps.google.com",
        "twitter.com", "x.com", "linkedin.com", "facebook.com", "instagram.com",
        "youtube.com", "vimeo.com", "pinterest.com", "tiktok.com", "wordpress.org",
        "gravatar.com", "w3.org", "schema.org", "gstatic.com", "googleapis.com",
    }
)

_WS = re.compile(r"\s+")


@dataclass
class DirectoryEntry:
    """One member as the directory printed it."""

    name: str
    website: str | None = None
    region: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None

    #: The host as listed, e.g. "www.20.20.co.uk".
    hostname: str | None = field(default=None)
    #: eTLD+1 of ``website``, which is the identity this entry claims.
    registrable: str | None = field(default=None)


def _text(node) -> str | None:
    if node is None:
        return None
    value = _WS.sub(" ", node.text(deep=True, separator=" ")).strip()
    return value or None


def parse_directory(html: str) -> list[DirectoryEntry]:
    """Read member entries out of an association directory page.

    Kept separate from fetching so the parser can be tested against captured
    markup without a network request, and so a markup change fails a test
    rather than silently yielding nothing.
    """
    from selectolax.parser import HTMLParser

    if not html:
        return []
    try:
        tree = HTMLParser(html)
    except Exception:  # noqa: BLE001 - hostile input must not abort a run
        return []

    entries: list[DirectoryEntry] = []
    for block in tree.css(".directory-member"):
        name = _text(block.css_first(".directory-member-name"))
        if not name:
            # A block with no name is markup we do not understand. Skipping is
            # correct: inventing a name from the website would fabricate the
            # one field entity resolution blocks on.
            continue

        website = None
        anchor = block.css_first("a.directory-member-website")
        if anchor is not None:
            website = (anchor.attributes.get("href") or "").strip() or None

        email = None
        mail = block.css_first('a[href^="mailto:"]')
        if mail is not None:
            email = (mail.attributes.get("href") or "")[7:].split("?")[0].strip() or None

        phone = None
        tel = block.css_first('a[href^="tel:"]')
        if tel is not None:
            phone = _WS.sub(" ", (tel.attributes.get("href") or "")[4:]).strip() or None

        address = None
        maps = block.css_first('a[href*="google.com/maps"]')
        if maps is not None:
            href = maps.attributes.get("href") or ""
            if "query=" in href:
                from urllib.parse import unquote

                address = unquote(href.split("query=", 1)[1]).strip() or None

        hostname = registrable = None
        if website:
            hostname = normalize_hostname(website)
            registrable = registrable_domain(hostname or website) or hostname
            if registrable and registrable.lower() in _NEVER_A_MEMBER:
                # The association's own link inside a member block is not that
                # member's website.
                website = hostname = registrable = None

        entries.append(
            DirectoryEntry(
                name=name,
                website=website,
                region=_text(block.css_first(".directory-member-region")),
                email=email,
                phone=phone,
                address=address,
                hostname=hostname,
                registrable=registrable,
            )
        )
    return entries


@register_adapter
class AssociationDirectoryAdapter(SourceAdapter):
    """Members of a public association directory, from one page."""

    key = "web.association_directory"
    kind = SourceKind.MANUAL
    version = "1"

    @property
    def directory_url(self) -> str:
        return str(self.config.get("directory_url") or "")

    @property
    def association_name(self) -> str:
        return str(self.config.get("association_name") or "an industry association")

    @property
    def country_code(self) -> str | None:
        """The association's country. Recorded as a weak hint, never as fact.

        A UK trade body's members are overwhelmingly UK companies, but "listed
        by a British association" is not the same statement as "is a British
        company", and the site itself is the authority.
        """
        code = self.config.get("country_code")
        return str(code).upper() if code else None

    @property
    def limit(self) -> int | None:
        """Hard ceiling on candidates yielded, for a bounded pilot."""
        value = self.config.get("limit")
        return int(value) if value else None

    @staticmethod
    def _selection_rank(registrable: str) -> str:
        """Deterministic, outcome-independent order for a bounded pilot.

        Directories are published alphabetically, so taking the first N would
        select every agency whose name begins with a symbol or a digit -- a
        cohort that shares a naming convention and possibly an era. Hashing the
        domain gives a fixed, reproducible order that correlates with nothing
        being measured, and in particular not with whether the agency already
        publishes a team page.
        """
        return hashlib.sha256(registrable.encode()).hexdigest()

    def discover(self) -> Iterator[OrgCandidate]:
        url = self.directory_url
        if not url:
            self.result.errors.append("no directory_url configured")
            return

        log.info("association_directory.discover_start", url=url)

        try:
            result = fetch(self.session, url)
        except FetchError as exc:
            self.result.fetch_failures += 1
            self.result.errors.append(f"{url}: {exc}")
            log.info("association_directory.fetch_failed", url=url, error=str(exc)[:200])
            return

        if not result.ok:
            self.result.fetch_failures += 1
            self.result.errors.append(f"{url}: HTTP {result.status_code}")
            return

        self.result.fetch_successes += 1
        document = store_fetch_result(self.session, result, source_id=self.source.id)
        # Committed before the loop, not merely flushed. The discovery handler
        # rolls back on a bad candidate and continues to the next one; an
        # uncommitted document would vanish with that rollback while
        # `document.id` still read back a UUID, so every remaining candidate
        # would carry a `raw_document_id` pointing at a row that no longer
        # exists and fail its foreign key in turn. One malformed member would
        # cost the entire rest of the directory.
        self.session.commit()
        document_id = document.id
        html = result.content.decode("utf-8", errors="replace")

        entries = parse_directory(html)
        log.info("association_directory.parsed", url=url, entries=len(entries))

        self.result.records_seen = len(entries)

        seen: set[str] = set()
        resolvable: list[DirectoryEntry] = []
        for entry in entries:
            if not entry.registrable:
                # A member with no website cannot be resolved to an
                # organization, and a name alone is not enough to claim one.
                continue
            if entry.registrable in seen:
                # The same agency listed twice is one organization.
                continue
            seen.add(entry.registrable)
            resolvable.append(entry)

        if self.limit is not None:
            resolvable.sort(key=lambda e: self._selection_rank(e.registrable or ""))
            resolvable = resolvable[: self.limit]

        for entry in resolvable:
            yield self._candidate(entry, document_id=document_id, url=url)
            self.result.candidates_yielded += 1

    def _candidate(self, entry: DirectoryEntry, *, document_id, url: str) -> OrgCandidate:
        candidate = OrgCandidate(
            name=entry.name,
            external_id=entry.registrable or entry.name,
            source_url=url,
            observed_at=datetime.now(timezone.utc),
            raw_document_id=document_id,
        )

        candidate.add(
            "organization.name",
            entry.name,
            # A directory prints a trading name, which is a real observation by
            # a body that verified membership -- stronger than an operator's
            # label, weaker than the company's own site.
            confidence=ev.CONFIDENCE_HEURISTIC,
            locator=".directory-member-name",
            context=f"listed by {self.association_name}",
        )

        if entry.region:
            candidate.locations = [entry.region]
            candidate.add(
                "organization.region",
                entry.region,
                confidence=ev.CONFIDENCE_HEURISTIC,
                locator=".directory-member-region",
            )
        if entry.address:
            candidate.add(
                "organization.address",
                entry.address,
                confidence=ev.CONFIDENCE_HEURISTIC,
                locator="maps link",
            )
        if entry.phone:
            candidate.add(
                "organization.phone",
                entry.phone,
                confidence=ev.CONFIDENCE_HEURISTIC,
                locator='a[href^="tel:"]',
            )
        if entry.email:
            # Explicitly a *company* mailbox. The directory lists a switchboard
            # address for the agency; it names no person and must never be
            # promoted to one.
            candidate.add(
                "organization.email",
                entry.email,
                confidence=ev.CONFIDENCE_HEURISTIC,
                locator='a[href^="mailto:"]',
                context="company mailbox printed in a member directory",
            )

        candidate.country_code = self.country_code

        candidate.domain_hints = [
            DomainHint(
                # The host as listed, not its eTLD+1. "www.20.20.co.uk"
                # reduces to "20.co.uk" under the Public Suffix List, which is
                # a different party -- verification must be offered the host the
                # directory actually printed.
                hostname=entry.hostname or entry.registrable,
                registrable=entry.registrable,
                # Lower than an operator's 0.95: an association publishes what
                # its member supplied, and verification still has to confirm the
                # domain resolves and corroborates the name.
                weight=0.85,
                reason=f"listed as this member's website by {self.association_name}",
                occurrences=1,
            )
        ]
        return candidate
