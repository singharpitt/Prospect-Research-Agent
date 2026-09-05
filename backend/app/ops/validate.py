"""Executable data-quality invariants for a live database.

Tests assert what the code does on data the tests themselves made up. This
asserts what is *true of the data we actually hold*, which is a different
question and the one that has caught more defects here: a role mailbox
attached to a person, a country with no provenance, a switchboard number in a
person's phone column. None of those were type errors and none of them failed a
unit test.

Every invariant is phrased so that a violation names the specific rows. It is
meant to be run against production as readily as against the development
database, and to exit non-zero when something is wrong, so it can gate a
deploy.

    python -m app.cli validate            # human-readable
    python -m app.cli validate --json     # machine-readable
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal, Literal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.models.base import BuyerTier, OrgStatus, ProspectStatus
from app.models.evidence import Evidence
from app.models.organization import Domain, Location, Organization
from app.models.person import Email, Person, PersonSurface
from app.models.prospect import Prospect

#: Past this, a record presented as current is misleading.
STALE_AFTER = timedelta(days=180)

#: A Literal rather than a bare str: a typo like "criticial" sorted last in the
#: ordering and matched none of the four names `worst` knows, so a report could
#: come back not-ok with a worst severity of None and exit 0.
Severity = Literal["critical", "high", "medium", "low"]
SEVERITIES: tuple[Severity, ...] = ("critical", "high", "medium", "low")


@dataclass
class Violation:
    check: str
    severity: Severity
    message: str
    #: Enough to find the offending rows without a second investigation.
    examples: list[str] = field(default_factory=list)
    count: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "check": self.check,
            "severity": self.severity,
            "message": self.message,
            "count": self.count,
            "examples": self.examples[:5],
        }


@dataclass
class Report:
    violations: list[Violation] = field(default_factory=list)
    checks_run: int = 0

    @property
    def ok(self) -> bool:
        return not self.violations

    @property
    def worst(self) -> Severity | None:
        for level in SEVERITIES:
            if any(v.severity == level for v in self.violations):
                return level
        return None

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "checks_run": self.checks_run,
            "violations": [v.as_dict() for v in self.violations],
            "worst_severity": self.worst,
        }


CHECKS: list[Callable[[Session], Violation | None]] = []


def check(name: str, severity: Severity):
    if severity not in SEVERITIES:  # pragma: no cover - a typo must not ship
        raise ValueError(f"unknown severity {severity!r}; expected one of {SEVERITIES}")

    def wrap(fn: Callable[[Session], tuple[int, list[str]] | None]):
        def run(session: Session) -> Violation | None:
            result = fn(session)
            if not result:
                return None
            count, examples = result
            if not count:
                return None
            return Violation(
                check=name, severity=severity,
                message=(fn.__doc__ or name).strip().split("\n")[0],
                examples=examples, count=count,
            )

        run.__name__ = fn.__name__
        CHECKS.append(run)
        return run

    return wrap


# ---------------------------------------------------------------------------
# The prospect is a person
# ---------------------------------------------------------------------------


@check("accepted_prospect_has_a_buyer", "critical")
def _accepted_has_buyer(session: Session):
    """An accepted prospect must be a person with buying authority."""
    rows = session.execute(
        select(Prospect.id, Prospect.full_name)
        .join(Person, Person.id == Prospect.person_id, isouter=True)
        .where(
            Prospect.status == ProspectStatus.ACCEPTED,
            or_(Person.id.is_(None), Person.buyer_tier == BuyerTier.NON_BUYER),
        )
    ).all()
    return len(rows), [f"{r.full_name} ({r.id})" for r in rows]


@check("accepted_prospect_is_person_reachable", "critical")
def _accepted_is_reachable(session: Session):
    """An accepted prospect must be reachable as an individual, not as a company."""
    rows = session.execute(
        select(Prospect.id, Prospect.full_name, Prospect.contactability).where(
            Prospect.status == ProspectStatus.ACCEPTED,
            Prospect.contactability.in_(["company_only", "none"]),
        )
    ).all()
    return len(rows), [f"{r.full_name}: {r.contactability}" for r in rows]


@check("role_mailbox_is_not_a_person_contact", "critical")
def _role_mailbox_not_personal(session: Session):
    """A shared mailbox must never be a person's accepted contact."""
    rows = session.execute(
        select(Prospect.full_name, Email.address)
        .join(Email, Email.id == Prospect.email_id)
        .where(Email.is_role_account.is_(True))
    ).all()
    return len(rows), [f"{r.full_name} -> {r.address}" for r in rows]


