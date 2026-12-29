"""Finding email addresses in already-fetched pages.

Deliberately runs over **stored** documents rather than fetching anything. The
pages this needs — the homepage, the team page — were already retrieved during
domain verification and buyer discovery, and re-reading them costs no network,
no source load and no block risk (spec §17). That is the whole argument for
keeping raw evidence.
"""

from __future__ import annotations

import re

from selectolax.parser import HTMLParser

from app.core.normalize import normalize_hostname

EXTRACTOR_VERSION = "1"

#: Used only on the no-parse fallback path, so that removing markup separates
#: adjacent text rather than joining it.
_TAG_RE = re.compile(r"<[^>]*>")

_EMAIL_RE = re.compile(
    r"\b[a-zA-Z0-9._%+\-]{1,64}@[a-zA-Z0-9.\-]{1,255}\.[a-zA-Z]{2,24}\b"
)

# Sites obfuscate addresses to defeat naive scrapers. These are the forms that
# actually occur; anything more exotic is left alone rather than guessed at.
_OBFUSCATION_PATTERNS = [
    (re.compile(r"\s*\[\s*at\s*\]\s*", re.IGNORECASE), "@"),
    (re.compile(r"\s*\(\s*at\s*\)\s*", re.IGNORECASE), "@"),
    (re.compile(r"\s+at\s+(?=[a-z0-9.\-]+\s*(\[|\()?\s*dot)", re.IGNORECASE), "@"),
    (re.compile(r"\s*\[\s*dot\s*\]\s*", re.IGNORECASE), "."),
    (re.compile(r"\s*\(\s*dot\s*\)\s*", re.IGNORECASE), "."),
    (re.compile(r"\s+dot\s+", re.IGNORECASE), "."),
]

# Addresses that belong to the page's tooling, not the company.
_IGNORED_DOMAINS = frozenset(
    {
        "example.com", "example.org", "domain.com", "yourdomain.com",
        "sentry.io", "wixpress.com", "squarespace.com", "godaddy.com",
        "email.com", "company.com", "acme.com",
        "address.com",
    }
)
_IGNORED_LOCAL_PREFIXES = ("noreply", "no-reply", "donotreply", "mailer-daemon")

# Fragments of JSON/JS escaping that the regex happily absorbs into a local
# part. Observed live: "u003esales@stripe.com" — the \u003e ("&gt;") of an
# escaped HTML tag inside embedded JSON.
_ESCAPE_ARTEFACT_RE = re.compile(
    r"^(u00[0-9a-f]{2}|x[0-9a-f]{2}|amp|quot|lt|gt|nbsp|039|8217)", re.IGNORECASE
)

# Machine addresses: bounce handlers, per-message tracking, ESP subdomains.
# They deliver perfectly and reach nobody.
_MACHINE_LOCAL_RE = re.compile(r"^[0-9a-f]{16,}$|^[a-z0-9]{20,}$", re.IGNORECASE)
_MACHINE_SUBDOMAINS = (
    "mail.", "email.", "e.", "d.", "m.", "click.", "link.", "track.",
    "send.", "mailer.", "notify.", "bounce.", "reply.", "inbound.",
)

# Placeholder addresses from documentation and code samples. A vendor's API
# docs are full of realistic-looking people who do not exist.
_SAMPLE_LOCAL_PARTS = frozenset(
    {
        "jenny.rosen", "jane.doe", "john.doe", "jane.smith", "john.smith",
        "jane.diaz", "test", "testing", "sample", "example", "demo",
        "user", "username", "customer", "someone", "yourname", "your.name",
        "first.last", "firstname.lastname", "foo", "bar", "baz", "changeme",
    }
)

# What a sign-up form shows as its hint. Only on a free provider: "email@" is a
# real shared mailbox at plenty of small companies.
_FORM_HINTS = frozenset(
    f"{local}@{domain}"
    for local in ("email", "name", "you", "your", "yourname", "me")
    for domain in ("gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "yahoo.com")
)

# File extensions that the address regex matches inside asset filenames.
_ASSET_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js")


def _deobfuscate(text: str) -> str:
    for pattern, replacement in _OBFUSCATION_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def extract_emails(html: str, *, restrict_to_domain: str | None = None) -> set[str]:
    """Pull email addresses out of a page.

    ``restrict_to_domain`` keeps only addresses on the company's own domain,
    which removes the large majority of false positives — vendor support
    addresses, compliance contacts and testimonial authors all live elsewhere.
    """
    if not html:
        return set()

    found: set[str] = set()

    try:
        tree = HTMLParser(html)
    except Exception:  # noqa: BLE001 - hostile input
        tree = None

    if tree is not None:
        # mailto: links first: unambiguous, and never obfuscated.
        for anchor in tree.css('a[href^="mailto:"]'):
            href = anchor.attributes.get("href") or ""
            address = href[7:].split("?")[0].strip()
            if address:
                found.add(address.lower())

        body = tree.body or tree.root
        # `separator` is not cosmetic. Without it selectolax joins descendant
        # text with nothing between, so adjacent elements weld into one run and
        # the regex reads straight across the boundary: a name in the cell above
        # an address produced "directorroisin@dynamo.ie", and the name below it
        # produced "roisin@dynamo.iesiobhan". Both are manufactured strings that
        # never appeared on the page. An element boundary is a token boundary.
        text = body.text(deep=True, separator=" ") if body is not None else ""
    else:
        # No parse: fall back to the raw markup, where tags themselves separate
        # adjacent text. Stripping them without a separator would recreate the
        # welding this guard exists to prevent.
        text = _TAG_RE.sub(" ", html)

    text = _deobfuscate(text[:400_000])
    for match in _EMAIL_RE.finditer(text):
        found.add(match.group(0).lower())

    return {
        address
        for address in found
        if _is_plausible(address, restrict_to_domain)
    }


def _is_plausible(address: str, restrict_to_domain: str | None) -> bool:
    if address.count("@") != 1:
        return False
    local_part, _, domain = address.partition("@")
    if not local_part or not domain:
        return False
    if address in _FORM_HINTS:
        return False
    if address.endswith(_ASSET_SUFFIXES):
        return False
    if any(local_part.startswith(prefix) for prefix in _IGNORED_LOCAL_PREFIXES):
        return False
    if _ESCAPE_ARTEFACT_RE.match(local_part):
        return False
    if _MACHINE_LOCAL_RE.match(local_part):
        return False
    if local_part in _SAMPLE_LOCAL_PARTS:
        return False

    normalized_domain = normalize_hostname(domain)
    if not normalized_domain or normalized_domain in _IGNORED_DOMAINS:
        return False
    # An address on a sending subdomain is infrastructure, not a person.
    if any(normalized_domain.startswith(prefix) for prefix in _MACHINE_SUBDOMAINS):
        return False

    if restrict_to_domain:
        target = normalize_hostname(restrict_to_domain)
        if target and not (
            normalized_domain == target or normalized_domain.endswith("." + target)
        ):
            return False

    return True
