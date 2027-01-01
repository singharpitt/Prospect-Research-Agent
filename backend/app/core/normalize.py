"""Normalisation primitives.

Every comparison the platform makes -- "is this the same company?", "is this
the same domain?", "have we seen this fact before?" -- runs on normalised
values. Getting this wrong produces either duplicate organizations (annoying)
or false merges (destructive), so the rules here are deliberately conservative
and deterministic: no fuzzy logic, no I/O, no randomness. Fuzziness belongs one
layer up, in entity resolution, where it can be scored and logged.

Two invariants hold for every ``normalize_*`` function and are tested:

1. **Idempotence** -- ``f(f(x)) == f(x)``.
2. **Totality** -- any string input returns a string; never raises.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

import tldextract

# A bundled snapshot of the Public Suffix List. suffix_list_urls=() disables
# the network fetch entirely: the crawler must not depend on an outbound call
# to normalise a hostname, and a silent fetch would be an unlogged egress.
# cache_dir=None keeps it from trying to write a cache it does not need — the
# container filesystem is read-only for the app user, and the attempt logs a
# misleading warning about refreshing the list over HTTP.
_tld_extract = tldextract.TLDExtract(
    suffix_list_urls=(), fallback_to_snapshot=True, cache_dir=None
)


# ---------------------------------------------------------------------------
# Organization names
# ---------------------------------------------------------------------------

# Legal-form suffixes across the countries in scope (US, UK, FR, AU, CH, CA,
# plus the European forms that appear constantly in ATS data). Stripped from
# the comparison key because "Acme Ltd" and "Acme Limited" are one company --
# but kept in canonical_name, because the legal form is real information.
_LEGAL_SUFFIXES: frozenset[str] = frozenset(
    {
        # Anglosphere
        "inc", "incorporated", "corp", "corporation", "co", "company",
        "ltd", "limited", "llc", "lc", "llp", "lp", "plc", "pllc",
        # NOTE: "holdings", "group", "international", "ventures" and similar are
        # deliberately NOT here. They are not legal forms — they distinguish one
        # legal entity from another in the same corporate family. Stripping them
        # would normalise "Acme Holdings" and "Acme Ltd" to the same key and let
        # a parent merge with its subsidiary, which is the single most damaging
        # false merge this platform can make (spec §23).
        # UK / IE
        "cic", "cio", "ltd liability partnership",
        # Australia / NZ
        "pty", "pty ltd", "nl", "trust",
        # France
        "sarl", "sas", "sasu", "sa", "sci", "snc", "eurl", "scop", "sem",
        # Germany / Austria / Switzerland
        "gmbh", "ag", "kg", "kgaa", "ohg", "gbr", "ug", "se", "mbh",
        # Netherlands / Belgium
        "bv", "nv", "vof", "cv", "bvba", "cvba",
        # Nordics
        "ab", "asa", "as", "aps", "oy", "oyj", "hf", "ehf",
        # Southern Europe
        "spa", "srl", "srls", "sl", "slu", "sau", "lda", "sp z oo",
        # Canada
        "ulc", "cie",
        # Generic
        "the",
    }
)

# Punctuation that carries no identity information.
_PUNCT_RE = re.compile(r"[^\w\s&+]", re.UNICODE)
_WS_RE = re.compile(r"\s+")
# "&" and "and" must unify: "Smith & Jones" == "Smith and Jones".
_AMPERSAND_RE = re.compile(r"\s*&\s*")
# Dotted acronyms: "S.A.R.L." must become "sarl" *before* punctuation is
# stripped, otherwise it shatters into four single-letter tokens and the legal
# suffix is never recognised.
_DOTTED_ACRONYM_RE = re.compile(r"\b(?:[a-z]\.){2,}")


def strip_accents(text: str) -> str:
    """Fold accented characters to ASCII base letters.

    Necessary for the French and Swiss sources, where the same company appears
    with and without diacritics depending on the register.
    """
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_org_name(name: str | None) -> str:
    """Reduce an organization name to its comparison key.

    Not for display -- ``Organization.canonical_name`` keeps the readable form.
    """
    if not name:
        return ""

    text = strip_accents(str(name)).lower()
    text = _DOTTED_ACRONYM_RE.sub(lambda m: m.group(0).replace(".", ""), text)
    text = _AMPERSAND_RE.sub(" and ", text)
    text = _PUNCT_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text).strip()
    if not text:
        return ""

    tokens = text.split(" ")

    # Strip legal suffixes from the end only. A leading or interior match is
    # usually part of the name proper -- "Group Nine Media" is not "Nine Media",
    # and "The Trade Desk" is not "Trade Desk".
    while len(tokens) > 1 and tokens[-1] in _LEGAL_SUFFIXES:
        tokens.pop()

    # A two-token legal form such as "pty ltd" leaves "pty" behind after the
    # first pop; the loop above already handles it since both are listed.
    return " ".join(tokens).strip()


def org_blocking_key(normalized_name: str) -> str:
    """Coarse key that puts plausible duplicates into the same comparison block.

    Entity resolution only compares organizations sharing a block, which keeps
    the candidate set O(block size) rather than O(n²). The key must be *lossy
    enough* that spelling variants collide, and *specific enough* that blocks
    stay small.

    Strategy: the first two tokens, each truncated to 4 characters, plus the
    total token count bucket. "international business machines" and
    "international business machs" both yield ``inte-busi-3``.
    """
    if not normalized_name:
        return "_empty_"
    tokens = normalized_name.split(" ")
    head = "-".join(t[:4] for t in tokens[:2])
    bucket = "1" if len(tokens) == 1 else "2" if len(tokens) == 2 else "3"
    return f"{head}-{bucket}"[:64]


# ---------------------------------------------------------------------------
# Domains and URLs
# ---------------------------------------------------------------------------

_HOST_STRIP_RE = re.compile(r"^(?:https?:)?//")
_TRAILING_DOT_RE = re.compile(r"\.+$")


def normalize_hostname(value: str | None) -> str:
    """Lowercase, IDNA-encode and strip a hostname to its bare form.

    Accepts a bare host or a full URL. Returns "" for anything unusable, so
    callers can treat the empty string as "not a hostname" without exceptions.
    """
    if not value:
        return ""

    text = str(value).strip().lower()
    text = _HOST_STRIP_RE.sub("", text)
    # Drop scheme, credentials, path, query, fragment and port.
    text = text.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if "@" in text:
        text = text.rsplit("@", 1)[1]
    if ":" in text:
        text = text.split(":", 1)[0]
    text = _TRAILING_DOT_RE.sub("", text)

    if not text or " " in text:
        return ""

    # IDNA-encode internationalised domains so "münchen.de" and
    # "xn--mnchen-3ya.de" compare equal.
    try:
        text = text.encode("idna").decode("ascii")
    except (UnicodeError, UnicodeDecodeError):
        # Already ASCII, or genuinely malformed. Keep the ASCII form if it is
        # one; the caller's validation will reject it otherwise.
        try:
            text.encode("ascii")
        except UnicodeEncodeError:
            return ""

    # A hostname must contain a dot and only legal characters.
    if "." not in text or not re.fullmatch(r"[a-z0-9.\-]+", text):
        return ""
    if ".." in text or text.startswith("-") or text.startswith("."):
        return ""

    return text


def strip_www(hostname: str) -> str:
    """Remove a leading ``www.`` label. ``www`` is never identity-bearing."""
    return hostname[4:] if hostname.startswith("www.") else hostname


@lru_cache(maxsize=100_000)
def registrable_domain(hostname: str) -> str:
    """eTLD+1 via the Public Suffix List.

    ``blog.acme.co.uk`` -> ``acme.co.uk``. This, not the full hostname, is the
    key that ties a company's many subdomains to one organization.
    """
    host = normalize_hostname(hostname)
    if not host:
        return ""
    parts = _tld_extract(host)
    if not parts.domain or not parts.suffix:
        return ""
    return f"{parts.domain}.{parts.suffix}"


@lru_cache(maxsize=100_000)
def domain_suffix(hostname: str) -> str:
    """Public suffix alone, e.g. ``co.uk``. Used as a weak country hint.

    Note this is a *projection*, not a closed normaliser: its output is a
    suffix rather than a hostname, so it is not idempotent by construction and
    must never be applied to its own result.
    """
    host = normalize_hostname(hostname)
    if not host:
        return ""
    return _tld_extract(host).suffix or ""


# Query parameters that never change what a page *is*. Removing them collapses
# many URLs onto one document and avoids storing the same page repeatedly.
_TRACKING_PARAMS = frozenset(
    {
        "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
        "utm_id", "gclid", "fbclid", "msclkid", "mc_cid", "mc_eid", "ref",
        "referrer", "source", "_ga", "_gl", "igshid", "yclid", "dclid",
    }
)


def canonical_url(url: str | None) -> str:
    """Canonical form of a URL, for deduplicating fetches.

    Lowercases scheme and host, drops the default port, drops the fragment,
    removes tracking parameters, sorts the remaining query, and strips a
    trailing slash from non-root paths.
    """
    if not url:
        return ""

    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    text = str(url).strip()
    if not text:
        return ""
    if "://" not in text:
        text = "https://" + text

    try:
        parts = urlsplit(text)
    except ValueError:
        return ""

    scheme = (parts.scheme or "https").lower()
    if scheme not in ("http", "https"):
        return ""

    host = normalize_hostname(parts.netloc)
    if not host:
        return ""

    # Drop the port when it is the scheme default. `parts.port` re-parses the
    # authority and raises on a malformed one — "example.comtel:+1877..." comes
    # from concatenating a `tel:` href onto a base URL — and this function is
    # required to be total, so the failure is absorbed rather than propagated.
    try:
        port = parts.port
    except ValueError:
        return ""
    netloc = host
    if port and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
        netloc = f"{host}:{port}"

    # The trailing slash is kept. It looks like noise, and stripping it does
    # tighten deduplication, but the path belongs to the server's namespace and
    # is not ours to rewrite: scandit.com/company/ 308-redirects to itself with
    # the slash restored, so a canonicaliser that removes it turns every fetch
    # of that site into a redirect loop and the whole host becomes unreachable.
    # Occasionally storing one page under two URLs is much cheaper than that.
    path = parts.path or "/"

    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in _TRACKING_PARAMS
    ]
    query = urlencode(sorted(query_pairs))

    return urlunsplit((scheme, netloc, path, query, ""))


# ---------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------

# Honorifics and post-nominals carry no identity and vary by source.
_NAME_PREFIXES = frozenset({"mr", "mrs", "ms", "miss", "dr", "prof", "sir", "madam", "mx"})
_NAME_SUFFIXES = frozenset(
    {"jr", "sr", "ii", "iii", "iv", "phd", "md", "mba", "cpa", "esq", "cfa", "msc", "bsc"}
)


def normalize_person_name(name: str | None) -> str:
    """Comparison key for a person's name."""
    if not name:
        return ""

    text = strip_accents(str(name)).lower()
    text = _PUNCT_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text).strip()
    if not text:
        return ""

    tokens = [t for t in text.split(" ") if t]
    while tokens and tokens[0] in _NAME_PREFIXES:
        tokens.pop(0)
    while tokens and tokens[-1] in _NAME_SUFFIXES:
        tokens.pop()

    return " ".join(tokens)


