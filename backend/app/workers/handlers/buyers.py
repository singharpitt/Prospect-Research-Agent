"""``buyer.discover`` -- find the decision makers at a qualified organization.

For an ICP capped at 200 employees the company's own site is the best free
buyer source available: small companies publish their founders and leadership,
and it costs one or two page fetches.

The handler is deliberately frugal. It fetches the homepage, ranks the links
that look like they list people, follows at most a couple, and stops as soon as
the size policy says it has enough. Collecting every name would cost more crawl
budget and add no buying authority (spec §24).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.acquisition.http import FetchError, fetch
from app.core import evidence as ev
from app.core.buyer import (
    BuyerCandidate,
    classify_title,
    policy_for_size,
    select_buyers,
)
from app.core.documents import distinct_documents
from app.core.evidence_store import store_fetch_result
from app.core.normalize import (
    normalize_person_name,
    registrable_domain,
    split_person_name,
)
from app.extraction.imprint import (
    conventional_imprint_urls,
    extract_officers,
    find_imprint_urls,
)
from app.extraction.contact import (
    ContactDetails,
    extract_contact_details,
    find_contact_page_urls,
)
from app.extraction.people import (
    EXTRACTOR_VERSION,
    ExtractionStats,
    conventional_team_urls,
    extract_people_with_stats,
    find_team_page_urls,
)
from app.core.brief_scope import briefs_of, role_matches, wanted_roles
from app.jobq import enqueue
from app.jobq import keys as job_keys
from app.logging_setup import get_logger
from app.models.base import BuyerTier, DomainStatus, EmailStatus, OrgStatus
from app.models.evidence import Source
from app.models.ops import Job
from app.models.organization import Domain, Organization
from app.models.person import Person
from app.workers.registry import handler

log = get_logger(__name__)

# How many pages beyond the homepage to follow. Two covers "/about" plus
# "/team"; more is rarely additive and multiplies crawl cost across every
# organization in the database.
CONTACT_VERSION = "1"

MAX_TEAM_PAGES = 2
#: People one brief's roles may add beyond the size policy, per company.
MAX_ROLE_RESTORES = 10
# One contact page is almost always enough; companies do not spread a
# switchboard number across several.
MAX_CONTACT_PAGES = 1
# Conventional paths to probe when navigation yields nothing. Bounded because
# each is a request against a host that may not have the page at all.
MAX_CONVENTIONAL_PROBES = 3
# How many stored pages to re-mine per organization. Bounded because parsing is
# not free, and ordered largest-first so the richest capture is always included.
MAX_IMPRINT_PROBES = 2

MAX_STORED_DOCUMENTS = 12
MAX_PAGE_BYTES = 1024 * 1024


@handler("buyer.discover")
def discover_buyers(session: Session, job: Job) -> dict[str, Any]:
    organization_id = job.payload.get("organization_id")
    if not organization_id:
        raise ValueError("buyer.discover requires an organization_id")

    organization = session.get(Organization, uuid.UUID(str(organization_id)))
    if organization is None:
        return {"skipped": "organization no longer exists"}
    if organization.status in (OrgStatus.MERGED, OrgStatus.REJECTED):
        return {"skipped": f"organization is {organization.status}"}

    domain = session.execute(
        select(Domain)
        .where(
            Domain.organization_id == organization.id,
            Domain.status == DomainStatus.VERIFIED,
        )
        .order_by(Domain.is_primary.desc(), Domain.confidence.desc())
        .limit(1)
    ).scalar_one_or_none()

    if domain is None:
        return {"skipped": "no verified domain to crawl"}

    source = session.execute(
        select(Source).where(Source.key == "company_site")
    ).scalar_one_or_none()

    open_roles = _open_roles(session, organization)
    policy = policy_for_size(organization.employee_count, open_roles)

    candidates: list[BuyerCandidate] = []
    stats = ExtractionStats()
    contact = ContactDetails()
    pages_fetched = 0
    homepage_url = f"https://{domain.hostname}/"

    phone_country = _phone_country(session, organization)

    def absorb(html: str, url: str) -> None:
        # The extractor needs to know whose page this is: a testimonial credit
        # has the same shape as a team heading, and the only thing separating
        # them is whether the title names somebody else's company.
        found, page_stats = extract_people_with_stats(
            html, source_url=url, organization_name=organization.canonical_name
        )
        candidates.extend(found)
        stats.titles_seen += page_stats.titles_seen
        stats.non_buyer_titles += page_stats.non_buyer_titles
        stats.third_party_credits += page_stats.third_party_credits

        # Contact details come from the same pages, so they cost no extra
        # fetches: a homepage footer and a team page both routinely carry the
        # switchboard number and the general mailbox.
        page_contact = extract_contact_details(
            html, country_hint=phone_country
        )
        seen_numbers = {p.e164 for p in contact.phones}
        contact.phones.extend(
            p for p in page_contact.phones if p.e164 not in seen_numbers
        )
        contact.emails |= page_contact.emails
        contact.addresses.extend(
            a for a in page_contact.addresses if a not in contact.addresses
        )

    probed_urls: list[str] = []

    homepage = _fetch_page(session, organization, source, homepage_url)
    if homepage is not None:
        pages_fetched += 1
        absorb(homepage.text, homepage.final_url)
        team_urls = find_team_page_urls(homepage.text, homepage.final_url)
        contact_urls = find_contact_page_urls(homepage.text, homepage.final_url)
    else:
        team_urls = []
        contact_urls = []

    for url in team_urls[:MAX_TEAM_PAGES]:
        # Stop early once the policy is satisfied; the remaining pages would
        # only produce names the selector is going to discard anyway.
        if _senior_count(candidates) >= policy.sufficient_senior:
            break
        page = _fetch_page(session, organization, source, url)
        if page is None:
            continue
        pages_fetched += 1
        absorb(page.text, page.final_url)

    # If the site's navigation did not lead anywhere useful, try the
    # conventional paths directly. A company that publishes its founders at
    # /about should not be buyer-less because its nav says "Story".
    if _senior_count(candidates) < policy.sufficient_senior and homepage is not None:
        tried = {homepage.final_url, *team_urls}
        for url in conventional_team_urls(homepage.final_url, exclude=tried)[
            :MAX_CONVENTIONAL_PROBES
        ]:
            if _senior_count(candidates) >= policy.sufficient_senior:
                break
            page = _fetch_page(session, organization, source, url)
            if page is None:
                continue
            pages_fetched += 1
            probed_urls.append(url)
            absorb(page.text, page.final_url)

    # A contact page is worth fetching even when enough buyers were already
    # found: it is where the phone number lives, and a buyer with no way to
    # reach them is not a prospect.
    for url in contact_urls[:MAX_CONTACT_PAGES]:
        if url in {homepage.final_url if homepage else None, *team_urls}:
            continue
        page = _fetch_page(session, organization, source, url)
        if page is None:
            continue
        pages_fetched += 1
        absorb(page.text, page.final_url)

    # The statutory imprint. Germany and Austria (DDG §5) compel a commercial
    # website to name the natural persons authorised to represent the company;
    # France compels naming a directeur de la publication. It is the one page
    # where a decision-maker's name is a legal obligation rather than a
    # marketing choice, which is why it is worth probing on companies that
    # publish nothing else about their people. Probed only where the duty
    # exists, because two requests spent guessing is two the contact waterfall
    # no longer has.
    imprint_officers: list[str] = []
    if homepage is not None and _imprint_is_likely(organization, domain.hostname):
        imprint_urls = find_imprint_urls(homepage.text, homepage.final_url) or \
            conventional_imprint_urls(homepage.final_url)
        for url in imprint_urls[:MAX_IMPRINT_PROBES]:
            page = _fetch_page(session, organization, source, url)
            if page is None:
                continue
            pages_fetched += 1
            probed_urls.append(url)
            absorb(page.text, page.final_url)
            for officer in extract_officers(page.text, source_url=page.final_url):
                candidate = _officer_to_candidate(officer)
                if candidate is not None:
                    candidates.append(candidate)
                    imprint_officers.append(officer.name)
            # One imprint per company; a second path is the same page or none.
            break

    # Re-read every version of this organization's pages that has ever been
    # stored, not only what this run fetched. Two reasons, both observed live:
    # a site can serve a thinner page on a later request (Dropbox returned a
    # 477 KB about page carrying its whole leadership team, then a 142 KB one
    # carrying none, and the pipeline silently lost eight buyers), and an
    # improved extractor should be able to mine history without touching the
    # network. This costs no request, no source load and no block risk, which
    # is the entire argument for keeping raw evidence.
    _absorb_stored_documents(session, organization, absorb)

    _store_contact_details(session, organization, source, contact)

    kept, rejected = select_buyers(candidates, policy)
    kept, rejected = _restore_wanted_roles(
        kept, rejected, wanted_roles(session, organization.id)
    )

    stored = 0
    for candidate in kept:
        if _persist(session, organization, source, candidate):
            stored += 1

    organization.last_enriched_at = datetime.now(timezone.utc)
    # Deliberately does *not* promote to ACTIVE. Storing a buyer is not the
    # same as having someone an operator can act on, and an earlier version
    # promoting here marked ICP-rejected organizations active — leaving the
    # record contradicting its own scoring. prospect.evaluate owns that
    # transition because only it knows whether a prospect was accepted.

    # Record the attempt itself, so "no buyers" is distinguishable from
    # "never looked" — which is the difference between a gap and a finding.
    ev.record(
        session,
        subject_type="organization",
        subject_id=organization.id,
        organization_id=organization.id,
        attribute="organization.buyer_discovery",
        # Records what was *observed*, not what the database did with it. The
        # first version stored the count of newly-inserted rows, which is a
        # delta: a second run inserted nothing, produced a different value, and
        # wrote a second evidence row — breaking replay idempotency. Evidence
        # describes the page, and the page yields the same buyers every time.
        value=f"{len(kept)} buyers identified",
        value_json={
            "pages_fetched": pages_fetched,
            "people_seen": stats.titles_seen,
            "filtered_as_non_buyers": stats.non_buyer_titles,
            "filtered_as_third_party": stats.third_party_credits,
            "candidates_found": len(candidates),
            "buyers_identified": len(kept),
            "rejected": len(rejected) + stats.non_buyer_titles,
            "rejected_by_policy": len(rejected),
            "policy_band": policy.band,
            "policy_rationale": policy.rationale,
            "team_urls": team_urls[:MAX_TEAM_PAGES],
            "probed_urls": probed_urls,
            "contact_urls": contact_urls[:MAX_CONTACT_PAGES],
            "phones_found": len(contact.phones),
            "contact_emails_found": len(contact.emails),
        },
        source_id=source.id if source else None,
        source_url=homepage_url,
        collector="buyer.discover",
        collector_version=EXTRACTOR_VERSION,
        confidence=ev.CONFIDENCE_STRUCTURED_FIELD,
    )

    if source is not None:
        source.buyers_found = (source.buyers_found or 0) + stored

    if kept:
        enqueue(
            session,
            "email.infer",
            {"organization_id": str(organization.id)},
            priority=organization.priority_score,
            dedup_key=job_keys.infer_emails(organization.id),
        )
        # Person-level contact acquisition: the strategy waterfall that looks
        # for a way to reach each buyer specifically, rather than a company
        # mailbox that reaches nobody in particular.
        enqueue(
            session,
            "contact.acquire",
            {"organization_id": str(organization.id)},
            priority=organization.priority_score,
            dedup_key=f"contact.acquire:{organization.id}",
        )
        # Queued behind contact discovery but independently: a buyer with no
        # reachable address is a `missing_contact` prospect, which is a
        # finding worth recording rather than a silence.
        enqueue(
            session,
            "prospect.evaluate",
            {"organization_id": str(organization.id)},
            priority=organization.priority_score - 1,
            dedup_key=job_keys.evaluate_organization(organization.id),
        )

    log.info(
        "buyers.discovered",
        organization=organization.canonical_name,
        pages=pages_fetched, found=len(candidates),
        stored=stored, band=policy.band,
    )
    return {
        "pages_fetched": pages_fetched,
        "candidates": len(candidates),
        "stored": stored,
        "rejected": len(rejected),
        "policy": policy.band,
    }


def _restore_wanted_roles(
    kept: list[BuyerCandidate], rejected: list[BuyerCandidate], roles: list[str]
) -> tuple[list[BuyerCandidate], list[BuyerCandidate]]:
    """Put back people the size policy dropped but a brief asked for by role.

    The policy is a guess at who matters in a company this size. A brief that
    names a role has been told. Someone with no buying authority stays out
    either way: acceptance could never pass them.
    """
    if not roles:
        return kept, rejected
    names = {c.full_name.strip().lower() for c in kept}
    still_rejected = []
    restored = []
    for candidate in rejected:
        name = candidate.full_name.strip().lower()
        if (
            name and name not in names and len(restored) < MAX_ROLE_RESTORES
            and candidate.classification.is_buyer
            and role_matches(candidate.title, roles)
        ):
            names.add(name)
            restored.append(candidate)
        else:
            still_rejected.append(candidate)
    return kept + restored, still_rejected


def _absorb_stored_documents(
    session: Session,
    organization: Organization,
    absorb: Any,
) -> int:
    """Run extraction over previously stored pages for this organization."""
    from app.core.evidence_store import read_document
    from app.models.evidence import RawDocument

    # Only pages on the organization's own domain. Contact acquisition
    # legitimately fetches third-party pages — a person's own site, a booking
    # service — and stores them against the organization for provenance. Mining
    # those for *buyers* would attribute other companies' people to this one:
    # thoughtbot's stored set includes twitch.tv, and Twitch's staff are not
    # thoughtbot's leadership.
    own_domains = {
        d for d in session.execute(
            select(Domain.registrable_domain).where(
                Domain.organization_id == organization.id
            )
        ).scalars().all()
        if d
    }
    if organization.primary_domain:
        own_domains.add(organization.primary_domain)

    # Distinct URLs, best copy of each. Ordering by size over every stored fetch
    # spent the whole window on repeat captures of the largest page.
    documents = [
        document
        for document in distinct_documents(
            session, organization.id, limit=MAX_STORED_DOCUMENTS * 3
        )
        if registrable_domain(document.hostname) in own_domains
    ][:MAX_STORED_DOCUMENTS]

    processed = 0
    for document in documents:
        if document.content_type and "html" not in document.content_type:
            continue
        try:
            content = read_document(document)
        except (FileNotFoundError, OSError) as exc:
            log.info(
                "buyers.stored_document_unreadable",
                document_id=str(document.id), error=str(exc)[:120],
            )
            continue
        absorb(content.decode("utf-8", errors="replace"), document.url_canonical)
        processed += 1

    if processed:
        log.debug(
            "buyers.stored_documents_mined",
            organization=organization.canonical_name, documents=processed,
        )
    return processed


def _store_contact_details(
    session: Session,
    organization: Organization,
    source: Source | None,
    contact: ContactDetails,
) -> None:
    """Record the organization's contact points, best-first.

    The chosen number is the highest-confidence one, preferring a number whose
    country matches the organization's — a company's own switchboard, not the
    number of a regional office or a partner listed in the footer.
    """
    if contact.phones:
        def rank(candidate) -> tuple:
            matches_country = (
                organization.country_code is not None
                and candidate.country_code == organization.country_code
            )
            return (-candidate.confidence, not matches_country, candidate.e164)

        best = sorted(contact.phones, key=rank)[0]
        organization.phone = best.e164[:64]
        organization.phone_country = best.country_code

        # A person's number may have been stored before the switchboard was
        # known -- structured person data is read during buyer discovery, and
        # the organization's number is chosen here, afterwards. Clearing it now
        # is what makes the ordering irrelevant (D-095).
        cleared = session.execute(
            update(Person)
            .where(
                Person.organization_id == organization.id,
                Person.phone == organization.phone,
            )
            .values(phone=None)
        ).rowcount
        if cleared:
            log.info(
                "buyer.switchboard_cleared_from_people",
                organization=organization.canonical_name, people=cleared,
            )

        ev.record(
            session,
            subject_type="organization",
            subject_id=organization.id,
            organization_id=organization.id,
            attribute="organization.phone",
            value=best.e164,
            value_json={
                "display": best.display,
                "country": best.country_code,
                "type": best.number_type,
                "all_numbers": [
                    {"e164": p.e164, "country": p.country_code, "type": p.number_type}
                    for p in contact.phones[:10]
                ],
            },
            source_id=source.id if source else None,
            collector="contact_extractor",
            collector_version=CONTACT_VERSION,
            confidence=best.confidence,
            extraction_locator=best.locator,
            context_snippet=best.context,
        )

    if contact.addresses:
        organization.headquarters_address = contact.addresses[0][:2000]
        ev.record(
            session,
            subject_type="organization",
            subject_id=organization.id,
            organization_id=organization.id,
            attribute="organization.address",
            value=contact.addresses[0],
            value_json={"all_addresses": contact.addresses[:5]},
            source_id=source.id if source else None,
            collector="contact_extractor",
            collector_version=CONTACT_VERSION,
            confidence=ev.CONFIDENCE_SELECTOR,
        )

    # A general mailbox is not a buyer, but it is a real way to reach the
    # company, so it is kept on the organization rather than attached to a person.
    from app.core.email_validation import ROLE_LOCAL_PARTS

    role_mailboxes = [
        address
        for address in sorted(contact.emails)
        if address.partition("@")[0] in ROLE_LOCAL_PARTS
    ]
    if role_mailboxes and not organization.contact_email:
        organization.contact_email = role_mailboxes[0][:255]


def _store_organization_email(
    session: Session,
    organization: Organization,
    source: Source | None,
    assessment,
) -> None:
    """Keep a role mailbox found beside a person — as the company's."""
    from app.models.person import Email

    existing = session.execute(
        select(Email).where(
            Email.organization_id == organization.id,
            Email.address == assessment.address,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return
    session.add(
        Email(
            organization_id=organization.id,
            person_id=None,
            address=assessment.address,
            local_part=assessment.local_part,
            domain=assessment.domain,
            origin="observed",
            acquisition_method="observed",
            status=EmailStatus.ROLE_ACCOUNT,
            is_role_account=True,
            syntax_valid=True,
            confidence=0.4,
        )
    )


def _store_person_email(
    session: Session,
    organization: Organization,
    source: Source | None,
    person: Person,
    candidate: BuyerCandidate,
) -> None:
    """Persist an address found *beside* this person.

    This is the strongest contact evidence the platform can get for free: the
    company published the address next to the individual it belongs to. It is
    recorded here rather than left to the pattern-inference pass, which would
    otherwise generate a guess for someone whose real address was on the page.
    """
    address = (candidate.extras or {}).get("email")
    if not address or "@" not in address:
        return

    from app.core.email_validation import assess
    from app.models.person import Email

    acquisition = (candidate.extras or {}).get("acquisition", "observed")
    assessment = assess(address, skip_dns=True)
    if not assessment.syntax_valid or assessment.is_disposable:
        return

    # A shared mailbox standing near a name is not that person's address. The
    # contact strategies have carried this guard for a while; this path had
    # not, and it attached info@muz.li — a role mailbox on an unrelated
    # domain — to a "person" who was himself a job title. It is recorded
    # against the organization instead, which is what it actually is.
    if assessment.is_role_account:
        _store_organization_email(session, organization, source, assessment)
        return

    existing = session.execute(
        select(Email).where(
            Email.organization_id == organization.id,
            Email.address == assessment.address,
        )
    ).scalar_one_or_none()

    if existing is not None:
        if existing.person_id is None:
            existing.person_id = person.id
        # An observation always outranks an inference, so upgrade in place.
        if acquisition in ("observed", "structured"):
            existing.acquisition_method = acquisition
            existing.origin = "observed"
            existing.pattern_used = None
        return

    session.add(
        Email(
            person_id=person.id,
            organization_id=organization.id,
            address=assessment.address[:255],
            local_part=assessment.local_part[:128],
            domain=assessment.domain[:255],
            origin="observed",
            acquisition_method=acquisition,
            status=assessment.status,
            syntax_valid=True,
            is_role_account=assessment.is_role_account,
            is_free_provider=assessment.is_free_provider,
            confidence=0.85 if acquisition == "structured" else 0.8,
        )
    )
    session.flush()

    ev.record(
        session,
        subject_type="email",
        subject_id=person.id,
        organization_id=organization.id,
        attribute="person.email",
        value=assessment.address,
        value_json={"acquisition": acquisition, "attributed_to": person.full_name},
        source_id=source.id if source else None,
        source_url=candidate.source_url,
        collector="people_extractor",
        collector_version=EXTRACTOR_VERSION,
        confidence=0.85,
        extraction_locator=candidate.locator,
        context_snippet=f"published beside {person.full_name}",
    )


def _open_roles(session: Session, organization: Organization) -> int | None:
    from app.models.evidence import Evidence

    value = session.execute(
        select(Evidence.value_text)
        .where(
            Evidence.organization_id == organization.id,
            Evidence.attribute == "organization.open_roles",
        )
        .order_by(Evidence.observed_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    try:
        return int(value) if value else None
    except (TypeError, ValueError):
        return None


def _imprint_is_likely(organization: Organization, hostname: str) -> bool:
    """Is this company under a duty to publish a named representative?

    Germany and Austria are the strong cases; France compels a directeur de la
    publication; Switzerland and Liechtenstein are weaker but conventional. A
    company outside those jurisdictions usually has no such page, and probing
    for it would spend the crawl budget proving a 404.
    """
    tld = hostname.rsplit(".", 1)[-1].lower()
    if tld in {"de", "at", "ch", "fr", "li"}:
        return True
    return (organization.country_code or "").upper() in {"DE", "AT", "CH", "FR", "LI"}


#: German and French statutory role labels, mapped to the English titles the
#: buyer taxonomy already understands. Mapping rather than special-casing keeps
#: one classifier as the authority on seniority, so a German managing director
#: and an English one are tiered by the same rule.
_OFFICER_TITLE_EQUIVALENT = {
    "Geschäftsführer": "Managing Director",
    "Geschäftsführerin": "Managing Director",
    "Geschäftsführung": "Managing Director",
    "Vorstandsvorsitzender": "Chief Executive Officer",
    "Vorstand": "Managing Director",
    "Vorständin": "Managing Director",
    "Inhaber": "Owner",
    "Inhaberin": "Owner",
    "Vertretungsberechtigter": "Managing Director",
    "Vertretungsberechtigter Gesellschafter": "Managing Partner",
    "Vertreten durch": "Managing Director",
    "Prokurist": "Authorised Signatory",
    "Directeur de la publication": "Managing Director",
    "Directrice de la publication": "Managing Director",
    "Représentant légal": "Managing Director",
    "Gérant": "Managing Director",
}


def _officer_to_candidate(officer) -> BuyerCandidate | None:
    """Turn a named statutory representative into a buyer candidate.

    ``source_is_registry`` is set because that is what this is: a legally
    compelled disclosure, not a page somebody wrote about themselves. The
    original German label is kept in ``extras`` so the operator sees what the
    page actually said rather than only our translation of it.
    """
    equivalent = _OFFICER_TITLE_EQUIVALENT.get(officer.role_label)
    if not equivalent:
        return None

    # The imprint reader finds a name beside a statutory role label, and a
    # German imprint is dense with capitalised nouns that are not names:
    # "Sitz der Gesellschaft" (registered office), "Externe Links",
    # "Assistenz der Geschäftsführung". Every one of those reached the corpus
    # as a Managing Director because this path trusted the name it was handed
    # (D-075). The same two guards the DOM path uses apply here.
    from app.extraction.people import looks_like_person_name, reads_as_prose

    if not looks_like_person_name(officer.name) or reads_as_prose(officer.name):
        return None

    # The name must actually appear in the text the role label was read from.
    # When the imprint reader picks up a nearby heading instead of the officer
    # -- "Externe Links" beside "Vertreten durch", "Registered Office" beside
    # "Geschäftsführer" -- the name it hands back is absent from its own
    # context snippet, while a real officer is always inside it. Structural,
    # so it does not need a list of the headings already seen.
    context = officer.context or ""
    if context and officer.name not in context:
        return None

    # The name must sit on the same side of the label as the officer, and
    # within reach of it. Widening the context window to cover the
    # name-before-label shape also re-admitted headings that merely sit near
    # an imprint block -- "Externe Links" is in the window, but 40 characters
    # away from the role label with a full stop and a heading between.
    # No further positional rule. Two were tried and both traded one failure
    # for another: a character gap kept "Externe Links", and a word gap dropped
    # the last member of a real four-person board. The remaining false
    # positives here are headings that share an imprint block with a real
    # officer, and separating them needs the *markup* -- which element the text
    # came from -- rather than a distance measured in the flattened string.
    # That is a change to the imprint reader, not a filter over its output, and
    # it is recorded rather than approximated (D-078).

    classification = classify_title(equivalent, source_is_registry=True)
    if classification.tier == "non_buyer":
        return None
    return BuyerCandidate(
        full_name=officer.name,
        title=equivalent,
        classification=classification,
        confidence=0.85,
        source_url=officer.evidence_url,
        locator="imprint",
        context=officer.context,
        extras={"statutory_role": officer.role_label, "source": "imprint"},
    )


def _senior_count(candidates: list[BuyerCandidate]) -> int:
    return sum(
        1
        for c in candidates
        if c.classification.tier in (BuyerTier.TIER_1, BuyerTier.TIER_2)
    )


def _fetch_page(
    session: Session,
    organization: Organization,
    source: Source | None,
    url: str,
):
    """Fetch one page, storing it as evidence. Failures are not fatal."""
    try:
        result = fetch(session, url, check_robots=True, max_bytes=MAX_PAGE_BYTES)
    except FetchError as exc:
        log.info("buyers.page_failed", url=url, error=str(exc)[:200])
        return None

    if not result.ok:
        return None

    store_fetch_result(
        session, result,
        source_id=source.id if source else None,
        organization_id=organization.id,
    )
    session.commit()
    return result


def _phone_country(session: Session, organization: Organization) -> str | None:
    """Whose numbering plan a number without a country code belongs to.

    Until a company's own country is known, the brief that asked for it is the
    best evidence. Without it "80438 90266" on an Indian site parsed as a valid
    American number, and would have reached a stranger.
    """
    if organization.country_code:
        return organization.country_code
    for brief in briefs_of(session, organization.id):
        return (brief.geography or {}).get("country")
    return None


def _persist(
    session: Session,
    organization: Organization,
    source: Source | None,
    candidate: BuyerCandidate,
) -> bool:
    """Insert or refresh one buyer. Idempotent on (org, name).

    The title is not part of who somebody is. Matching on it as well made a
    second person out of every reworded title -- "CTO and co-founder" on one
    page, "CTO and co-founder of Getsafe" on another -- and the operator then
    met the same human twice.
    """
    normalized_name = normalize_person_name(candidate.full_name)
    if not normalized_name:
        return False

    title_normalized = candidate.classification.normalized or None
    first, last = split_person_name(candidate.full_name)

    same_name = session.execute(
        select(Person).where(
            Person.organization_id == organization.id,
            Person.normalized_name == normalized_name[:255],
        ).order_by(Person.seniority_rank, Person.created_at)
    ).scalars().all()
    exact = [p for p in same_name if p.title_normalized == title_normalized]
    existing = (exact or same_name or [None])[0]

    now = datetime.now(timezone.utc)

    if existing is not None:
        existing.last_seen_at = now
        # Re-observing must not weaken what we already believed.
        existing.confidence = max(existing.confidence, candidate.confidence)
        if not exact and candidate.classification.seniority < existing.seniority_rank:
            # The more senior of two titles is the one that says whether they
            # can approve a purchase.
            existing.title_raw = (candidate.title or "")[:512] or None
            existing.title_normalized = title_normalized[:255] if title_normalized else None
            existing.buyer_tier = candidate.classification.tier
            existing.function = candidate.classification.function
            existing.seniority_rank = candidate.classification.seniority
        if candidate.linkedin_url and not existing.linkedin_url:
            existing.linkedin_url = candidate.linkedin_url
        person = existing
        created = False
    else:
        person = Person(
            organization_id=organization.id,
            full_name=candidate.full_name[:255],
            normalized_name=normalized_name[:255],
            first_name=first[:128] if first else None,
            last_name=last[:128] if last else None,
            title_raw=(candidate.title or "")[:512] or None,
            title_normalized=title_normalized[:255] if title_normalized else None,
            buyer_tier=candidate.classification.tier,
            function=candidate.classification.function,
            seniority_rank=candidate.classification.seniority,
            confidence=candidate.confidence,
            linkedin_url=candidate.linkedin_url,
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(person)
        created = True

    session.flush()

    # After the flush, because both need the person's id.
    if candidate.extras.get("telephone") and not person.phone:
        from app.extraction.contact import parse_phone

        parsed = parse_phone(
            candidate.extras["telephone"],
            hint_regions=[c for c in [_phone_country(session, organization)] if c],
            locator="structured person telephone",
        )
        if parsed and parsed.e164[:64] != (organization.phone or ""):
            person.phone = parsed.e164[:64]
        elif parsed:
            # The company switchboard, printed inside a person's structured
            # block. Storing it would ship "call reception and ask for Anna"
            # as a direct line -- the exact overclaim the contact model exists
            # to prevent. It is already on the organization; leaving the
            # person's phone empty keeps ownership honest (D-095).
            log.info(
                "buyer.switchboard_not_a_person_phone",
                person=person.full_name, phone=parsed.e164,
            )

    _store_person_email(session, organization, source, person, candidate)

    # Two distinct claims, evidenced separately: that this person is
    # associated with this organization at all, and that they hold this title.
    # Acceptance weighs them independently because they can be supported to
    # very different degrees.
    ev.record(
        session,
        subject_type="person",
        subject_id=person.id,
        organization_id=organization.id,
        attribute="person.employment",
        value=organization.canonical_name,
        value_json={
            "organization_id": str(organization.id),
            "domain": organization.primary_domain,
            "observed_on": candidate.source_url,
        },
        source_id=source.id if source else None,
        source_url=candidate.source_url,
        collector="people_extractor",
        collector_version=EXTRACTOR_VERSION,
        confidence=candidate.confidence,
        extraction_locator=candidate.locator,
        context_snippet=candidate.context,
    )

    ev.record(
        session,
        subject_type="person",
        subject_id=person.id,
        organization_id=organization.id,
        attribute="person.title",
        value=candidate.title,
        value_json={
            "tier": str(candidate.classification.tier),
            "function": candidate.classification.function,
            "matched_rule": candidate.classification.matched_rule,
            "reason": candidate.classification.reason,
        },
        source_id=source.id if source else None,
        source_url=candidate.source_url,
        collector="people_extractor",
        collector_version=EXTRACTOR_VERSION,
        confidence=candidate.confidence,
        extraction_locator=candidate.locator,
        context_snippet=candidate.context,
    )
    return created
