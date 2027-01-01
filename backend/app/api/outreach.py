"""Calls, emails, templates and imported lists."""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.acquisition.http import FetchError
from app.api.deps import require_token
from app.config import get_settings
from app.core import contact_import, email_writer, site_check, world, world_search
from app.core.outreach import (
    NEW_PER_DAY,
    VIEWS,
    Target,
    days_list,
    fill,
    is_off_limits,
    load_targets,
    missing_fields,
    place_finding,
    results,
    unknown_fields,
    with_signature,
)
from app.db import get_db
from app.logging_setup import get_logger
from app.models.base import OrgStatus
from app.models.brief import Brief
from app.models.organization import Organization
from app.models.outreach import ContactEvent, Deal, EmailTemplate
from app.models.person import SuppressionEntry

log = get_logger(__name__)
router = APIRouter(prefix="/api", tags=["outreach"], dependencies=[Depends(require_token)])

Channel = Literal["call", "email"]
Written = Literal["email", "whatsapp"]


class EventOut(BaseModel):
    id: uuid.UUID
    channel: str
    outcome: str
    person_name: str | None
    address: str | None
    note: str | None
    follow_up_on: date | None
    subject: str | None
    body: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class ContactOut(BaseModel):
    name: str
    role: str | None
    phone: str | None
    email: str | None

    model_config = {"from_attributes": True}


class TargetOut(BaseModel):
    organization_id: uuid.UUID
    company: str
    city: str | None
    product: str | None
    website: str | None
    country: str | None
    limited: bool
    check_first: bool
    score: float | None
    found_in: str | None
    contacts: list[ContactOut]
    phones: list[str]
    emails: list[str]
    #: Numbers that may be on WhatsApp.
    mobiles: list[str]
    #: Messages sent in a row with no answer, for choosing a follow-up.
    unanswered: dict[str, int]
    events: list[EventOut]
    off_limits: bool = False


class ListOut(BaseModel):
    """A brief whose companies can be contacted, or the imported ones."""

    id: str
    name: str
    count: int


class CountryCount(BaseModel):
    code: str
    count: int


class IndustryCount(BaseModel):
    key: str
    name: str
    count: int


class TargetList(BaseModel):
    total: int
    counts: dict[str, int]
    cities: list[str]
    lists: list[ListOut]
    countries: list[CountryCount]
    industries: list[IndustryCount]
    items: list[TargetOut]


def _out(t: Target, *, off_limits: bool = False) -> TargetOut:
    org = t.organization
    return TargetOut(
        organization_id=org.id, company=org.canonical_name, city=t.city,
        product=org.industry, website=org.primary_domain, country=org.country_code,
        limited=t.limited, check_first=t.check_first, score=org.icp_score,
        found_in=t.found_in, contacts=[ContactOut.model_validate(c) for c in t.contacts],
        phones=[] if off_limits else t.phones, emails=[] if off_limits else t.emails,
        mobiles=[] if off_limits else t.mobiles,
        unanswered={c: t.unanswered(c) for c in ("email", "whatsapp")},
        events=[EventOut.model_validate(e) for e in t.events], off_limits=off_limits,
    )


def _areas(
    targets: list[Target], found_as: dict[str, str]
) -> tuple[list[CountryCount], list[IndustryCount]]:
    """The countries and industries these companies are in."""
    countries = Counter(t.organization.country_code for t in targets if t.organization.country_code)
    industries = Counter(found_as.get(t.organization.primary_domain) for t in targets)
    return (
        [CountryCount(code=code, count=n) for code, n in sorted(countries.items())],
        [IndustryCount(key=i.key, name=i.name, count=industries[i.key])
         for i in world.INDUSTRIES if industries[i.key]],
    )


def _in_area(t: Target, country: str, industry: str, found_as: dict[str, str]) -> bool:
    return (not country or t.organization.country_code == country) and (
        not industry or found_as.get(t.organization.primary_domain) == industry)


