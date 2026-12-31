"""Extracting buyers from a company's own web pages.

For an ICP capped at 200 employees this is the highest-value buyer source
there is: small companies almost always publish their founders and leadership,
and it costs one or two page fetches per organization.

**The extraction is anchored on titles, not on names.** Scanning a page for
things that look like personal names is a false-positive machine — product
names, testimonial authors, city names and navigation labels all pass any
reasonable name heuristic. Anchoring on a title that already classifies as
buying authority inverts the problem: the platform only wants those people
anyway, so starting from the title makes precision the default and recall the
thing to work on.

Three strategies, in descending order of confidence:

1. **JSON-LD** ``Person`` entities with a ``jobTitle``. Structured, published
   by the company, unambiguous.
2. **DOM proximity.** A short element whose text classifies as a buyer title,
   paired with a name found in the nearest sensible relation — a heading in
   the same card, a sibling, or the parent's other text.
3. **Inline text patterns.** "Jane Smith, Chief Technology Officer" in prose.

Anything the name validator rejects is dropped rather than guessed at.
"""

from __future__ import annotations

import json
import html
import re
from dataclasses import dataclass

from selectolax.parser import HTMLParser, Node

from app.core.buyer import BuyerCandidate, classify_title, normalize_title
from app.core.geography import CITY_COUNTRY
from app.core.normalize import (
    canonical_url,
    normalize_hostname,
    normalize_org_name,
    normalize_person_name,
    registrable_domain,
)

EXTRACTOR_VERSION = "1"

# Tokens that appear inside something shaped like a name but are not one.
_NON_NAME_TOKENS = frozenset(
    {
        "inc", "ltd", "llc", "gmbh", "team", "about", "careers", "contact",
        "home", "blog", "news", "press", "login", "sign", "menu", "search",
        "privacy", "cookie", "terms", "policy", "read", "more", "learn",
        "company", "our", "the", "and", "meet", "join", "view", "all",
        "leadership", "management", "board", "advisors", "investors",
        "linkedin", "twitter", "email", "phone", "download", "subscribe",
        # Read live as people: "Agent Service", "Facebook Messenger", "Online
        # Retail Brand", "Physical In-Person Verification", "Anonymous Media
        # Publisher", "Features Jane Sampleton". None of these is a surname.
        "service", "services", "facebook", "instagram", "messenger", "whatsapp",
        "online", "retail", "verification", "verified", "anonymous", "publisher",
        "features", "featured", "physical", "website", "customer", "customers",
        "industries", "enterprises", "limited", "pvt", "solutions", "technologies",
        "products", "quality", "certified", "registered", "address", "office",
        "design", "editorial", "media", "plc", "notice", "pricing", "quotes",
        "vat", "capacity", "europe", "transparent", "officer", "legal", "infectious",
        "directions", "reach", "select", "type", "importer", "wholesale", "leather",
        "machinery", "works", "influence", "manufacturer", "manufacturing", "unit",
        "retailer", "ceramic",
    }
)

# Particles that legitimately appear lowercase inside a surname.
_NAME_PARTICLES = frozenset(
    {"van", "von", "de", "del", "della", "der", "den", "di", "da", "du",
     "la", "le", "el", "al", "bin", "ibn", "mac", "mc", "o", "st",
     # German contracted particles: "Peter zur Linde", "Anna zum Felde".
     "zur", "zum", "vom", "ter", "op"}
)

# Allows an uppercase letter after a hyphen or apostrophe, so "Mary-Jane"
# and "O'Brien" are names rather than rejections.
_NAME_TOKEN_RE = re.compile(r"^[A-ZÀ-Þ][a-zà-ÿA-ZÀ-Þ'’\-]{1,19}$")
_INITIAL_RE = re.compile(r"^[A-Z]\.?$")

# "Jane Smith, Chief Technology Officer" / "Jane Smith — Head of Sales"
_INLINE_RE = re.compile(
    r"(?P<name>(?:[A-ZÀ-Þ][a-zà-ÿ'’\-]{1,19}\s+){1,3}[A-ZÀ-Þ][a-zà-ÿ'’\-]{1,19})"
    r"\s*[,–—|]\s*"
    r"(?P<title>[A-Za-z][A-Za-z&/ .\-]{2,60})",
)

# Elements whose text is a plausible title: short, and not a paragraph.
MAX_TITLE_TEXT = 90
MAX_NAME_TEXT = 60

# Link text and hrefs that suggest a page listing people.
TEAM_PAGE_PATTERNS = [
    r"/about-?us?/?$", r"/about/?$", r"/team/?$", r"/our-?team/?$",
    r"/leadership/?$", r"/management/?$", r"/people/?$", r"/who-we-are/?$",
    r"/company/?$", r"/founders?/?$", r"/executive", r"/meet-the-team",
    r"/board/?$", r"/our-?story/?$",
]
_TEAM_PATH_RE = [re.compile(p, re.IGNORECASE) for p in TEAM_PAGE_PATTERNS]

TEAM_LINK_TEXT = re.compile(
    r"\b(about( us)?|our team|the team|team|leadership|management|our people|"
    r"who we are|meet the team|founders?|executives?|board)\b",
    re.IGNORECASE,
)


def tidy_person_name(text: str | None) -> str:
    """Trim the punctuation a name picks up from its surroundings.

    "Jason Fried, " comes from a list item that continued into an email link.
    The validator already ignored the trailing comma; the extracted value has
    to as well, or it is stored — and later matched — with the punctuation on.
    """
    return (text or "").strip().strip(",;:.–—|·").strip()


#: Words that begin a job title and never a given name. The name validator
#: already rejects anything that classifies as a *buyer* title, which catches
#: "Chief Executive Officer" — but "Information Architect", "Project Manager"
#: and "Product Owner" classify as non-buyer and sailed through, so a role
#: became a human being. Observed live: an "Information Architect" at Clearleft
#: acquired info@muz.li as a personal contact.
#:
#: Only the *leading* word is tested. Occupation words make common surnames —
#: Baker, Carpenter, Cook, Mason, Turner, Archer — and rejecting on the trailing
#: word would throw away real people.
_ROLE_LEADING_WORDS = frozenset(
    {
        "information", "project", "product", "program", "programme", "account",
        "business", "technical", "general", "managing", "associate", "principal",
        "digital", "creative", "executive", "operations", "marketing", "sales",
        "engineering", "data", "quality", "service", "support", "content",
        "brand", "community", "financial", "human", "customer", "client",
        "solution", "solutions", "systems", "software", "security", "delivery",
        "portfolio", "regional", "national", "global", "senior", "junior",
        "assistant", "deputy", "interim", "acting", "lead", "staff", "chief", "operating",
    }
)


#: Role nouns that are never surnames. Deliberately short: every entry must be
#: a word no person is plausibly called, because a false entry here silently
#: deletes a real buyer. Baker, Mason, Cook, Smith, Taylor, Carpenter, Marshall
#: and Chandler are all occupations *and* surnames, and none of them belongs.
#:
#: Removed after review for failing that test: Founder (an attested English
#: occupational surname, of exactly the Baker/Mason formation this list is
#: supposed to exclude), Editor, Producer, Planner and Architect. Each is rare
#: as a surname, but "rare" is not "never", and the same list is enforced
#: against the live `people` table by an invariant -- so a real person carrying
#: one would become a hard validation failure that could only be cleared by
#: editing this list.
_NEVER_A_SURNAME = frozenset(
    {
        "designer", "developer", "engineer", "manager", "director",
        "officer", "consultant", "strategist", "specialist", "analyst",
        "coordinator", "administrator", "supervisor", "intern", "assistant",
        "executive", "copywriter", "illustrator", "animator",
        "researcher", "lead", "chair",
    }
)