def split_person_name(full_name: str | None) -> tuple[str | None, str | None]:
    """Best-effort first/last split.

    Deliberately naive: it is used only to generate email-pattern candidates,
    which are then validated. Guessing wrong costs one rejected candidate, not
    a data-quality defect, so a heuristic is the right cost/benefit here.
    """
    normalized = normalize_person_name(full_name)
    if not normalized:
        return None, None
    tokens = normalized.split(" ")
    if len(tokens) == 1:
        return tokens[0], None
    return tokens[0], tokens[-1]


# ---------------------------------------------------------------------------
# Identifiers
# ---------------------------------------------------------------------------

_ID_STRIP_RE = re.compile(r"[^A-Z0-9]")


def normalize_identifier(value: str | None) -> str:
    """Comparison key for a registration number.

    Uppercased with all separators removed, so ``FR 123 456 789`` and
    ``fr123456789`` are recognised as the same registration. Exact identifier
    equality is the strongest merge evidence the platform has, so this must
    never fold two genuinely different numbers together -- which is why it only
    removes separators and never truncates or pads.
    """
    if not value:
        return ""
    return _ID_STRIP_RE.sub("", str(value).upper())


# ---------------------------------------------------------------------------
# Misc
# ---------------------------------------------------------------------------


def normalize_country_code(value: str | None) -> str | None:
    """Return an uppercase ISO-3166-1 alpha-2 code, or None."""
    if not value:
        return None
    text = strip_accents(str(value)).strip().upper()
    # Alias map first: "UK" is a common input but GB is the ISO code, so the
    # two-letter shortcut below would otherwise emit an invalid code.
    mapped = _COUNTRY_NAME_TO_ISO.get(text)
    if mapped:
        return mapped
    if len(text) == 2 and text.isalpha():
        return text
    return None


