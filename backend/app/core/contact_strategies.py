"""Contact acquisition: an ordered set of strategies, stopped as soon as enough.

Measuring the corpus first changed what this module is. The gap distribution
across 26 unreachable buyers was:

    company_mailbox_only          50%
    no_address_on_fetched_pages   38%
    site_barely_crawled           12%

with **nothing** in the pattern-inference categories — there were not enough
observed personal addresses to learn a pattern from. Probing the companies
directly then settled it: thoughtbot, PostHog, Plausible and Clearleft publish
no personal address anywhere on their own sites — not on team pages, about
pages, author pages or contact pages. So "crawl the company site harder" is not
the answer, because the data is not there.

What *is* there: a company's per-person page links to the person's own site, and
people publish an address on their own site because they want to be reached.
``clearleft.com/about/team/jeremy-keith`` links to ``adactio.com``, which
publishes ``jeremy@adactio.com``.

That shapes the design. Strategies are ordered by **evidence strength**, not by
convenience, and the ordering encodes a principle:

> Prefer a channel the person published *in order to be contacted*.

An address someone put on their own contact page is both more defensible and
more likely to be answered than one reconstructed from a pattern. Acquisition
stops as soon as a sufficiently strong contact exists, so the expensive
strategies only run for people the cheap ones failed on (spec §18).
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.email_validation import ROLE_LOCAL_PARTS, assess, render_pattern
from app.core.normalize import (
    canonical_url,
    normalize_hostname,
    registrable_domain,
    split_person_name,
)
from app.logging_setup import get_logger
from app.models.base import EmailStatus
from app.models.evidence import RawDocument
from app.models.organization import Organization
from app.models.person import DomainEmailProfile, Person

log = get_logger(__name__)

STRATEGY_VERSION = "1"

# A contact this strong ends acquisition: it was published by the person, on a
# page about them, as a way to reach them.
SUFFICIENT_CONFIDENCE = 0.75


@dataclass
class ContactCandidate:
    """One possible way to reach a person, with the reason to believe it."""

    address: str
    person_id: Any
    strategy: str
    #: observed | structured | pattern_inferred
    acquisition_method: str
    confidence: float
    evidence_url: str | None = None
    reasoning: str = ""
    #: How the platform got from the person to this address. A contact is only
    #: as trustworthy as the chain that produced it, and the chain is what an
    #: operator needs to see when they ask "how do you know?".
    chain: list[str] = field(default_factory=list)

    @property
    def local_part(self) -> str:
        return self.address.partition("@")[0]

    @property
    def is_role_account(self) -> bool:
        return self.local_part.lower() in ROLE_LOCAL_PARTS


@dataclass
class StrategyContext:
    """Everything a strategy may use, and the only way it may reach the network."""

    session: Session
    organization: Organization
    person: Person
    domain: str | None
    #: Fetch a URL through the platform's guarded, rate-limited fetcher.
    #: Strategies never construct their own client — the SSRF guard, robots
    #: handling and per-host politeness all depend on being unbypassable.
    fetch: Callable[[str], Any]
    #: Pages already stored for this organization, so a strategy can mine
    #: history before spending a request.
    stored_documents: list[RawDocument] = field(default_factory=list)
    budget_requests: int = 4

    def spend(self, n: int = 1) -> bool:
        if self.budget_requests < n:
            return False
        self.budget_requests -= n
        return True


#: Fragments that mark a domain as a project — a talk, a book, an event —
#: rather than somebody's own site.
_PROJECT_DOMAIN_HINTS = (
    "conf", "conference", "summit", "meetup", "event", "book", "workshop",
    "course", "podcast", "newsletter", "awards", "festival", "expo", "camp",
)


def _looks_like_a_project(host: str, full_url: str = "") -> bool:
    """Is this a thing they made rather than where they live?

    Checked against the whole hostname, not the registrable label:
    ``book.webtypography.net`` is a book, and its label is "webtypography".
    """
    haystack = f"{host} {full_url}".lower()
    return any(hint in haystack for hint in _PROJECT_DOMAIN_HINTS)


#: Scheduling services. Not a personal site, but a link to one is a real way
#: to reach a decision maker — often a better one than an address, since they
#: published it precisely to be booked.
BOOKING_HOSTS = frozenset(
    {
        "calendly.com", "cal.com", "app.google", "savvycal.com", "hubspot.com",
        "youcanbook.me", "acuityscheduling.com", "koalendar.com", "zcal.co",
        "tidycal.com", "book.ms", "chilipiper.com", "calendarhero.com",
    }
)


def _name_tokens(person: Person) -> tuple[str | None, str | None]:
    first, last = person.first_name, person.last_name
    if not first:
        first, last = split_person_name(person.full_name)
    return first, last


def address_matches_person(address: str, person: Person) -> float:
    """How strongly a local part looks like it belongs to this person.

    Returns 0.0 when it does not. This is what separates
    ``jeremy@adactio.com`` on Jeremy Keith's page from ``info@`` sitting in the
    same footer, and it is the difference between a personal contact and a
    company one.
    """
    local = re.sub(r"[^a-z]", "", address.partition("@")[0].lower())
    if not local:
        return 0.0

    first, last = _name_tokens(person)
    first = re.sub(r"[^a-z]", "", (first or "").lower())
    last = re.sub(r"[^a-z]", "", (last or "").lower())

    if first and last and first in local and last in local:
        return 1.0
    if last and len(last) >= 4 and local == last:
        return 0.9
    if first and len(first) >= 3 and local == first:
        return 0.85
    if last and len(last) >= 4 and last in local:
        return 0.7
    if first and len(first) >= 4 and first in local:
        return 0.6
    return 0.0


class ContactStrategy(ABC):
    """One way of finding a contact, with its cost and evidence strength."""

    key: str = ""
    #: Roughly how many outbound requests this costs. Used to order cheap
    #: strategies ahead of expensive ones at equal strength.
    request_cost: int = 0
    #: Ceiling on the confidence anything this strategy produces can carry.
    #: An inference cannot outrank an observation however well it validates.
    max_confidence: float = 0.5

    @abstractmethod
    def run(self, context: StrategyContext) -> list[ContactCandidate]:
        raise NotImplementedError

    def applicable(self, context: StrategyContext) -> bool:  # noqa: D102
        return True


class StoredPagesStrategy(ContactStrategy):
    """Re-read pages already fetched, looking for an address near this person.

    Costs nothing and runs first for that reason. An improved matcher can mine
    everything ever stored without touching the network.
    """

    key = "stored_pages"
    request_cost = 0
    max_confidence = 0.9

    def run(self, context: StrategyContext) -> list[ContactCandidate]:
        from app.core.evidence_store import read_document
        from app.extraction.emails import extract_emails

        found: dict[str, ContactCandidate] = {}
        for document in context.stored_documents[:12]:
            if document.content_type and "html" not in document.content_type:
                continue
            try:
                html = read_document(document).decode("utf-8", errors="replace")
            except (FileNotFoundError, OSError):
                continue

            for address in extract_emails(html):
                # A role mailbox is the company's, whatever it happens to spell.
                # "Mark Chen" scores 0.6 against marketing@ on the substring
                # rule, which cleared the sufficiency threshold at 0.76 and
                # stopped the waterfall — so the company's marketing inbox was
                # stored as his personal contact and no later strategy ever ran.
                if address.partition("@")[0].lower() in ROLE_LOCAL_PARTS:
                    continue
                affinity = address_matches_person(address, context.person)
                if affinity < 0.6:
                    continue
                confidence = min(self.max_confidence, 0.55 + 0.35 * affinity)
                found.setdefault(
                    address,
                    ContactCandidate(
                        address=address,
                        person_id=context.person.id,
                        strategy=self.key,
                        acquisition_method="observed",
                        confidence=confidence,
                        evidence_url=document.url_canonical,
                        reasoning=(
                            f"published on {document.url_canonical} and the local "
                            f"part matches this person's name"
                        ),
                        chain=[f"stored page {document.url_canonical}"],
                    ),
                )
        return list(found.values())


class PersonPageStrategy(ContactStrategy):
    """Fetch the company's own page about this person.

    A per-person page is where a company puts what it wants said about someone,
    and often where their own contact details or personal site appear. The URL
    is either already known (a team card linked it) or guessed from
    conventional slug patterns, which is cheap and high-precision because the
    slug is the person's name.
    """

    key = "person_page"
    request_cost = 2
    max_confidence = 0.9

    #: Conventional locations for a per-person page, observed across the corpus.
    PATH_TEMPLATES = (
        "/about/team/{slug}",
        "/team/{slug}",
        "/about/{slug}",
        "/people/{slug}",
        "/team/members/{slug}",
        "/blog/authors/{slug}",
        "/authors/{slug}",
    )

    def applicable(self, context: StrategyContext) -> bool:
        return bool(context.domain)

    def _slugs(self, person: Person) -> list[str]:
        first, last = _name_tokens(person)
        if not first:
            return []
        first = re.sub(r"[^a-z]", "", first.lower())
        last = re.sub(r"[^a-z]", "", (last or "").lower())
        if not last:
            return [first]
        return [f"{first}-{last}", f"{first}{last}", f"{first}.{last}"]

    def _linked_url(self, context: StrategyContext) -> str | None:
        """Find this person's page by the link the team page already carries.

        Guessing URL templates costs a request per miss and only works for
        conventions we happen to have listed — Scandit's cost five requests and
        found nothing, leaving no budget for the strategy that would have
        worked. The team page has already been fetched and stored, and it links
        each person's page by name. Reading it is free and exact.
        """
        from selectolax.parser import HTMLParser

        from app.core.evidence_store import read_document

        first, last = _name_tokens(context.person)
        tokens = [re.sub(r"[^a-z]", "", t.lower()) for t in (first, last) if t]
        tokens = [t for t in tokens if len(t) >= 3]
        if not tokens:
            return None

        company_domain = registrable_domain(context.domain or "")

        for document in context.stored_documents[:12]:
            if document.content_type and "html" not in document.content_type:
                continue
            try:
                html = read_document(document).decode("utf-8", errors="replace")
            except (FileNotFoundError, OSError):
                continue
            try:
                tree = HTMLParser(html)
            except Exception:  # noqa: BLE001
                continue

            for anchor in tree.css("a[href]"):
                href = (anchor.attributes.get("href") or "").strip()
                # tel:, mailto: and fragments are not pages. Concatenating one
                # onto the base produced "thoughtbot.comtel:+1877…", whose
                # authority does not parse.
                if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
                    continue
                absolute = canonical_url(
                    href if "://" in href else f"https://{context.domain}/{href.lstrip('/')}"
                )
                if not absolute or registrable_domain(absolute) != company_domain:
                    continue
                path = absolute.split(company_domain, 1)[-1].lower()
                # Every name token must appear in the path: "richard-rutter"
                # matches, "richard-branson-on-design" does not.
                if all(token in path for token in tokens):
                    return absolute
        return None

    def run(self, context: StrategyContext) -> list[ContactCandidate]:
        from app.extraction.emails import extract_emails

        found: list[ContactCandidate] = []
        slugs = self._slugs(context.person)
        if not slugs:
            return found

        # The link, if the team page gave us one, then the conventional
        # templates as a fallback.
        linked = self._linked_url(context)
        urls = [linked] if linked else []
        urls += [
            f"https://{context.domain}{template.format(slug=slugs[0])}"
            for template in self.PATH_TEMPLATES
        ]

        for url in urls:
            if not context.spend():
                break
            result = context.fetch(url)
            if result is None or not getattr(result, "ok", False):
                continue

            html = result.text
            for address in extract_emails(html):
                affinity = address_matches_person(address, context.person)
                if affinity < 0.6:
                    continue
                found.append(
                    ContactCandidate(
                        address=address,
                        person_id=context.person.id,
                        strategy=self.key,
                        acquisition_method="observed",
                        confidence=min(self.max_confidence, 0.6 + 0.3 * affinity),
                        evidence_url=result.final_url,
                        reasoning=f"published on this person's own page at {result.final_url}",
                        chain=[f"person page {result.final_url}"],
                    )
                )

            # Whether or not an address was on it, the page usually links the
            # person's own site — which is where the next strategy looks.
            context.person_page_html = html  # type: ignore[attr-defined]
            context.person_page_url = result.final_url  # type: ignore[attr-defined]

            # Stop at the first page that resolved, not at the first address.
            # A company uses one URL convention, so a second template cannot
            # find a different page — and continuing burned the whole budget
            # on 404s, leaving nothing for the personal-site strategy. Observed
            # live: Jeremy Keith's page was found on the first attempt and had
            # no address, then five requests were spent proving the other six
            # templates do not exist, and the link to adactio.com — where his
            # address actually is — was never followed.
            break

        return found


class PersonalSiteStrategy(ContactStrategy):
    """Follow the person's own website and read the address they publish there.

    This is the strategy the corpus actually called for. Company sites in this
    ICP publish no personal addresses, but a company's page about a person
    links that person's own site, and people put an address on their own site
    precisely so they can be reached.

    Attribution is the whole point: the link came from the company's page
    *about that person*, so the chain from person to address is explicit rather
    than assumed.
    """

    key = "personal_site"
    request_cost = 3
    max_confidence = 0.85

    #: Hosts that a personal link points at but which are not a personal site.
    NOT_A_PERSONAL_SITE = frozenset(
        {
            "twitter.com", "x.com", "linkedin.com", "github.com", "gitlab.com",
            "instagram.com", "facebook.com", "youtube.com", "vimeo.com",
            "flickr.com", "medium.com", "substack.com", "mastodon.social",
            "bsky.app", "dribbble.com", "behance.net", "threads.net",
            "goodreads.com", "amazon.com", "eventbrite.com", "meetup.com",
            "wikipedia.org", "crunchbase.com", "producthunt.com",
            # Trade bodies and directories. A member agency links its
            # association's badge from the same page that names its people, and
            # the association's switchboard was attributed to a real person:
            # enquiries@dba.org.uk became Lewis Woodham's email (D-053).
            "dba.org.uk", "bima.co.uk", "designcouncil.org.uk", "d-and-ad.com",
            "clutch.co", "sortlist.com", "designrush.com", "awwwards.com",
            "trustpilot.com", "glassdoor.com", "indeed.com",
        }
    ) | BOOKING_HOSTS
    CONTACT_PATHS = ("", "/contact", "/about", "/contact-me", "/hire-me")
    #: How many candidate sites to try. Three rather than two because a bio
    #: routinely links a conference and a book alongside the personal site.
    MAX_SITES = 3

    def applicable(self, context: StrategyContext) -> bool:
        return bool(
            getattr(context, "person_page_html", None) or context.stored_documents
        )

    def _team_card_html(self, context: StrategyContext) -> str:
        """The stored page section around this person's name.

        A fallback for companies whose per-person pages the templates never
        found — PostHog and Redgate among them. A team card often links the
        person's own site directly, so the links are reachable without ever
        resolving a per-person URL. Narrowing to the region around the name
        matters: taking the whole page would offer every outbound link on it,
        and the strategy would follow somebody else's.
        """
        from app.core.evidence_store import read_document

        # The full name as a phrase, never the surname alone. A surname is an
        # ordinary word often enough to matter — "How", "Wise", "Long", "Bell"
        # — and a bare substring search for "how" lands on "how we work",
        # returns that region of the page, and offers whatever site is linked
        # there as this person's own. The surfaces module was corrected for
        # exactly this; this path had the same defect and was missed.
        first, last = _name_tokens(context.person)
        if not (first and last) or len(f"{first}{last}") < 6:
            return ""
        pattern = re.compile(
            rf"\b{re.escape(first)}\s+(?:[A-Z]\.?\s+)?{re.escape(last)}\b", re.IGNORECASE
        )

        for document in context.stored_documents[:12]:
            if document.content_type and "html" not in document.content_type:
                continue
            try:
                html = read_document(document).decode("utf-8", errors="replace")
            except (FileNotFoundError, OSError):
                continue
            match = pattern.search(html)
            if match is None:
                continue
            index = match.start()
            # A window, not the page: a team card is a few kilobytes at most.
            return html[max(0, index - 3000) : index + 3000]
        return ""

    def _candidate_sites(
        self, context: StrategyContext
    ) -> list[tuple[str, bool]]:
        """Candidate sites, each flagged with whether its domain names the person.

        The flag is the only thing that licenses accepting an address which does
        not name them (see `run`), so it travels with the host rather than being
        recomputed by the caller.
        """
        from selectolax.parser import HTMLParser

        html = getattr(context, "person_page_html", "") or ""
        if not html:
            html = self._team_card_html(context)
        try:
            tree = HTMLParser(html)
        except Exception:  # noqa: BLE001
            return []

        company_domain = registrable_domain(context.domain or "")
        first, last = _name_tokens(context.person)
        # Lowercased to match `label`, which is. Without this the comparison
        # was "Chris" in "chrishow" -- always False -- so a domain carrying the
        # person's own name scored no better than a client link, and the one
        # signal that identifies a personal site never fired.
        name_parts = {p.lower() for p in (first, last) if p and len(p) >= 4}

        scored: dict[str, float] = {}
        #: Hosts whose domain carries the person's name. Only these may donate
        #: an address that does not match the person (see `run`).
        name_bearing: set[str] = set()
        for anchor in tree.css("a[href]"):
            href = canonical_url(anchor.attributes.get("href") or "")
            if not href:
                continue
            host = registrable_domain(href)
            if not host or host == company_domain or host in self.NOT_A_PERSONAL_SITE:
                continue

            score = 0.3
            label = host.split(".")[0].lower()
            # A domain carrying the person's name is almost certainly theirs —
            # but most are not named after their owner. adactio.com is Jeremy
            # Keith's and clagnut.com is Richard Rutter's, and neither contains
            # a name, so this is a bonus rather than a requirement.
            if any(part in label for part in name_parts):
                score += 0.6
                name_bearing.add(host)
            # A bare root link reads as "this is my site"; a deep link is a
            # reference to something on someone else's.
            if href.rstrip("/").count("/") <= 2:
                score += 0.3
            # Domains that describe a project rather than a person. A talk, a
            # book or a conference is something they made, not where they live.
            if _looks_like_a_project(host, href):
                score -= 0.35
            scored[host] = max(scored.get(host, 0.0), score)

        return [
            (h, h in name_bearing)
            for h, score in sorted(scored.items(), key=lambda kv: -kv[1])
            if score > 0
        ][: self.MAX_SITES]

    def run(self, context: StrategyContext) -> list[ContactCandidate]:
        from app.extraction.emails import extract_emails

        found: list[ContactCandidate] = []
        person_page = getattr(context, "person_page_url", None)

        for site, carries_their_name in self._candidate_sites(context):
            # Is this demonstrably *this person's* site, or merely a domain
            # their page links to? A team page links clients, projects, awards
            # and partners, and every one of those scores the same as a real
            # personal site -- measured: thehealth.house, chrishow.co.uk,
            # adactio.com, clagnut.com and bigclient.com all score 0.60. The
            # score cannot separate them, so it is not the instrument. Only a
            # name in the domain is direct evidence that the site is theirs,
            # and it is the sole thing that licenses accepting an address whose
            # local part does not name them (D-053).
            for path in self.CONTACT_PATHS:
                if not context.spend():
                    return found
                result = context.fetch(f"https://{site}{path}")
                if result is None or not getattr(result, "ok", False):
                    continue

                for address in extract_emails(result.text):
                    affinity = address_matches_person(address, context.person)
                    # An address on the person's own domain is theirs even when
                    # the local part is not their name — "hello@adactio.com" on
                    # Jeremy Keith's own site reaches Jeremy Keith. That holds
                    # only where the site is demonstrably theirs; on a merely
                    # linked domain the local part is the only evidence there is.
                    on_own_domain = (
                        carries_their_name
                        and registrable_domain(address.partition("@")[2]) == site
                    )
                    if affinity < 0.6 and not on_own_domain:
                        continue

                    confidence = 0.8 if affinity >= 0.6 else 0.7
                    found.append(
                        ContactCandidate(
                            address=address,
                            person_id=context.person.id,
                            strategy=self.key,
                            acquisition_method="observed",
                            confidence=min(self.max_confidence, confidence),
                            evidence_url=result.final_url,
                            reasoning=(
                                f"published on {site}, the personal site linked "
                                f"from this person's page on the company website"
                            ),
                            chain=[
                                f"company page {person_page}",
                                f"links to {site}",
                                f"address published at {result.final_url}",
                            ],
                        )
                    )
                if found:
                    return found
        return found


class DomainPatternStrategy(ContactStrategy):
    """Apply the organization's observed address pattern.

    Last, and capped well below the observed strategies, because it produces an
    address nobody has ever seen. It only runs when the pattern is supported by
    at least two agreeing observations — one matching address is a coincidence,
    since plenty of local parts happen to equal a first name.
    """

    key = "domain_pattern"
    request_cost = 0
    max_confidence = 0.5

    MIN_SAMPLES = 2
    MIN_PATTERN_CONFIDENCE = 0.45

    def applicable(self, context: StrategyContext) -> bool:
        if not context.domain:
            return False
        profile = context.session.execute(
            select(DomainEmailProfile).where(DomainEmailProfile.domain == context.domain)
        ).scalar_one_or_none()
        return bool(
            profile
            and profile.dominant_pattern
            and profile.pattern_sample_size >= self.MIN_SAMPLES
            and profile.pattern_confidence >= self.MIN_PATTERN_CONFIDENCE
        )

    def run(self, context: StrategyContext) -> list[ContactCandidate]:
        profile = context.session.execute(
            select(DomainEmailProfile).where(DomainEmailProfile.domain == context.domain)
        ).scalar_one_or_none()
        if profile is None or not profile.dominant_pattern:
            return []

        first, last = _name_tokens(context.person)
        local = render_pattern(profile.dominant_pattern, first, last)
        if not local:
            return []

        return [
            ContactCandidate(
                address=f"{local}@{context.domain}",
                person_id=context.person.id,
                strategy=self.key,
                acquisition_method="pattern_inferred",
                confidence=min(self.max_confidence, profile.pattern_confidence),
                evidence_url=None,
                reasoning=(
                    f"generated from {profile.dominant_pattern}, the pattern "
                    f"{profile.pattern_sample_size} observed addresses at "
                    f"{context.domain} agree on — never seen directly"
                ),
                chain=[
                    f"{profile.pattern_sample_size} observed addresses at {context.domain}",
                    f"pattern {profile.dominant_pattern}",
                    "applied to this person's name",
                ],
            )
        ]


#: Ordered by evidence strength, then by cost. Acquisition walks this list and
#: stops as soon as a sufficiently strong contact exists.
class ImprintStrategy(ContactStrategy):
    """Read the statutory imprint the company is legally required to publish.

    Germany and Austria (DDG §5) compel a commercial website to name the
    natural persons authorised to represent the company and to publish contact
    details; France compels naming a directeur de la publication. That makes
    this page unlike a team page: it exists because the law says so, not
    because the company wants to be found, so it is present even on companies
    that publish nothing else about their people.

    **The imprint's own email is the company's mailbox.** It is published so
    that the *company* is reachable, and attaching it to the officer named a
    few lines above would fabricate a personal address that nobody ever
    published. Only an address whose local part matches this person is
    returned, exactly as on any other page.

    The officers themselves are mined during buyer discovery, where a named
    representative becomes a Tier-1 buyer with statutory provenance.
    """

    key = "imprint"
    request_cost = 2
    max_confidence = 0.9

    #: Jurisdictions that compel a named representative on the website.
    COMPELLED_TLDS = frozenset({"de", "at", "ch", "fr", "li"})
    COMPELLED_COUNTRIES = frozenset({"DE", "AT", "CH", "FR", "LI"})

    def applicable(self, context: StrategyContext) -> bool:
        """Only where an imprint is likely, so the budget is not spent guessing.

        Two requests against a US company that has no such page is two requests
        that the personal-site strategy could have used.
        """
        if not context.domain:
            return False
        tld = context.domain.rsplit(".", 1)[-1].lower()
        if tld in self.COMPELLED_TLDS:
            return True
        country = (getattr(context.organization, "country_code", None) or "").upper()
        if country in self.COMPELLED_COUNTRIES:
            return True
        # A .com company operating in Germany still publishes one, and says so
        # by linking it. That link is evidence; a guess is not.
        return bool(self._urls_from_stored(context))

    def _urls_from_stored(self, context: StrategyContext) -> list[str]:
        from app.core.evidence_store import read_document
        from app.extraction.imprint import find_imprint_urls

        for document in context.stored_documents[:8]:
            if document.content_type and "html" not in document.content_type:
                continue
            try:
                html = read_document(document).decode("utf-8", errors="replace")
            except (FileNotFoundError, OSError):
                continue
            urls = find_imprint_urls(html, document.url_canonical)
            if urls:
                return urls
        return []

    def run(self, context: StrategyContext) -> list[ContactCandidate]:
        from app.extraction.emails import extract_emails
        from app.extraction.imprint import conventional_imprint_urls

        urls = self._urls_from_stored(context)
        if not urls:
            urls = conventional_imprint_urls(f"https://{context.domain}/")

        found: list[ContactCandidate] = []
        for url in urls[:3]:
            if not context.spend():
                break
            result = context.fetch(url)
            if result is None or not getattr(result, "ok", False):
                continue

            html = result.text
            context.imprint_html = html  # type: ignore[attr-defined]
            context.imprint_url = result.final_url  # type: ignore[attr-defined]

            for address in extract_emails(html):
                affinity = address_matches_person(address, context.person)
                # The whole point of the guard. An imprint always carries a
                # company mailbox, and a company mailbox is not this person.
                if affinity < 0.6:
                    continue
                candidate = ContactCandidate(
                    address=address,
                    person_id=context.person.id,
                    strategy=self.key,
                    acquisition_method="observed",
                    confidence=min(self.max_confidence, 0.6 + 0.3 * affinity),
                    evidence_url=result.final_url,
                    reasoning=(
                        f"published on the company's statutory imprint at "
                        f"{result.final_url}, and the local part matches this person"
                    ),
                    chain=[f"imprint {result.final_url}"],
                )
                if candidate.is_role_account:
                    continue
                found.append(candidate)

            # The imprint is one page per company; a second path is the same
            # page or nothing.
            break

        return found


STRATEGIES: list[ContactStrategy] = [
    StoredPagesStrategy(),
    ImprintStrategy(),
    PersonPageStrategy(),
    PersonalSiteStrategy(),
    DomainPatternStrategy(),
]


def find_booking_links(html: str) -> list[str]:
    """Scheduling links on a page about a person.

    A decision maker who publishes a booking link has stated exactly how they
    want to be reached, which for outreach purposes is often stronger than an
    address — and for the people whose companies publish no addresses at all,
    it may be the only channel that exists.
    """
    from selectolax.parser import HTMLParser

    if not html:
        return []
    try:
        tree = HTMLParser(html)
    except Exception:  # noqa: BLE001
        return []

    found: list[str] = []
    for anchor in tree.css("a[href]"):
        url = canonical_url(anchor.attributes.get("href") or "")
        if not url:
            continue
        if registrable_domain(url) in BOOKING_HOSTS and url not in found:
            found.append(url)
    return found[:3]


@dataclass
class AcquisitionResult:
    candidates: list[ContactCandidate] = field(default_factory=list)
    #: Scheduling links found on the way. Not addresses, but real channels.
    booking_urls: list[str] = field(default_factory=list)
    strategies_run: list[str] = field(default_factory=list)
    strategies_skipped: list[str] = field(default_factory=list)
    requests_spent: int = 0
    stopped_early: bool = False

    @property
    def best(self) -> ContactCandidate | None:
        if not self.candidates:
            return None
        return sorted(
            self.candidates,
            key=lambda c: (-c.confidence, c.acquisition_method != "observed"),
        )[0]


def acquire_contacts(context: StrategyContext) -> AcquisitionResult:
    """Walk the strategies until a sufficiently strong contact exists."""
    result = AcquisitionResult()
    starting_budget = context.budget_requests

    for strategy in STRATEGIES:
        if not strategy.applicable(context):
            result.strategies_skipped.append(strategy.key)
            continue

        try:
            candidates = strategy.run(context)
        except Exception as exc:  # noqa: BLE001 - one strategy failing must
            # not deny the person every other strategy.
            log.warning(
                "contact.strategy_failed",
                strategy=strategy.key, person=context.person.full_name,
                error=type(exc).__name__, detail=str(exc)[:200],
            )
            result.strategies_skipped.append(f"{strategy.key} (failed)")
            continue

        result.strategies_run.append(strategy.key)
        result.candidates.extend(candidates)

        # Booking links surface on the same pages the strategies fetch, so
        # collecting them costs nothing extra.
        page_html = getattr(context, "person_page_html", None)
        if page_html:
            for url in find_booking_links(page_html):
                if url not in result.booking_urls:
                    result.booking_urls.append(url)

        best = result.best
        if best and best.confidence >= SUFFICIENT_CONFIDENCE:
            # Good enough. Running the rest would spend requests to confirm
            # something already established (spec §18).
            result.stopped_early = True
            break

    result.requests_spent = starting_budget - context.budget_requests
    return result
