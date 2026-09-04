"""Resolving free-text location labels to countries.

Job boards, registries and websites all state locations as human text --
"Berlin, DE", "San Francisco, CA", "Toronto, ON". Two-letter subdivision codes
collide badly with ISO country codes (CA is California *and* Canada, DE is
Delaware *and* Germany), and a wrong country silently corrupts ICP scoring, so
an ambiguous label must never be guessed at.

The strategy is city-first: a modest gazetteer of major cities across the
target countries resolves the common cases with high precision, and anything it
does not recognise falls back to the trailing token -- which is rejected
outright when it is an ambiguous subdivision code.

The gazetteer is deliberately small. It covers the cities that actually appear
in this pipeline's sources, not the world; growing it is a data change with no
structural cost.
"""

from __future__ import annotations

import re

from app.core.normalize import normalize_country_code, strip_accents

# Two-letter subdivision codes that collide with ISO-3166 country codes.
AMBIGUOUS_SUBDIVISION_CODES: frozenset[str] = frozenset(
    {
        # US states
        "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID",
        "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS",
        "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK",
        "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV",
        "WI", "WY", "DC",
        # Canadian provinces
        "AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT",
        # Australian states and territories
        "NSW", "QLD", "TAS", "VIC", "ACT",
    }
)

# City -> ISO-3166 alpha-2. Lowercase, accent-stripped keys.
CITY_COUNTRY: dict[str, str] = {
    # United States
    "san francisco": "US", "new york": "US", "new york city": "US", "nyc": "US",
    "seattle": "US", "austin": "US", "boston": "US", "chicago": "US",
    "los angeles": "US", "san jose": "US", "palo alto": "US", "mountain view": "US",
    "denver": "US", "atlanta": "US", "miami": "US", "washington": "US",
    "portland": "US", "san diego": "US", "philadelphia": "US", "dallas": "US",
    "houston": "US", "phoenix": "US", "minneapolis": "US", "detroit": "US",
    "salt lake city": "US", "nashville": "US", "raleigh": "US", "pittsburgh": "US",
    "brooklyn": "US", "oakland": "US", "sunnyvale": "US", "redwood city": "US",
    # United Kingdom
    "london": "GB", "manchester": "GB", "edinburgh": "GB", "bristol": "GB",
    "birmingham": "GB", "cambridge": "GB", "oxford": "GB", "leeds": "GB",
    "glasgow": "GB", "belfast": "GB", "cardiff": "GB", "brighton": "GB",
    "reading": "GB", "newcastle": "GB", "sheffield": "GB", "nottingham": "GB",
    # Ireland
    "dublin": "IE", "cork": "IE", "galway": "IE",
    # France
    "paris": "FR", "lyon": "FR", "marseille": "FR", "toulouse": "FR",
    "bordeaux": "FR", "lille": "FR", "nantes": "FR", "nice": "FR",
    "montpellier": "FR", "strasbourg": "FR", "rennes": "FR", "grenoble": "FR",
    # Germany
    "berlin": "DE", "munich": "DE", "munchen": "DE", "hamburg": "DE",
    "frankfurt": "DE", "cologne": "DE", "koln": "DE", "stuttgart": "DE",
    "dusseldorf": "DE", "leipzig": "DE", "dresden": "DE", "karlsruhe": "DE",
    # Switzerland
    "zurich": "CH", "geneva": "CH", "geneve": "CH", "basel": "CH",
    "bern": "CH", "lausanne": "CH", "zug": "CH", "lugano": "CH",
    "st gallen": "CH", "winterthur": "CH",
    # Austria
    "vienna": "AT", "wien": "AT", "graz": "AT", "linz": "AT", "salzburg": "AT",
    # Netherlands
    "amsterdam": "NL", "rotterdam": "NL", "utrecht": "NL", "eindhoven": "NL",
    "the hague": "NL", "den haag": "NL", "delft": "NL",
    # Belgium
    "brussels": "BE", "bruxelles": "BE", "antwerp": "BE", "ghent": "BE", "leuven": "BE",
    # Nordics
    "stockholm": "SE", "gothenburg": "SE", "goteborg": "SE", "malmo": "SE",
    "oslo": "NO", "bergen": "NO", "trondheim": "NO",
    "copenhagen": "DK", "kobenhavn": "DK", "aarhus": "DK",
    "helsinki": "FI", "espoo": "FI", "tampere": "FI",
    "reykjavik": "IS",
    # Southern Europe
    "madrid": "ES", "barcelona": "ES", "valencia": "ES", "seville": "ES",
    "bilbao": "ES", "malaga": "ES",
    "milan": "IT", "milano": "IT", "rome": "IT", "roma": "IT", "turin": "IT",
    "torino": "IT", "bologna": "IT", "florence": "IT", "naples": "IT",
    "lisbon": "PT", "lisboa": "PT", "porto": "PT",
    # Canada
    "toronto": "CA", "vancouver": "CA", "montreal": "CA", "ottawa": "CA",
    "calgary": "CA", "edmonton": "CA", "waterloo": "CA", "kitchener": "CA",
    "halifax": "CA", "winnipeg": "CA", "quebec city": "CA", "victoria": "CA",
    # Australia and New Zealand
    "sydney": "AU", "melbourne": "AU", "brisbane": "AU", "perth": "AU",
    "adelaide": "AU", "canberra": "AU", "hobart": "AU", "gold coast": "AU",
    "auckland": "NZ", "wellington": "NZ", "christchurch": "NZ",
    # Asia-Pacific
    "singapore": "SG", "tokyo": "JP", "osaka": "JP", "seoul": "KR",
    "hong kong": "HK", "bangalore": "IN", "bengaluru": "IN", "mumbai": "IN",
    "delhi": "IN", "new delhi": "IN", "hyderabad": "IN", "pune": "IN",
    "chennai": "IN", "gurgaon": "IN", "gurugram": "IN", "noida": "IN",
    # Other
    "tel aviv": "IL", "warsaw": "PL", "krakow": "PL", "prague": "CZ",
    "budapest": "HU", "bucharest": "RO", "sofia": "BG", "athens": "GR",
    "istanbul": "TR", "dubai": "AE", "sao paulo": "BR", "mexico city": "MX",
}