def _organization(db: Session, organization_id: uuid.UUID) -> Organization:
    org = db.get(Organization, organization_id)
    if org is None or org.status == OrgStatus.MERGED:
        raise HTTPException(404, "company not found")
    return org


def _lists(db: Session, targets: list[Target]) -> list[ListOut]:
    found = Counter(str(b) for t in targets for b in t.briefs)
    out = [
        ListOut(id=str(b.id), name=b.name, count=found[str(b.id)])
        for b in db.scalars(select(Brief).order_by(Brief.created_at.desc())) if found[str(b.id)]
    ]
    imported = sum(t.imported for t in targets)
    return out + ([ListOut(id="imported", name="Imported lists", count=imported)] if imported else [])


def _in_list(t: Target, list_id: str) -> bool:
    return not list_id or (t.imported if list_id == "imported" else list_id in map(str, t.briefs))


@router.get("/outreach", response_model=TargetList)
def list_targets(
    channel: Channel,
    today: date,
    view: str = "new",
    q: str = Query("", max_length=200),
    city: str = Query("", max_length=128),
    list_id: str = Query("", alias="list", max_length=64),
    country: str = Query("", max_length=2),
    industry: str = Query("", max_length=64),
    named: bool = False,
    limited: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> TargetList:
    """Companies with a phone (or address), by what happened last."""
    if view not in VIEWS:
        raise HTTPException(422, f"view must be one of {', '.join(VIEWS)}")
    reachable = [t for t in load_targets(db) if (t.phones if channel == "call" else t.emails)]
    cities = Counter(t.city for t in reachable if t.city)
    found_as = world_search.industry_of(db)
    countries, industries = _areas(reachable, found_as)
    needle = q.strip().lower()
    digits = "".join(ch for ch in q if ch.isdigit())
    matching = [
        t for t in reachable
        if (not city or t.city == city)
        and _in_list(t, list_id)
        and _in_area(t, country, industry, found_as)
        and (not named or t.contacts) and (not limited or t.limited)
        and (
            not needle
            or needle in f"{t.organization.canonical_name} {t.organization.industry or ''}".lower()
            or any(needle in c.name.lower() for c in t.contacts)
            or (len(digits) >= 5 and any(digits in p for p in t.phones))
        )
    ]
    counts = dict.fromkeys(VIEWS, 0)
    chosen = []
    for t in matching:
        at = t.view(channel, today)
        counts[at] += 1
        if at == view:
            chosen.append(t)

    def order(t: Target) -> tuple:
        last = t.latest(channel)
        when = last.follow_up_on if last and last.follow_up_on else date.max
        return (
            when if view in ("due", "later") else date.min,
            # The operator's own list comes before companies found on the web.
            not t.imported, -(t.organization.icp_score or 0), t.organization.canonical_name.lower(),
        )

    chosen.sort(key=order)
    return TargetList(
        total=len(chosen), counts=counts, cities=[c for c, _ in cities.most_common()],
        lists=_lists(db, reachable),
        countries=countries, industries=industries,
        items=[_out(t) for t in chosen[offset:offset + limit]],
    )


@router.get("/organizations/{organization_id}/outreach", response_model=TargetOut)
def one_target(organization_id: uuid.UUID, db: Session = Depends(get_db)) -> TargetOut:
    org = _organization(db, organization_id)
    return _out(load_targets(db, org.id)[0], off_limits=is_off_limits(db, org))


# --- logging ----------------------------------------------------------------


class CallIn(BaseModel):
    organization_id: uuid.UUID
    outcome: Literal["no_answer", "call_back", "interested", "not_interested", "wrong_number"]
    phone: str | None = Field(None, max_length=64)
    person_name: str | None = Field(None, max_length=255)
    note: str | None = Field(None, max_length=4000)
    follow_up_on: date | None = None


class EmailIn(BaseModel):
    organization_id: uuid.UUID
    to: str = Field(min_length=3, max_length=255)
    person_name: str | None = Field(None, max_length=255)
    subject: str = Field(min_length=1, max_length=512)
    body: str = Field(min_length=1, max_length=20000)
    template_name: str | None = Field(None, max_length=128)
    note: str | None = Field(None, max_length=4000)
    follow_up_on: date | None = None


def _may_contact(db: Session, org: Organization, address: str | None = None) -> None:
    blocked = is_off_limits(db, org) or (address and db.scalar(
        select(SuppressionEntry.id).where(
            SuppressionEntry.entry_type == "email",
            SuppressionEntry.value_normalized == address,
        )
    ))
    if blocked:
        raise HTTPException(409, "This contact is on your do-not-contact list.")


def _save(db: Session, event: ContactEvent) -> EventOut:
    db.add(event)
    db.commit()
    db.refresh(event)
    log.info("outreach.logged", channel=event.channel, outcome=event.outcome)
    return EventOut.model_validate(event)


@router.post("/outreach/calls", response_model=EventOut, status_code=201)
def log_call(body: CallIn, db: Session = Depends(get_db)) -> EventOut:
    org = _organization(db, body.organization_id)
    _may_contact(db, org)
    return _save(db, ContactEvent(
        organization_id=org.id, channel="call", outcome=body.outcome, address=body.phone,
        person_name=body.person_name or None, note=(body.note or "").strip() or None,
        follow_up_on=body.follow_up_on,
    ))


@router.post("/outreach/emails", response_model=EventOut, status_code=201)
def log_email(body: EmailIn, db: Session = Depends(get_db)) -> EventOut:
    org = _organization(db, body.organization_id)
    address = body.to.strip().lower()
    _may_contact(db, org, address)
    return _save(db, ContactEvent(
        organization_id=org.id, channel="email", outcome="sent", address=address,
        person_name=body.person_name or None, subject=body.subject, body=body.body,
        template_name=body.template_name or None,
        note=(body.note or "").strip() or None, follow_up_on=body.follow_up_on,
    ))


class WhatsAppIn(BaseModel):
    organization_id: uuid.UUID
    phone: str = Field(min_length=8, max_length=32)
    person_name: str | None = Field(None, max_length=255)
    body: str = Field(min_length=1, max_length=4000)
    template_name: str | None = Field(None, max_length=128)
    follow_up_on: date | None = None


@router.post("/outreach/whatsapp", response_model=EventOut, status_code=201)
def log_whatsapp(body: WhatsAppIn, db: Session = Depends(get_db)) -> EventOut:
    org = _organization(db, body.organization_id)
    _may_contact(db, org)
    return _save(db, ContactEvent(
        organization_id=org.id, channel="whatsapp", outcome="sent", address=body.phone,
        person_name=body.person_name or None, body=body.body,
        template_name=body.template_name or None, follow_up_on=body.follow_up_on,
    ))


class ReplyIn(BaseModel):
    organization_id: uuid.UUID
    channel: Written = "email"
    outcome: Literal["replied", "interested", "not_interested", "bounced"]
    note: str | None = Field(None, max_length=4000)
    follow_up_on: date | None = None


@router.post("/outreach/replies", response_model=EventOut, status_code=201)
def log_reply(body: ReplyIn, db: Session = Depends(get_db)) -> EventOut:
    """What came back after the last message to this company."""
    org = _organization(db, body.organization_id)
    sent = db.scalar(
        select(ContactEvent)
        .where(ContactEvent.organization_id == org.id, ContactEvent.channel == body.channel,
               ContactEvent.outcome == "sent", ContactEvent.undone_at.is_(None))
        .order_by(ContactEvent.created_at.desc()).limit(1)
    )
    if sent is None:
        raise HTTPException(409, "No message to this company is saved yet.")
    return _save(db, ContactEvent(
        organization_id=org.id, channel=body.channel, outcome=body.outcome, address=sent.address,
        person_name=sent.person_name, note=(body.note or "").strip() or None,
        follow_up_on=body.follow_up_on,
    ))


@router.post("/outreach/events/{event_id}/undo", response_model=EventOut)
def undo_event(event_id: uuid.UUID, db: Session = Depends(get_db)) -> EventOut:
    event = db.get(ContactEvent, event_id)
    if event is None or event.undone_at is not None:
        raise HTTPException(404, "nothing to undo")
    event.undone_at = datetime.now(timezone.utc)
    db.commit()
    return EventOut.model_validate(event)


# --- today, results and deals ---------------------------------------------------


class TodayItem(BaseModel):
    channel: Literal["call", "email", "whatsapp"]
    target: TargetOut


class TodayOut(BaseModel):
    due: list[TodayItem]
    fresh: list[TodayItem]
    #: Companies contacted for the first time today.
    begun: int
    per_day: int
    lists: list[ListOut]
    countries: list[CountryCount]
    industries: list[IndustryCount]


@router.get("/outreach/today", response_model=TodayOut)
def todays_list(
    today: date,
    since: datetime,
    list_id: str = Query("", alias="list", max_length=64),
    country: str = Query("", max_length=2),
    industry: str = Query("", max_length=64),
    db: Session = Depends(get_db),
) -> TodayOut:
    """Follow-ups first, then the best new companies, up to a day's share."""
    if since.tzinfo is None:
        raise HTTPException(422, "since needs a time zone")
    targets = load_targets(db)
    found_as = world_search.industry_of(db)
    due, fresh, begun = days_list(
        [t for t in targets if _in_list(t, list_id) and _in_area(t, country, industry, found_as)],
        today, since,
    )
    reachable = [t for t in targets if t.phones or t.emails]
    countries, industries = _areas(reachable, found_as)
    return TodayOut(
        due=[TodayItem(channel=c, target=_out(t)) for t, c in due],
        fresh=[TodayItem(channel=c, target=_out(t)) for t, c in fresh],
        begun=begun, per_day=NEW_PER_DAY,
        lists=_lists(db, reachable), countries=countries, industries=industries,
    )


class ResultRow(BaseModel):
    name: str
    contacted: int
    answered: int
    interested: int
    won: int


@router.get("/outreach/results")
def outreach_results(db: Session = Depends(get_db)) -> dict[str, list[ResultRow]]:
    won = set(db.scalars(select(Deal.organization_id).where(Deal.stage == "won")))
    names = {str(b.id): b.name for b in db.scalars(select(Brief))}
    names |= {"imported": "Imported lists", "other": "Found by other sources"}
    return {
        group: sorted(
            (ResultRow(name=names.get(key, key) if group == "list" else key, **vars(row))
             for key, row in rows.items()),
            key=lambda r: (-r.contacted, r.name),
        )
        for group, rows in results(load_targets(db), won).items()
    }


Stage = Literal["interested", "meeting", "quote", "won", "lost"]


class DealIn(BaseModel):
    stage: Stage
    amount: Decimal | None = Field(None, ge=0, max_digits=12, decimal_places=2)
    currency: str = Field("INR", pattern="^[A-Z]{3}$")
    note: str | None = Field(None, max_length=4000)


class DealOut(BaseModel):
    organization_id: uuid.UUID
    company: str
    country: str | None
    person: str | None
    stage: Stage
    amount: float | None
    currency: str
    note: str | None
    since: datetime
    #: False while it is only an "Interested" answer nobody has worked on.
    saved: bool
    quote: dict | None = None


#: Catalogue countries that use the euro. Pipeline.tsx keeps the same list.
_EURO = ("AT", "BE", "DE", "ES", "FI", "FR", "GR", "IE", "IT", "NL", "PT")


def _currency(org: Organization) -> str:
    code = org.country_code or "IN"
    return {"IN": "INR", "GB": "GBP"}.get(code, "EUR" if code in _EURO else "USD")


def _deal_out(deal: Deal, org: Organization, person: str | None) -> DealOut:
    return DealOut(
        organization_id=org.id, company=org.canonical_name, country=org.country_code,
        person=person, stage=deal.stage, amount=deal.amount, currency=deal.currency,
        note=deal.note, since=deal.updated_at, saved=True, quote=deal.quote,
    )


@router.get("/deals", response_model=list[DealOut])
def list_deals(db: Session = Depends(get_db)) -> list[DealOut]:
    """Saved deals, and companies whose last answer was "Interested"."""
    targets = {t.organization.id: t for t in load_targets(db)}
    out = []
    saved = set()
    for deal, org in db.execute(
        select(Deal, Organization).join(Organization, Organization.id == Deal.organization_id)
    ).all():
        t = targets.get(org.id)
        out.append(_deal_out(deal, org, t.contacts[0].name if t and t.contacts else None))
        saved.add(org.id)
    for org_id, t in targets.items():
        yes = next((e for e in t.events if e.outcome in ("interested", "not_interested")), None)
        if org_id not in saved and yes is not None and yes.outcome == "interested":
            org = t.organization
            out.append(DealOut(
                organization_id=org_id, company=org.canonical_name, country=org.country_code,
                person=yes.person_name or (t.contacts[0].name if t.contacts else None),
                stage="interested", amount=None, currency=_currency(org), note=yes.note,
                since=yes.created_at, saved=False,
            ))
    return sorted(out, key=lambda d: d.since, reverse=True)


@router.put("/organizations/{organization_id}/deal", response_model=DealOut)
def save_deal(
    organization_id: uuid.UUID, body: DealIn, db: Session = Depends(get_db)
) -> DealOut:
    org = _organization(db, organization_id)
    deal = db.scalar(select(Deal).where(Deal.organization_id == org.id))
    if deal is None:
        deal = Deal(organization_id=org.id)
        db.add(deal)
    deal.stage, deal.amount, deal.currency = body.stage, body.amount, body.currency
    deal.note = (body.note or "").strip() or None
    db.commit()
    db.refresh(deal)
    return _deal_out(deal, org, None)


class QuoteItem(BaseModel):
    what: str = Field(min_length=1, max_length=300)
    amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class QuoteIn(BaseModel):
    made_on: date
    sender: str = Field(min_length=1, max_length=1000)
    receiver: str = Field(min_length=1, max_length=1000)
    items: list[QuoteItem] = Field(min_length=1, max_length=30)
    currency: str = Field(pattern="^[A-Z]{3}$")
    time_needed: str = Field("", max_length=200)
    valid_until: date | None = None
    note: str = Field("", max_length=2000)


@router.put("/organizations/{organization_id}/quote", response_model=DealOut)
def save_quote(
    organization_id: uuid.UUID, body: QuoteIn, db: Session = Depends(get_db)
) -> DealOut:
    """Keep the quote on the deal. A quote moves an open deal to "Quote sent"."""
    org = _organization(db, organization_id)
    deal = db.scalar(select(Deal).where(Deal.organization_id == org.id))
    if deal is None:
        deal = Deal(organization_id=org.id, stage="quote")
        db.add(deal)
    elif deal.stage in ("interested", "meeting"):
        deal.stage = "quote"
    number = (deal.quote or {}).get("number")
    if not number:
        prefix = f"Q-{body.made_on.year}-"
        used = db.scalars(select(Deal.quote["number"].astext).where(
            Deal.quote["number"].astext.startswith(prefix, autoescape=True)))
        number = f"{prefix}{max((int(n.removeprefix(prefix)) for n in used), default=0) + 1:03}"
    deal.amount = sum(i.amount for i in body.items)
    deal.currency = body.currency
    deal.quote = {**body.model_dump(mode="json"), "number": number}
    db.commit()
    db.refresh(deal)
    return _deal_out(deal, org, None)


@router.delete("/organizations/{organization_id}/deal")
def delete_deal(organization_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, bool]:
    deal = db.scalar(select(Deal).where(Deal.organization_id == organization_id))
    if deal is None:
        raise HTTPException(404, "no deal is saved for this company")
    db.delete(deal)
    db.commit()
    return {"deleted": True}


# --- website check ---------------------------------------------------------------


class SiteFinding(BaseModel):
    kind: str
    sentence: str
    url: str
    model_config = {"from_attributes": True}


class SiteCheckOut(BaseModel):
    #: When the page was read; null if no home page is saved.
    read_at: datetime | None
    live: bool
    findings: list[SiteFinding]


def _with_site(db: Session, organization_id: uuid.UUID) -> Organization:
    org = _organization(db, organization_id)
    if not org.primary_domain:
        raise HTTPException(409, "No website is known for this company.")
    return org


@router.get("/organizations/{organization_id}/site-check", response_model=SiteCheckOut)
def saved_site_check(organization_id: uuid.UUID, db: Session = Depends(get_db)) -> SiteCheckOut:
    """Problems the saved home page proves. No request is made."""
    org = _with_site(db, organization_id)
    found, page = site_check.from_saved(db, org, date.today().year)
    return SiteCheckOut(
        read_at=(page.last_seen_at or page.fetched_at) if page else None, live=False,
        findings=[SiteFinding.model_validate(f) for f in found],
    )


@router.post("/organizations/{organization_id}/site-check", response_model=SiteCheckOut)
def live_site_check(organization_id: uuid.UUID, db: Session = Depends(get_db)) -> SiteCheckOut:
    """Reads the home page and a few linked pages now."""
    org = _with_site(db, organization_id)
    if is_off_limits(db, org):
        raise HTTPException(409, "This contact is on your do-not-contact list.")
    try:
        found = site_check.live(db, org, date.today().year)
    except FetchError as exc:
        db.commit()
        raise HTTPException(502, f"The website could not be read: {exc}") from exc
    db.commit()
    return SiteCheckOut(
        read_at=datetime.now(timezone.utc), live=True,
        findings=[SiteFinding.model_validate(f) for f in found],
    )


# --- templates and drafts -----------------------------------------------------


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    #: Only an email has one.
    subject: str = Field("", max_length=512)
    body: str = Field(min_length=1, max_length=10000)
    channel: Literal["email", "whatsapp", "call"] = "email"
    step: int = Field(1, ge=1, le=3)
    signature: str = Field("", max_length=2000)
    country_code: str | None = Field(None, pattern="^[A-Z]{2}$")

    @model_validator(mode="after")
    def _email_has_subject(self) -> "TemplateIn":
        self.subject = self.subject.strip()
        if self.channel == "email" and not self.subject:
            raise ValueError("an email needs a subject")
        return self

    @field_validator("name", "body")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value.strip()


class TemplateOut(TemplateIn):
    id: uuid.UUID
    model_config = {"from_attributes": True}


def _check_fields(body: TemplateIn) -> None:
    unknown = unknown_fields(body.subject, body.body)
    if unknown:
        raise HTTPException(
            422, f"Unknown field {{{unknown[0]}}}. Use {{name}}, {{company}}, {{product}}, "
            "{{city}} or {{finding}}."
        )


def _template(db: Session, template_id: uuid.UUID) -> EmailTemplate:
    template = db.get(EmailTemplate, template_id)
    if template is None:
        raise HTTPException(404, "template not found")
    return template


def _commit_template(db: Session, template: EmailTemplate) -> TemplateOut:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "A template with this name exists already.") from exc
    db.refresh(template)
    return TemplateOut.model_validate(template)


