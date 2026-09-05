"""Company facts the company itself published as structured data.

`schema.org` `Organization` and `LocalBusiness` blocks are the company stating
its own name, address, phone, size and founding date in machine-readable form.
Measured on the corpus, **50 of 74** organizations with company-owned pages
carry one, and none of it had ever been read.

Three properties make this the cheapest enrichment available:

* it costs **no network request** -- the pages are already on disk;
* it is *self-declared*, so it is `observed` rather than inferred; and
* it is structured, so nothing has to be guessed out of prose. That matters
  because guessing out of prose is exactly what was measured and rejected
  before: "30,000+ employees" was a customer count and "200,000 people" a user
  base (D-038).

**What this module refuses to do** is as important as what it extracts.
`sameAs` is a *company* profile and never a person's professional URL.
`numberOfEmployees` is read only from the structured field, never from text.
Industry is only recorded when the markup states a category, never from a
description -- a marketing slogan is a description, and it is stored as one.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from app.core.org_enrichment import FieldValue

#: The types that describe the company whose page this is.
_COMPANY_TYPES = frozenset({"Organization", "LocalBusiness", "Corporation"})

#: `LocalBusiness` subtypes state a real category. `Organization` and the
#: generic `LocalBusiness` do not -- they say "a company", which is not an
#: industry -- so they are excluded rather than recorded as one.
_GENERIC_TYPES = frozenset(
    {"organization", "localbusiness", "corporation", "thing", "webpage", "website"}
)

#: Types that describe something other than a business category. `Person` is
#: the one that mattered: a node typed ["Person", "Organization"] stored an
#: industry of "Person".
_NOT_A_BUSINESS_TYPE = frozenset(
    {"person", "webpage", "website", "article", "blogposting", "breadcrumblist",
     "searchaction", "imageobject", "logo", "place", "postaladdress", "brand"}
)

#: schema.org business categories that genuinely name an industry. A closed
#: vocabulary rather than "anything that is not generic", so an unrecognised
#: type leaves the field unknown instead of inventing a category.
_BUSINESS_TYPES = frozenset(
    {
        "professionalservice", "softwarecompany", "designagency", "advertisingagency",
        "marketingagency", "webdesigncompany", "consultingservice", "financialservice",
        "legalservice", "medicalbusiness", "homeandconstructionbusiness",
        "automotivebusiness", "foodestablishment", "lodgingbusiness", "store",
        "educationalorganization", "ngo", "governmentorganization", "sportsorganization",
        "medicalorganization", "newsmediaorganization", "performingroup",
        "realestateagent", "travelagency", "employmentagency", "insuranceagency",
        "accountingservice", "internetcafe", "entertainmentbusiness",
        "healthandbeautybusiness", "emergencyservice", "childcare", "library",
    }
)

#: Units that mean "people". Anything else on a `numberOfEmployees` value --
#: customers, users, projects -- means the number counts something else.
_EMPLOYEE_UNITS = frozenset(
    {"c62", "employee", "employees", "people", "person", "persons", "staff", "fte"}
)

#: Hosts that are a company's social presence, not an industry or a person.
_SOCIAL = (
    "twitter.com", "x.com", "linkedin.com", "facebook.com", "instagram.com",
    "youtube.com", "vimeo.com", "tiktok.com", "pinterest.com", "github.com",
    "xing.com", "threads.net", "bsky.app", "medium.com", "flickr.com",
)

#: Bounds on how far into one document to walk. A page is allowed to be odd;
#: it is not allowed to cost unbounded CPU or memory.
_MAX_JSON_DEPTH = 8
_MAX_JSON_NODES = 2_000


@dataclass
class CompanyFacts:
    """What one page's structured data says about the company.

    Every field is a :class:`FieldValue`, so provenance travels with the value
    and nothing can be stored without it.
    """

    name: FieldValue | None = None
    description: FieldValue | None = None
    address: FieldValue | None = None
    postal_code: FieldValue | None = None
    city: FieldValue | None = None
    country_code: FieldValue | None = None
    telephone: FieldValue | None = None
    email: FieldValue | None = None
    founded_year: FieldValue | None = None
    employee_count: FieldValue | None = None
    industry: FieldValue | None = None
    #: Company social/profile URLs. Never a person's professional URL.
    company_profiles: list[str] = field(default_factory=list)

    def populated(self) -> list[str]:
        return [
            name
            for name in (
                "name", "description", "address", "postal_code", "city",
                "country_code", "telephone", "email", "founded_year",
                "employee_count", "industry",
            )
            if getattr(self, name) is not None
        ] + (["company_profiles"] if self.company_profiles else [])


def _blocks(html: str) -> Iterable[Any]:
    """Every JSON-LD object on the page, at any nesting depth.

    Parsed with the HTML parser rather than a regex. The regex form was
    quadratic -- each unterminated `<script` open restarted a whole-document
    `.*?` scan, and 4,000 of them took 2.6s while 16,000 took 47s against a
    5 MB response cap. That is a worker stall on one hostile or merely broken
    page.
    """
    from selectolax.parser import HTMLParser

    try:
        tree = HTMLParser(html or "")
    except Exception:  # noqa: BLE001 - hostile input must not abort a run
        return

    for script in tree.css('script[type="application/ld+json"]'):
        raw = script.text()
        if not raw or not raw.strip():
            continue
        try:
            data = json.loads(raw.strip())
        except (ValueError, TypeError, RecursionError):
            # Malformed JSON-LD is common and is not an error worth raising:
            # the page is still readable by every other extractor. RecursionError
            # is included because a deeply nested payload raises it from
            # `json.loads` and it is not a subclass of either other name.
            continue
        yield from _walk(data, depth=0, seen=0)


def _walk(value: Any, *, depth: int, seen: int) -> Iterable[dict]:
    """Yield every dict in a JSON-LD document, depth- and count-bounded.

    Nesting matters: `{"@type": "WebPage", "publisher": {"@type":
    "Organization"}}` is one of the commonest real shapes, and a reader that
    only looks at the top level and one `@graph` misses it entirely.
    """
    if depth > _MAX_JSON_DEPTH or seen > _MAX_JSON_NODES:
        return
    if isinstance(value, dict):
        yield value
        for nested in value.values():
            if isinstance(nested, (dict, list)):
                yield from _walk(nested, depth=depth + 1, seen=seen + 1)
    elif isinstance(value, list):
        for item in value[:_MAX_JSON_NODES]:
            if isinstance(item, (dict, list)):
                yield from _walk(item, depth=depth + 1, seen=seen + 1)


def _types(node: dict) -> list[str]:
    value = node.get("@type") or ""
    values = value if isinstance(value, list) else [value]
    return [str(v) for v in values if v]


def _is_company(node: dict) -> bool:
    """Does this node describe a company?

    Either it carries a generic company type, or it carries one of the known
    business subtypes -- `ProfessionalService` and `DesignAgency` are companies
    without the word "Organization" appearing anywhere in the type.
    """
    for candidate in _types(node):
        name = candidate.rsplit("/", 1)[-1]
        # Exact match on the final path segment. A substring test admitted
        # `OrganizationRole` -- schema.org's *role* wrapper, not the company --
        # whose `name` is a job title and whose `telephone` is role-scoped, and
        # both were being written onto the organization.
        if name in _COMPANY_TYPES:
            return True
        if name.lower() in _BUSINESS_TYPES:
            return True
    return False


def _text(value: Any) -> str | None:
    """A plain string from a value that may be a string, list or object."""
    if isinstance(value, str):
        cleaned = re.sub(r"\s+", " ", value).strip()
        return cleaned or None
    if isinstance(value, list):
        for item in value:
            text = _text(item)
            if text:
                return text
        return None
    if isinstance(value, dict):
        for key in ("name", "value", "@value"):
            text = _text(value.get(key))
            if text:
                return text
    return None


def _field(value: str, *, source_url: str | None, detail: str, confidence: float = 0.8):
    return FieldValue(
        value=value,
        source="json_ld",
        # The company published this about itself in machine-readable form.
        # Nothing here is inferred.
        state="observed",
        confidence=confidence,
        detail=f"{detail} in schema.org markup on {source_url}" if source_url else detail,
    )


def _employee_count(node: dict) -> int | None:
    """Headcount, only from the structured field and only when it is a number.

    Never from text. A number in prose is a customer count, a user count or a
    project count far more often than a headcount, which is the measured reason
    the text-based extractor was rejected (D-038).
    """
    raw = node.get("numberOfEmployees")
    if raw is None:
        return None

    if isinstance(raw, dict):
        # QuantitativeValue: {"@type": "QuantitativeValue", "value": 300}.
        #
        # A unit that is not people means this is not a headcount. Measured:
        # {"value": 300000, "unitText": "customers"} was read as 300,000
        # employees -- the exact failure D-038 rejected the text extractor for,
        # reproduced through the structured field the docstring calls safe.
        unit = str(raw.get("unitText") or raw.get("unitCode") or "").strip().lower()
        if unit and unit not in _EMPLOYEE_UNITS:
            return None
        # Only the stated value. `minValue` is the bottom of a range, and
        # taking it is the same invented precision the string branch refuses
        # for "50-200".
        raw = raw.get("value")

    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        count = int(raw)
    elif isinstance(raw, str) and raw.strip().isascii() and raw.strip().isdigit():
        # `str.isdigit()` alone is Unicode-aware and accepts "٣٠٠" and "３００",
        # which `int()` then happily parses. Neither is a plausible headcount
        # in a schema.org field, and accepting them widens "only when it is a
        # number" past what was intended.
        count = int(raw.strip())
    else:
        # "50-200", "over 300", "several hundred" -- a range or prose is not a
        # count, and picking an end of it would be inventing precision.
        return None
    return count if 1 <= count <= 5_000_000 else None


def _founded_year(node: dict) -> int | None:
    raw = _text(node.get("foundingDate"))
    if not raw:
        return None
    match = re.search(r"\b(1[6-9]\d{2}|20[0-4]\d)\b", raw)
    return int(match.group(1)) if match else None


def _industry(node: dict) -> str | None:
    """A stated business category, never a description and never a guess.

    A `LocalBusiness` subtype ("DesignAgency", "SoftwareCompany",
    "ProfessionalService") is the company naming its own category. Three kinds
    of type are excluded:

    * the generic ones -- "Organization" means "a company", not an industry;
    * `Person`, which is not a category at all. Map Project Office types its
      node ``["Person", "Organization"]``, and taking the first non-generic
      entry stored the industry "Person";
    * anything outside the known schema.org business vocabulary, so an
      unrecognised or invented type is left unknown rather than recorded.

    Insufficient confidence means unknown. That is the whole point.
    """
    for candidate in _types(node):
        lowered = candidate.lower().rsplit("/", 1)[-1]
        if lowered in _GENERIC_TYPES or lowered in _NOT_A_BUSINESS_TYPE:
            continue
        if lowered not in _BUSINESS_TYPES:
            continue
        readable = re.sub(r"(?<!^)(?=[A-Z])", " ", candidate.rsplit("/", 1)[-1]).strip()
        if 2 <= len(readable) <= 60:
            return readable
    return None


def company_facts_from_page(html: str, *, source_url: str | None = None) -> CompanyFacts:
    """Read the company's own structured data from one already-stored page.

    The caller is responsible for only passing pages the company published --
    this function reads whatever it is given and cannot tell whose site it came
    from, exactly as :func:`description_from_page` cannot.
    """
    facts = CompanyFacts()
    if not html:
        return facts

    for node in _blocks(html):
        if not _is_company(node):
            continue

        if facts.name is None and (value := _text(node.get("name"))):
            facts.name = _field(value, source_url=source_url, detail="the company's stated name")

        if facts.description is None and (value := _text(node.get("description"))):
            if 20 <= len(value) <= 400:
                facts.description = _field(
                    value, source_url=source_url, detail="the company's stated description"
                )

        if facts.telephone is None and (value := _text(node.get("telephone"))):
            facts.telephone = _field(
                value, source_url=source_url, detail="the company's stated telephone"
            )

        if facts.email is None and (value := _text(node.get("email"))):
            cleaned = value.replace("mailto:", "").strip()
            if "@" in cleaned:
                facts.email = _field(
                    cleaned, source_url=source_url, detail="the company's stated email"
                )

        address = node.get("address")
        if isinstance(address, dict):
            if facts.city is None and (value := _text(address.get("addressLocality"))):
                facts.city = _field(
                    value, source_url=source_url, detail="the company's stated city"
                )
            if facts.postal_code is None and (value := _text(address.get("postalCode"))):
                facts.postal_code = _field(
                    value, source_url=source_url, detail="the company's stated postal code"
                )
            if facts.country_code is None and (value := _text(address.get("addressCountry"))):
                code = value.strip().upper()
                if len(code) == 2 and code.isalpha():
                    facts.country_code = _field(
                        code, source_url=source_url, detail="the company's stated country"
                    )
            if facts.address is None:
                parts = [
                    _text(address.get(key))
                    for key in ("streetAddress", "postalCode", "addressLocality", "addressRegion")
                ]
                joined = ", ".join(p for p in parts if p)
                if joined:
                    facts.address = _field(
                        joined, source_url=source_url, detail="the company's stated address"
                    )
        elif facts.address is None and (value := _text(address)):
            facts.address = _field(
                value, source_url=source_url, detail="the company's stated address"
            )

        if facts.founded_year is None and (year := _founded_year(node)) is not None:
            facts.founded_year = _field(
                str(year), source_url=source_url, detail="the company's stated founding date"
            )

        if facts.employee_count is None and (count := _employee_count(node)) is not None:
            facts.employee_count = _field(
                str(count),
                source_url=source_url,
                detail="the company's stated headcount",
            )

        if facts.industry is None and (value := _industry(node)):
            facts.industry = _field(
                value,
                source_url=source_url,
                # A stated type is weaker evidence than a stated phone number:
                # it is a schema choice, not a fact about the business.
                confidence=0.6,
                detail="the company's stated schema.org type",
            )

        same_as = node.get("sameAs")
        if same_as:
            for url in (same_as if isinstance(same_as, list) else [same_as]):
                if isinstance(url, str) and "//" in url and url not in facts.company_profiles:
                    facts.company_profiles.append(url)

    return facts


def is_company_profile(url: str) -> bool:
    """Is this URL a company's social presence rather than a person's?

    Used to keep `sameAs` out of a person's professional URL field. A company's
    LinkedIn page is not a person's professional profile, and storing it as one
    would claim an ownership that does not exist.
    """
    lowered = (url or "").lower()
    return any(host in lowered for host in _SOCIAL)