def looks_like_person_name(text: str | None) -> bool:
    """Conservative check that a string is a personal name.

    Rejects on doubt. A false positive here becomes a fabricated buyer with a
    real title attached, which is worse than missing a real one.
    """
    if not text:
        return False
    candidate = text.strip().strip(",.–—|")
    if not candidate or len(candidate) > MAX_NAME_TEXT:
        return False
    if any(ch.isdigit() for ch in candidate):
        return False
    if "@" in candidate or "://" in candidate:
        return False

    tokens = candidate.split()
    if not 2 <= len(tokens) <= 4:
        return False

    # "I'm Jane", "Hello Jane": a greeting, with only a first name in it.
    if re.match(r"(?:i|i['’]m|hi|hello|meet|hey)\b", candidate, re.IGNORECASE):
        return False

    # ALL CAPS is almost always a heading or a logo, not a name as written.
    if candidate == candidate.upper() and len(candidate) > 5:
        return False

    # "CMONoname Security": two words run together, the first an abbreviation.
    # "McDonald" and "DeSilva" have one small letter before the capital.
    # "FounderShaped By" is a role glued to the next word.
    if any(
        re.match(r"[A-Z]{3,}[a-z]|(?:Founder|Officer|Director|Manager)[A-Z]", t)
        for t in tokens
    ):
        return False

    lowered = {t.lower().strip(".") for t in tokens}
    if lowered & _NON_NAME_TOKENS:
        return False

    # A job title whose head noun is not a buyer title still is not a person.
    # Only the leading word is tested against the broad list: occupation words
    # make common surnames, and rejecting on the trailing one would discard
    # Sarah Baker and Tom Mason.
    if tokens[0].lower().strip(".") in _ROLE_LEADING_WORDS:
        return False

    # The trailing word is tested against a much narrower set: role nouns that
    # are not surnames in any naming tradition. "Social Media Designer" reached
    # the corpus as a person with "Design Director" as their title, because its
    # leading word was not listed -- and extending the leading list one word at
    # a time only waits for the next unlisted prefix. Nobody is called Designer.
    if tokens[-1].lower().strip(".") in _NEVER_A_SURNAME:
        return False

    # Place names are indistinguishable from personal names by shape, and an
    # office page pairs a city with a title exactly the way a team page pairs a
    # person with one. Reuse the geography gazetteer rather than keeping a
    # second list that would drift from it.
    if candidate.strip().lower() in CITY_COUNTRY:
        return False

    real_tokens = 0
    for token in tokens:
        stripped = token.strip(".,")
        if stripped.lower() in _NAME_PARTICLES or _INITIAL_RE.match(stripped):
            continue
        if not _NAME_TOKEN_RE.match(stripped):
            return False
        if len(stripped) >= 3:
            real_tokens += 1

    # "Chief Executive Officer" satisfies every rule above — capitalised words,
    # no digits, no stopwords — and would be extracted as a person standing
    # next to their own title. A string that classifies as a title is a title.
    if classify_title(candidate).is_buyer:
        return False

    # At least one substantial surname; initials may supply the rest, so
    # "J. Smith" and "J. K. Rowling" both survive.
    return real_tokens >= 1


#: An image filename that reached a title. A team page whose photo carries the
#: person's role in its alt text or src produced "Chief Design Officer.jpg" —
#: a real title with the asset extension still attached, which then ships to
#: the operator and the export exactly like that.
_FILE_EXTENSION = re.compile(
    r"\.(?:jpe?g|png|gif|webp|svg|avif|bmp|tiff?)\b\s*$", re.IGNORECASE
)


_NAME_THEN_ROLE = re.compile(r"\s*([^()\d]{5,60}?)\s*\(([^()]{2,60})\)\s*")


def name_in_title(title: str | None) -> tuple[str, str] | None:
    """"Asha Verma (Owner)" is a person and their role, not a title.

    Supplier pages write it this way under a heading such as "Get Directions",
    and the heading was being stored as the person.
    """
    match = _NAME_THEN_ROLE.fullmatch(title or "")
    if match is None:
        return None
    name, role = tidy_person_name(match[1]), match[2].strip()
    if name.isupper():
        name = name.title()
    if not looks_like_person_name(name) or not classify_title(role).is_buyer:
        return None
    return name, role