@check("company_mailbox_is_not_a_person_email", "critical")
def _company_mailbox_not_person(session: Session):
    """The organization's mailbox must not appear as the person's address."""
    rows = session.execute(
        select(Prospect.full_name, Prospect.email_address)
        .join(Organization, Organization.id == Prospect.organization_id)
        .where(
            Prospect.email_address.is_not(None),
            Prospect.email_address == Organization.contact_email,
        )
    ).all()
    return len(rows), [f"{r.full_name} -> {r.email_address}" for r in rows]


@check("company_phone_is_not_a_person_phone", "critical")
def _company_phone_not_person(session: Session):
    """A switchboard must not appear in a person's phone column."""
    rows = session.execute(
        select(Prospect.full_name, Prospect.phone).where(
            Prospect.phone.is_not(None),
            Prospect.phone == Prospect.company_phone,
        )
    ).all()
    return len(rows), [f"{r.full_name} -> {r.phone}" for r in rows]


@check("inferred_address_is_not_accepted", "high")
def _inferred_not_accepted(session: Session):
    """An inferred address is an inference and cannot carry an acceptance."""
    rows = session.execute(
        select(Prospect.full_name, Prospect.email_address).where(
            Prospect.status == ProspectStatus.ACCEPTED,
            Prospect.email_acquisition == "pattern_inferred",
        )
    ).all()
    return len(rows), [f"{r.full_name} -> {r.email_address}" for r in rows]


# ---------------------------------------------------------------------------
# Provenance
# ---------------------------------------------------------------------------


@check("country_has_provenance", "high")
def _country_provenance(session: Session):
    """A populated country must say whether it was observed or inferred."""
    rows = session.execute(
        select(Organization.canonical_name, Organization.country_code).where(
            Organization.country_code.is_not(None),
            Organization.status != OrgStatus.MERGED,
            ~Organization.attribute_provenance.has_key("country_code"),  # noqa: W601
        )
    ).all()
    return len(rows), [f"{r.canonical_name}={r.country_code}" for r in rows]


@check("provenance_states_are_valid", "high")
def _provenance_states(session: Session):
    """Every provenance entry must declare observed or inferred explicitly."""
    bad: list[str] = []
    for organization in session.execute(
        select(Organization).where(Organization.attribute_provenance != {})
    ).scalars():
        for attribute, entry in (organization.attribute_provenance or {}).items():
            if not isinstance(entry, dict):
                bad.append(f"{organization.canonical_name}.{attribute}: not an object")
                continue
            if entry.get("state") not in ("observed", "inferred"):
                bad.append(f"{organization.canonical_name}.{attribute}: state={entry.get('state')!r}")
            if not entry.get("source"):
                bad.append(f"{organization.canonical_name}.{attribute}: no source")
            if not entry.get("observed_at"):
                bad.append(f"{organization.canonical_name}.{attribute}: no timestamp")
    return len(bad), bad


@check("surface_states_why_it_is_this_person", "high")
def _surface_matched_on(session: Session):
    """A public surface must record why it belongs to this person."""
    rows = session.execute(
        select(PersonSurface.url).where(
            or_(PersonSurface.matched_on.is_(None), PersonSurface.matched_on == "")
        )
    ).all()
    return len(rows), [r.url for r in rows]