@router.get("/email-templates", response_model=list[TemplateOut])
def list_templates(db: Session = Depends(get_db)) -> list[TemplateOut]:
    rows = db.scalars(select(EmailTemplate).order_by(EmailTemplate.created_at))
    return [TemplateOut.model_validate(t) for t in rows]


@router.post("/email-templates", response_model=TemplateOut, status_code=201)
def create_template(body: TemplateIn, db: Session = Depends(get_db)) -> TemplateOut:
    _check_fields(body)
    template = EmailTemplate(**body.model_dump())
    db.add(template)
    return _commit_template(db, template)


@router.patch("/email-templates/{template_id}", response_model=TemplateOut)
def update_template(
    template_id: uuid.UUID, body: TemplateIn, db: Session = Depends(get_db)
) -> TemplateOut:
    _check_fields(body)
    template = _template(db, template_id)
    for key, value in body.model_dump().items():
        setattr(template, key, value)
    return _commit_template(db, template)


@router.delete("/email-templates/{template_id}")
def delete_template(template_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, bool]:
    db.delete(_template(db, template_id))
    db.commit()
    return {"deleted": True}


class DraftIn(BaseModel):
    organization_id: uuid.UUID
    template_id: uuid.UUID
    person_name: str | None = Field(None, max_length=255)
    use_ai: bool = False
    #: A website problem the operator chose to mention.
    finding: str | None = Field(None, max_length=400)


