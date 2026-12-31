"""Bringing the operator's own CSV list of companies into the database.

``plan`` reads the file and decides what each row would do; ``apply`` does it.
Both run the same matching, so the preview is what happens. Existing values are
never replaced: a list fills blanks, and every row keeps where it came from.

Listed people are stored as facts about the company, not as buyers. Nothing has
shown yet that they hold the role, and counting them as found buyers would make
every figure on the home screen mean something else.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import evidence as ev
from app.core.domain_inference import is_plausible_company_domain
from app.core.icp import ensure_local_profile, score_organization
from app.core.normalize import (
    normalize_country_code,
    normalize_org_name,
    org_blocking_key,
    registrable_domain,
)
from app.core.outreach import IMPORT_PREFIX, LISTED_PERSON
from app.extraction.contact import parse_phone
from app.jobq import enqueue
from app.models.base import DomainStatus, OrgStatus, SourceKind
from app.models.evidence import Source
from app.models.organization import (
    Domain,
    Location,
    Organization,
    OrganizationName,
)
from app.models.person import Email, Person

MAX_ROWS = 5000
COLLECTOR = "csv.import"

_HEADERS = {
    "company": ("company", "company name", "business", "business name", "firm", "organization"),
    "person": ("person", "name", "owner", "contact", "contact person", "contact name", "full name"),
    "role": ("role", "title", "designation", "position"),
    "phone": ("phone", "mobile", "phone number", "mobile number", "contact number", "telephone"),
    "other_phone": ("other phone", "phone 2", "alternate phone", "second phone"),
    "email": ("email", "e-mail", "mail", "email address"),
    "website": ("website", "site", "url", "domain", "web"),
    "address": ("address", "full address"),
    "city": ("city", "area", "town", "location", "district"),
    "product": ("what they do", "product", "products", "industry", "business type", "description"),
    "found_in": ("where found", "source", "found in"),
    "certainty": ("how sure", "certainty", "note", "notes", "remarks"),
}
_EMAIL = re.compile(r"^[^\s@,;<>\"']+@[^\s@,;<>\"']+\.[a-z]{2,}$", re.IGNORECASE)


class ListError(ValueError):
    """The file cannot be read as a contact list."""


@dataclass
class Row:
    line: int
    country: str
    company: str = ""
    people: list[str] = field(default_factory=list)
    role: str | None = None
    phone: str | None = None
    other_phone: str | None = None
    email: str | None = None
    website: str | None = None
    address: str | None = None
    city: str | None = None
    product: str | None = None
    found_in: str | None = None
    certainty: str | None = None
    #: new | matched | repeat | problem
    result: str = "new"
    why: str | None = None
    notes: list[str] = field(default_factory=list)
    match_id: uuid.UUID | None = None
    match_name: str | None = None

    @property
    def key(self) -> str:
        return normalize_org_name(self.company) or self.company.lower()


def _cell(value: str | None) -> str:
    # A leading apostrophe is how a spreadsheet marks text it must not run.
    return " ".join((value or "").strip().lstrip("'").split())


def read(text: str, country: str) -> list[Row]:
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    try:
        header = next(reader)
        body = [r for r in reader if any(c.strip() for c in r)]
    except StopIteration:
        raise ListError("The file is empty.") from None
    except csv.Error as exc:
        raise ListError(f"This is not a readable CSV file: {exc}") from exc
    if len(body) > MAX_ROWS:
        raise ListError(f"The file has {len(body)} rows. The limit is {MAX_ROWS}.")

    names = [" ".join(h.strip().lower().split()) for h in header]
    column = {
        key: next((names.index(a) for a in aliases if a in names), None)
        for key, aliases in _HEADERS.items()
    }
    if column["company"] is None:
        raise ListError("The file needs a column named Company.")

    rows = []
    for number, cells in enumerate(body, start=2):
        def get(key: str) -> str:
            at = column[key]
            return _cell(cells[at]) if at is not None and at < len(cells) else ""

        row = Row(line=number, country=country, company=get("company")[:512])
        row.people = [p for p in (x.strip() for x in re.split(r"[,;]", get("person"))) if p][:10]
        if row.people and (not row.company or row.company.startswith("(")):
            # "(firm not given)" is not a name two rows can share.
            row.company = f"{row.people[0]} (firm not named)"
        for key in ("role", "address", "city", "product", "found_in", "certainty"):
            setattr(row, key, get(key) or None)
        for key in ("phone", "other_phone"):
            raw = get(key)
            if raw:
                parsed = parse_phone(raw, hint_regions=[country], locator="import")
                if parsed:
                    setattr(row, key, parsed.e164[:64])
                else:
                    row.notes.append(f"{raw} is not a valid phone number")
        if not row.phone and row.other_phone:
            row.phone, row.other_phone = row.other_phone, None
        address = get("email").lower()
        if address:
            if _EMAIL.match(address):
                row.email = address[:255]
            else:
                row.notes.append(f"{address} is not a valid email address")
        site = get("website")
        if site:
            domain = registrable_domain(site)
            if domain and is_plausible_company_domain(domain):
                row.website = domain
            else:
                row.notes.append(f"{site} is not a company website")

        if not row.company:
            row.result, row.why = "problem", "No company name"
        elif not (row.phone or row.email or row.website):
            row.result, row.why = "problem", "No phone, email or website"
        rows.append(row)
    return rows


def plan(session: Session, rows: list[Row]) -> list[Row]:
    """Decide which rows are new, and which company the others already are."""
    live = Organization.status != OrgStatus.MERGED
    names: dict[str, Organization] = {}
    phones: dict[str, Organization] = {}
    for org in session.execute(select(Organization).where(live)).scalars():
        names.setdefault(org.normalized_name, org)
        if org.phone:
            phones.setdefault(org.phone, org)
    for org, name in session.execute(
        select(Organization, OrganizationName.normalized_name)
        .join(OrganizationName, OrganizationName.organization_id == Organization.id)
        .where(live)
    ):
        names.setdefault(name, org)
    domains = {
        d: org for org, d in session.execute(
            select(Organization, Domain.registrable_domain)
            .join(Domain, Domain.organization_id == Organization.id)
            .where(live, Domain.status != DomainStatus.REJECTED)
        )
    }

    seen: dict[str, Row] = {}
    seen_phone: dict[str, Row] = {}
    for row in rows:
        if row.result == "problem":
            continue
        match = domains.get(row.website) if row.website else None
        why = "Same website"
        if match is None and row.key in names:
            match, why = names[row.key], "Same name"
            if match.country_code and match.country_code != row.country:
                match = None  # a name shared across countries is a coincidence
        if match is None and row.phone in phones:
            # One owner often runs two firms on one number, so a number alone
            # does not make two names one company.
            other = phones[row.phone]
            if other.name_block_key == org_blocking_key(row.key):
                match, why = other, "Same phone and a similar name"
            else:
                row.notes.append(f"Same phone as {other.canonical_name}")
        if match is not None:
            row.result, row.why = "matched", why
            row.match_id, row.match_name = match.id, match.canonical_name
        elif row.key in seen:
            row.result, row.why = "repeat", f"Same company as line {seen[row.key].line}"
        elif row.phone in seen_phone:
            row.notes.append(f"Same phone as {seen_phone[row.phone].company}")
        seen.setdefault(row.key, row)
        if row.phone:
            seen_phone.setdefault(row.phone, row)
    return rows


def prepare(session: Session, text: str, country: str) -> list[Row]:
    code = normalize_country_code(country)
    if not code:
        raise ListError("Choose the country these companies are in.")
    return plan(session, read(text, code))


def import_source(session: Session, filename: str) -> Source:
    slug = re.sub(r"[^a-z0-9]+", "-", filename.lower().removesuffix(".csv")).strip("-")
    key = f"{IMPORT_PREFIX}{slug or 'list'}"[:64]
    source = session.scalar(select(Source).where(Source.key == key))
    if source is None:
        source = Source(
            key=key, name=f"Your list: {filename}"[:255], kind=SourceKind.MANUAL,
            adapter=COLLECTOR,
            # Nothing to fetch: the rows arrive through the import screen.
            enabled=False,
        )
        session.add(source)
        session.flush()
    return source


def apply(session: Session, rows: list[Row], *, filename: str, country: str) -> dict[str, int]:
    """Write the planned rows. Running the same file again changes nothing."""
    code = normalize_country_code(country)
    source = import_source(session, filename)
    profile = ensure_local_profile(session, code)
    created: dict[str, Organization] = {}
    counts = dict.fromkeys(("new", "matched", "repeat", "problem"), 0)
    for row in rows:
        counts[row.result] += 1
        if row.result == "problem":
            continue
        if row.result == "matched":
            org = session.get(Organization, row.match_id)
        else:
            org = created.get(row.key)
        fresh = org is None
        if org is None:
            org = _create(session, row, code)
            created[row.key] = org
        _fill(session, source, org, row, code)
        if fresh:
            session.flush()
            result = score_organization(session, org, profile)
            # Not marked as a good match: that state promises a website.
            if result.passed:
                org.icp_score, org.icp_reasons = result.score, result.reasons
                org.icp_profile_key, org.icp_evaluated_at = result.profile_key, _now()
    asserted = {r.website for r in rows if r.website and r.result != "problem"}
    # The operator's word for which website is whose, as for a brief.
    source.config = {
        "asserted": sorted(asserted | set((source.config or {}).get("asserted") or []))
    }
    source.records_seen = (source.records_seen or 0) + len(rows)
    source.last_run_at = source.last_success_at = _now()
    session.flush()
    return counts


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _create(session: Session, row: Row, country: str | None) -> Organization:
    now = _now()
    org = Organization(
        canonical_name=row.company, normalized_name=row.key[:512],
        name_block_key=org_blocking_key(row.key)[:64], status=OrgStatus.DISCOVERED,
        first_seen_at=now, last_seen_at=now,
    )
    session.add(org)
    session.flush()
    session.add(OrganizationName(
        organization_id=org.id, name=row.company, normalized_name=row.key[:512],
        name_type="source_variant", is_primary=True, first_seen_at=now, last_seen_at=now,
    ))
    return org


def _fill(
    session: Session, source: Source, org: Organization, row: Row, country: str | None
) -> None:
    def record(attribute: str, value: Any, detail: dict | None = None) -> None:
        ev.record(
            session, subject_type="organization", subject_id=org.id, organization_id=org.id,
            attribute=attribute, value=value, value_json=detail, source_id=source.id,
            collector=COLLECTOR, collector_version="1", confidence=0.6,
            extraction_locator=f"line {row.line}",
            context_snippet=". ".join(filter(None, [row.found_in, row.certainty])) or None,
        )

    def blank(column: str, value: str | None) -> bool:
        if not value or getattr(org, column):
            return False
        setattr(org, column, value)
        provenance = dict(org.attribute_provenance or {})
        provenance[column] = {
            "state": "observed", "source": source.key,
            "observed_at": _now().isoformat(), "detail": row.found_in or "your list",
        }
        org.attribute_provenance = provenance
        return True

    # A list that knows only the website adds no name to a company we have.
    only_a_website = row.result == "matched" and registrable_domain(row.company) == row.website
    if not (only_a_website and (row.people or row.found_in)):
        record("organization.name", row.company)
    had_route = bool(org.phone or org.contact_email)
    blank("country_code", country)
    if country and org.country_code == country:
        record("organization.country_code", country)
    if row.product:
        record("organization.industry", row.product)
        blank("industry", row.product[:128])
    if row.address:
        record("organization.address", row.address)
        blank("headquarters_address", row.address)
    if row.phone:
        record("organization.phone", row.phone)
        # A number already held as one person's own is not the company's line.
        if session.scalar(select(Person.id).where(
            Person.organization_id == org.id, Person.phone == row.phone).limit(1)) is None:
            if blank("phone", row.phone):
                org.phone_country = country
    if row.email:
        record("organization.email", row.email)
        if session.scalar(select(Email.id).where(
            Email.address == row.email, Email.person_id.is_not(None)).limit(1)) is None:
            blank("contact_email", row.email)

    city = re.sub(r"\s*\(.*?\)", "", row.city or "").strip()
    if city and session.scalar(
        select(Location.id).where(Location.organization_id == org.id).limit(1)
    ) is None:
        session.add(Location(
            organization_id=org.id, location_type="headquarters", city=city[:128],
            address_raw=row.address, country_code=org.country_code, is_primary=True,
        ))

    # The row's own number, where the company already shows a different one.
    spare = row.other_phone or (row.phone if row.phone != org.phone else None)
    for at, name in enumerate(row.people or [""]):
        if name or row.found_in:
            record(LISTED_PERSON, name, {
                "role": row.role, "other_phone": spare if at == 0 else None,
                "found_in": row.found_in, "certainty": row.certainty,
            })

    if row.website and session.scalar(
        select(Domain.id).where(Domain.hostname == row.website)
    ) is None:
        # Read and confirmed like any other website before it is believed.
        enqueue(
            session, "domain.verify",
            {"organization_id": str(org.id), "hostname": row.website,
             "source_id": str(source.id), "hint_weight": 0.9},
            priority=45.0, dedup_key=f"domain.verify:{row.website}", target_host=row.website,
        )
    if row.result == "matched" and not had_route and (org.phone or org.contact_email):
        # People here were judged when the company had no contact at all.
        enqueue(
            session, "prospect.evaluate", {"organization_id": str(org.id)},
            priority=30.0, dedup_key=f"prospect.evaluate:{org.id}",
        )
    org.last_seen_at = _now()