# Labels that carry no location at all.
_NON_LOCATIONS = frozenset(
    {
        "remote", "anywhere", "global", "worldwide", "distributed",
        "remote - us", "remote us", "remote uk", "remote europe", "hybrid",
        "multiple locations", "various", "flexible", "work from home", "wfh",
    }
)


def _clean(part: str) -> str:
    return strip_accents(part).strip().lower().replace(".", "").replace("-", " ")


def country_from_location(label: str | None) -> str | None:
    """Resolve a free-text location to an ISO-3166 alpha-2 code, or None.

    Returns None rather than guessing whenever the label is ambiguous or
    unrecognised: an unknown country is a gap the pipeline can fill later, but
    a wrong one is a defect that silently mis-scores the organization.
    """
    if not label:
        return None

    text = _clean(label)
    if not text or text in _NON_LOCATIONS:
        return None

    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not parts:
        return None

    # 1. An explicit country at the end wins over everything. The gazetteer
    #    holds one country per city name and cities are not unique across the
    #    world: it lists Cambridge as GB and Birmingham as GB, so consulting it
    #    first turned "Cambridge, MA, United States" into a British company and
    #    "Geelong, Victoria, Australia" into a Canadian one. The label already
    #    said which country it meant.
    tail = parts[-1]
    upper = tail.upper().replace(" ", "")
    if not (len(upper) in (2, 3) and upper in AMBIGUOUS_SUBDIVISION_CODES):
        explicit = normalize_country_code(tail)
        if explicit:
            return explicit

    # 2. A subdivision code anywhere in the label means the city gazetteer
    #    cannot be trusted for it — "Birmingham, AL" is Alabama, not England,
    #    and the union of US, Canadian and Australian codes cannot say which
    #    nation on its own. An unknown country is a gap; a wrong one is scored,
    #    gated and exported on.
    if any(
        len(part.upper().replace(" ", "")) in (2, 3)
        and part.upper().replace(" ", "") in AMBIGUOUS_SUBDIVISION_CODES
        for part in parts
    ):
        return None

    # 3. Only now the city, which is precise when nothing contradicts it.
    for part in parts:
        city = CITY_COUNTRY.get(part)
        if city:
            return city

    return None


# ---------------------------------------------------------------------------
# Inferring a country from signals we already hold
# ---------------------------------------------------------------------------

#: ccTLDs that are used generically rather than nationally. A .io domain says
#: nothing about the British Indian Ocean Territory, and treating it as a
#: country signal would put companies in the wrong hemisphere.
GENERIC_CCTLDS: frozenset[str] = frozenset(
    {
        "io", "ai", "co", "tv", "me", "cc", "ly", "fm", "gg", "sh", "to",
        "is", "st", "im", "am", "ws", "nu", "mu", "vc", "cx", "gs", "la",
    }
)