class DraftOut(BaseModel):
    subject: str
    body: str
    missing: list[str]
    written_by: Literal["template", "ai"]


@router.get("/email-writer")
def writer_status() -> dict[str, bool]:
    return {"connected": email_writer.is_connected(get_settings())}


@router.post("/outreach/draft", response_model=DraftOut)
def draft(body: DraftIn, db: Session = Depends(get_db)) -> DraftOut:
    template = _template(db, body.template_id)
    target = load_targets(db, _organization(db, body.organization_id).id)[0]
    facts = {
        "company": target.organization.canonical_name,
        "product": target.organization.industry, "city": target.city,
    }
    values = {**facts, "name": body.person_name, "finding": body.finding}
    # Placed before the AI writes, so a problem is never reworded into a guess.
    text = {
        "subject": template.subject.replace("{finding}", body.finding or ""),
        "body": place_finding(template.body, body.finding),
    }
    signature = template.signature
    # The request to the AI service can take seconds; hold no transaction open.
    missing = [f for f in missing_fields(template, values) if f != "finding"]
    db.commit()
    if body.use_ai:
        try:
            text = email_writer.write(get_settings(), **text, facts=facts)
        except email_writer.WriterLimit as exc:
            raise HTTPException(429, str(exc)) from exc
        except email_writer.WriterError as exc:
            raise HTTPException(502, str(exc)) from exc
    return DraftOut(
        subject=fill(text["subject"], values),
        body=with_signature(fill(text["body"], values), signature),
        missing=missing, written_by="ai" if body.use_ai else "template",
    )