@check("evidence_is_attached_to_something", "medium")
def _orphaned_evidence(session: Session):
    """Evidence about an organization must name an organization that exists."""
    rows = session.execute(
        select(Evidence.id, Evidence.attribute)
        .join(Organization, Organization.id == Evidence.organization_id, isouter=True)
        .where(Evidence.organization_id.is_not(None), Organization.id.is_(None))
    ).all()
    # Not limited: a count that stops at twenty under-reports by orders of
    # magnitude and makes the finding look small. Only the examples are capped.
    return len(rows), [f"{r.attribute} ({r.id})" for r in rows[:20]]


# ---------------------------------------------------------------------------
# Entity integrity
# ---------------------------------------------------------------------------


#: Invariants the schema already makes impossible. They are kept as a second
#: line — a dropped constraint, a manual edit, a future migration — and are
#: honestly labelled, because claiming a test for something that cannot be
#: constructed would be claiming a sensor that has never been triggered.
#: `test_validate.py` asserts the guarding constraint still exists instead, so
#: removing it makes these load-bearing and fails a test on the way.
SCHEMA_GUARDED = frozenset(
    {
        "one_prospect_per_person",
        "evidence_is_attached_to_something",
        "surface_belongs_to_a_live_person",
        "verified_domain_belongs_to_its_organization",
    }
)


@check("one_prospect_per_person", "critical")
def _one_prospect_per_person(session: Session):
    """A person is one prospect. Two rows means two claims about one human."""
    rows = session.execute(
        select(Prospect.person_id, func.count(Prospect.id).label("n"))
        .group_by(Prospect.person_id)
        .having(func.count(Prospect.id) > 1)
    ).all()
    return len(rows), [f"person {r.person_id} has {r.n} prospects" for r in rows]


@check("person_belongs_to_a_live_organization", "high")
def _person_org_valid(session: Session):
    """A person must belong to an organization that exists and is not merged away."""
    rows = session.execute(
        select(Person.full_name, Organization.canonical_name, Organization.status)
        .join(Organization, Organization.id == Person.organization_id, isouter=True)
        .where(
            Person.buyer_tier != BuyerTier.NON_BUYER,
            or_(Organization.id.is_(None), Organization.status == OrgStatus.MERGED),
        )
    ).all()
    return len(rows), [f"{r.full_name} -> {r.canonical_name} ({r.status})" for r in rows]


@check("prospect_matches_its_person", "high")
def _prospect_denormalisation(session: Session):
    """The denormalised copy on a prospect must agree with the person row."""
    rows = session.execute(
        select(Prospect.full_name, Person.full_name.label("actual"))
        .join(Person, Person.id == Prospect.person_id)
        .where(Prospect.full_name != Person.full_name)
    ).all()
    return len(rows), [f"{r.full_name!r} != {r.actual!r}" for r in rows]


@check("email_belongs_to_its_person_organization", "high")
def _email_org_matches(session: Session):
    """An address attached to a person must belong to that person's organization."""
    rows = session.execute(
        select(Email.address, Person.full_name)
        .join(Person, Person.id == Email.person_id)
        .where(
            Email.person_id.is_not(None),
            Email.organization_id.is_not(None),
            Email.organization_id != Person.organization_id,
        )
    ).all()
    return len(rows), [f"{r.address} on {r.full_name}" for r in rows]


@check("surface_belongs_to_a_live_person", "medium")
def _surface_person_valid(session: Session):
    """A surface must point at a person who exists."""
    rows = session.execute(
        select(PersonSurface.url)
        .join(Person, Person.id == PersonSurface.person_id, isouter=True)
        .where(Person.id.is_(None))
    ).all()
    return len(rows), [r.url for r in rows]


@check("no_duplicate_canonical_domains", "medium")
def _duplicate_primary_domains(session: Session):
    """Two live organizations must not claim the same primary domain."""
    rows = session.execute(
        select(Organization.primary_domain, func.count(Organization.id).label("n"))
        .where(
            Organization.primary_domain.is_not(None),
            Organization.status != OrgStatus.MERGED,
        )
        .group_by(Organization.primary_domain)
        .having(func.count(Organization.id) > 1)
    ).all()
    return len(rows), [f"{r.primary_domain} claimed by {r.n}" for r in rows]


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------


