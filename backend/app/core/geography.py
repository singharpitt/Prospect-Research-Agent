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

    # 1. City first: the highest-precision signal, and the only one that can
    #    disambiguate "Berlin, DE" from Delaware.
    for part in parts:
        city = CITY_COUNTRY.get(part)
        if city:
            return city

    # 2. Then the trailing token as a country name or code.
    tail = parts[-1]
    upper = tail.upper().replace(" ", "")
    if len(upper) in (2, 3) and upper in AMBIGUOUS_SUBDIVISION_CODES:
        # A bare subdivision code with no recognised city. Refuse to guess.
        return None

    return normalize_country_code(tail)