# --- importing a list -----------------------------------------------------------


class ImportIn(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    country: str = Field(min_length=2, max_length=2)
    text: str = Field(min_length=1, max_length=5_000_000)


class ImportRowOut(BaseModel):
    line: int
    company: str
    people: list[str]
    result: str
    why: str | None
    match_id: uuid.UUID | None
    match_name: str | None
    notes: list[str]

    model_config = {"from_attributes": True}


def _prepare(db: Session, body: ImportIn) -> list[contact_import.Row]:
    try:
        return contact_import.prepare(db, body.text, body.country)
    except contact_import.ListError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/import/preview")
def preview_import(body: ImportIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    """What importing this file would do. Nothing is written."""
    rows = _prepare(db, body)
    counts = Counter(r.result for r in rows)
    return {
        "counts": {k: counts.get(k, 0) for k in ("new", "matched", "repeat", "problem")},
        "names": sum(len(r.people) for r in rows if r.result != "problem"),
        "phones": sum(bool(r.phone) for r in rows if r.result != "problem"),
        "emails": sum(bool(r.email) for r in rows if r.result != "problem"),
        "rows": [ImportRowOut.model_validate(r) for r in rows],
    }


@router.post("/import/confirm", status_code=201)
def confirm_import(body: ImportIn, db: Session = Depends(get_db)) -> dict[str, int]:
    counts = contact_import.apply(
        db, _prepare(db, body), filename=body.filename, country=body.country
    )
    db.commit()
    log.info("import.done", **counts)
    return counts