@check("qualified_organization_has_a_domain", "high")
def _qualified_has_domain(session: Session):
    """An organization cannot be qualified without a resolvable domain."""
    rows = session.execute(
        select(Organization.canonical_name).where(
            Organization.status == OrgStatus.QUALIFIED,
            Organization.primary_domain.is_(None),
        )
    ).all()
    return len(rows), [r.canonical_name for r in rows]


@check("contactability_agrees_with_status", "high")
def _contactability_agrees(session: Session):
    """company_contact_only must carry company_only contactability, and vice versa."""
    bad = session.execute(
        select(Prospect.full_name, Prospect.status, Prospect.contactability).where(
            or_(
                and_(
                    Prospect.status == ProspectStatus.COMPANY_CONTACT_ONLY,
                    Prospect.contactability != "company_only",
                ),
                and_(
                    Prospect.status == ProspectStatus.MISSING_CONTACT,
                    Prospect.contactability != "none",
                ),
            )
        )
    ).all()
    return len(bad), [f"{r.full_name}: {r.status}/{r.contactability}" for r in bad]


@check("accepted_prospect_has_required_fields", "high")
def _accepted_required_fields(session: Session):
    """An accepted prospect must carry the fields the export promises."""
    rows = session.execute(
        select(Prospect.id, Prospect.full_name).where(
            Prospect.status == ProspectStatus.ACCEPTED,
            or_(
                Prospect.full_name.is_(None), Prospect.full_name == "",
                Prospect.company_name.is_(None), Prospect.domain.is_(None),
                Prospect.title.is_(None),
            ),
        )
    ).all()
    return len(rows), [f"{r.full_name or '(no name)'} ({r.id})" for r in rows]


@check("stale_records_are_not_presented_as_current", "medium")
def _stale_accepted(session: Session):
    """An accepted prospect not re-checked in 180 days is stale, not current."""
    cutoff = datetime.now(timezone.utc) - STALE_AFTER
    rows = session.execute(
        select(Prospect.full_name, Prospect.last_evaluated_at).where(
            Prospect.status == ProspectStatus.ACCEPTED,
            Prospect.last_evaluated_at.is_not(None),
            Prospect.last_evaluated_at < cutoff,
        )
    ).all()
    return len(rows), [f"{r.full_name} last seen {r.last_evaluated_at:%Y-%m-%d}" for r in rows]


@check("location_country_agrees_with_organization", "medium")
def _location_country_agrees(session: Session):
    """A location's country must not contradict its organization's."""
    rows = session.execute(
        select(Organization.canonical_name, Organization.country_code, Location.country_code)
        .join(Location, Location.organization_id == Organization.id)
        .where(
            Organization.country_code.is_not(None),
            Location.country_code.is_not(None),
            Location.country_code != Organization.country_code,
        )
    ).all()
    return len(rows), [f"{r[0]}: org={r[1]} location={r[2]}" for r in rows]


@check("verified_domain_belongs_to_its_organization", "medium")
def _domain_org_valid(session: Session):
    """A domain must point at an organization that exists."""
    rows = session.execute(
        select(Domain.hostname)
        .join(Organization, Organization.id == Domain.organization_id, isouter=True)
        .where(Organization.id.is_(None))
    ).all()
    return len(rows), [r.hostname for r in rows]


@check("company_metadata_comes_from_a_company_page", "high")
def _description_is_the_companys_own(session: Session):
    """A description must be derivable from a page the company published.

    The read path is guarded, but a guard only holds for values written after
    it exists. This asserts the property against the live table, which is where
    the original defect was found: Thoughtbot's description was Twitch's and
    Clearleft's was Adactio's, both stored with provenance claiming the page was
    the company's own (D-050).

    Only rows whose provenance names the page-metadata enricher are judged.
    A description from an ATS listing is a different, legitimate source and is
    not required to match a page on the company's own host.
    """
    from app.core.documents import company_hosts, speaks_for_company
    from app.core.evidence_store import read_document
    from app.core.org_enrichment import description_from_page
    from app.models.evidence import RawDocument

    offenders = []
    rows = session.execute(
        select(Organization).where(Organization.description.is_not(None))
    ).scalars().all()

    for org in rows:
        provenance = (org.attribute_provenance or {}).get("description") or {}
        if provenance.get("source") != "page_metadata":
            continue
        hosts = company_hosts(session, org.id)
        supported = False
        for document in session.execute(
            select(RawDocument).where(RawDocument.organization_id == org.id)
        ).scalars():
            if not speaks_for_company(document, hosts):
                continue
            try:
                html = read_document(document).decode("utf-8", errors="replace")
            except (FileNotFoundError, OSError):
                continue
            value = description_from_page(html, source_url=document.url)
            if value and value.value == org.description:
                supported = True
                break
        if not supported:
            offenders.append(f"{org.canonical_name}: {org.description[:60]}")

    return len(offenders), offenders


