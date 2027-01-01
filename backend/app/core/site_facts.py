"""What a small company's own saved pages say about it: its name, whether it is
a limited company, and the owner who introduces themselves.

Used once a brief has read its websites. Everything here rejects on doubt: a
wrong name ends up at the top of an email.
"""

from __future__ import annotations

import re

from selectolax.parser import HTMLParser
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import evidence as ev
from app.core.evidence_store import read_document
from app.core.normalize import normalize_org_name, org_blocking_key
from app.core.outreach import LISTED_PERSON
from app.models.evidence import Evidence, RawDocument
from app.models.organization import Organization
from app.models.person import Person

_COMPANY = re.compile(
    r"((?:[A-Z0-9&][\w'’&.-]*\s+){1,6}?)((?:Pvt\.?\s+|Private\s+)?(?:Ltd|LTD|Limited|LIMITED)|LLP)\b"
)
_SPLIT = re.compile(r"\s+[|–—:-]\s+|\s*[|]\s*")
_FIRST = r"([A-Z][a-z]{2,14})"
_JOB = r"(?:the\s+)?(?:proud\s+|sole\s+)?(?:co-?)?(?:founder|owner|maker)\b"
_OWNER = (
    re.compile(rf"\b(?:I['’]m|I am|[Mm]y name is)\s+{_FIRST}\s*[,–—-]?\s*(?:and\s+(?:I['’]m|I am)\s+)?{_JOB}"),
    re.compile(rf"\b[Ff]ounded by\s+{_FIRST}(?=\s*[,.]|\s+in\s+\d)"),
)
#: Capitalised words that follow "I'm" without being a name.
_NOT_A_NAME = {
    "The", "This", "Our", "Your", "Here", "Just", "Now", "Also", "Sure", "Proud", "Happy",
    "Family", "Women", "Mothers", "Friends", "Two", "Three", "Parents",
}


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _label(domain: str | None) -> str:
    return _squash((domain or "").split(".")[0])


def _same(text: str, label: str) -> bool:
    """One is the start of the other, and long enough to mean something."""
    a, b = _squash(text), label
    return min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a))


def site_name(html: str, domain: str | None) -> str | None:
    """The name as the site writes it, if it matches the web address."""
    tree = HTMLParser(html)
    node = tree.css_first('meta[property="og:site_name"]')
    title = tree.css_first("title")
    texts = [(node.attributes.get("content") if node else "") or "", title.text() if title else ""]
    for text in texts:
        for part in _SPLIT.split(" ".join(text.split())):
            part = part.strip()
            if 2 <= len(part) <= 60 and "." not in part and _same(part, _label(domain)):
                return part
    return None


def limited_name(text: str, names: list[str]) -> str | None:
    """"Acme Candles Ltd" when one of ``names`` is that company's own."""
    for match in _COMPANY.finditer(text):
        words = match[1].split()
        for start in range(len(words)):
            own = " ".join(words[start:])
            if any(_same(own, _squash(n)) for n in names if n):
                return f"{own} {match[2]}"
    return None


def owner_first_name(text: str) -> str | None:
    for pattern in _OWNER:
        found = pattern.search(text)
        if found and found[1] not in _NOT_A_NAME:
            return found[1]
    return None


def mentions(text: str, places: list[str]) -> bool:
    return not places or bool(re.search(
        r"\b(?:" + "|".join(re.escape(p) for p in places) + r")\b", text, re.IGNORECASE
    ))


def pages(session: Session, org: Organization) -> list[tuple[str, str]]:
    """``(html, visible text)`` of each saved page."""
    out = []
    for doc in session.scalars(
        select(RawDocument).where(
            RawDocument.organization_id == org.id, RawDocument.http_status == 200,
            RawDocument.content_type.like("%html%"),
        ).order_by(RawDocument.url)
    ):
        try:
            html = read_document(doc).decode("utf-8", "ignore")
        except FileNotFoundError:
            continue
        tree = HTMLParser(html)
        for node in tree.css("script,style,noscript,template"):
            node.decompose()
        out.append((html, " ".join(tree.body.text(separator=" ").split()) if tree.body else ""))
    return out


def learn(session: Session, org: Organization, saved: list[tuple[str, str]]) -> dict[str, str]:
    """Record what the pages prove and nobody has recorded yet."""
    known = session.scalars(
        select(Evidence).where(
            Evidence.organization_id == org.id, Evidence.attribute == "organization.name"
        ).order_by(Evidence.first_seen_at)
    ).all()
    if not known:
        return {}
    learned: dict[str, str] = {}

    def record(attribute: str, value: str, collector: str, detail: dict | None = None) -> None:
        ev.record(
            session, subject_type="organization", subject_id=org.id, organization_id=org.id,
            attribute=attribute, value=value, value_json=detail, source_id=known[0].source_id,
            collector=collector, collector_version="1", confidence=0.8,
            context_snippet="Read from its own website",
        )
        learned[attribute] = value

    domain = org.primary_domain
    # Only a name that was made from the web address is replaced.
    if _squash(org.canonical_name) == _label(domain):
        name = next(filter(None, (site_name(html, domain) for html, _ in saved)), None)
        if name and name != org.canonical_name:
            record("organization.name", name, "site.name")
            org.canonical_name = name
            org.normalized_name = normalize_org_name(name)
            org.name_block_key = org_blocking_key(org.normalized_name)
    if not org.legal_form:
        names = [org.canonical_name, _label(domain)]
        full = next(filter(None, (limited_name(text, names) for _, text in saved)), None)
        if full:
            record("organization.legal_form", "Limited company", "site.legal_form", {"name": full})
            org.legal_form = "Limited company"
    has_person = session.scalar(select(Person.id).where(Person.organization_id == org.id).limit(1))
    listed = session.scalar(select(Evidence.id).where(
        Evidence.organization_id == org.id, Evidence.attribute == LISTED_PERSON).limit(1))
    if not has_person and not listed:
        owner = next(filter(None, (owner_first_name(text) for _, text in saved)), None)
        if owner:
            record(LISTED_PERSON, owner, "site.owner", {"role": "Founder"})
    return learned
