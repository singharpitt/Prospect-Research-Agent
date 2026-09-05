"""Recovering organization fields from evidence already on disk.

Nothing here spends a network request. Everything is read from pages the
crawler has already fetched, which is what makes it safe to run over the whole
corpus and cheap to re-run whenever the extractors improve.

**What is deliberately absent matters as much as what is here.** Two fields
were measured and rejected rather than built:

*Company size* from page text matched in 7% of organizations and every match
was wrong — "30,000+ employees" was Staffbase's customer count, "200,000
people" was Redgate's user base. A regex that confidently produces a wrong
headcount is worse than an empty field, because the ICP is size-scoped and the
error is invisible.

*Industry* from meta tags is present on 89% of organizations and is marketing
copy, not a classification: "Try Jimdo, the all-in-one small business solution"
is a description. It is stored as a description, which is what it is, and the
industry field stays empty until something actually classifies.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone

from app.core.geography import CITY_COUNTRY

#: Tokens that end the street portion of an address, so the city is what
#: follows rather than whatever happens to be capitalised.
#: No leading word boundary on purpose. A stripped address glues the street
#: number to the postcode — "Waldhofer Str. 10269123 Heidelberg" is 102 and
#: 69123 run together — and \b refuses to match inside a digit run, so the city
#: was lost on exactly the addresses that needed help most.
_POSTCODE = re.compile(r"(\d{4,5})\s+([A-Z][\w.'-]+(?:\s+[A-Z][\w.'-]+)?)")


#: How many digits a numeric postcode has, by country. Needed because a
#: stripped address glues the street number to the postcode, and a greedy
#: five-digit match then reads Austrian 4020 as 64020 — the "6" is the end of
#: the street number. Where the length is unknown the code is not recorded.
_POSTCODE_DIGITS = {
    "DE": 5, "US": 5, "FR": 5, "IT": 5, "ES": 5, "FI": 5, "TR": 5,
    "AT": 4, "CH": 4, "BE": 4, "DK": 4, "NO": 4, "HU": 4, "AU": 4,
    "NZ": 4, "LU": 4, "SI": 4, "BG": 4, "PT": 4,
}



@dataclass
class FieldValue:
    """One recovered field, with everything needed to judge it."""

    value: str
    source: str
    state: str  # observed | inferred
    confidence: float
    detail: str

    def as_provenance(self) -> dict:
        return {
            "value": self.value,
            "source": self.source,
            "state": self.state,
            "confidence": self.confidence,
            "detail": self.detail,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }


def city_from_address(
    address: str | None, *, country_code: str | None = None
) -> FieldValue | None:
    """The city named in a stored postal address.

    Two readings, in order of certainty. A known city name is unambiguous. A
    postcode followed by a capitalised word is the standard German and Swiss
    shape ("40219 Düsseldorf") and is reliable enough to record as observed,
    because the postcode anchors it — an ordinary capitalised word elsewhere in
    the string would not be.
    """
    if not address:
        return None

    # Undo the newline-stripping that glues lines together, the same damage the
    # country reader has to handle.
    flat = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", address)
    flat = re.sub(r"\s+", " ", flat).strip()

    for city in CITY_COUNTRY:
        if len(city) < 4:
            continue
        if re.search(rf"\b{re.escape(city)}\b", flat, re.IGNORECASE):
            return FieldValue(
                value=city.title(),
                source="postal_address",
                state="observed",
                confidence=0.85,
                detail=f"the stored address names {city.title()}",
            )

    # The postcode fallback only fires when the country is known *and* the
    # digit run matches that country's convention. Without that anchor it reads
    # any number followed by capitalised words as a place: one stored address
    # contained "Summer Release 2022" and produced a city called Summer Release.
    expected = _POSTCODE_DIGITS.get((country_code or "").upper())
    if expected is None:
        return None
    for match in _POSTCODE.finditer(flat):
        digits = match.group(1)
        if len(digits) < expected:
            continue
        candidate = match.group(2).strip()
        if not (2 < len(candidate) <= 40):
            continue
        return FieldValue(
            value=candidate,
            source="postal_address",
            state="observed",
            confidence=0.7,
            detail=f"follows the postcode {digits[-expected:]} in the stored address",
        )
    return None


def description_from_page(html: str, *, source_url: str | None = None) -> FieldValue | None:
    """The company's own one-line description of itself.

    This is *not* an industry and is never stored as one. It is the company's
    marketing summary, which is genuinely useful context on a prospect record
    and completely useless as a classification.

    ``source_url`` is recorded in the provenance so the claim can be checked
    against the page that made it. The caller is responsible for only passing
    pages the company actually published -- this function reads whatever HTML it
    is given and cannot tell whose site it came from.
    """
    from selectolax.parser import HTMLParser

    try:
        tree = HTMLParser(html)
    except Exception:  # noqa: BLE001 - extraction never fails a job
        return None

    for selector, attribute in (
        ('meta[property="og:description"]', "content"),
        ('meta[name="description"]', "content"),
    ):
        node = tree.css_first(selector)
        if node is None:
            continue
        text = (node.attributes.get(attribute) or "").strip()
        text = re.sub(r"\s+", " ", text)
        if 20 <= len(text) <= 400:
            detail = "meta description"
            if source_url:
                detail = f"meta description on {source_url}"
            return FieldValue(
                value=text,
                source="page_metadata",
                state="observed",
                confidence=0.7,
                detail=detail,
            )
    return None


def postal_code_from_address(
    address: str | None, *, country_code: str | None = None
) -> str | None:
    """The postcode in a stored address, when it can be read unambiguously.

    Returns ``None`` rather than a plausible-looking wrong value: a postcode is
    a low-value field and not worth a fabrication.
    """
    if not address:
        return None
    flat = re.sub(r"\s+", " ", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", address))
    match = _POSTCODE.search(flat)
    if not match:
        return None

    digits = match.group(1)
    expected = _POSTCODE_DIGITS.get((country_code or "").upper())
    if expected is None:
        # Unknown convention. Only trust a code that stands on its own.
        return digits if re.search(rf"\b{digits}\b", flat) else None
    if len(digits) == expected:
        return digits
    if len(digits) > expected:
        # The leading digits belong to the street number.
        return digits[-expected:]
    return None