@check("provenance_does_not_overclaim_ownership", "high")
def _provenance_makes_no_false_ownership_claim(session: Session):
    """Stored provenance must not assert whose page a value came from.

    The enricher cannot see whose site it read, so a detail reading "the
    company's own meta description" was a claim it had no basis to make -- and
    on two organizations it was simply false. The detail now records the URL,
    which is checkable.
    """
    offenders = []
    for org in session.execute(
        select(Organization).where(Organization.attribute_provenance != {})
    ).scalars():
        for attribute, provenance in (org.attribute_provenance or {}).items():
            detail = (provenance or {}).get("detail") or ""
            if "company's own" in detail:
                offenders.append(f"{org.canonical_name}.{attribute}: {detail}")
    return len(offenders), offenders


def _flatten(value: str) -> str:
    """Lowercase and drop the separators that a local part omits.

    An address writes "Anne O'Brien" as `aobrien` or `anne.obrien`; comparing
    against the name unchanged never matches.
    """
    return "".join(ch for ch in (value or "").lower() if ch.isalnum())


@check("person_email_is_not_a_foreign_role_mailbox", "high")
def _person_email_not_foreign_role_mailbox(session: Session):
    """A person's email must sit on their employer's domain or name them.

    Anything else is a mailbox belonging to somebody else. Live failures:
    `knockknock@thehealth.house` attributed to Gyuri Ruisz because his team page
    linked a client project, and `enquiries@dba.org.uk` attributed to Lewis
    Woodham because his employer's page carries a trade-body badge (D-053).
    """
    from app.core.normalize import registrable_domain
    from app.models.person import Email, Person

    offenders = []
    rows = session.execute(
        select(Person.full_name, Email.address, Organization.primary_domain)
        .join(Email, Email.person_id == Person.id)
        .join(Organization, Organization.id == Email.organization_id)
        .where(Email.person_id.is_not(None))
    ).all()

    for full_name, address, primary_domain in rows:
        local, _, domain = address.partition("@")
        email_host = registrable_domain(domain) or domain
        company_host = registrable_domain(primary_domain or "") or (primary_domain or "")
        if email_host and company_host and email_host == company_host:
            continue
        # Off the employer's domain the local part has to name them. Every
        # token counts, however short: a `len >= 3` filter erased Chinese,
        # Korean and Vietnamese names entirely, leaving an empty token set that
        # fell straight through to a violation -- so "Bo Ng" with `bo@` was
        # reported as a false attribution. Separators are stripped from the
        # name as well as the local part, or "Anne O'Brien" could never match
        # `aobrien@`.
        tokens = {
            stripped
            for t in (full_name or "").replace(".", " ").replace("-", " ").split()
            if (stripped := _flatten(t))
        }
        flat = _flatten(local)
        if tokens and any(t in flat for t in tokens):
            continue
        offenders.append(f"{full_name}: {address} (employer {primary_domain})")

    return len(offenders), offenders


@check("a_person_is_not_a_job_title", "high")
def _person_is_not_a_job_title(session: Session):
    """A stored person must still pass the name validator.

    "Information Architect" and "Social Media Designer" both reached the corpus
    as people with real titles attached. A fabricated buyer looks exactly like a
    real one downstream, so this is asserted against the table rather than left
    to the extractor's own tests.
    """
    from app.extraction.people import looks_like_person_name
    from app.models.person import Person

    offenders = [
        name
        for (name,) in session.execute(select(Person.full_name)).all()
        if not looks_like_person_name(name)
    ]
    return len(offenders), offenders


