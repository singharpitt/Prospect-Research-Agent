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
        # Recruiting CRMs and assessment tools. These appear in almost every
        # posting from companies that use them and would otherwise outrank the
        # company's own domain on prevalence alone.
        "gem.com", "goodtime.io", "hired.com", "codility.com", "hackerrank.com",
        "karat.com", "codesignal.com", "woven.teams", "metaview.ai",
        "checkr.com", "sterlingcheck.com", "hireright.com", "gusto.com",
        "rippling.com", "justworks.com", "sequoia.com", "lattice.com",
        "cultureamp.com", "15five.com", "greenhouse.com",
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

# Suffixes that are essentially never a company's primary site. A company
# that owns acme.careers owns acme.com; the careers domain is a satellite.
# Observed live: instacart.careers and dropbox.jobs beat the real domains on
# prevalence because postings link them constantly.
SATELLITE_SUFFIXES: frozenset[str] = frozenset(
    {
        "careers", "jobs", "legal", "help", "support", "status", "blog",
        "docs", "dev", "tech", "engineering", "design", "community",
        "events", "shop", "store", "app", "cdn", "media", "press",
    }
)

# Ranked preference among suffixes when the same label appears under several.
# ".com" outranks ".io" outranks a country code outranks a satellite suffix.
_SUFFIX_RANK: dict[str, int] = {"com": 0, "co": 1, "io": 2, "ai": 3, "net": 4, "org": 5}
_SATELLITE_RANK = 90
_DEFAULT_RANK = 10


def suffix_rank(registrable: str) -> int:
    """Lower is more likely to be the company's primary site."""
    parts = registrable.split(".")
    suffix = ".".join(parts[1:]) if len(parts) > 1 else ""
    if suffix in SATELLITE_SUFFIXES:
        return _SATELLITE_RANK
    return _SUFFIX_RANK.get(suffix, _DEFAULT_RANK)


def domain_label(registrable: str) -> str:
    """The part before the public suffix: ``acme`` in ``acme.co.uk``."""
    return registrable.split(".")[0] if registrable else ""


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

    Four signals, in decreasing order of reliability:

    1. **Name match.** The domain label equalling the normalised company name
       is very high precision -- ``figma.com`` for Figma. Weighted heavily
       because the alternative failure (a vendor domain linked from every
       posting) is common and this is what distinguishes it.
    2. **Prevalence.** How many *distinct* postings link it. A domain in
       twenty postings is better evidence than one in a single posting, but
       prevalence alone picks the company's recruiting CRM, so it cannot
       dominate.
    3. **Suffix quality.** Among domains sharing a label, ``.com`` beats
       ``.jobs``. A satellite suffix is penalised outright: a company that owns
       ``acme.careers`` owns ``acme.com``.
    4. **Derived candidates.** If a label appears only under a satellite suffix
       -- ``dropbox.tech``, ``dropbox.jobs`` -- the ``.com`` form is proposed
       even though nothing linked it, because one cheap HTTP check is worth far
       more than leaving the company domain-unresolved.

    Nothing here asserts a domain. Verification decides; this only ranks what
    is worth checking.
    """
    normalized_company = normalize_org_name(company_name).replace(" ", "")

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

    # --- Derived candidates -------------------------------------------------
    derived: set[str] = set()
    observed_labels = {domain_label(d) for d in document_counts}
    for label in observed_labels:
        if not label:
            continue
        # Only derive for a label we have reason to associate with this company:
        # either it matches the name, or every observed form of it is a
        # satellite. Deriving indiscriminately would propose a .com for every
        # vendor mentioned in a posting.
        forms = [d for d in document_counts if domain_label(d) == label]
        all_satellite = all(suffix_rank(d) == _SATELLITE_RANK for d in forms)
        matches_name = label == normalized_company
        if not (all_satellite or matches_name):
            continue
        for suffix in ("com", "io", "ai", "co"):
            proposal = f"{label}.{suffix}"
            if proposal not in document_counts and is_plausible_company_domain(proposal):
                derived.add(proposal)
                break  # one derived form per label is enough to probe

    if normalized_company and normalized_company not in observed_labels:
        proposal = f"{normalized_company}.com"
        if is_plausible_company_domain(proposal):
            derived.add(proposal)

    if not document_counts and not derived:
        return []

    document_total = max(1, len(texts))
    hints: list[DomainHint] = []

    for registrable in set(document_counts) | derived:
        is_derived = registrable in derived and registrable not in document_counts
        doc_count = document_counts.get(registrable, 0)
        prevalence = doc_count / document_total
        affinity = _name_affinity(company_name, registrable)
        rank = suffix_rank(registrable)

        if is_derived:
            # Unlinked, so it has no prevalence evidence at all. Its whole case
            # is the name match, and it must rank below anything observed with
            # comparable affinity.
            weight = 0.30 * affinity
            reasons = ["derived from the company name; not linked directly"]
        else:
            weight = 0.45 * affinity + 0.40 * prevalence
            reasons = [
                f"linked from {doc_count}/{document_total} documents"
                if prevalence < 0.5
                else f"linked from {doc_count}/{document_total} documents"
            ]
            if affinity >= 0.99:
                reasons.append("domain matches the company name exactly")
            elif affinity >= 0.6:
                reasons.append("domain resembles the company name")

        if rank == _SATELLITE_RANK:
            # A careers or docs domain is a satellite of the real one.
            weight *= 0.35
            reasons.append("satellite suffix, not a primary corporate domain")
        elif rank <= 1:
            weight += 0.10

        hints.append(
            DomainHint(
                hostname=registrable,
                registrable=registrable,
                weight=round(max(0.0, min(1.0, weight)), 4),
                reason="; ".join(reasons),
                occurrences=total_occurrences.get(registrable, 0),
                sample_urls=samples.get(registrable, []),
            )
        )

    hints.sort(key=lambda h: (-h.weight, suffix_rank(h.registrable), -h.occurrences))
    return hints[:max_candidates]
