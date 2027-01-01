"""Small, provable problems on a company's own website.

Each finding is a sentence the operator may put in an email, so a check only
speaks when the page's own code proves it. Anything a script could add after
loading, and anything that depends on pages nobody read, is left out.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from selectolax.parser import HTMLParser
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.acquisition.http import FetchError, fetch
from app.core.evidence_store import read_document
from app.models.evidence import RawDocument
from app.models.organization import Organization

#: Links followed in a live check. Each one waits its turn for the host.
MAX_LINKS = 8
_PLACEHOLDER = re.compile(
    r"lorem ipsum|[\w.+-]+@(?:yourstore|yourdomain|yourcompany|example)\.\w+", re.IGNORECASE
)
_YEAR = re.compile(r"(?:©|copyright)\s*(?:\(c\)\s*)?((?:20\d\d)(?:\s*[-–]\s*20\d\d)?)", re.IGNORECASE)
_SKIP_LINK = re.compile(r"/(?:cart|account|checkout|search|cdn|login|customer_|policies)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    kind: str
    #: Written to the company, ready for an email.
    sentence: str
    url: str


def inspect(html: str, url: str, year: int) -> list[Finding]:
    """What one home page's code proves."""
    tree = HTMLParser(html)
    if tree.body is None:
        return []
    out: list[Finding] = []

    def add(kind: str, sentence: str) -> None:
        out.append(Finding(kind, sentence, url))

    def meta(name: str) -> str:
        node = tree.css_first(f'meta[name="{name}"]')
        return ((node.attributes.get("content") if node else "") or "").strip()

    images = tree.css("img")
    bare = sum(not (i.attributes.get("alt") or "").strip() for i in images)
    for node in tree.css("script,style,noscript,template"):
        node.decompose()
    text = re.sub(r"\s+", " ", tree.body.text(separator=" "))

    sample = _PLACEHOLDER.search(text)
    if sample:
        add("sample_text", f"Your home page still shows sample text from the template: “{sample[0]}”.")
    years = [int(y[-4:]) for y in _YEAR.findall(text)]
    if years and max(years) < year - 1:
        add("old_year", f"The copyright line on your home page still says {max(years)}.")
    if not meta("viewport"):
        add("phone_layout", "Your home page has no setting for phone screens, so it can look very small on a phone.")
    if not meta("description"):
        add("no_description", "Your home page has no search description, so Google has to pick the text it shows by itself.")
    if len(images) >= 6 and bare * 3 > len(images):
        add("image_text", f"{bare} of the {len(images)} pictures on your home page have no text description, "
            "so Google and blind customers cannot tell what they show.")
    return out


def _is_home(url: str) -> bool:
    return urlsplit(url).path in ("", "/")


def from_saved(session: Session, org: Organization, year: int) -> tuple[list[Finding], RawDocument | None]:
    """Findings from the newest saved home page, with no request made."""
    rows = session.scalars(
        select(RawDocument)
        .where(RawDocument.organization_id == org.id, RawDocument.http_status == 200)
        .order_by(RawDocument.fetched_at.desc())
    )
    for doc in rows:
        if _is_home(doc.url) and "html" in (doc.content_type or ""):
            try:
                return inspect(read_document(doc).decode("utf-8", "ignore"), doc.url, year), doc
            except FileNotFoundError:
                continue
    return [], None


def links(html: str, base: str) -> list[str]:
    """Pages of the same site that the home page links to."""
    host = urlsplit(base).hostname
    found: dict[str, None] = {}
    for node in HTMLParser(html).css("a[href]"):
        url = urljoin(base, (node.attributes.get("href") or "").strip()).split("#")[0]
        part = urlsplit(url)
        if (
            part.scheme in ("http", "https") and part.hostname == host
            and not _is_home(url) and not part.query and not _SKIP_LINK.search(part.path)
        ):
            found.setdefault(url)
    return list(found)


def live(session: Session, org: Organization, year: int, *, get: Callable = fetch) -> list[Finding]:
    """Read the home page now, and a few pages it links to."""
    page = get(session, f"https://{org.primary_domain}/", max_age=None)
    if not page.ok:
        raise FetchError(f"the home page answered {page.status_code}", status=page.status_code)
    base = page.final_url
    out = inspect(page.text, base, year)
    for url in links(page.text, base)[:MAX_LINKS]:
        try:
            status = get(session, url, max_age=None).status_code
        except FetchError as exc:
            status = exc.status
        if status in (404, 410):
            path = urlsplit(url).path
            out.insert(0, Finding("broken_link", f"A link on your home page opens a page that does not exist: {path}", url))
        elif status in (403, 429, 503):
            break  # The site wants fewer requests.
    return out
