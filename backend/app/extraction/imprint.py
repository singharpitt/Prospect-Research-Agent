"""Extraction for the statutory web imprint.

Germany and Austria (DDG §5, formerly TMG §5) require a commercial website to
publish the provider's name, the **named natural persons authorised to
represent it**, a postal address, an email address and a phone number. France
requires "mentions légales" naming the *directeur de la publication* (LCEN
art. 6.III).

That makes the page unusual and valuable: the decision-maker's name is a
compliance artefact on the company's own property rather than a marketing
choice, so it does not depend on the company wanting to be reached.

Two cautions shape this module.

The page is dense with things that look like names and are not. A German
imprint sits a street address, a court of registration, a VAT number and a
regulator directly beside the officer's name — an early probe of this idea
returned "Gladbacher Straße" as a person. Candidates are therefore validated,
not merely pattern-matched.

And the contact details an imprint carries are the *company's*, published
because the law demands a reachable company. They are not the named officer's
personal address, and this module never returns them as though they were. That
distinction is the caller's to preserve; see :func:`extract_officers` versus
:func:`extract_imprint_contacts`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.extraction.people import looks_like_person_name, tidy_person_name

#: Conventional paths, in the order they are worth trying. The German forms
#: come first because that is the jurisdiction that compels the page.
IMPRINT_PATHS: tuple[str, ...] = (
    "/impressum",
    "/de/impressum",
    "/impressum/",
    "/imprint",
    "/legal-notice",
    "/mentions-legales",
    "/fr/mentions-legales",
    "/rechtliches/impressum",
    "/ueber-uns/impressum",
)

#: Words that mark a link as pointing at the imprint, in href or link text.
_IMPRINT_LINK_HINTS: tuple[str, ...] = (
    "impressum", "imprint", "legal-notice", "legal notice",
    "mentions-legales", "mentions légales", "mentions legales",
    "rechtliche", "aviso-legal",
)

#: Role labels that denote a person who can authorise a purchase, mapped to the
#: buyer tier the title implies. Ordered longest-first so that
#: "Vertretungsberechtigter Gesellschafter" is not shadowed by a shorter match.
_OFFICER_ROLES: tuple[tuple[str, str, str], ...] = (
    (r"vertretungsberechtigte[rn]?\s+gesellschafter", "Vertretungsberechtigter Gesellschafter", "tier_1"),
    (r"directeur\s+de\s+la\s+publication", "Directeur de la publication", "tier_1"),
    (r"directrice\s+de\s+la\s+publication", "Directrice de la publication", "tier_1"),
    (r"vertretungsberechtigte[rn]?", "Vertretungsberechtigter", "tier_1"),
    (r"gesch[äa]ftsf[üu]hrerin", "Geschäftsführerin", "tier_1"),
    (r"gesch[äa]ftsf[üu]hrer", "Geschäftsführer", "tier_1"),
    (r"gesch[äa]ftsf[üu]hrung", "Geschäftsführung", "tier_1"),
    (r"vorstandsvorsitzende[rn]?", "Vorstandsvorsitzender", "tier_1"),
    (r"vertreten\s+durch", "Vertreten durch", "tier_1"),
    (r"vorst[äa]ndin", "Vorständin", "tier_1"),
    (r"vorstand", "Vorstand", "tier_1"),
    (r"inhaberin", "Inhaberin", "tier_1"),
    (r"inhaber", "Inhaber", "tier_1"),
    (r"repr[ée]sentant\s+l[ée]gal", "Représentant légal", "tier_1"),
    (r"g[ée]rant[e]?", "Gérant", "tier_1"),
    (r"authoris?zed\s+representatives?", "Vertretungsberechtigter", "tier_1"),
    (r"managing\s+directors?", "Geschäftsführer", "tier_1"),
    (r"represented\s+by", "Vertreten durch", "tier_1"),
    (r"executive\s+board", "Vorstand", "tier_1"),
    (r"board\s+of\s+management", "Vorstand", "tier_1"),
    (r"prokurist(?:in)?", "Prokurist", "tier_2"),
)

_ROLE_RE = re.compile(
    "|".join(f"(?P<g{i}>{pattern})" for i, (pattern, _, _) in enumerate(_OFFICER_ROLES)),
    re.IGNORECASE,
)

#: Tokens that mean the candidate is an address, a registration or a company —
#: the four things that crowd around an officer's name on this exact page.
_NOT_A_PERSON = re.compile(
    # Every token is anchored. An earlier version wrote the German legal form
    # "e.K." as `e\.?k\.?`, which with both dots optional matches a bare "ek"
    # anywhere in a word — so "Julian Weselek" was silently rejected as a
    # company. An over-broad guard on this page does not produce a wrong
    # person; it produces no person, which is far harder to notice.
    r"(stra[sß]{1,2}e\b|\bstr\.|platz\b|\bweg\b|allee\b|gasse\b|\bring\b|"
    r"\bdamm\b|\bufer\b|chaussee\b|postfach\b|geb[äa]ude\b|etage\b|\bstock\b|"
    r"\bgmbh\b|\bmbh\b|\bag\b|\bkg\b|\bug\b|\be\.\s?k\.|\bohg\b|\bgbr\b|"
    r"\bs\.?a\.?r\.?l\.?\b|\bsas\b|\bs\.a\.\b|\blimited\b|\bltd\b|\binc\b|"
    r"\bplc\b|\bholding\b|amtsgericht|registergericht|handelsregister|"
    r"steuernummer|umsatzsteuer|ust-?\s?idnr|finanzamt|\btelefon\b|telefax|"
    r"\be-?mail\b|\bwebsite\b|www\.)",
    re.IGNORECASE,
)

#: Characters German sites scatter through names for hyphenation and which are
#: invisible when rendered. exxeta publishes its board as "Achim Kirch\xadgäs\xads\xadner";
#: without stripping these, no name on that page can ever match anything.
_INVISIBLE = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\ufeff\u2060"), None)

#: Honorifics and academic titles that precede a name and are not part of it.
_HONORIFICS = re.compile(
    r"^(herr|frau|mr\.?|mrs\.?|ms\.?|m\.|mme|dr\.?|prof\.?|dipl\.?[\w.\-]*|"
    r"mag\.?|ing\.?|med\.?|rer\.?|nat\.?|h\.?c\.?|dott\.?)\s+",
    re.IGNORECASE,
)


@dataclass
class Officer:
    """A natural person the imprint names as authorised to represent the company."""

    name: str
    role_label: str
    buyer_tier: str
    #: The text the name was read out of, so an operator can check the reading.
    context: str = ""
    evidence_url: str | None = None


@dataclass
class ImprintContacts:
    """Contact details the imprint publishes. These belong to the **company**."""

    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)


#: Field names an imprint uses to label a registry value. Each is followed by
#: its value, and flattening the pair leaves the label looking like a line of
#: its own -- which is how "Registered Office" became a Managing Director.
_REGISTRY_FIELD_LABEL = re.compile(
    r"(?:registered\s+office|register(?:ed)?\s+court|district\s+court|"
    r"tax\s+id|vat(?:\s+id)?(?:\s+no\.?)?|hrb(?:\s+id)?|iban|bic|bank|"
    r"email\s+address|phone|telephone|address|handelsregister|registergericht|"
    r"sitz\s+der\s+gesellschaft|umsatzsteuer[\w-]*|steuernummer|"
    r"amtsgericht|rechtsform|anschrift)",
    re.IGNORECASE,
)

#: Elements whose text is page furniture rather than imprint content. Headings
#: are included: an imprint states its facts in running text and labelled lines,
#: and a heading above or beside that block is a section title.
_NOT_IMPRINT_TEXT = (
    "header", "nav", "footer", "aside", "script", "style", "noscript",
    "h1", "h2", "h3", "button", "form", "figcaption",
)


def _imprint_text(html: str) -> str:
    """Readable text with block boundaries preserved.

    Newlines matter here: an imprint is a stack of short labelled lines, and
    "Geschäftsführer:\\nMax Mustermann" is the common shape. Flattening it to
    spaces is what lets a street address on the next line be read as the name.
    """
    from selectolax.parser import HTMLParser

    try:
        tree = HTMLParser(html)
    except Exception:  # noqa: BLE001 - extraction is never allowed to fail a job
        return ""

    # Remove the page's furniture before flattening. A heading, a nav item or a
    # footer link is never an officer, and once the tree is a string there is no
    # way left to tell it from one: "Externe Links" sits in a <header> beside a
    # real imprint block and became a Managing Director. Distance heuristics
    # were tried instead and each traded one failure for another (D-080), so
    # this uses the structure while it still exists.
    for node in tree.css(", ".join(_NOT_IMPRINT_TEXT)):
        node.decompose()

    # Definition-list imprints state facts as label/value pairs -- "TAX ID" then
    # "DE318241668", "Registered Office" then "Berlin". The label is a field
    # name, never a person, and flattening the pair puts it on its own line
    # where it looks exactly like one.
    #
    # Only labels that name a *registry field* are removed. The same markup
    # carries role labels ("Managing Director & Founder-CEO"), which the
    # extractor matches on, so removing the class wholesale deleted Framen's
    # real officer along with the noise.
    for item in tree.css("dt, [class*=imprint] [class*=faded], [class*=label]"):
        text = re.sub(r"\s+", " ", (item.text(deep=True) or "")).strip()
        if text and _REGISTRY_FIELD_LABEL.fullmatch(text):
            item.decompose()

    try:
        text = tree.text(separator="\n")
    except Exception:  # noqa: BLE001
        return ""
    text = text.translate(_INVISIBLE)
    lines = [re.sub(r"[ \t\xa0]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def _strip_honorifics(text: str) -> str:
    previous = None
    while previous != text:
        previous = text
        text = _HONORIFICS.sub("", text).strip()
    return text


def _names_in(fragment: str) -> list[str]:
    """Pull person names out of one line of an imprint.

    A line may carry several officers ("Max Mustermann und Erika Musterfrau"),
    so it is split before validation rather than after.
    """
    fragment = fragment.strip().lstrip(":;-–—").strip()
    if not fragment or _NOT_A_PERSON.search(fragment) or any(c.isdigit() for c in fragment):
        return []

    names: list[str] = []
    # sipgate writes "Thilo Salmon · Tim Mois"; others use bullets or pipes.
    for part in re.split(r"[,;·•|/]| und | & | and | et | e ", fragment):
        candidate = _strip_honorifics(part.strip())
        candidate = tidy_person_name(candidate)
        if not candidate or not looks_like_person_name(candidate):
            continue
        if _NOT_A_PERSON.search(candidate):
            continue
        names.append(candidate)
    return names


def extract_officers(html: str, *, source_url: str | None = None) -> list[Officer]:
    """Named natural persons the imprint says can represent the company.

    Returns only people. The company's own contact details are deliberately not
    part of this result — see :func:`extract_imprint_contacts` — because an
    imprint's email is the company's mailbox and attaching it to the officer
    standing beside it would manufacture a personal address that was never
    published.
    """
    text = _imprint_text(html)
    if not text:
        return []

    found: dict[str, Officer] = {}
    for match in _ROLE_RE.finditer(text):
        index = next(i for i, name in enumerate(match.groupdict()) if match.group(name))
        _, label, tier = _OFFICER_ROLES[index]

        # After the label is the usual shape; a few sites put the name first,
        # as in "Max Mustermann (Geschäftsführer)".
        after = text[match.end() : match.end() + 160]
        before = text[max(0, match.start() - 90) : match.start()]

        # A board is usually a vertical list — one officer per line under a
        # single "Vorstand" heading — so collection continues while the lines
        # keep parsing as names and stops at the first that does not. Breaking
        # at the first name instead returned one of exxeta's three board
        # members and silently dropped the other two.
        candidates: list[str] = []
        started = False
        for line in after.splitlines()[:8]:
            names = _names_in(line)
            if names:
                candidates.extend(names)
                started = True
                continue
            if started:
                break
        if not candidates:
            tail = before.splitlines()[-1] if before.splitlines() else ""
            candidates.extend(_names_in(tail.rstrip("(（ ")))

        for name in candidates:
            key = name.casefold()
            if key not in found:
                found[key] = Officer(
                    name=name,
                    role_label=label,
                    buyer_tier=tier,
                    # Both sides of the label. The name-before-label shape --
                    # "Max Mustermann (Geschäftsführer)" -- is read from
                    # `before`, so a context built only from `after` omitted
                    # the very name it belongs to. The window also covers the
                    # whole span names are collected from, so the last member
                    # of a board list is inside its own context rather than
                    # truncated out of it.
                    context=re.sub(
                        r"\s+",
                        " ",
                        (before[-90:] + " " + match.group(0) + " " + after[:160]),
                    ).strip(),
                    evidence_url=source_url,
                )
    return list(found.values())


def extract_imprint_contacts(html: str) -> ImprintContacts:
    """The **company's** published contact details. Never a person's."""
    from app.extraction.contact import extract_contact_details
    from app.extraction.emails import extract_emails

    try:
        emails = sorted(set(extract_emails(html)))
    except Exception:  # noqa: BLE001
        emails = []
    try:
        phones = [p.e164 for p in extract_contact_details(html).phones][:4]
    except Exception:  # noqa: BLE001
        phones = []
    return ImprintContacts(emails=emails[:4], phones=phones)


def find_imprint_urls(html: str, base_url: str, *, limit: int = 2) -> list[str]:
    """Imprint links the page itself offers, which beat guessing a path."""
    from selectolax.parser import HTMLParser

    from app.core.normalize import canonical_url

    try:
        tree = HTMLParser(html)
    except Exception:  # noqa: BLE001
        return []

    urls: list[str] = []
    for anchor in tree.css("a[href]"):
        href = (anchor.attributes.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        haystack = f"{href} {anchor.text() or ''}".casefold()
        if not any(hint in haystack for hint in _IMPRINT_LINK_HINTS):
            continue
        try:
            absolute = canonical_url(str(_join(base_url, href)))
        except Exception:  # noqa: BLE001
            continue
        if absolute and absolute not in urls:
            urls.append(absolute)
        if len(urls) >= limit:
            break
    return urls


def _join(base: str, href: str) -> str:
    from urllib.parse import urljoin

    return urljoin(base, href)


def conventional_imprint_urls(base_url: str, *, limit: int = 3) -> list[str]:
    """Paths worth probing when the page offers no imprint link."""
    from urllib.parse import urljoin

    from app.core.normalize import canonical_url

    urls: list[str] = []
    for path in IMPRINT_PATHS:
        candidate = canonical_url(urljoin(base_url, path))
        if candidate and candidate not in urls:
            urls.append(candidate)
        if len(urls) >= limit:
            break
    return urls
