"""Inferring an organization's own domain from text it published.

The platform requires domain-resolvable organizations, but most free sources
give a company *name* rather than a website. Job postings are the exception:
a company's own careers content routinely links to its privacy policy, product
pages or legal notices on its own domain.

This module turns those links into ranked candidates. It never asserts a
domain -- it proposes them with a reason and a weight, and a later step
verifies the winner over HTTP. Guessing a domain and treating it as fact is how
one company's data ends up attached to another's.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from app.core.normalize import normalize_org_name, registrable_domain

# Domains that appear in company content but never *are* the company: ATS
# vendors, social networks, compliance boilerplate, CDNs, link shorteners.
# Matched on the registrable domain.
NON_COMPANY_DOMAINS: frozenset[str] = frozenset(
    {
        # ATS and job boards
        "greenhouse.io", "boards.greenhouse.io", "lever.co", "ashbyhq.com",
        "workable.com", "smartrecruiters.com", "recruitee.com", "bamboohr.com",
        "jobvite.com", "icims.com", "workday.com", "myworkdayjobs.com",
        "personio.de", "teamtailor.com", "breezy.hr", "applytojob.com",
        "indeed.com", "glassdoor.com", "ziprecruiter.com", "monster.com",
        "linkedin.com", "otta.com", "wellfound.com", "angel.co",
        # Social and media
        "twitter.com", "x.com", "facebook.com", "instagram.com", "youtube.com",
        "tiktok.com", "medium.com", "substack.com", "reddit.com", "github.com",
        "gitlab.com", "bsky.app", "threads.net", "vimeo.com", "spotify.com",
        # Compliance / legal boilerplate that appears in almost every posting
        "eeoc.gov", "dol.gov", "uscis.gov", "ada.gov", "gov.uk", "europa.eu",
        "justice.gov", "ftc.gov", "hhs.gov", "irs.gov", "ca.gov", "ny.gov",
        # Infrastructure, standards, docs
        "google.com", "gstatic.com", "googleapis.com", "gravatar.com",
        "w3.org", "schema.org", "creativecommons.org", "adobe.com",
        "microsoft.com", "apple.com", "amazon.com", "cloudfront.net",
        "amazonaws.com", "akamaized.net", "typeform.com", "docusign.net",
        "calendly.com", "zoom.us", "notion.so", "airtable.com", "docsend.com",
        # Shorteners — resolve to something else entirely
        "bit.ly", "t.co", "lnkd.in", "goo.gl", "tinyurl.com", "ow.ly",
    }
)

# Suffixes that are shared hosting rather than an organization's own domain.
SHARED_HOSTING_SUFFIXES: tuple[str, ...] = (
    ".github.io", ".gitlab.io", ".netlify.app", ".vercel.app", ".herokuapp.com",
    ".wordpress.com", ".wixsite.com", ".squarespace.com", ".webflow.io",
    ".myshopify.com", ".blogspot.com", ".notion.site", ".pages.dev",
)

_URL_RE = re.compile(r"https?://[^\s\"'<>\)\]]+", re.IGNORECASE)
# Bare domains in text, e.g. "visit acme.com" — weaker evidence than a link.
_BARE_DOMAIN_RE = re.compile(
    r"\b((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24})\b", re.IGNORECASE
)


@dataclass
class DomainHint:
    """A proposed domain with the reason it was proposed."""

    hostname: str
    registrable: str
    weight: float
    reason: str
    occurrences: int = 1
    sample_urls: list[str] = field(default_factory=list)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"DomainHint({self.registrable!r}, {self.weight:.2f}, {self.reason})"


def is_plausible_company_domain(registrable: str) -> bool:
    """Filter out domains that cannot be a company's own site."""
    if not registrable or "." not in registrable:
        return False
    if registrable in NON_COMPANY_DOMAINS:
        return False
    if any(registrable.endswith(suffix) for suffix in SHARED_HOSTING_SUFFIXES):
        return False
    # Government and academic domains belong to institutions we are not
    # discovering through ATS boards, and they generate constant boilerplate
    # noise in job postings.
    if registrable.endswith((".gov", ".mil", ".edu", ".ac.uk", ".gov.uk", ".gov.au")):
        return False
    return True


def extract_domains(text: str, *, from_links: bool = True) -> Counter[str]:
    """Count registrable domains appearing in a block of text."""
    if not text:
        return Counter()

    counts: Counter[str] = Counter()
    pattern = _URL_RE if from_links else _BARE_DOMAIN_RE

    for match in pattern.finditer(text):
        raw = match.group(0)
        registrable = registrable_domain(raw)
        if registrable and is_plausible_company_domain(registrable):
            counts[registrable] += 1

    return counts


def _name_affinity(company_name: str, registrable: str) -> float:
    """How much the domain looks like it belongs to this company.

    A bonus, never a requirement: plenty of legitimate companies have a domain
    that shares no letters with their legal name, so absence of affinity must
    not disqualify a candidate that the text otherwise supports.
    """
    normalized = normalize_org_name(company_name).replace(" ", "")
    label = registrable.split(".")[0]
    if not normalized or not label:
        return 0.0
    if label == normalized:
        return 1.0
    if label in normalized or normalized in label:
        return 0.6

    from rapidfuzz import fuzz

    ratio = fuzz.ratio(label, normalized) / 100.0
    return max(0.0, (ratio - 0.5) * 1.2)


def infer_domains(
    company_name: str,
    texts: list[str],
    *,
    max_candidates: int = 5,
) -> list[DomainHint]:
    """Rank candidate domains for a company from text it published.

    Ranking combines how often a domain appears across *distinct* documents --
    a domain linked from twenty job postings is far better evidence than one
    linked from a single posting -- with how much the domain resembles the
    company name.
    """
    if not texts:
        return []

    # Count documents containing each domain, not raw occurrences: a single
    # posting that links its privacy policy six times should not outrank a
    # domain that appears once in each of six postings.
    document_counts: Counter[str] = Counter()
    total_occurrences: Counter[str] = Counter()
    samples: dict[str, list[str]] = {}

    for text in texts:
        found = extract_domains(text)
        for registrable, count in found.items():
            document_counts[registrable] += 1
            total_occurrences[registrable] += count
            if registrable not in samples:
                match = _URL_RE.search(text)
                samples[registrable] = [match.group(0)[:300]] if match else []

    if not document_counts:
        return []

    document_total = max(1, len(texts))
    hints: list[DomainHint] = []

    for registrable, doc_count in document_counts.items():
        prevalence = doc_count / document_total
        affinity = _name_affinity(company_name, registrable)
        # Prevalence dominates; name affinity breaks ties and rewards the
        # obvious case without being able to invent a winner on its own.
        weight = min(1.0, 0.7 * prevalence + 0.3 * affinity)
        reasons = []
        if prevalence >= 0.5:
            reasons.append(f"linked from {doc_count}/{document_total} documents")
        else:
            reasons.append(f"linked from {doc_count} document(s)")
        if affinity >= 0.6:
            reasons.append("domain matches company name")

        hints.append(
            DomainHint(
                hostname=registrable,
                registrable=registrable,
                weight=round(weight, 4),
                reason="; ".join(reasons),
                occurrences=total_occurrences[registrable],
                sample_urls=samples.get(registrable, []),
            )
        )

    hints.sort(key=lambda h: (h.weight, h.occurrences), reverse=True)
    return hints[:max_candidates]