# Only the countries in scope plus the handful of spellings that actually
# appear in these sources. An unknown country is left as None rather than
# guessed -- a wrong country silently corrupts ICP scoring.
_COUNTRY_NAME_TO_ISO: dict[str, str] = {
    "UNITED STATES": "US", "UNITED STATES OF AMERICA": "US", "USA": "US", "U.S.": "US",
    "UNITED KINGDOM": "GB", "GREAT BRITAIN": "GB", "ENGLAND": "GB", "SCOTLAND": "GB",
    "WALES": "GB", "NORTHERN IRELAND": "GB", "UK": "GB",
    "FRANCE": "FR", "AUSTRALIA": "AU", "SWITZERLAND": "CH", "SUISSE": "CH",
    "SCHWEIZ": "CH", "CANADA": "CA", "IRELAND": "IE", "GERMANY": "DE",
    "DEUTSCHLAND": "DE", "NETHERLANDS": "NL", "THE NETHERLANDS": "NL",
    "SPAIN": "ES", "ITALY": "IT", "SWEDEN": "SE", "NORWAY": "NO",
    "DENMARK": "DK", "FINLAND": "FI", "BELGIUM": "BE", "AUSTRIA": "AT",
    "NEW ZEALAND": "NZ", "SINGAPORE": "SG", "INDIA": "IN",
}


def _flatten(value: str | None) -> str:
    """Lowercase and drop the separators that a local part omits.

    An address writes "Anne O'Brien" as `aobrien` or `anne.obrien`; comparing
    against the name unchanged never matches.
    """
    return "".join(ch for ch in (value or "").lower() if ch.isalnum())


def mailbox_is_theirs(full_name: str | None, address: str, employer: str | None) -> bool:
    """On the employer's domain, or naming the person; otherwise it is somebody else's."""
    local, _, domain = address.partition("@")
    email_host = registrable_domain(domain) or domain
    if email_host and email_host == (registrable_domain(employer or "") or employer):
        return True
    # Every token counts, however short: a minimum length erased Chinese,
    # Korean and Vietnamese names, so "Bo Ng" with `bo@` was called false.
    tokens = {
        flat for t in (full_name or "").replace(".", " ").replace("-", " ").split()
        if (flat := _flatten(t))
    }
    return any(t in _flatten(local) for t in tokens)