class CountryInference:
    """A country, where it came from, and how much to trust it.

    The source is kept because these signals are not equally good and the
    difference matters downstream: a postal address states a country, while a
    phone number only says where a line is registered — a US company with a
    London sales number is an ordinary thing, not an anomaly.
    """

    __slots__ = ("country", "source", "confidence", "detail")

    def __init__(self, country: str, source: str, confidence: float, detail: str):
        self.country = country
        self.source = source
        self.confidence = confidence
        self.detail = detail

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"CountryInference({self.country!r}, {self.source!r}, {self.confidence})"

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, CountryInference)
            and (self.country, self.source) == (other.country, other.source)
        )


#: A UK postcode outward code is distinctive enough to identify the country on
#: its own, which matters because scraped addresses arrive without separators
#: ("Moor Place1 Fore St AveLondon EC2Y") and the comma-splitting reader cannot
#: see the city inside them.
_UK_POSTCODE = re.compile(
    r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d?[A-Z]{0,2}\b(?=\s|$|,)", re.IGNORECASE
)


def _country_from_dense_address(address: str) -> tuple[str, str] | None:
    """Read a country out of an address that has lost its separators.

    Scraped addresses routinely arrive with the newlines stripped and no commas
    — "diva-e NEXT GmbH (Berlin)Heidestraße" — so the comma-splitting reader
    finds no recognisable part and the caller falls through to a weaker signal.
    That is how a Berlin agency was recorded as Bulgarian and a company with a
    London office as Finnish.
    """
    # Stripping newlines out of a multi-line address glues the lines together
    # ("Fore St Ave" + "London" -> "AveLondon"), and a word-boundary match
    # cannot see the city inside that. Re-inserting a space at each
    # lower-to-upper transition undoes exactly that damage.
    flat = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", strip_accents(address))
    # A city name anywhere in the string, matched on word boundaries so that a
    # street called "Berliner Allee" does not resolve as the city of Berlin.
    #
    # The *last* match wins, not the first. An address runs from the specific
    # to the general, so the city sits near the end while a street name can
    # borrow another city's name entirely: "Boston Manor Road, London" is in
    # England, and taking the first match put it in the United States.
    best: tuple[int, str, str] | None = None
    for city, country in CITY_COUNTRY.items():
        if len(city) < 4:
            continue
        for match in re.finditer(rf"\b{re.escape(city)}\b", flat, re.IGNORECASE):
            if best is None or match.start() > best[0]:
                best = (match.start(), country, city)
    if best:
        return best[1], f"address contains the city {best[2].title()}"
    return None


def infer_country(
    *,
    address: str | None = None,
    domain: str | None = None,
    phone: str | None = None,
) -> CountryInference | None:
    """Best available country from data already on disk. No network.

    Ordered by how directly the signal states a country, not by how often it is
    present. Returns ``None`` rather than guessing, on the same principle as
    :func:`country_from_location`: an unknown country is a gap that can be
    filled later, a wrong one silently mis-scores the organization for good.

    **A phone number is never sufficient on its own.** Measured against the
    live corpus it was wrong three times in nine — a German agency published a
    Bulgarian mobile, a Swiss company a Finnish number, and a Cambridge company
    its Austin office line. A dialling code says where a line is registered,
    which is not where the company is, so it is accepted only when a second
    signal already agrees with it.
    """
    # 1. A postal address names the country outright. Nothing beats it.
    if address:
        resolved = country_from_location(address)
        if resolved:
            return CountryInference(
                resolved, "address", 0.9, f"postal address resolves to {resolved}"
            )
        dense = _country_from_dense_address(address)
        if dense:
            return CountryInference(dense[0], "address", 0.85, dense[1])

    # 2. A national ccTLD is a deliberate choice by the company.
    if domain:
        tld = domain.rsplit(".", 1)[-1].lower()
        if len(tld) == 2 and tld not in GENERIC_CCTLDS:
            code = normalize_country_code(tld)
            if code:
                return CountryInference(
                    code, "cctld", 0.8, f".{tld} is a national top-level domain"
                )

    # 3. A phone number is corroboration, not evidence. Returning it alone was
    #    measurably wrong a third of the time, so there is nothing left to
    #    return: an unknown country is a gap, a wrong one is a silent defect.
    return None


def phone_country(phone: str | None) -> str | None:
    """The region a number is registered in, for corroborating another signal.

    Deliberately not part of :func:`infer_country`. It is exposed separately so
    that a caller has to decide consciously to use a weak signal, rather than
    receiving one that looks like the strong ones.
    """
    if not phone:
        return None
    try:
        import phonenumbers

        region = phonenumbers.region_code_for_number(phonenumbers.parse(phone, None))
    except Exception:  # noqa: BLE001 - a malformed stored number is not fatal
        return None
    return region if region and region != "ZZ" else None