@check("contactability_recomputes_to_its_stored_value", "high")
def _contactability_agrees_with_its_inputs(session: Session):
    """A derived label must still agree with the fields it was derived from.

    ``COMPANY_ONLY`` is impossible unless the organization actually publishes a
    mailbox or a number, and ``NONE`` is wrong the moment one appears. Three
    Airbnb buyers were stored ``company_only`` while Airbnb had neither -- the
    label claimed a route that did not exist, and outlived the inputs that once
    justified it (D-060).

    The person-level states are asserted only in the direction that can be
    checked from the prospect row: a stored ``PERSON_EMAIL`` must have an
    address on it. ``PERSON_CONTACT`` rests on surfaces held elsewhere and is
    left to the acceptance path, which is the only place that sees them.
    """
    offenders = []
    rows = session.execute(
        select(
            Prospect.full_name,
            Prospect.contactability,
            Prospect.email_address,
            Organization.contact_email,
            Organization.phone,
        ).join(Organization, Organization.id == Prospect.organization_id)
    ).all()

    for name, state, person_email, org_email, org_phone in rows:
        company_reachable = bool(org_email or org_phone)
        value = str(getattr(state, "value", state))

        if value == "company_only" and not company_reachable:
            offenders.append(f"{name}: company_only but the organization has no email or phone")
        elif value == "none" and company_reachable:
            offenders.append(f"{name}: none but the organization publishes a contact")
        elif value == "person_email" and not person_email:
            offenders.append(f"{name}: person_email but no address is stored")

    return len(offenders), offenders


@check("a_title_is_not_prose", "medium")
def _title_is_not_prose(session: Session):
    """A stored title must be short enough to be a title.

    The extractor caps captured titles at six words, but a guard only holds for
    rows written after it exists. Four rows predating it carried page furniture
    -- "Verwaltung und IT Privatpraxis Dr. Hilton & Partner" -- and two of those
    named a *different* employer inside the title, which is the wrong-employer
    failure wearing a different shape (D-067).

    Severity is medium rather than high: a long title is a quality problem, not
    a false claim about who somebody is. Genuine long titles exist -- "Chief
    Growth Officer & Mitglied der Geschäftsleitung" is real -- so the threshold
    sits above the measured maximum for a real title rather than at it.
    """
    from app.extraction.people import _MAX_TITLE_WORDS_IN_PROSE

    limit = _MAX_TITLE_WORDS_IN_PROSE + 1
    offenders = [
        f"{name}: {title}"
        for name, title in session.execute(
            select(Prospect.full_name, Prospect.title).where(Prospect.title.is_not(None))
        ).all()
        if len((title or "").split()) > limit
    ]
    return len(offenders), offenders


def validate(session: Session) -> Report:
    """Run every invariant against this database."""
    report = Report()
    for run in CHECKS:
        report.checks_run += 1
        violation = run(session)
        if violation is not None:
            report.violations.append(violation)
    report.violations.sort(key=lambda v: SEVERITIES.index(v.severity))
    return report


def render(report: Report, *, as_json: bool = False) -> str:
    if as_json:
        return json.dumps(report.as_dict(), indent=2)

    lines = [f"{report.checks_run} invariants checked"]
    if report.ok:
        lines.append("\n  ✔ no violations")
        return "\n".join(lines)

    lines.append("")
    for violation in report.violations:
        lines.append(
            f"  [{violation.severity.upper():<8}] {violation.check}  ×{violation.count}"
        )
        lines.append(f"             {violation.message}")
        for example in violation.examples[:5]:
            lines.append(f"               · {example}")
        if violation.count > 5:
            lines.append(f"               … and {violation.count - 5} more")
        lines.append("")
    lines.append(f"  worst severity: {report.worst}")
    return "\n".join(lines)
