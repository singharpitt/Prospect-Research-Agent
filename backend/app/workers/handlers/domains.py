"""``domain.verify`` -- turn a proposed domain into a verified one, or reject it.

A domain hint is an inference from links in job postings. Before it becomes
*the* organization's domain it has to earn that: resolve in DNS, serve content
over HTTP, and not be a parking page. Skipping this step would attach one
company's data to another's website, which then poisons entity resolution --
domains are one of the strongest merge signals, so a wrong one propagates.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any

from selectolax.parser import HTMLParser
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.acquisition.http import FetchError, fetch
from app.acquisition.ssrf import SSRFBlocked, resolve_safe_addresses
from app.core import evidence as ev
from app.core.evidence_store import store_fetch_result
from app.core.normalize import (
    normalize_hostname,
    normalize_org_name,
    registrable_domain,
    strip_www,
)
from app.jobq import enqueue
from app.logging_setup import get_logger
from app.models.base import DomainStatus
from app.models.evidence import Source
from app.models.ops import Job
from app.models.organization import Domain, Organization
from app.workers.registry import handler

log = get_logger(__name__)

# Phrases that mark a registrar parking page or a domain for sale. Such a page
# resolves and returns 200, so status alone cannot distinguish it from a real
# site.
PARKED_MARKERS = (
    "domain is for sale", "buy this domain", "this domain is parked",
    "domain parking", "domain for sale", "parked free, courtesy",
    "the domain you are looking for is for sale", "godaddy.com/domainfind",
    "sedoparking", "afternic", "hugedomains",
)

MIN_CONTENT_BYTES = 512

# A domain must clear this to represent the organization. Set so that a
# name-corroborated page (0.9) and a DNS-confirmed exact name match (0.7) both
# qualify, while a domain that merely responded (0.5) does not.
PRIMARY_DOMAIN_MIN_CONFIDENCE = 0.7


#: Probe outcomes that mean "this hostname serves the company's site, well
#: enough to represent it". Anything else — a 404, a parked page, a near-empty
#: body — is a reason to keep looking, not a result to stop on.
#:
#: "verified_unconfirmed" is deliberately absent. It is scored 0.5, below
#: PRIMARY_DOMAIN_MIN_CONFIDENCE, so it can never become the primary domain:
#: treating it as established stopped the www probe at precisely the outcome
#: that leaves the organization with no usable domain, and the ICP gate then
#: declines a company whose real, corroborated site was one request away.
ESTABLISHED_STATUSES = frozenset({"verified", "verified_dns_only"})


def _established(outcome: dict[str, Any] | None) -> bool:
    """Did this probe actually establish the domain?

    Written as a predicate rather than an `is None` check because the two are
    not the same thing and conflating them cost the www fallback entirely:
    `_probe` returns None only when the request could not be made at all, while
    a 404 is a perfectly successful request that establishes nothing.
    """
    return bool(outcome) and outcome.get("status") in ESTABLISHED_STATUSES


@handler("domain.verify")
def verify_domain(session: Session, job: Job) -> dict[str, Any]:
    organization_id = job.payload.get("organization_id")
    hostname = normalize_hostname(job.payload.get("hostname") or "")
    if not organization_id or not hostname:
        raise ValueError("domain.verify requires organization_id and hostname")

    organization = session.get(Organization, uuid.UUID(str(organization_id)))
    if organization is None:
        return {"skipped": "organization no longer exists"}

    source_id = job.payload.get("source_id")
    source = session.get(Source, uuid.UUID(str(source_id))) if source_id else None

    domain = _get_or_create_domain(session, organization, hostname)
    domain.status = DomainStatus.RESOLVING
    domain.last_checked_at = datetime.now(timezone.utc)
    session.commit()

    # Try the apex first; a great many company sites only answer on www.
    blocked: set[str] = set()
    outcome = _probe(session, organization, source, domain, f"https://{hostname}/", blocked)

    # A 404 at the apex is not a verified domain, and the fallback exists for
    # exactly that case: a default vhost answering the bare name while the real
    # site lives on www. The old condition was `outcome is None`, which only
    # happens on a transport failure — a *response* that failed always returned
    # a dict, so the www probe and the DNS fallback below it were unreachable
    # and such a company was permanently marked unresolved. The job then
    # returned success, so it never retried, and buyer discovery skipped the
    # organization for good.
    if not _established(outcome) and not hostname.startswith("www."):
        # Commit what the apex established before touching the network again.
        # The www fetch reserves a politeness slot, and a blocked host makes
        # that call roll the transaction back — which would discard the apex
        # probe's evidence rows and its stored document while leaving the
        # domain's verdict to be committed later with no provenance behind it.
        session.commit()

        www_outcome = _probe(
            session, organization, source, domain, f"https://www.{hostname}/", blocked
        )
        if _established(www_outcome) or outcome is None:
            outcome = www_outcome
        else:
            # Restore every field the www probe touched, not the four that were
            # once listed by hand: it also writes http_status, title, final_url,
            # redirects_to_hostname and the seen timestamps, and a hand-picked
            # subset committed a row that was half one probe and half the other
            # — PARKED with the *other* host's 404 and title beside it. Reading
            # the committed apex state back is complete by construction.
            session.rollback()
            session.refresh(domain)

    # DNS-only acceptance is for "we could not reach it at all", not for "we
    # reached it and it told us something". A parked page is a real finding,
    # and assigning the fallback's result over it turned a known-parked domain
    # into an unresolved one.
    if outcome is None:
        outcome = _accept_on_dns_alone(
            session, organization, source, domain, blocked=bool(blocked)
        )

    if outcome is None:
        domain.status = DomainStatus.UNRESOLVED
        domain.resolves = False
        domain.confidence = 0.0
        session.commit()
        _enqueue_scoring(session, organization)
        session.commit()
        return {"hostname": hostname, "status": "unresolved"}

    session.commit()
    _enqueue_scoring(session, organization)
    session.commit()
    return {"hostname": hostname, **outcome}


def _get_or_create_domain(
    session: Session, organization: Organization, hostname: str
) -> Domain:
    existing = session.execute(
        select(Domain).where(Domain.hostname == hostname)
    ).scalar_one_or_none()

    if existing is not None:
        if existing.organization_id != organization.id:
            # Another organization already owns this hostname. Reassigning it
            # here would silently move a domain between companies; the conflict
            # belongs in the review queue instead.
            raise ValueError(
                f"hostname {hostname} is owned by organization "
                f"{existing.organization_id}, not {organization.id}"
            )
        return existing

    domain = Domain(
        organization_id=organization.id,
        hostname=hostname,
        registrable_domain=registrable_domain(hostname) or hostname,
        status=DomainStatus.CANDIDATE,
        first_seen_at=datetime.now(timezone.utc),
    )
    session.add(domain)
    session.flush()
    return domain


def _probe(
    session: Session,
    organization: Organization,
    source: Source | None,
    domain: Domain,
    url: str,
    blocked: set[str],
) -> dict[str, Any] | None:
    """Fetch one URL and record what it says about the domain.

    Returns None when the domain could not be reached at all, so the caller can
    try the ``www`` variant.
    """
    try:
        # No cache here: verification asks whether the host answers *now* and
        # what it redirects to. A stored copy cannot answer that, and serving
        # one would let a dead domain keep verifying itself indefinitely.
        result = fetch(session, url, check_robots=True, max_bytes=512 * 1024, max_age=None)
    except FetchError as exc:
        # A 403/429 means the host exists and refused *us*; a DNS or connection
        # failure means it may not exist at all. Conflating the two would
        # discard every company behind bot protection, which at scale is a
        # large share of real ones.
        if exc.status in (401, 403, 429):
            blocked.add(domain.hostname)
        log.info("domain.probe_failed", hostname=domain.hostname, url=url, error=str(exc)[:200])
        return None

    document = store_fetch_result(
        session, result, source_id=source.id if source else None,
        organization_id=organization.id,
    )

    title = _extract_title(result.text)
    parked = _looks_parked(result.text, title)
    final_host = normalize_hostname(result.final_url)

    domain.resolves = True
    domain.http_status = result.status_code
    domain.final_url = result.final_url[:2000]
    domain.title = (title or "")[:512] or None
    domain.is_parked = parked
    domain.last_checked_at = datetime.now(timezone.utc)
    domain.last_seen_at = datetime.now(timezone.utc)

    if final_host and strip_www(final_host) != strip_www(domain.hostname):
        domain.redirects_to_hostname = final_host[:255]

    if parked:
        domain.status = DomainStatus.PARKED
        domain.confidence = 0.1
        status = "parked"
    elif not result.ok:
        domain.status = DomainStatus.UNRESOLVED
        domain.confidence = 0.2
        status = f"http_{result.status_code}"
    elif len(result.content) < MIN_CONTENT_BYTES:
        # Resolves and returns 200 but serves almost nothing. Not proof of a
        # real site, so it is not promoted to verified.
        domain.status = DomainStatus.UNRESOLVED
        domain.confidence = 0.25
        status = "empty"
    else:
        domain.status = DomainStatus.VERIFIED
        corroborated = _name_corroborated(organization.canonical_name, title, result.text)
        # A domain that resolves is not necessarily *this* company's domain.
        # Observed live: Asana's postings linked gem.com (their recruiting CRM)
        # more often than asana.com, and gem.com verifies perfectly well.
        # Requiring the page to mention the company is what catches that.
        # Unless the operator said so: a website pasted into a brief is their
        # statement of which company they mean, and their word is what the page
        # would otherwise be asked to confirm.
        asserted = _operator_asserted(source, domain)
        domain.confidence = 0.9 if corroborated else 0.75 if asserted else 0.5
        status = "verified" if corroborated or asserted else "verified_unconfirmed"
        _promote_primary(session, organization, domain)

    ev.record(
        session,
        subject_type="domain",
        subject_id=domain.id,
        organization_id=organization.id,
        attribute="domain.verification",
        value=status,
        value_json={
            "url": url,
            "final_url": result.final_url,
            "http_status": result.status_code,
            "title": title,
            "parked": parked,
            "bytes": len(result.content),
            "redirect_chain": result.redirect_chain[:5],
        },
        source_id=source.id if source else None,
        source_url=result.final_url,
        raw_document_id=document.id,
        collector="domain.verify",
        collector_version="1",
        # This is a direct observation by us, not a third-party claim.
        confidence=ev.CONFIDENCE_STRUCTURED_FIELD,
        context_snippet=title,
    )

    log.info(
        "domain.verified",
        hostname=domain.hostname, status=status,
        http_status=result.status_code, title=(title or "")[:80],
    )
    return {"status": status, "http_status": result.status_code, "title": title}


def _operator_asserted(source: Source | None, domain: Domain) -> bool:
    if source is None:
        return False
    return domain.registrable_domain in ((source.config or {}).get("asserted") or [])


def _accept_on_dns_alone(
    session: Session,
    organization: Organization,
    source: Source | None,
    domain: Domain,
    *,
    blocked: bool,
) -> dict[str, Any] | None:
    """Accept a domain that exists but refuses to serve us.

    Bot protection is ubiquitous on real company sites, and treating a 403 as
    "this domain does not exist" would silently drop a large share of genuine
    prospects — observed live on robinhood.com and doctolib.com, both of which
    are obviously real.

    The bar is deliberately high, because nothing here has actually seen the
    page: the host must have *refused* us rather than failed to resolve, DNS
    must confirm the name exists, and the domain label must match the company
    name exactly. Confidence is capped below the corroborated band to record
    that this is inference, not observation.
    """
    if not blocked:
        return None

    label = domain.registrable_domain.split(".")[0]
    if label != normalize_org_name(organization.canonical_name).replace(" ", ""):
        return None

    try:
        addresses = resolve_safe_addresses(domain.hostname, 443)
    except SSRFBlocked as exc:
        log.info("domain.dns_check_failed", hostname=domain.hostname, reason=exc.reason)
        return None
    if not addresses:
        return None

    domain.resolves = True
    domain.status = DomainStatus.VERIFIED
    # Below the 0.9 that a corroborated page earns, and below 0.7 would make it
    # ineligible to become primary — this sits exactly at the promotion bar.
    domain.confidence = 0.7
    domain.last_checked_at = datetime.now(timezone.utc)
    domain.last_seen_at = datetime.now(timezone.utc)
    _promote_primary(session, organization, domain)

    ev.record(
        session,
        subject_type="domain",
        subject_id=domain.id,
        organization_id=organization.id,
        attribute="domain.verification",
        value="verified_dns_only",
        value_json={
            "reason": "host refused HTTP but DNS resolves and the label matches the company name",
            "addresses": [ip for _family, ip in addresses[:3]],
        },
        source_id=source.id if source else None,
        collector="domain.verify",
        collector_version="1",
        confidence=ev.CONFIDENCE_HEURISTIC,
    )
    log.info("domain.verified_dns_only", hostname=domain.hostname)
    return {"status": "verified_dns_only", "http_status": None, "title": None}


def _promote_primary(session: Session, organization: Organization, domain: Domain) -> None:
    """Make this the organization's primary domain if it is the best evidence.

    Candidates are verified in descending order of hint strength, so the first
    verified domain is usually right. But a later candidate that the page
    itself corroborates should still win over an earlier one it does not --
    otherwise a vendor domain that happened to rank first keeps the slot
    permanently. Promotion therefore compares confidence rather than simply
    taking the first arrival, which also stops the record flapping between
    equally-good domains.
    """
    # A domain the page did not corroborate is not this company's domain, even
    # if it is the only one that responded. Observed live: Robinhood's postings
    # linked cerulli.com on every posting, robinhood.com was bot-blocked, and
    # the unconfirmed domain took the primary slot — attributing another
    # company's website to Robinhood. Leaving it unresolved is the honest
    # outcome, and the ICP domain gate then correctly declines to qualify it.
    if domain.confidence < PRIMARY_DOMAIN_MIN_CONFIDENCE:
        return

    current = session.execute(
        select(Domain).where(
            Domain.organization_id == organization.id,
            Domain.is_primary.is_(True),
        )
    ).scalar_one_or_none()

    if current is not None and current.id != domain.id:
        if domain.confidence <= current.confidence:
            return
        current.is_primary = False

    domain.is_primary = True
    organization.primary_domain = domain.registrable_domain


def _name_corroborated(company_name: str, title: str | None, body: str) -> bool:
    """Does this page look like it belongs to the named company?

    Deliberately generous. Requiring an exact match would reject real sites
    that brand differently from their legal name, and the cost of a false
    negative here is only a lower confidence score, not a discarded record.
    Every significant token of the name must appear somewhere in the title or
    the first slice of the body.
    """
    normalized = normalize_org_name(company_name)
    if not normalized:
        return False

    haystack = f"{title or ''} {body[:40_000]}".lower()
    haystack = re.sub(r"[^a-z0-9]+", " ", haystack)

    tokens = [t for t in normalized.split() if len(t) >= 3]
    if not tokens:
        # Very short names ("Wise", "Gem") carry too little signal to match on
        # tokens; fall back to the whole string.
        return normalized.replace(" ", "") in haystack.replace(" ", "")

    return all(token in haystack for token in tokens)


def _enqueue_scoring(session: Session, organization: Organization) -> None:
    enqueue(
        session,
        "org.score_icp",
        {"organization_id": str(organization.id)},
        priority=40.0,
        dedup_key=f"org.score_icp:{organization.id}",
    )


_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _extract_title(html: str) -> str | None:
    """Page title, via a real parser with a regex fallback.

    selectolax handles the malformed markup that a regex cannot, but a
    catastrophically broken page can still defeat it, and a missing title must
    not fail the job.
    """
    if not html:
        return None
    try:
        node = HTMLParser(html).css_first("title")
        if node is not None and node.text():
            return re.sub(r"\s+", " ", node.text()).strip()[:512] or None
    except Exception:  # noqa: BLE001 - parser fed hostile input
        pass

    match = _TITLE_RE.search(html)
    if match:
        return re.sub(r"\s+", " ", match.group(1)).strip()[:512] or None
    return None


def _looks_parked(html: str, title: str | None) -> bool:
    haystack = f"{title or ''} {html[:20_000]}".lower()
    return any(marker in haystack for marker in PARKED_MARKERS)