def _clean(text: str | None) -> str:
    """Collapse whitespace, and drop an image extension that reached the text.

    A team page whose photo carries the role in its alt text or filename
    produced the title "Chief Design Officer.jpg", which then shipped to the
    operator and into the CSV exactly like that.

    HTML entities are decoded here too. selectolax resolves them in element
    text, but not in attribute values, so a role read from an ``alt`` or
    ``title`` attribute shipped literally: "President, Global Supply Chain
    &amp; Procurement" reached a stored prospect and tripped the
    a_title_is_not_prose invariant.
    """
    cleaned = html.unescape(text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = _FILE_EXTENSION.sub("", cleaned).strip()
    # Leading separator punctuation belongs to the layout, not the value. A
    # "<strong>Jane Smith</strong>: Chief Executive Officer" card puts the colon
    # at the front of the title's own text run, and it shipped as
    # ": Chief Executive Officer".
    return cleaned.lstrip(":–—-|·•").strip()


def _first_text_of(node: Node) -> str:
    """The element's *first* direct text run, not all of them joined.

    selectolax's ``text(deep=False)`` concatenates every direct text child, so
    a card like ``<div>Chief Legal Officer<span/>Will Yoon is our…</div>``
    yields "Chief Legal OfficerWill Yoon is our…" — a title glued to a bio,
    with no separator to split on afterwards. Observed live on a real
    leadership page. Taking only the first run keeps the label.
    """
    child = node.child
    while child is not None:
        if child.tag == "-text":
            text = _clean(child.text())
            if text:
                return text
        child = child.next
    return ""


@dataclass
class ExtractionStats:
    """What the extractor saw, including what it deliberately did not keep.

    Without these counts the evidence record cannot distinguish "this company
    publishes no leadership" from "we found five people and none of them had
    buying authority" — which are very different findings about the same page.
    """

    titles_seen: int = 0
    buyer_titles: int = 0
    non_buyer_titles: int = 0
    people_named: int = 0
    #: People named on the page who work somewhere else — testimonial credits,
    #: quoted customers, advisory boards.
    third_party_credits: int = 0


def extract_people(
    html: str, *, source_url: str | None = None, organization_name: str | None = None
) -> list[BuyerCandidate]:
    """Extract buyer candidates from a page."""
    return extract_people_with_stats(
        html, source_url=source_url, organization_name=organization_name
    )[0]


def extract_people_with_stats(
    html: str, *, source_url: str | None = None, organization_name: str | None = None
) -> tuple[list[BuyerCandidate], ExtractionStats]:
    """Extract buyer candidates and report what was filtered out.

    Returns candidates in no particular order and with no policy applied —
    selection and the size cap belong to the caller, which knows the company.
    """
    stats = ExtractionStats()
    if not html:
        return [], stats

    try:
        tree = HTMLParser(html)
    except Exception:  # noqa: BLE001 - hostile input must degrade, not fail
        return [], stats

    candidates: dict[str, BuyerCandidate] = {}

    for candidate in _from_json_ld(tree, source_url):
        candidates.setdefault(_key(candidate), candidate)
    page_host = normalize_hostname(source_url or "") or None
    for candidate in _from_dom(tree, source_url, stats, page_host):
        candidates.setdefault(_key(candidate), candidate)
    for candidate in _from_inline_text(tree, source_url):
        candidates.setdefault(_key(candidate), candidate)
    for candidate in _from_name_then_role(tree, source_url, page_host):
        candidates.setdefault(_key(candidate), candidate)
    for candidate in _from_founder_sentences(tree, source_url, organization_name):
        candidates.setdefault(_key(candidate), candidate)

    for candidate in list(candidates.values()):
        found = name_in_title(str(candidate.extras.get("raw_title") or candidate.title or ""))
        if found:
            del candidates[_key(candidate)]
            candidate.full_name, candidate.title = found
            candidate.extras["raw_title"] = found[1]
            candidate.classification = classify_title(found[1])
            candidates.setdefault(_key(candidate), candidate)

    # Drop anyone who works somewhere else. A testimonial credit has exactly
    # the shape of a team heading, and attributing a quoted customer to the
    # company quoting them is a confidently wrong record — worse than no
    # record, because everything downstream trusts it.
    #
    # Two independent signals, either sufficient: the title names a different
    # company, or the markup labels the surrounding block as a testimonial.
    # The second matters because the employer is often only in the quote, not
    # in the title — observed live, Metabase's homepage credited
    # "Peer Richelsen, Co-founder" whose company appears nowhere in the title.
    if organization_name:
        for key, candidate in list(candidates.items()):
            employer = names_a_different_employer(candidate.title, organization_name)
            quoted = candidate.extras.get("in_quotation_context")
            if employer or (quoted and not _company_quoting_its_own_person(candidate)):
                stats.third_party_credits += 1
                del candidates[key]

    stats.buyer_titles = len(candidates)
    stats.people_named = len(candidates)
    return list(candidates.values()), stats


def _company_quoting_its_own_person(candidate: BuyerCandidate) -> bool:
    """A quote credit that is the company naming its own owner, not a customer.

    A testimonial credits somebody at another company, which is why quotation
    context deletes a candidate outright. A small agency also quotes *itself* --
    r-design.co.uk carries "Dave Richmond: Owner & Creative Director" in a
    blockquote footer, and he is the founder of the company whose page it is.

    Three conditions together, all of which a customer testimonial fails:

    * the element states the name and the title in one string, so the
      relationship is asserted rather than inferred from layout;
    * the title names no other employer -- already checked by the caller, and
      the reason this is safe;
    * the title is *ownership* level. A quoted customer is credited with their
      own job ("VP Marketing"); a company quoting itself in its own voice is
      almost always the owner or founder speaking for the business.

    The last condition is what keeps this narrow. It does not relax testimonial
    suppression in general: a quoted "Head of Marketing" or "CTO" at any company
    is still deleted, because that is the shape a customer credit takes.
    """
    if not candidate.extras.get("pair_in_one_element"):
        return False
    # Judge the title as it was written, not as it was normalised.
    # `normalize_title` strips a trailing employer -- "Founder, Globex
    # Industries" becomes "Founder" -- which was harmless while every quoted
    # candidate was deleted, and stops being harmless the moment one is kept.
    raw_title = str(candidate.extras.get("raw_title") or candidate.title or "")

    # An ownership title and nothing else. A customer testimonial is credited
    # with their employer -- "Founder of Globex Industries", "Owner Northwind
    # Traders" -- and the first version of this guard tested only for a comma,
    # so every other separator walked straight through and produced exactly the
    # wrong-employer prospect the quotation rule exists to prevent.
    #
    # Requiring the title to be *nothing but* an ownership phrase is the
    # narrow, checkable version: "Owner", "Co-Founder", "Owner & Creative
    # Director" pass; anything carrying a further proper noun does not.
    if not _BARE_OWNERSHIP_TITLE.fullmatch(raw_title.strip()):
        return False
    tier = getattr(candidate.classification, "tier", None)
    if str(getattr(tier, "value", tier)) != "tier_1":
        return False
    return bool(_OWNERSHIP_TITLE.search(candidate.title or ""))


#: Ownership-level words. Deliberately not every tier-1 title: a CEO or a
#: Managing Director is routinely quoted *as a customer* in somebody else's
#: testimonial, whereas an owner or founder quoted on their own company's site
#: is speaking for that company.
_OWNERSHIP_TITLE = re.compile(
    r"\b(owner|founder|co-?founder|proprietor|principal)\b", re.IGNORECASE
)

#: The whole title, not a word inside it. "Founder of Globex Industries" and
#: "Owner Northwind Traders" both contain an ownership word and both name
#: somebody else's company; only a title that is *entirely* an ownership phrase
#: can be the company speaking about itself.
_OWNERSHIP_WORD = r"(?:owner|founder|co-?founder|proprietor|principal)"
_ROLE_WORD = (
    r"(?:creative|managing|executive|design|art|technical|commercial|"
    r"director|officer|partner|ceo|md)"
)
_BARE_OWNERSHIP_TITLE = re.compile(
    rf"{_OWNERSHIP_WORD}(?:\s*(?:&|and|/|\+)\s*{_ROLE_WORD}(?:\s+{_ROLE_WORD})?)?",
    re.IGNORECASE,
)


def _key(candidate: BuyerCandidate) -> str:
    return normalize_person_name(candidate.full_name)


# --- Strategy 1: JSON-LD --------------------------------------------------


def _from_json_ld(tree: HTMLParser, source_url: str | None) -> list[BuyerCandidate]:
    found: list[BuyerCandidate] = []

    for node in tree.css('script[type="application/ld+json"]'):
        raw = node.text()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue

        for entity in _walk_json(payload):
            if not isinstance(entity, dict):
                continue
            if str(entity.get("@type", "")).lower() != "person":
                continue

            name = tidy_person_name(_clean(str(entity.get("name") or "")))
            title = _clean(str(entity.get("jobTitle") or ""))
            if not name or not title or not looks_like_person_name(name):
                continue

            classification = classify_title(title)
            if not classification.is_buyer:
                continue

            found.append(
                BuyerCandidate(
                    full_name=name,
                    title=title,
                    classification=classification,
                    # Published by the company in a machine-readable form; the
                    # strongest signal available short of a registry filing.
                    confidence=0.9,
                    source_url=source_url,
                    locator='script[type="application/ld+json"] $.jobTitle',
                    context=f"{name} — {title}",
                    linkedin_url=_linkedin_from(entity),
                    extras={
                        # Structured markup routinely carries the address next
                        # to the person. Taking it here attributes it to the
                        # right individual, which pattern inference can only
                        # guess at.
                        "email": _clean(str(entity.get("email") or "")).lower() or None,
                        "telephone": _clean(str(entity.get("telephone") or "")) or None,
                        "profile_url": _clean(str(entity.get("url") or "")) or None,
                        "acquisition": "structured",
                    },
                )
            )

    return found


def _walk_json(node, depth: int = 0):
    """Yield every dict in a JSON-LD document.

    Depth-limited: JSON-LD can nest arbitrarily and this runs on untrusted
    input, so a pathological document must not blow the stack.
    """
    if depth > 8:
        return
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk_json(value, depth + 1)
    elif isinstance(node, list):
        for item in node[:200]:
            yield from _walk_json(item, depth + 1)


def safe_profile_url(href: str | None) -> str | None:
    """Return an http(s) LinkedIn profile URL, or None.

    A substring test is not enough. ``javascript:fetch(...)//linkedin.com/in/x``
    contains "linkedin.com/in/", and this value is later rendered as an ``href``
    in the operator UI — an origin whose dev-server proxy attaches the operator
    bearer token to every API request. A scheme check here is the difference
    between provenance and a script-execution sink, so the URL is canonicalised
    (which rejects every non-HTTP scheme) and its host is checked properly
    rather than by substring.
    """
    if not href or not isinstance(href, str):
        return None

    canonical = canonical_url(href)
    if not canonical:
        return None

    host = normalize_hostname(canonical)
    registrable = registrable_domain(host)
    if registrable != "linkedin.com":
        return None
    if "/in/" not in canonical:
        return None

    return canonical[:500]


def _linkedin_from(entity: dict) -> str | None:
    same_as = entity.get("sameAs")
    urls = same_as if isinstance(same_as, list) else [same_as] if same_as else []
    for url in urls:
        validated = safe_profile_url(url) if isinstance(url, str) else None
        if validated:
            return validated
    return None


# --- Strategy 2: DOM proximity -------------------------------------------

# Elements that plausibly hold a person's name near a title. The definition
# list is here because it is the conventional "signature" layout —
# <dt>Jason Fried</dt><dd>Co-founder &amp; CEO</dd> — and omitting dt/dd meant
# that whole shape yielded nothing. Observed live on basecamp.com/about.
_NAME_TAGS = (
    "h1", "h2", "h3", "h4", "h5", "h6", "strong", "b", "span", "p", "div", "a",
    "dt", "dd", "li", "td", "th", "figcaption", "cite", "em", "small", "address",
)


def _from_dom(
    tree: HTMLParser,
    source_url: str | None,
    stats: ExtractionStats | None = None,
    page_host: str | None = None,
) -> list[BuyerCandidate]:
    found: list[BuyerCandidate] = []

    body = tree.body or tree.root
    if body is None:
        return found

    for node in body.traverse(include_text=False):
        text = _first_text_of(node)
        if not text or len(text) > MAX_TITLE_TEXT:
            continue

        # "Eric Webster, Chief Business Officer" in one element — a very common
        # heading shape, and one where no sibling holds the name.
        paired = _split_name_and_title(text)
        if paired is not None:
            pair_name, pair_title = paired
            # Same discipline as the prose path: one buyer word anywhere in a
            # long run classifies the whole run. Osborne Pike's portfolio reads
            # "FrieslandCampina Ingredients, Biotis See more work A true partner
            # who understood the brief" -- a client credit whose comma split
            # into a plausible name and eleven words of marketing copy.
            pair_title = _TRAILING_SENTENCE.split(pair_title, 1)[0].strip() or pair_title
            pair_classification = classify_title(pair_title)
            if (
                pair_classification.is_buyer
                and len(pair_title.split()) <= _MAX_TITLE_WORDS_IN_PROSE
                and not reads_as_prose(pair_title)
                and not reads_as_prose(pair_name)
            ):
                if stats is not None:
                    stats.titles_seen += 1
                found.append(
                    BuyerCandidate(
                        full_name=pair_name,
                        title=normalize_title(pair_title),
                        classification=pair_classification,
                        # The element states both facts and their relationship,
                        # so this is stronger than inferring from layout — but
                        # a testimonial credit has exactly the same shape, so
                        # quotation context and a trailing employer knock it
                        # back below anything found on a real team page.
                        confidence=(
                            0.35
                            if _is_third_party_credit(node, pair_title)
                            else 0.75
                        ),
                        source_url=source_url,
                        locator=f"{node.tag} (name, title in one element)",
                        context=text,
                        linkedin_url=_linkedin_near(node),
                        extras={
                            "in_quotation_context": _is_third_party_credit(
                                node, pair_title, page_host
                            ),
                            # The element stated both facts together, which the
                            # own-person exemption requires.
                            "pair_in_one_element": True,
                            # Before normalisation, which strips a trailing
                            # employer the exemption must still be able to see.
                            "raw_title": pair_title,
                        },
                    )
                )
                continue

        if len(text.split()) > 8:
            # A title that is the whole of a long block is prose, not a label.
            continue

        classification = classify_title(text)
        if not classification.is_buyer or reads_as_prose(text):
            # Count only text that plausibly *is* a title of some kind, so the
            # tally reflects people seen and passed over rather than every
            # short string on the page.
            if stats is not None and _looks_like_a_role_label(text, node):
                stats.titles_seen += 1
                stats.non_buyer_titles += 1
            continue

        if stats is not None:
            stats.titles_seen += 1

        name = _find_name_near(node)
        if not name or reads_as_prose(name):
            continue

        quoted = _is_third_party_credit(node, text, page_host)

        # Deliberately no node-identity dedup here. selectolax hands out
        # short-lived wrapper objects, so id() is recycled by the garbage
        # collector mid-traversal and silently skipped real people. Dedup
        # happens by person in extract_people, which is what we actually mean.
        found.append(
            BuyerCandidate(
                full_name=name,
                title=normalize_title(text),
                classification=classification,
                # A layout inference: correct on well-structured team pages,
                # wrong on unusual ones, so it sits below JSON-LD.
                confidence=0.35 if quoted else 0.65,
                source_url=source_url,
                locator=f"{node.tag} (DOM proximity)",
                context=f"{name} — {text}",
                linkedin_url=_linkedin_near(node),
                extras={**_contact_near(node, name), "in_quotation_context": quoted},
            )
        )

    return found


# Elements that mark a quotation or a credit rather than a staff listing.
#: Longest a title may be when read out of flattened prose, after the trailing
#: sentence is trimmed. Six rather than the observed four, so an unusually long
#: but genuine title ("Head of Experience Design and Research") survives; the
#: fabrications measured are eight and nine words with nothing to trim.
_MAX_TITLE_WORDS_IN_PROSE = 6

#: Where a captured title stops being a title. A full stop or the start of a
#: new clause ends it; the rest is the sentence it was embedded in.
#: Where a captured title stops being a title.
#:
#: A sentence boundary needs a word of at least four letters before the period.
#: Abbreviations are shorter -- "Sr.", "Dr.", "Jr.", "Prof." -- and the previous
#: rule split on all of them, turning "Sr. Director of Engineering" into "Sr",
#: which then failed the buyer classifier and dropped the person entirely.
_TRAILING_SENTENCE = re.compile(
    # A sentence boundary: a word of four letters or more, then a full stop and
    # a capital. The lookbehind consumes nothing, so the word itself stays in
    # the title -- an earlier version matched the word too and trimmed
    # "Chief Technology Officer. The office…" down to "Chief Technology".
    r"(?<=[A-Za-z]{4})\.\s+[A-Z]"
    r"|\.\s*$"                                      # a trailing full stop
    r"|\s+See\s+(?:more|news)\b"                   # page furniture
)

_QUOTE_ANCESTORS = frozenset({"blockquote", "cite", "figure", "figcaption", "q"})

# Class/attribute fragments that mark testimonial and social-proof widgets.
# Real pages label these; the markup is the strongest signal available that a
# person named here works somewhere else.
_QUOTE_CLASS_HINTS = (
    "testimonial", "quote", "review", "tweet", "social-proof", "socialproof",
    "customer-story", "case-study", "logos", "endorsement", "praise",
    # A portfolio item names the *client*, by construction. Osborne Pike's
    # homepage carries <div class="work__item--company">FrieslandCampina
    # Ingredients, Biotis</div>, which was stored as a person with the
    # surrounding marketing copy as their title.
    "work__item", "work-item", "portfolio", "our-work", "project-card",
    "client-logo", "clients",
)

# Domains that are where a quote lives rather than where a person works.
_QUOTE_SOURCE_DOMAINS = frozenset(
    {"twitter.com", "x.com", "mastodon.social", "bsky.app", "threads.net",
     "producthunt.com", "news.ycombinator.com", "reddit.com", "youtube.com"}
)


def _links_off_site(href: str | None, page_host: str | None) -> bool:
    """Does this link leave the site being crawled?

    A person's name wrapped in an off-site link is being *cited*, not listed.
    When the page's own host is unknown the check is limited to the domains
    that only ever host quotes, so it cannot start dropping real people from a
    caller that did not supply context.
    """
    if not href:
        return False
    registrable = registrable_domain(href)
    if not registrable:
        return False
    if registrable in _QUOTE_SOURCE_DOMAINS:
        return True
    if not page_host:
        return False
    return registrable != (registrable_domain(page_host) or page_host)


# A title that names an employer: "Co-founder and CEO at Hugging Face",
# "Co-founder, Cal.com", "Geschäftsführer bei Acme".
_EMPLOYER_IN_TITLE_RE = re.compile(
    r"(?:\s+at\s+|\s+bei\s+|\s+von\s+|\s*@\s*|,\s*)"
    r"([A-Z][\w&.'\-]*(?:\s+[\w&.'\-]+){0,3})\s*$"
)

#: The "of" form, which is genuinely ambiguous and needs the function
#: vocabulary below to resolve. Measured on the live corpus:
#:
#:   Head of Marketing / Director of Technology  -> a function
#:   CTO and co-founder of Getsafe               -> a company
#:   Founder & owner of Seidenfadenknits         -> a company
#:
#: The preposition does not separate them; what follows it does. Excluding "of"
#: entirely was safe but let three wrong-employer prospects through, and
#: including it blindly would delete every "Head of Sales" in the corpus.
_EMPLOYER_AFTER_OF_RE = re.compile(
    r"\s+of\s+([A-Z][\w&.'\-]*(?:\s+[\w&.'\-]+){0,3})\s*$"
)

#: Business functions and departments. A title reading "<role> of <one of
#: these>" names what the person does, not who they work for. Kept as a closed
#: vocabulary so an unrecognised word leaves the title alone rather than
#: guessing -- the failure direction here deletes a real buyer.
_A_FUNCTION_NOT_A_COMPANY = frozenset(
    {
        "sales", "marketing", "engineering", "technology", "tech", "product",
        "design", "operations", "ops", "finance", "people", "hr", "talent",
        "growth", "revenue", "strategy", "communications", "policy", "brand",
        "content", "data", "analytics", "security", "legal", "compliance",
        "research", "delivery", "partnerships", "customer service",
        "customer success", "customer experience", "business development",
        "digital", "digital product", "experience design", "leading design",
        "events", "logistics", "procurement", "quality", "support", "it",
        "fintech", "innovation", "creative", "production", "insight",
        "insights", "media", "social", "seo", "paid media", "e-commerce",
        "ecommerce", "retail", "training", "learning", "recruitment",
        "warehouse operations", "logistics and warehouse operations",
        "communications & policy", "staff", "studio", "the board",
    }
)

# Trailing segments that look like an employer but are a region, a team or a
# legal form.
_NOT_AN_EMPLOYER = frozenset(
    {
        "emea", "apac", "amer", "americas", "uk", "us", "usa", "eu", "europe",
        "asia", "global", "international", "north america", "latam", "dach",
        "ltd", "limited", "inc", "llc", "gmbh", "sa", "sas", "bv", "ab", "plc",
        "remote", "hybrid", "team", "group", "division", "office",
    }
)


#: Legal forms and corporate suffixes. A tail carrying one of these is a
#: company by its own declaration, which is the only evidence strong enough to
#: justify deleting a buyer.
_COMPANY_SUFFIX = re.compile(
    r"\b(gmbh|ag|kg|ohg|ug|mbh|se|inc|llc|ltd|limited|plc|corp|corporation|"
    r"co|company|bv|nv|sa|sas|sarl|spa|srl|oy|ab|as|aps|pty|holdings?|group|"
    r"partners|ventures|labs|studio|studios|agency|media|technologies|systems)\b"
    r"|\.(com|de|io|co|net|org|ai|studio|agency)\b",
    re.IGNORECASE,
)


def _looks_like_a_company(tail: str) -> bool:
    """Is this trailing phrase positively identifiable as a company?

    Deliberately conservative. The alternative -- treating anything unfamiliar
    as a company -- deletes real buyers whose function nobody happened to list,
    and does so silently.
    """
    if not tail:
        return False
    if _is_a_function(tail):
        return False
    if _COMPANY_SUFFIX.search(tail):
        return True
    # A capitalised word that is not a function and not a common noun phrase:
    # "Aligent", "Globex Industries", "Getsafe". Requiring every word to be
    # capitalised keeps ordinary functions out -- "Talent Acquisition" is
    # capitalised too, which is why the function check runs first and why a
    # single unrecognised capitalised word is not enough on its own.
    words = tail.split()
    if not words:
        return False

    # A single capitalised word that is not an ordinary business noun.
    # "Aligent", "Getsafe", "Seidenfadenknits" -- a proper noun with nothing
    # else it could be.
    if len(words) == 1:
        return words[0][:1].isupper() and words[0].lower() not in _COMMON_TAIL_NOUNS

    # Beyond one word, capitalisation stops discriminating -- "Globex
    # Industries" and "Talent Acquisition" are the same shape. The head noun
    # does discriminate: a function *ends* in an ordinary business noun
    # ("Acquisition", "Chain", "Relations", "Audit"), while a company name ends
    # in something that is not one ("Industries", "Face", "McCain", "Viant").
    #
    # Every word must still be capitalised, so a fragment of prose cannot
    # qualify, and any word being unrecognised is not enough on its own -- only
    # the last one decides, because that is the word the phrase is *about*.
    if not all(w[:1].isupper() or w.lower() in _FUNCTION_CONNECTIVES for w in words):
        return False
    return words[-1].lower() not in _COMMON_TAIL_NOUNS


#: Single capitalised words that follow "of" in an ordinary title and are not
#: companies. Short by design: this only has to cover the one-word case, and a
#: word landing here merely keeps a buyer rather than deleting one.
_COMMON_TAIL_NOUNS = frozenset(
    {
        "sustainability", "risk", "treasury", "audit", "compliance", "tax",
        "engineering", "marketing", "sales", "product", "design", "technology",
        "operations", "finance", "people", "talent", "growth", "revenue",
        "strategy", "communications", "brand", "content", "data", "security",
        "legal", "research", "delivery", "partnerships", "digital", "events",
        "logistics", "procurement", "quality", "support", "innovation",
        "creative", "production", "insights", "media", "staff", "training",
        "recruitment", "analytics", "infrastructure", "platform", "diversity",
        "inclusion", "sourcing", "merchandising", "distribution", "publishing",
        # Head nouns of multi-word functions. These decide the multi-word case
        # -- a function is *about* its last word, and "Talent Acquisition" is
        # about acquisition while "Globex Industries" is about Globex.
        "acquisition", "chain", "relations", "science", "estate", "culture",
        "audit", "affairs", "development", "management", "services", "success",
        "experience", "excellence", "transformation", "enablement", "planning",
        "intelligence", "assurance", "governance", "safety", "wellbeing",
        "engagement", "retention", "acquisition", "operations", "systems",
    }
)


def _is_a_function(tail: str) -> bool:
    """Does this trailing phrase name a business function rather than a company?

    Checked whole and then by leading words, so "Digital Product for Retail" and
    "Customer Success" both resolve without either being listed twice.

    A *trailing* proper noun after a function defeats it: "VP of Marketing
    McCain" is a real wrong-employer credit, and "Marketing" alone would
    otherwise excuse it.
    """
    lowered = tail.lower().strip()
    if lowered in _A_FUNCTION_NOT_A_COMPANY:
        return True

    words = lowered.split()
    for size in (4, 3, 2, 1):
        if len(words) < size:
            continue
        head = " ".join(words[:size])
        if head not in _A_FUNCTION_NOT_A_COMPANY:
            continue
        rest = words[size:]
        if not rest:
            return True
        # "Marketing McCain" -- the function is a prefix of something longer,
        # and the remainder is not itself function vocabulary. But
        # "Digital Product for Retail" continues the function, so the remainder
        # is scanned for a connective plus more function words rather than
        # rejected on the first unknown token.
        if _continues_a_function(rest):
            return True
        return False
    return False


def _continues_a_function(words: list[str]) -> bool:
    """Is this remainder more of the same function phrase, or a company name?"""
    if not words:
        return True
    if all(word in _FUNCTION_CONNECTIVES for word in words):
        return True
    remainder = " ".join(words)
    if remainder in _A_FUNCTION_NOT_A_COMPANY:
        return True
    # A connective introduces more function: "... for Retail", "... and Policy".
    if words[0] in _FUNCTION_CONNECTIVES:
        return _continues_a_function(words[1:])
    return False


#: Words that continue a function phrase without naming a company.
_FUNCTION_CONNECTIVES = frozenset(
    {"and", "&", "for", "of", "the", "our", "group", "team", "department"}
)


def names_a_different_employer(
    title: str | None, organization_name: str | None
) -> str | None:
    """Return the employer a title names, when it is not this organization.

    Testimonial credits are indistinguishable from team headings by layout —
    a name beside a job title — and the only thing that separates them is that
    the title names somebody else's company. Observed live: Plausible's
    homepage yielded "Clem Delangue, Co-founder and CEO at Hugging Face" and
    Metabase's yielded "Peer Richelsen, Co-founder, Cal.com", both stored as
    buyers at the wrong company.
    """
    if not title or not organization_name:
        return None

    stripped = title.strip()
    # A later "at"/"bei" wins over an earlier "of": in "Director of Global
    # Partnerships At Viant" the function is what precedes, and the employer is
    # what follows the last preposition.
    match = _EMPLOYER_IN_TITLE_RE.search(stripped)
    if match is None:
        # The "of" form only counts when what follows is not a business
        # function. See `_A_FUNCTION_NOT_A_COMPANY`.
        of_match = _EMPLOYER_AFTER_OF_RE.search(stripped)
        if of_match is None:
            return None
        tail = of_match.group(1).strip()
        # Inverted: the tail must look *positively* like a company before it is
        # treated as one. The first version asked whether the tail was a known
        # function and treated everything unrecognised as an employer -- and a
        # non-None return here deletes the candidate, so an unlisted function
        # silently destroyed a real buyer. Measured over 8 role prefixes and 40
        # real business functions, 312 of 320 were misread: "Head of
        # Sustainability", "VP of Talent Acquisition", "Head of Supply Chain".
        #
        # Failing toward keeping the buyer is the correct direction, and it
        # costs nothing here: the three cases this branch was added for are
        # already caught by the organization-name containment check below.
        if not _looks_like_a_company(tail):
            return None
        match = of_match

    candidate = match.group(1).strip()
    if candidate.lower() in _NOT_AN_EMPLOYER:
        return None
    # A trailing word that is itself part of the role is not an employer.
    if classify_title(candidate).is_buyer:
        return None

    normalized_candidate = normalize_org_name(candidate)
    normalized_org = normalize_org_name(organization_name)
    if not normalized_candidate or not normalized_org:
        return None

    # Either direction of containment counts as the same company: "Acme" on
    # "Acme Analytics Ltd"'s page is not a third party.
    if (
        normalized_candidate == normalized_org
        or normalized_candidate in normalized_org
        or normalized_org in normalized_candidate
    ):
        return None

    return candidate


def _is_third_party_credit(
    node: Node, title: str, page_host: str | None = None
) -> bool:
    """Does this look like someone at another company being quoted?

    Several independent signals, any one sufficient, because testimonial
    markup varies and a team heading is otherwise structurally identical:

    * the element sits inside a quotation element;
    * an ancestor's class labels a testimonial or social-proof widget;
    * **the name is wrapped in a link that leaves this site** — a team page
      links to internal profiles or to nothing, whereas a quote links to where
      it was said. Observed live: Plausible's homepage wraps each credit in
      ``<a href="https://twitter.com/robhope/status/…">``, and the widget's
      class sat on a sibling rather than an ancestor, so nothing else caught it;
    * the title names a different employer.
    """
    ancestor = node
    for _ in range(6):
        ancestor = ancestor.parent
        if ancestor is None:
            break
        if ancestor.tag in _QUOTE_ANCESTORS:
            return True
        # Real pages label their testimonial widgets; the class attribute is
        # often the only structural signal available.
        classes = (ancestor.attributes.get("class") or "").lower()
        if any(hint in classes for hint in _QUOTE_CLASS_HINTS):
            return True
        if ancestor.tag == "a" and _links_off_site(
            ancestor.attributes.get("href"), page_host
        ):
            return True

    # "Chief Operating Officer, Globex Industries" — the trailing segment is
    # neither a role nor a region, so it is most likely an employer.
    #
    # The region check is the point of the sentence above and was missing from
    # the code below it. Without it "VP Marketing, EMEA", "CTO, Europe" and
    # "Head of Sales, APAC" were all read as somebody else's employees and
    # deleted — genuine buyers with ordinary regional titles, dropped silently
    # and counted as quoted outsiders. `names_a_different_employer` consults the
    # same vocabulary; this path did not.
    if "," in title:
        tail = title.split(",")[-1].strip()
        if (
            tail
            and tail.lower() not in _NOT_AN_EMPLOYER
            and not classify_title(tail).is_buyer
            and len(tail.split()) <= 5
        ):
            return True

    return False


def _split_name_and_title(text: str) -> tuple[str, str] | None:
    """Split "Jane Smith, Head of Sales" into its two halves.

    Only accepts the split when the first half validates as a name and the
    second is short enough to be a title; anything else is left for the other
    strategies rather than forced into this shape.
    """
    for separator in (",", " - ", " – ", " — ", " | ", ": "):
        if separator not in text:
            continue
        head, _, tail = text.partition(separator)
        head, tail = head.strip(), tail.strip()
        if not head or not tail or len(tail) > MAX_TITLE_TEXT:
            continue
        if looks_like_person_name(head):
            return tidy_person_name(head), tail
    return None


#: Function words that only occur inside a sentence. A job title is a noun
#: phrase; prose is not. German matters here because every German noun is
#: capitalised, so "Dein Partner für Data-driven Advertising" is shaped exactly
#: like a title and reads as one to every check built for English.
_PROSE_FUNCTION_WORDS = frozenset(
    {
        # German
        "dem", "den", "der", "die", "das", "des", "im", "in", "bei", "für",
        "mit", "von", "zum", "zur", "unser", "unsere", "dein", "deine", "ihr",
        "ihre", "sowie", "und", "als", "auf", "aus", "durch", "über",
        # English
        "the", "a", "an", "our", "your", "their", "with", "through", "across",
    }
)

#: Words that open a genuine German board title. "Mitglied der Geschäftsführung"
#: (member of the executive board) and "Assistenz der Geschäftsführung"
#: (assistant to it) are the same shape, and only the leading word separates
#: the person who sits on the board from the department that supports it.
_GERMAN_BOARD_LEAD = frozenset(
    {"mitglied", "vorsitzender", "vorsitzende", "sprecher", "sprecherin",
     "stellvertretender", "stellvertretende", "leiter", "leiterin"}
)

#: German role and department nouns. Present in a job description, absent from
#: a personal name -- which is the distinction capitalisation cannot make.
_GERMAN_ROLE_NOUN = re.compile(
    r"\b(gesch[äa]ftsf[üu]hr\w*|vorstand\w*|inhaber\w*|assistenz|leitung|"
    r"leiter\w*|abteilung\w*|vertretung\w*|prokurist\w*|gesellschaft\w*|"
    r"aufsichtsrat\w*|direktion|bereichsleit\w*|niederlassung\w*|"
    r"verwaltung\w*|redaktion|sitz)\b",
    re.IGNORECASE,
)

#: Imperative verbs that open a link's text rather than name a person.
_CALL_TO_ACTION = frozenset(
    {
        # German
        "mehr", "jetzt", "hier", "alle", "zum", "weiter", "lesen", "erfahren",
        "entdecken", "kontakt", "anfragen",
        # English
        "learn", "read", "see", "view", "discover", "explore", "find", "get",
        "book", "start", "contact", "download", "watch", "show",
        # Second words, so a two-word call to action is recognised whole:
        # "Learn More", "Read More", "Mehr Erfahren".
        "more", "details", "profile", "info", "now",
    }
)

#: "Partner" is a buying role in "Managing Partner" and a *commercial*
#: relationship in "AWS Partner" or "Dein Partner für …". The difference is
#: whether a seniority word accompanies it.
_PARTNER_SENIORITY = re.compile(
    r"\b(managing|senior|founding|general|equity|name|creative|strategy"
    # Practice areas, which is how professional-services firms title partners.
    r"|tax|audit|legal|corporate|advisory|transaction|assurance|consulting"
    r"|deal|restructuring|litigation|dispute)\b",
    re.IGNORECASE,
)


def reads_as_prose(text: str) -> bool:
    """Is this a sentence fragment rather than a label?

    Three live false buyers came in this way, all German, all with a title that
    is marketing copy: "Dein Partner für Data-driven Advertising" (a flip-box
    heading), "AWS Partner" (a feature list item) and "dem Chief Digital Officer
    im Mittelstand" (a clause from a paragraph). Each contains a real buyer word
    -- Partner, Chief Digital Officer -- which is why title classification alone
    could not reject them.

    The signal is grammatical rather than lexical, so it does not need a list
    of the phrases already seen.
    """
    words = [w.strip(".,;:!?()").lower() for w in (text or "").split()]
    if not words:
        return False

    # A single letter is an initial, not an article. "David A. Yovanno" and
    # "David A. Steinberg" are real people, and treating their middle initial
    # as the English article "a" rejected both.
    words = [w for w in words if len(w) > 1]
    if not words:
        return False

    # A call to action is not a person. "Mehr Erfahren" ("learn more") is the
    # text of a link to somebody's profile, and it became the person that link
    # points at. Verbs in the imperative are the signal, and they are the same
    # handful in any language a page is written in.
    # Two words, the first an imperative: "Mehr Erfahren", "Learn More".
    # Requiring the *second* word to be non-name-like keeps "Contact
    # Nkemdirim" and "Book Chen", which are real names beginning with a word
    # that is also a verb.
    if words[0] in _CALL_TO_ACTION and (
        len(words) == 1 or words[-1] in _CALL_TO_ACTION or words[-1] in _PROSE_FUNCTION_WORDS
    ):
        return True

    # A leading function word is a fragment, never a title: no job is called
    # "dem Chief Digital Officer" or "der Studio Gong".
    if words[0] in _PROSE_FUNCTION_WORDS:
        return True

    # A function word *inside* the phrase is prose too -- but three exemptions,
    # each found by testing against inputs the live corpus does not contain:
    #
    #  * nobiliary particles. "von", "der", "den", "zur" are standard name
    #    particles, and rejecting them deleted Jan van der Berg, Karl von
    #    Habsburg and Klaus von Klitzing -- in the very language this rule was
    #    written for;
    #  * a phrase opening with a real role, whose tail extends the title:
    #    "Chief Growth Officer & Mitglied der Geschäftsleitung";
    #  * German board titles, which are built on "der": "Mitglied der
    #    Geschäftsführung", "Vorsitzender der Geschäftsführung".
    interior = set(words[1:]) & (
        _PROSE_FUNCTION_WORDS - {"of", "and", "the"} - _NAME_PARTICLES
    )
    if interior and not classify_title(" ".join(words[:3])).is_buyer:
        return True

    # A role noun anywhere in the phrase means it describes a job, not a
    # person. This is what the particle exemption above cost: exempting "der"
    # so that "Karl von Habsburg" survives also let "Geschäftsführer der Studio
    # Gong" and "Assistenz der Geschäftsführung" through -- and those reached
    # the corpus as people *with inferred email addresses*, which is the worst
    # form the failure takes. A name never contains one of these words; a
    # German role phrase always does.
    # A bare role word *is* a title -- "Geschäftsführer", "Vorstand",
    # "Inhaber". What marks a fabrication is a role word carrying extra
    # material: "Geschäftsführer der Studio Gong" names a company, "Assistenz
    # der Geschäftsführung" names a department. One word is a job; several
    # around a role noun is a description of one.
    if (
        len(words) > 1
        and _GERMAN_ROLE_NOUN.search(text or "")
        and words[0] not in _GERMAN_BOARD_LEAD
    ):
        return True

    # "der/den/zur" survives the particle exemption above, so a German board
    # title reaches here intact rather than being read as a sentence.

    # "Partner" is a commercial relationship when something *qualifies* it --
    # "AWS Partner", "Stripe Partner ecosystem" -- and a job title when it
    # stands alone or beside a seniority or ownership word. Rejecting the bare
    # form deleted a real buyer: Imogen Woodham at WOOD&HAM is a "Partner".
    if (
        "partner" in words
        and len(words) > 1
        and not _PARTNER_SENIORITY.search(text or "")
        and not _OWNERSHIP_TITLE.search(text or "")
    ):
        return True

    return False


def _looks_like_a_role_label(text: str, node: Node) -> bool:
    """Is this short string plausibly somebody's job title?

    Used only for counting. It requires a name nearby, which is what separates
    "Senior Engineer" beside a person from an arbitrary two-word heading.
    """
    if not 1 <= len(text.split()) <= 8:
        return False
    return _find_name_near(node) is not None


def _is_a_field_label(node: Node) -> bool:
    """Is this element the *label* of a field rather than a value?

    A statutory imprint is a run of "<strong>Label</strong>: value" pairs, and
    several labels are shaped exactly like names. Getsafe's imprint reads
    "<strong>Managing Directors</strong>: Christian Wiens, Marius Simon …
    <strong>VAT ID No</strong>.: DE29 4955 956" -- the real directors sit in
    plain text, so the proximity search walked past them to the next bold
    element and stored **VAT ID No** as a person with the title "Managing
    Director".

    The signal is the punctuation that follows, not the words themselves: a
    label is followed by a colon. This is a structural test rather than a
    blacklist, so it holds for the German, Austrian and English imprints alike
    and for labels nobody has seen yet.
    """
    # A name is not a label, whatever punctuation follows it. Without this the
    # rule fired on the ordinary "<strong>Jane Smith</strong>: Chief Executive
    # Officer" team card and silently dropped every person on it -- a recall
    # regression across an entire common layout, in exchange for catching
    # "VAT ID No", which fails `looks_like_person_name` and so is unaffected.
    own_text = _clean(node.text(deep=False))
    if looks_like_person_name(own_text):
        return False

    following = node.next
    while following is not None:
        text = following.text() if following.tag == "-text" else following.text(deep=True)
        text = (text or "").strip()
        if text:
            return text.startswith(":") or text.startswith(".:")
        following = following.next
    return False


def _find_name_near(node: Node) -> str | None:
    """Look for a person's name in the relations that a team card actually uses.

    Order matters: the name is nearly always *before* the title in reading
    order, and inside the same card.
    """
    # 1. Preceding siblings, nearest first. Both the shallow and the deep
    #    reading are tried: a name sitting beside its own email address —
    #    "<dt>Jason Fried, <a>jason@…</a></dt>" — fails the deep reading
    #    because of the "@", but the element's own text is exactly the name.
    sibling = node.prev
    hops = 0
    while sibling is not None and hops < 4:
        if sibling.tag != "-text" and not _is_a_field_label(sibling):
            for text in (
                _clean(sibling.text(deep=False)),
                _clean(sibling.text(deep=True, separator=" ")),
            ):
                if looks_like_person_name(text):
                    return tidy_person_name(text)
            hops += 1
        sibling = sibling.prev

    # 2. Other children of the parent card.
    parent = node.parent
    if parent is not None:
        for child in parent.iter(include_text=False):
            if child is node:
                continue
            if child.tag not in _NAME_TAGS or _is_a_field_label(child):
                continue
            text = _clean(child.text(deep=False))
            if looks_like_person_name(text):
                return tidy_person_name(text)

    # 3. The grandparent card's heading, for layouts that wrap each field.
    grandparent = parent.parent if parent is not None else None
    if grandparent is not None:
        for child in grandparent.traverse(include_text=False):
            if child.tag not in ("h1", "h2", "h3", "h4", "h5", "h6", "strong"):
                continue
            if _is_a_field_label(child):
                continue
            text = _clean(child.text(deep=False))
            if looks_like_person_name(text):
                return tidy_person_name(text)

    # 4. Following sibling, for the minority of layouts that put the title first.
    following = node.next
    hops = 0
    while following is not None and hops < 2:
        if following.tag != "-text":
            text = _clean(following.text(deep=True, separator=" "))
            if looks_like_person_name(text):
                return tidy_person_name(text)
            hops += 1
        following = following.next

    return None


def _contact_near(node: Node, name: str) -> dict:
    """Pick up a mailto: link or a personal page inside the same team card.

    An address found beside a person is attributed to *that* person, which is
    strictly better evidence than generating one from a domain pattern. The
    personal page is recorded so a later pass can fetch it — team cards very
    often link to a bio page carrying the direct address.
    """
    extras: dict = {"acquisition": "observed"}
    parent = node.parent
    container = parent.parent if parent is not None else parent
    if container is None:
        return extras

    surname = (name.split()[-1] if name else "").lower()
    for anchor in container.css("a[href]"):
        href = (anchor.attributes.get("href") or "").strip()
        if href.lower().startswith("mailto:"):
            address = href[7:].split("?")[0].strip().lower()
            if address and "@" in address:
                extras["email"] = address
        elif surname and len(surname) >= 4 and surname in href.lower():
            # A link whose path carries the person's surname is very likely
            # their own page rather than a nav item.
            extras.setdefault("profile_url", href)

    return extras


def _linkedin_near(node: Node) -> str | None:
    parent = node.parent
    container = parent.parent if parent is not None else parent
    if container is None:
        return None
    for anchor in container.css("a"):
        validated = safe_profile_url(anchor.attributes.get("href"))
        if validated:
            return validated
    return None


# --- Strategy 3: inline prose --------------------------------------------


def _from_inline_text(tree: HTMLParser, source_url: str | None) -> list[BuyerCandidate]:
    found: list[BuyerCandidate] = []

    body = tree.body or tree.root
    if body is None:
        return found

    # separator=" " matters: without it selectolax concatenates adjacent
    # elements directly, so <h3>Eric Webster, Chief Business Officer</h3>
    # followed by a bio produced "…Chief Business OfficerEric has led…" and the
    # inline pattern captured the bio as part of the title. Observed live.
    text = _clean(body.text(deep=True, separator=" "))[:200_000]

    for match in _INLINE_RE.finditer(text):
        name = tidy_person_name(_clean(match.group("name")))
        title = _clean(match.group("title"))
        if not looks_like_person_name(name):
            continue

        classification = classify_title(title)
        if not classification.is_buyer:
            continue

        # This path reads flattened page text, so a capture routinely runs past
        # the end of the title. Trim at the first sentence boundary before
        # judging length: "Chief Technology Officer. The office is in New York"
        # is a real title with a sentence stuck to it, and rejecting it outright
        # loses a genuine buyer.
        title = _TRAILING_SENTENCE.split(title, 1)[0].strip() or title
        if reads_as_prose(title) or reads_as_prose(name):
            continue

        # What remains must still be short enough to be a title. A single buyer
        # word anywhere in a long run is enough to classify it, which is how
        # "Biotis See more work A true partner who" -- a portfolio credit for a
        # client -- became somebody's job.
        if len(title.split()) > _MAX_TITLE_WORDS_IN_PROSE:
            continue

        classification = classify_title(title)
        if not classification.is_buyer:
            continue

        start = max(0, match.start() - 60)
        found.append(
            BuyerCandidate(
                full_name=name,
                title=normalize_title(title),
                classification=classification,
                # Prose is the weakest signal: the pattern also matches
                # testimonials and press quotes about people at other companies.
                confidence=0.4,
                source_url=source_url,
                locator="inline text pattern",
                context=text[start : match.end() + 40],
            )
        )

    return found


# --- Strategy 4: a sentence that says who founded or runs the company ------

_HONORIFIC = r"(?:(?:Mr|Mrs|Ms|Dr|Shri|Sri|Smt|Er|Late)\.?\s+)?"
_SENTENCE_NAME = (
    # A full stop only after a short form: "Mohd.", "S." -- never "Gupta. It".
    r"(?P<name>(?:(?:[A-ZÀ-Þ][a-zà-ÿ'’\-]{1,19}|[A-Z][a-z]{0,3}\.)\s+){1,3}"
    r"[A-ZÀ-Þ][a-zà-ÿ'’\-]{1,19})"
)
_SENTENCE_ROLE = (
    r"(?P<title>(?:[Cc]o-?)?[Ff]ounder(?:\s+(?:and|&)\s+(?:CEO|[Dd]irector|[Oo]wner))?"
    r"|[Oo]wner|[Pp]roprietor|[Pp]roprietress|[Mm]anaging\s+[Dd]irector|CEO)"
)
_FOUNDER_SENTENCES = (
    # "founded in 1984 by Shri Ram Prasad Gupta"
    re.compile(
        r"\b(?:founded|established|started|set\s+up)\s+(?:in\s+(?:the\s+year\s+)?\d{4}\s+)?by\s+"
        r"(?:(?:our|its)\s+founder,?\s+)?" + f"(?P<hon>{_HONORIFIC})" + _SENTENCE_NAME
    ),
    # "our founder, Mr. Anil Kumar" / "Proprietor: Anil Kumar"
    re.compile(
        r"\b(?:[Oo]ur|[Ii]ts|[Tt]he)\s+" + _SENTENCE_ROLE + r"\s*[,:]?\s+"
        + f"(?P<hon>{_HONORIFIC})" + _SENTENCE_NAME
    ),
    re.compile(
        r"(?:^|[.\s])" + _SENTENCE_ROLE + r"\s*(?:[Nn]ame)?\s*[:\-–]\s*"
        + f"(?P<hon>{_HONORIFIC})" + _SENTENCE_NAME
    ),
    # "Mr. Anil Kumar is the founder"
    re.compile(
        f"(?P<hon>{_HONORIFIC})" + _SENTENCE_NAME + r"\s+is\s+(?:the|our)\s+" + _SENTENCE_ROLE + r"\b"
    ),
    # "I'm Jane Smith, and I started ...": how small shops introduce themselves.
    # The second half matters: a reviewer also says who they are.
    re.compile(
        r"\b(?:I['’]m|I\s+am|[Mm]y\s+name\s+is|[Mm]y\s+name['’]s)\s+"
        + f"(?P<hon>{_HONORIFIC})" + _SENTENCE_NAME
        + r"(?=[^.!?]{0,160}\b(?:founder|owner|founded|started|created|set\s+up|launched"
        r"|maker\s+behind)\b)"
    ),
    # "Jane Smith, founder of Acme"
    re.compile(
        f"(?P<hon>{_HONORIFIC})" + _SENTENCE_NAME
        + r"\s*,\s*(?:the\s+)?" + _SENTENCE_ROLE + r"\s+of\b"
    ),
)
#: A sentence about this company, rather than about a client or a brand it sells.
_OWN_COMPANY = re.compile(r"\b(?:we|our|us|the\s+company|the\s+firm)\b", re.IGNORECASE)


def _from_name_then_role(
    tree: HTMLParser, source_url: str | None, page_host: str | None
) -> list[BuyerCandidate]:
    """An element that says only "Asha Verma (Owner)", as supplier pages do."""
    out = []
    for node in tree.css("p, span, div, li, td, strong, b, h3, h4, h5"):
        text = _clean(node.text(deep=True, separator=" "))
        found = name_in_title(text) if len(text) <= 120 else None
        if found:
            name, role = found
            out.append(BuyerCandidate(
                full_name=name, title=normalize_title(role), classification=classify_title(role),
                confidence=0.6, source_url=source_url, locator="name (role)", context=text,
                extras={
                    "raw_title": role, "pair_in_one_element": True,
                    "in_quotation_context": _is_third_party_credit(node, role, page_host),
                },
            ))
    return out


def _from_founder_sentences(
    tree: HTMLParser, source_url: str | None, organization_name: str | None
) -> list[BuyerCandidate]:
    """Owners named in prose: how small Indian makers usually introduce them.

    The sentence must be about this company. "Founded by" on a client page names
    somebody else's founder, and that is a wrong-employer record.
    """
    body = tree.body or tree.root
    if body is None:
        return []
    text = _clean(body.text(deep=True, separator=" "))[:200_000]
    own_words = {
        w for w in normalize_org_name(organization_name or "").split() if len(w) >= 4
    }
    found = []
    for pattern in _FOUNDER_SENTENCES:
        for match in pattern.finditer(text):
            # Somebody who has died cannot be written to.
            if match["hon"].lower().startswith("late"):
                continue
            words = match["name"].split()
            # The pattern takes up to four capitalised words and may run into
            # the next sentence; trim from the end until it is a name.
            while len(words) > 2 and not looks_like_person_name(" ".join(words)):
                words.pop()
            name = tidy_person_name(" ".join(words))
            if not looks_like_person_name(name) or reads_as_prose(name):
                continue
            # From the last full stop that is not an abbreviation's.
            before = re.split(r"(?<=[a-z]{3})[.!?]\s", text[max(0, match.start() - 200):match.start()])[-1]
            around = before + text[match.start():match.end() + 80]
            if not (
                _OWN_COMPANY.search(around)
                or any(w in normalize_org_name(around).split() for w in own_words)
            ):
                continue
            title = match.groupdict().get("title") or "Founder"
            classification = classify_title(title)
            if not classification.is_buyer:
                continue
            found.append(BuyerCandidate(
                full_name=name, title=normalize_title(title), classification=classification,
                # As weak as other prose: right about the role, less so about
                # whether the person is still there.
                confidence=0.45, source_url=source_url, locator="founder sentence",
                context=text[max(0, match.start() - 60):match.end() + 60],
            ))
    return found


# --- Finding the page in the first place ---------------------------------


def find_team_page_urls(html: str, base_url: str, *, limit: int = 4) -> list[str]:
    """Rank links on a homepage by how likely they are to list people.

    Path matches are trusted above link text because navigation labels are
    translated and stylised while URL paths are conventional.
    """
    from urllib.parse import urljoin, urlsplit

    if not html:
        return []
    try:
        tree = HTMLParser(html)
    except Exception:  # noqa: BLE001
        return []

    base_host = urlsplit(base_url).hostname or ""
    scored: dict[str, float] = {}

    for anchor in tree.css("a"):
        href = anchor.attributes.get("href") or ""
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue

        absolute = urljoin(base_url, href)
        parts = urlsplit(absolute)
        if parts.scheme not in ("http", "https"):
            continue
        # Stay on the company's own site; an off-site "team" link is someone
        # else's team.
        if (parts.hostname or "").removeprefix("www.") != base_host.removeprefix("www."):
            continue

        path = parts.path or "/"
        if len(path) > 120:
            continue

        score = 0.0
        if any(pattern.search(path) for pattern in _TEAM_PATH_RE):
            score += 1.0
        if TEAM_LINK_TEXT.search(_clean(anchor.text(deep=True, separator=" "))):
            score += 0.4
        # A shallow path is more likely to be the real section page.
        depth = len([p for p in path.split("/") if p])
        if score > 0 and depth <= 2:
            score += 0.2

        if score > 0:
            url = parts._replace(query="", fragment="").geturl()
            scored[url] = max(scored.get(url, 0.0), score)

    return [url for url, _ in sorted(scored.items(), key=lambda kv: -kv[1])][:limit]


# Paths worth trying even when nothing links to them. Team-page discovery
# otherwise depends entirely on a site's navigation wording, which varies far
# more than its URLs do — observed live: 37signals publishes its founders at
# /about, and the homepage link was not matched at all. Probing a handful of
# conventional paths is the same trick that worked for derived domains: a few
# cheap requests beat leaving a company buyer-less.
CONVENTIONAL_TEAM_PATHS = (
    "/about", "/about-us", "/team", "/our-team", "/people",
    "/leadership", "/company", "/who-we-are",
)


def conventional_team_urls(base_url: str, *, exclude: set[str] | None = None) -> list[str]:
    """Conventional team-page URLs for a site, minus any already known."""
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return []

    excluded = {u.rstrip("/") for u in (exclude or set())}
    urls: list[str] = []
    for path in CONVENTIONAL_TEAM_PATHS:
        url = urlunsplit((parts.scheme, parts.netloc, path, "", ""))
        if url.rstrip("/") not in excluded:
            urls.append(url)
    return urls
