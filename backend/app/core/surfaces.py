"""Discovering public web surfaces that belong to a specific person.

A surface is any public page that is *about* this person — a personal site, an
author page, a conference profile, a bio on a sibling company's site. It may
carry a contact, and it is worth recording even when it does not, because it is
evidence of identity and the next strategy's starting point.

Two rules govern everything here.

**A name is not an identity.** R3 measured the alternative: OpenAlex returns
twenty-four people called "Jeff Foster" and none is Redgate's. Every surface
therefore records ``matched_on`` — the specific reason it is believed to belong
to this person — and a surface that cannot state one is not stored.

**Nothing here spends a request.** Everything is mined from pages already on
disk, which is what makes it free to run over the whole corpus and safe to run
often.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.evidence_store import read_document
from app.core.normalize import registrable_domain
from app.models.base import SurfaceKind
from app.models.evidence import RawDocument
from app.models.organization import Domain, Organization
from app.models.person import Person, PersonSurface

#: Networks whose automated collection is excluded by policy or terms.
#: XING sits here for the same reason LinkedIn does — it is the same product in
#: a different market, and the exclusion is about the terms, not the brand.
EXCLUDED_NETWORKS = frozenset(
    {
        "linkedin.com", "xing.com", "facebook.com", "instagram.com",
        "twitter.com", "x.com", "tiktok.com", "threads.net",
    }
)

#: Destinations that are never a person's surface.
_NOT_A_SURFACE = frozenset(
    {
        "google.com", "apple.com", "microsoft.com", "youtube.com", "vimeo.com",
        "w3.org", "schema.org", "creativecommons.org", "gravatar.com",
        "europa.eu", "eventbrite.com", "ti.to", "tickettailor.com",
        "wikipedia.org", "archive.org", "doi.org", "cloudflare.com",
        "gstatic.com", "googleapis.com", "typekit.net", "fontawesome.com",
        # Developer and social platforms are excluded outright rather than
        # classified. GitHub's terms forbid using its data to build outreach
        # lists (R2 §F), and the rest are profiles whose automated collection
        # sits in the same category as LinkedIn's.
        "github.com", "gitlab.com", "mastodon.social", "bsky.app",
        "app.google", "medium.com", "substack.com",
    }
)

#: More links than this next to one name means we are reading a list — a
#: blogroll, a link post, a conference line-up — not a page about that person.
#: Observed live: "Chris How" produced twenty-one surfaces, among them Jeremy
#: Keith's and Richard Rutter's personal domains, because a Clearleft links page
#: mentioned the word "how" beside every entry.
MAX_SURFACES_PER_PAGE = 4

#: Hosts that indicate a talk, a conference or a publication about the person.
_SPEAKER_HINTS = ("conf", "summit", "meetup", "event", "talks", "sessionize", "workshop")
_AUTHOR_HINTS = ("blog", "author", "writing", "posts", "medium", "substack")


@dataclass
class SurfaceCandidate:
    url: str
    domain: str
    kind: SurfaceKind
    matched_on: str
    confidence: float
    source_url: str | None = None


def _name_tokens(person: Person) -> tuple[str, str]:
    first = (person.first_name or "").strip().lower()
    last = (person.last_name or "").strip().lower()
    if not first and person.full_name:
        parts = person.full_name.split()
        first = parts[0].lower() if parts else ""
        last = parts[-1].lower() if len(parts) > 1 else ""
    return first, last


def _domain_names_the_person(domain: str, first: str, last: str) -> bool:
    """Does the domain itself contain this person's name?

    The strongest signal available without leaving the page: a domain that
    spells out the surname is very unlikely to belong to someone else with the
    same employer. It is also the *only* signal here that survives the person
    changing jobs.
    """
    stem = re.sub(r"[^a-z]", "", domain.split(".")[0].lower())
    if not stem:
        return False
    if len(last) >= 4 and last in stem:
        return True
    return bool(first and last and len(first) >= 3 and first in stem and last in stem)


def _classify(domain: str, url: str, first: str, last: str) -> tuple[SurfaceKind, str, float]:
    if _domain_names_the_person(domain, first, last):
        return (
            SurfaceKind.PERSONAL_SITE,
            f"the domain {domain} contains this person's name",
            0.8,
        )
    haystack = f"{domain} {url}".lower()
    if any(hint in haystack for hint in _SPEAKER_HINTS):
        return (
            SurfaceKind.SPEAKER_PAGE,
            "linked beside this person's name on an event or conference site",
            0.5,
        )
    if any(hint in haystack for hint in _AUTHOR_HINTS):
        return (
            SurfaceKind.AUTHOR_PAGE,
            "linked beside this person's name on a publication site",
            0.5,
        )
    return (
        SurfaceKind.OTHER,
        "linked beside this person's name on a page the employer published",
        0.4,
    )


def _is_person_page(url: str | None, first: str, last: str) -> bool:
    """Is this the employer's page *about* this person?

    A slug carrying both name parts is a strong claim about whose page it is,
    and it is the difference between "linked from Jeremy's bio" and "mentioned
    on a page that also links twenty other people".
    """
    if not url or not first or not last:
        return False
    slug = re.sub(r"[^a-z]", "", url.lower())
    return first in slug and last in slug


def _own_domains(session: Session, organization: Organization) -> set[str]:
    domains = {
        registrable_domain(d)
        for d in session.execute(
            select(Domain.hostname).where(Domain.organization_id == organization.id)
        ).scalars()
    }
    if organization.primary_domain:
        domains.add(registrable_domain(organization.primary_domain))
    return {d for d in domains if d}


def discover_from_stored(
    session: Session, person: Person, *, max_documents: int = 12, window: int = 700
) -> list[SurfaceCandidate]:
    """Surfaces for this person that are already implied by pages on disk.

    Only links in the neighbourhood of the person's own name are considered. A
    page-wide scan would offer every outbound link the employer publishes and
    attach somebody else's site to this person, which is the failure mode this
    whole module is written to avoid.
    """
    from selectolax.parser import HTMLParser

    organization = session.get(Organization, person.organization_id)
    if organization is None:
        return []
    first, last = _name_tokens(person)
    # The **full name**, as a phrase. A surname alone is not a search term:
    # "How", "Wise", "Long", "Bell" and "Young" are ordinary English words, and
    # matching one of them case-insensitively puts every link on a page inside
    # somebody's window. The full name is also what makes the match evidence.
    if not (first and last) or len(f"{first}{last}") < 6:
        return []
    pattern = re.compile(
        rf"\b{re.escape(first)}\s+(?:[A-Z]\.?\s+)?{re.escape(last)}\b", re.IGNORECASE
    )

    own = _own_domains(session, organization)
    # The person's own page first, then the largest pages. Ordering by size
    # alone buried it: Clearleft has thirty-one stored documents and Jeremy
    # Keith's bio — the one page that links adactio.com — was not in the top
    # twelve by bytes, so the strongest surface in the corpus was invisible.
    everything = session.execute(
        select(RawDocument)
        .where(RawDocument.organization_id == organization.id)
        .order_by(RawDocument.byte_size.desc())
    ).scalars().all()
    person_pages = [d for d in everything if _is_person_page(d.url_canonical, first, last)]
    others = [d for d in everything if d not in person_pages]
    documents = (person_pages + others)[:max_documents]

    found: dict[str, SurfaceCandidate] = {}
    for document in documents:
        if document.content_type and "html" not in document.content_type:
            continue
        try:
            html = read_document(document).decode("utf-8", errors="replace")
        except (FileNotFoundError, OSError):
            continue
        if not pattern.search(html):
            continue

        for match in pattern.finditer(html):
            fragment = html[max(0, match.start() - window) : match.start() + window]
            try:
                tree = HTMLParser(fragment)
            except Exception:  # noqa: BLE001 - a partial fragment may not parse
                continue
            # Where the link was found decides how much proximity is worth.
            # On the company's page *about this person*, an outbound link is
            # plausibly theirs. Anywhere else, proximity is coincidence until
            # the domain itself says otherwise: Jeremy Keith's name sitting a
            # paragraph away from tantek.com does not make tantek.com his.
            on_person_page = _is_person_page(document.url_canonical, first, last)

            nearby: dict[str, SurfaceCandidate] = {}
            for anchor in tree.css("a[href]"):
                href = (anchor.attributes.get("href") or "").strip()
                if not href.startswith("http"):
                    continue
                domain = registrable_domain(href)
                if not domain or domain in own or domain in _NOT_A_SURFACE:
                    continue
                if domain in EXCLUDED_NETWORKS or domain in found:
                    continue
                kind, matched_on, confidence = _classify(domain, href, first, last)
                if kind != SurfaceKind.PERSONAL_SITE and not on_person_page:
                    continue
                if on_person_page and kind != SurfaceKind.PERSONAL_SITE:
                    matched_on = (
                        f"linked from {document.url_canonical}, the employer's "
                        f"own page about this person"
                    )
                    confidence = 0.6
                nearby[domain] = SurfaceCandidate(
                    url=href, domain=domain, kind=kind,
                    matched_on=matched_on, confidence=confidence,
                    source_url=document.url_canonical,
                )

            # A window crowded with links is a list, and a list says nothing
            # about any one person on it. Keep a domain that names the person
            # — that survives on its own merit — and discard the rest.
            if len(nearby) > MAX_SURFACES_PER_PAGE:
                nearby = {
                    d: c for d, c in nearby.items()
                    if c.kind == SurfaceKind.PERSONAL_SITE
                }
            found.update(nearby)
    return list(found.values())


def store_surfaces(
    session: Session, person: Person, candidates: list[SurfaceCandidate], *, collector: str
) -> int:
    """Persist surfaces idempotently, strengthening rather than duplicating.

    Re-observing a surface updates ``last_seen_at``; it does not create a second
    row, on the same principle as the evidence table.
    """
    now = datetime.now(timezone.utc)
    existing = {
        row.url: row
        for row in session.execute(
            select(PersonSurface).where(PersonSurface.person_id == person.id)
        ).scalars()
    }
    added = 0
    for candidate in candidates:
        row = existing.get(candidate.url)
        if row is not None:
            row.last_seen_at = now
            row.confidence = max(row.confidence, candidate.confidence)
            continue
        session.add(
            PersonSurface(
                person_id=person.id,
                organization_id=person.organization_id,
                kind=candidate.kind,
                url=candidate.url,
                domain=candidate.domain,
                state="observed",
                matched_on=candidate.matched_on,
                confidence=candidate.confidence,
                source_url=candidate.source_url,
                collector=collector,
                first_seen_at=now,
                last_seen_at=now,
            )
        )
        added += 1
    return added
