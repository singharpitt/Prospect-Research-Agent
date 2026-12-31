"""Extracting an organization's contact details from its own pages.

Phone numbers, postal addresses and general contact mailboxes. Like the people
extractor this runs over pages the pipeline already fetched, and like the email
waterfall it refuses to guess: a number that will not parse and validate for a
plausible country is discarded rather than stored in whatever shape it was
found.

Phone parsing uses Google's libphonenumber (via ``phonenumbers``). Writing
per-country regexes for twenty markets is a losing game — the library already
knows which prefixes are real, which are mobile, and how to render E.164.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberType
from selectolax.parser import HTMLParser

from app.core.geography import CITY_COUNTRY

EXTRACTOR_VERSION = "1"

# Link paths that lead to a page carrying contact details.
CONTACT_PATH_PATTERNS = [
    r"/contact-?us?/?$", r"/contact/?$", r"/get-in-touch/?$",
    r"/reach-us/?$", r"/offices?/?$", r"/locations?/?$", r"/imprint/?$",
    r"/impressum/?$", r"/legal-?notice/?$", r"/mentions-legales/?$",
]
_CONTACT_PATH_RE = [re.compile(p, re.IGNORECASE) for p in CONTACT_PATH_PATTERNS]

CONTACT_LINK_TEXT = re.compile(
    r"\b(contact( us)?|get in touch|reach us|offices?|locations?|"
    r"impressum|imprint|legal notice|mentions l[ée]gales)\b",
    re.IGNORECASE,
)

# Countries to try when a number is written without an international prefix.
# Ordered by how much of this pipeline's ICP they represent.
DEFAULT_REGIONS = ["US", "GB", "FR", "DE", "CH", "AU", "CA", "NL", "IE", "SE", "ES", "IT"]

# Numbers that are real but useless as a business contact.
_PREMIUM_OR_TOLL_PREFIXES = ("+1900", "+1976")

_TEL_HREF_RE = re.compile(r"^tel:(.+)$", re.IGNORECASE)
# Loose candidate matcher; libphonenumber does the actual validation.
_PHONE_CANDIDATE_RE = re.compile(
    r"(?:\+|00)\d[\d\s().\-]{6,20}\d|\(?\d{2,5}\)?[\s.\-]\d{3,4}[\s.\-]\d{3,5}"
)

#: "01-07-2017", the GST date on every supplier page, is a valid Italian number.
_DATE = re.compile(r"\d{1,2}[-/. ]\d{1,2}[-/. ](?:19|20)\d{2}")

# Sequences that match the loose pattern but are not phone numbers.
# Company registration numbers, VAT numbers and IBANs have the same shape as
# phone numbers and sit next to them in footers. Observed live: a UK company
# registration number parsed as a valid French landline.
_NOT_A_PHONE_CONTEXT = re.compile(
    r"(vat|v\.a\.t|tva|ust[- ]?id|mwst"
    r"|compan(y|ies)\s+(no|number|registration|reg)"
    r"|regist(ered|ration)\s*(no|number|in)?"
    r"|\breg\.?\s*no"
    r"|siret|siren|abn|acn|uid|ein|duns"
    r"|isbn|iban|bic|swift|sort\s*code|account\s*(no|number)"
    r"|invoice|purchase\s*order|\border\s*(no|number)"
    r"|version|copyright|©|charity)",
    re.IGNORECASE,
)


@dataclass
class PhoneCandidate:
    e164: str
    display: str
    country_code: str | None
    number_type: str
    confidence: float
    locator: str
    context: str | None = None


@dataclass
class ContactDetails:
    phones: list[PhoneCandidate] = field(default_factory=list)
    emails: set[str] = field(default_factory=set)
    addresses: list[str] = field(default_factory=list)


def _clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _describe_type(number) -> str:
    kind = phonenumbers.number_type(number)
    return {
        PhoneNumberType.MOBILE: "mobile",
        PhoneNumberType.FIXED_LINE: "fixed_line",
        PhoneNumberType.FIXED_LINE_OR_MOBILE: "fixed_or_mobile",
        PhoneNumberType.TOLL_FREE: "toll_free",
        PhoneNumberType.VOIP: "voip",
        PhoneNumberType.SHARED_COST: "shared_cost",
        PhoneNumberType.PREMIUM_RATE: "premium_rate",
    }.get(kind, "unknown")


def parse_phone(
    raw: str, *, hint_regions: list[str] | None = None, locator: str = "text"
) -> PhoneCandidate | None:
    """Parse and validate one candidate string.

    Returns None unless libphonenumber considers it a *valid* number for some
    plausible region — not merely well-shaped. An invalid number stored as a
    contact is worse than an empty field, because it looks actionable.
    """
    text = _clean(raw)
    if not text or len(text) > 40:
        return None

    regions: list[str | None] = [None]  # try as an international number first
    regions += hint_regions or []
    # Where the country is known, digits that are no number there are not a
    # foreign number either: Indian mobiles were being stored as French ones.
    if not hint_regions:
        regions += DEFAULT_REGIONS

    for region in regions:
        try:
            number = phonenumbers.parse(text, region)
        except NumberParseException:
            continue
        if not phonenumbers.is_valid_number(number):
            continue

        e164 = phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
        if e164.startswith(_PREMIUM_OR_TOLL_PREFIXES):
            return None

        country = phonenumbers.region_code_for_number(number)
        # A number parsed only by falling back through the region list is less
        # certain than one that carried its own country code.
        confidence = 0.9 if text.startswith(("+", "00")) else 0.6
        if region is not None and hint_regions and region in hint_regions:
            confidence = max(confidence, 0.75)

        return PhoneCandidate(
            e164=e164,
            display=phonenumbers.format_number(
                number, phonenumbers.PhoneNumberFormat.INTERNATIONAL
            ),
            country_code=country,
            number_type=_describe_type(number),
            confidence=confidence,
            locator=locator,
            context=text,
        )

    return None


def _match_numbers_in(
    text: str, hint_regions: list[str], locator: str
) -> list[PhoneCandidate]:
    """Find phone numbers in a block of text.

    Uses libphonenumber's own matcher rather than a hand-written regex. A
    regex has to encode every national grouping convention, and mine missed
    the two-digit grouping used across France, Germany and Switzerland
    ("01 42 68 53 00") while over-matching across element boundaries. The
    matcher already knows all of this, and validates as it goes.
    """
    found: list[PhoneCandidate] = []
    seen: set[str] = set()

    # None means "international format only", which is the highest-confidence
    # reading and is tried first.
    regions: list[str | None] = [None]
    regions += [r for r in hint_regions if r]
    if len(regions) == 1:
        regions += DEFAULT_REGIONS

    for region in regions:
        try:
            matches = list(
                phonenumbers.PhoneNumberMatcher(
                    text, region, leniency=phonenumbers.Leniency.VALID
                )
            )
        except (NumberParseException, UnicodeError, ValueError):
            # Narrow on purpose. A blanket `except Exception` here previously
            # swallowed an AttributeError from a mis-named constant, so the
            # matcher silently found nothing and every page-text number was
            # lost without a single error surfacing.
            continue

        for match in matches:
            if _DATE.fullmatch(match.raw_string.strip()):
                continue
            number = match.number
            if not phonenumbers.is_valid_number(number):
                continue
            e164 = phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
            if e164 in seen or e164.startswith(_PREMIUM_OR_TOLL_PREFIXES):
                continue
            seen.add(e164)
            found.append(
                PhoneCandidate(
                    e164=e164,
                    display=phonenumbers.format_number(
                        number, phonenumbers.PhoneNumberFormat.INTERNATIONAL
                    ),
                    country_code=phonenumbers.region_code_for_number(number),
                    number_type=_describe_type(number),
                    # A number that carried its own country code is stronger
                    # evidence than one read under an assumed region.
                    confidence=0.9 if region is None else 0.65,
                    locator=locator,
                )
            )

        # Stop at the first region that found anything: continuing would
        # reinterpret the same digits under other national plans and invent
        # numbers that are not on the page.
        if found:
            break

    return found


def extract_contact_details(
    html: str, *, country_hint: str | None = None
) -> ContactDetails:
    """Pull phone numbers, mailboxes and addresses out of a page."""
    details = ContactDetails()
    if not html:
        return details

    try:
        tree = HTMLParser(html)
    except Exception:  # noqa: BLE001 - hostile input
        return details

    hints = [country_hint] if country_hint else []
    seen: set[str] = set()

    def add(candidate: PhoneCandidate | None) -> None:
        if candidate and candidate.e164 not in seen:
            seen.add(candidate.e164)
            details.phones.append(candidate)

    # 1. tel: links — the company stating the number in machine-readable form.
    for anchor in tree.css("a[href]"):
        href = anchor.attributes.get("href") or ""
        match = _TEL_HREF_RE.match(href.strip())
        if match:
            candidate = parse_phone(match.group(1), hint_regions=hints, locator="a[href^=tel:]")
            if candidate:
                candidate.confidence = min(1.0, candidate.confidence + 0.1)
                add(candidate)

    # 2. Structured data.
    for node in tree.css('[itemprop="telephone"], [property="telephone"]'):
        text = _clean(node.text(deep=True, separator=" ")) or (
            node.attributes.get("content") or ""
        )
        add(parse_phone(text, hint_regions=hints, locator="microdata telephone"))

    body = tree.body or tree.root
    if body is None:
        return details

    # 3. Free text, scanned **per element** rather than over the flattened
    #    page. Flattening lets a candidate run past the end of its own element:
    #    "+44 20 7946 0958" followed by "12 Bahnhofstrasse" was matched as
    #    "+44 20 7946 0958 12", which then failed validation and was silently
    #    dropped. An element is also the right scope for the context guard,
    #    since a registration number sits in its own line.
    scanned = 0
    for node in body.traverse(include_text=False):
        if scanned > 4000:
            break
        element_text = _clean(node.text(deep=False))
        if not element_text or len(element_text) > 300:
            continue
        scanned += 1

        if _NOT_A_PHONE_CONTEXT.search(element_text):
            continue

        for candidate in _match_numbers_in(element_text, hints, f"{node.tag} text"):
            candidate.context = element_text[:200]
            add(candidate)

    from app.extraction.emails import extract_emails

    details.emails = extract_emails(html)
    details.addresses = _extract_addresses(tree)
    return details


_POSTAL_RE = re.compile(
    r"\b("
    r"[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}"          # UK
    r"|\d{5}(?:-\d{4})?"                            # US / FR / DE
    r"|\d{4}\s?[A-Z]{2}"                            # NL
    r"|CH-\d{4}|\d{4}"                              # CH / AU
    r")\b"
)


#: Words that appear in marketing prose and never in a postal address. The
#: structured path trusted whatever sat inside an <address> element or an
#: itemprop, and one site's press headline — "Airbnb announces the Airbnb 2022
#: Summer Release: The biggest..." — was stored as a headquarters address,
#: whose "2022" then read as a postcode and "Summer Release" as a city.
_PROSE_MARKERS = re.compile(
    r"(announc|introduc|discover|learn more|read more|sign up|subscribe|"
    r"cookie|privacy polic|terms of|all rights reserved|©|\bblog\b|"
    r"\bwe(?:'re| are)\b|\bour \w+ (?:is|are)\b)",
    re.IGNORECASE,
)


def _reads_like_an_address(text: str) -> bool:
    """Is this a postal address rather than a sentence about the company?

    Requires a positive signal — a known city or something postcode-shaped —
    and the absence of prose. Both halves are needed: a press release can carry
    a four-digit year that looks like a postcode, and a real address can be as
    terse as a street and a town.
    """
    if _PROSE_MARKERS.search(text):
        return False
    lowered = text.lower()
    has_city = any(city in lowered for city in CITY_COUNTRY)
    return bool(has_city or _POSTAL_RE.search(text))


def _extract_addresses(tree: HTMLParser) -> list[str]:
    """Collect address-shaped blocks.

    Structured markup first; otherwise a short block containing both a known
    city and something postcode-shaped. Deliberately shallow — full address
    parsing is its own problem, and a raw block is honest about what was seen.
    """
    found: list[str] = []

    for node in tree.css('address, [itemtype*="PostalAddress"], [itemprop="address"]'):
        text = _clean(node.text(deep=True, separator=" "))
        if 10 < len(text) < 300 and _reads_like_an_address(text):
            found.append(text)

    if found:
        return found[:5]

    body = tree.body or tree.root
    if body is None:
        return []

    for node in body.css("p, div, li, footer"):
        text = _clean(node.text(deep=False))
        if not (15 < len(text) < 200):
            continue
        lowered = text.lower()
        if not any(city in lowered for city in CITY_COUNTRY):
            continue
        if not _POSTAL_RE.search(text):
            continue
        found.append(text)
        if len(found) >= 5:
            break

    return found


def find_contact_page_urls(html: str, base_url: str, *, limit: int = 2) -> list[str]:
    """Rank links that lead to contact details."""
    from urllib.parse import urljoin, urlsplit

    if not html:
        return []
    try:
        tree = HTMLParser(html)
    except Exception:  # noqa: BLE001
        return []

    base_host = (urlsplit(base_url).hostname or "").removeprefix("www.")
    scored: dict[str, float] = {}

    for anchor in tree.css("a[href]"):
        href = anchor.attributes.get("href") or ""
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        absolute = urljoin(base_url, href)
        parts = urlsplit(absolute)
        if parts.scheme not in ("http", "https"):
            continue
        if (parts.hostname or "").removeprefix("www.") != base_host:
            continue

        path = parts.path or "/"
        score = 0.0
        if any(pattern.search(path) for pattern in _CONTACT_PATH_RE):
            score += 1.0
        if CONTACT_LINK_TEXT.search(_clean(anchor.text(deep=True, separator=" "))):
            score += 0.4
        if score > 0:
            url = parts._replace(query="", fragment="").geturl()
            scored[url] = max(scored.get(url, 0.0), score)

    return [url for url, _ in sorted(scored.items(), key=lambda kv: -kv[1])][:limit]
