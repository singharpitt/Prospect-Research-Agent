"""Brief endpoints: the operator's control surface for v2 searches.

CRUD over :class:`app.models.brief.Brief`, running one, and reading what it
found. Every flexible field is validated through :mod:`app.core.brief`, so a
Brief that the API accepts is one the pipeline can run. What counts as a result
is decided in :mod:`app.core.brief_scope`, which the run counters share.

All routes require the operator token, like the rest of the API.
"""

from __future__ import annotations

import csv
import io
import uuid
from collections import Counter
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require_token
from app.api.system import _csv_safe
from app.config import get_settings
from app.core import company_search
from app.core.brief import BriefValidationError, validate_brief_config
from app.core.brief_run import cancel_waiting_jobs, enqueue_tracking, refresh_counters
from app.core.brief_scope import brief_results, source_key
from app.core.search import SearchError, get_search_backend
from app.db import get_db
from app.jobq import enqueue
from app.models.brief import Brief, BriefRun, BriefRunStatus, BriefStatus
from app.models.base import ProspectStatus
from app.models.evidence import Source
from app.models.icp import IcpProfileRow

router = APIRouter(prefix="/api", tags=["briefs"], dependencies=[Depends(require_token)])


# --- schemas --------------------------------------------------------------


class BriefIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    geography: dict
    wanted_fields: list[str]
    target_roles: list[str] = Field(default_factory=list)
    company_filters: dict | None = None
    field_strictness: dict | None = None
    company_limit: int = 50
    budget_cap: float = 0
    icp_profile_key: str | None = None
    size_is_hard_gate: bool = False
    notes: str | None = None


class BriefPatch(BaseModel):
    """Every field optional: a PATCH changes only what it names."""

    name: str | None = Field(default=None, min_length=1, max_length=128)
    status: str | None = None
    geography: dict | None = None
    wanted_fields: list[str] | None = None
    target_roles: list[str] | None = None
    company_filters: dict | None = None
    field_strictness: dict | None = None
    company_limit: int | None = None
    budget_cap: float | None = None
    icp_profile_key: str | None = None
    size_is_hard_gate: bool | None = None
    notes: str | None = None


class BriefRunOut(BaseModel):
    id: uuid.UUID
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    counters: dict | None
    budget_spent: float
    last_error: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class BriefOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    geography: dict
    target_roles: list
    company_filters: dict
    wanted_fields: list
    field_strictness: dict
    company_limit: int
    budget_cap: float
    icp_profile_key: str | None
    size_is_hard_gate: bool
    notes: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @classmethod
    def of(cls, brief: Brief) -> "BriefOut":
        # Numeric(12,2) comes back as Decimal; JSON wants a float.
        data = {
            c.name: getattr(brief, c.name) for c in brief.__table__.columns
        }
        data["budget_cap"] = float(data["budget_cap"])
        return cls.model_validate(data)


# --- helpers --------------------------------------------------------------


def _get_or_404(db: Session, brief_id: uuid.UUID) -> Brief:
    brief = db.get(Brief, brief_id)
    if brief is None:
        raise HTTPException(404, "brief not found")
    return brief


def _check_profile(db: Session, key: str | None) -> None:
    if key and db.scalar(select(IcpProfileRow.id).where(IcpProfileRow.key == key)) is None:
        raise HTTPException(400, f"no scoring profile named {key!r}")


def _apply_config(brief: Brief, cfg: dict) -> None:
    for key, value in cfg.items():
        setattr(brief, key, value)


# --- routes ---------------------------------------------------------------


@router.get("/briefs", response_model=list[BriefOut])
def list_briefs(db: Session = Depends(get_db)) -> list[BriefOut]:
    briefs = db.execute(
        select(Brief).order_by(Brief.created_at.desc())
    ).scalars().all()
    return [BriefOut.of(b) for b in briefs]


@router.get("/briefs/{brief_id}", response_model=BriefOut)
def get_brief(brief_id: uuid.UUID, db: Session = Depends(get_db)) -> BriefOut:
    return BriefOut.of(_get_or_404(db, brief_id))


@router.post("/briefs", response_model=BriefOut, status_code=201)
def create_brief(body: BriefIn, db: Session = Depends(get_db)) -> BriefOut:
    try:
        cfg = validate_brief_config(
            geography=body.geography,
            target_roles=body.target_roles,
            wanted_fields=body.wanted_fields,
            field_strictness=body.field_strictness,
            company_filters=body.company_filters,
            company_limit=body.company_limit,
            budget_cap=body.budget_cap,
        )
    except BriefValidationError as exc:
        raise HTTPException(400, str(exc)) from exc

    _check_profile(db, body.icp_profile_key)
    brief = Brief(
        name=body.name,
        status=BriefStatus.DRAFT,
        icp_profile_key=body.icp_profile_key,
        size_is_hard_gate=body.size_is_hard_gate,
        notes=body.notes,
    )
    _apply_config(brief, cfg)
    db.add(brief)
    db.commit()
    db.refresh(brief)
    return BriefOut.of(brief)


@router.patch("/briefs/{brief_id}", response_model=BriefOut)
def update_brief(
    brief_id: uuid.UUID, body: BriefPatch, db: Session = Depends(get_db)
) -> BriefOut:
    brief = _get_or_404(db, brief_id)
    data = body.model_dump(exclude_unset=True)

    # Validate the flexible block as a whole, merging the patch over the
    # current values so a partial update still produces a coherent config.
    flexible = {"geography", "target_roles", "wanted_fields", "field_strictness",
                "company_filters", "company_limit", "budget_cap"}
    if flexible & data.keys():
        merged = {
            "geography": data.get("geography", brief.geography),
            "target_roles": data.get("target_roles", brief.target_roles),
            "wanted_fields": data.get("wanted_fields", brief.wanted_fields),
            "field_strictness": data.get("field_strictness", brief.field_strictness),
            "company_filters": data.get("company_filters", brief.company_filters),
            "company_limit": data.get("company_limit", brief.company_limit),
            "budget_cap": data.get("budget_cap", float(brief.budget_cap)),
        }
        try:
            cfg = validate_brief_config(**merged)
        except BriefValidationError as exc:
            raise HTTPException(400, str(exc)) from exc
        _apply_config(brief, cfg)

    if "status" in data:
        try:
            brief.status = BriefStatus(data["status"])
        except ValueError as exc:
            raise HTTPException(400, f"invalid status {data['status']!r}") from exc
    if "icp_profile_key" in data:
        _check_profile(db, data["icp_profile_key"])
    for key in ("name", "icp_profile_key", "size_is_hard_gate", "notes"):
        if key in data:
            setattr(brief, key, data[key])

    db.commit()
    db.refresh(brief)
    return BriefOut.of(brief)


@router.delete("/briefs/{brief_id}")
def delete_brief(brief_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    brief = _get_or_404(db, brief_id)
    # The companies and people stay: they are ordinary records now, and other
    # briefs may share them. Only the brief's own feed is switched off.
    source = db.scalar(select(Source).where(Source.key == source_key(brief_id)))
    if source is not None:
        source.enabled = False
    db.delete(brief)
    db.commit()
    return {"deleted": True, "id": str(brief_id)}


@router.get("/briefs/{brief_id}/runs", response_model=list[BriefRunOut])
def list_runs(brief_id: uuid.UUID, db: Session = Depends(get_db)) -> list[BriefRunOut]:
    _get_or_404(db, brief_id)
    runs = db.execute(
        select(BriefRun)
        .where(BriefRun.brief_id == brief_id)
        .order_by(BriefRun.created_at.desc())
    ).scalars().all()
    return [
        BriefRunOut.model_validate(
            {**{c.name: getattr(r, c.name) for c in r.__table__.columns},
             "budget_spent": float(r.budget_spent)}
        )
        for r in runs
    ]


@router.post("/briefs/{brief_id}/run", response_model=BriefRunOut, status_code=202)
def run_brief(brief_id: uuid.UUID, db: Session = Depends(get_db)) -> BriefRunOut:
    """Start a run: create a BriefRun and enqueue the brief.run job.

    The job does the work asynchronously (search, then the ordinary pipeline),
    so this returns the freshly created run immediately. The run row is the
    honest record of what happens — its status and counters are filled in by
    the worker, not fabricated here.
    """
    # Locked so two clicks cannot both find no run in progress.
    brief = db.execute(
        select(Brief).where(Brief.id == brief_id).with_for_update()
    ).scalar_one_or_none()
    if brief is None:
        raise HTTPException(404, "brief not found")
    running = db.scalar(
        select(BriefRun.id).where(
            BriefRun.brief_id == brief_id, BriefRun.status == BriefRunStatus.RUNNING
        )
    )
    if running is not None:
        raise HTTPException(409, "this brief is already running")

    run = BriefRun(
        brief_id=brief.id, status=BriefRunStatus.RUNNING.value,
        started_at=datetime.now(timezone.utc),
    )
    if brief.status == BriefStatus.DRAFT:
        brief.status = BriefStatus.ACTIVE
    db.add(run)
    db.flush()

    enqueue(
        db,
        "brief.run",
        {"brief_run_id": str(run.id), "brief_id": str(brief.id)},
        priority=70.0,
        dedup_key=f"brief.run:{run.id}",
    )
    # Queued here rather than by brief.run, so a run whose first job dies is
    # still noticed and closed.
    enqueue_tracking(db, run.id)
    db.commit()
    db.refresh(run)

    return BriefRunOut.model_validate(run)


@router.post("/briefs/{brief_id}/stop", response_model=BriefRunOut)
def stop_brief(brief_id: uuid.UUID, db: Session = Depends(get_db)) -> BriefRunOut:
    """Stop the run in progress. Work already done is kept."""
    brief = _get_or_404(db, brief_id)
    run = db.scalar(
        select(BriefRun).where(
            BriefRun.brief_id == brief_id, BriefRun.status == BriefRunStatus.RUNNING
        ).with_for_update()
    )
    if run is None:
        raise HTTPException(409, "this brief is not running")
    cancel_waiting_jobs(db, brief, run)
    refresh_counters(db, brief, run)
    run.status = BriefRunStatus.CANCELLED
    run.finished_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(run)
    return BriefRunOut.model_validate(run)


@router.get("/search-status")
def search_status(db: Session = Depends(get_db)) -> dict:
    """Whether web search is connected. Without it a brief needs websites."""
    settings = get_settings()
    name = get_search_backend(settings).name
    return {
        "connected": name != "none", "provider": None if name == "none" else name,
        "used": company_search.used_this_month(db), "limit": settings.search_monthly_limit,
    }


class CompanySearchIn(BaseModel):
    industry: str = Field(min_length=2, max_length=120)
    country: str = Field(min_length=2, max_length=2)
    #: The country as people write it, for the search text.
    country_name: str = Field(min_length=2, max_length=80)
    city: str = Field("", max_length=120)
    #: Empty asks for the suggested searches; nothing is searched.
    queries: list[str] = Field(default_factory=list, max_length=company_search.MAX_QUERIES)


class FoundWebsiteOut(BaseModel):
    domain: str
    title: str
    snippet: str
    query: str
    place_seen: bool
    industry_seen: bool
    known_as: str | None

    model_config = {"from_attributes": True}


class CompanySearchOut(BaseModel):
    queries: list[str]
    websites: list[FoundWebsiteOut] = Field(default_factory=list)
    searches_used: int = 0
    searches_reused: int = 0
    stopped: str | None = None


@router.post("/company-search", response_model=CompanySearchOut)
def search_companies(body: CompanySearchIn, db: Session = Depends(get_db)) -> CompanySearchOut:
    """Suggest searches, or run them and list the websites they found."""
    cities = [c.strip() for c in body.city.split(",") if c.strip()]
    queries = list(dict.fromkeys(q for q in (" ".join(x.split()) for x in body.queries) if q))
    if not queries:
        place = f"{cities[0]}, {body.country_name}" if cities else body.country_name
        return CompanySearchOut(queries=company_search.suggest(body.industry, place))
    try:
        found = company_search.find(
            db, get_settings(), queries=[q[:400] for q in queries], industry=body.industry,
            places=cities or [body.country_name], country=body.country.upper(),
        )
    except SearchError as exc:
        raise HTTPException(503, str(exc)) from exc
    return CompanySearchOut(queries=queries, **found)


class BriefCompanyOut(BaseModel):
    id: uuid.UUID
    name: str
    domain: str | None
    country_code: str | None
    size: str
    score: float | None
    excluded_because: str | None
    buyers: int


class BriefPersonOut(BaseModel):
    prospect_id: uuid.UUID
    person_id: uuid.UUID
    organization_id: uuid.UUID
    full_name: str
    title: str | None
    company_name: str
    blocker: str
    fields: dict[str, str]


class BriefResultsOut(BaseModel):
    counts: dict[str, int]
    left_out: dict[str, int]
    companies: list[BriefCompanyOut]
    people: list[BriefPersonOut]


@router.get("/briefs/{brief_id}/results", response_model=BriefResultsOut)
def get_results(brief_id: uuid.UUID, db: Session = Depends(get_db)) -> BriefResultsOut:
    brief = _get_or_404(db, brief_id)
    results = brief_results(db, brief)
    buyers = Counter(p.organization.id for p in results.people)
    return BriefResultsOut(
        counts=results.counts, left_out=results.left_out,
        companies=[
            BriefCompanyOut(
                id=c.organization.id, name=c.organization.canonical_name,
                domain=c.organization.primary_domain,
                country_code=c.organization.country_code, size=c.size, score=c.score,
                excluded_because=c.excluded_because, buyers=buyers[c.organization.id],
            )
            for c in results.companies
        ],
        people=[
            BriefPersonOut(
                prospect_id=p.prospect.id, person_id=p.prospect.person_id,
                organization_id=p.organization.id, full_name=p.prospect.full_name,
                title=p.prospect.title, company_name=p.organization.canonical_name,
                blocker=p.blocker,
                fields={
                    # Said on screen too: this number is answered by reception.
                    f: ", ".join(filter(None, p.fields[f]))
                    if p.fields[f][1] == "company line" else p.fields[f][0]
                    for f in brief.wanted_fields if f in p.fields
                },
            )
            for p in results.people
        ],
    )


# --- Export ---------------------------------------------------------------

@router.get("/briefs/{brief_id}/export.csv")
def export_brief(
    brief_id: uuid.UUID,
    db: Session = Depends(get_db),
    status: str = "accepted",
) -> StreamingResponse:
    """Export a brief's results as CSV: one row per prospect, only the brief's
    wanted fields, each paired with a provenance label (verified/found/guessed).

    The rows are the brief's results as :func:`brief_results` decides them, so
    the file holds exactly the people the screen shows. Blank values are kept on
    purpose — a blank with no label is an honest "not found". ``status`` takes
    prospect statuses, or ``all``.
    """
    brief = _get_or_404(db, brief_id)
    results = brief_results(db, brief)

    columns = ["company", "domain", "full_name", "title"]
    for name in brief.wanted_fields or []:
        columns += [name, f"{name}_source"]

    if status.strip() == "all":
        statuses = {s.value for s in ProspectStatus}
    else:
        statuses = {s.strip() for s in status.split(",") if s.strip()}
        unknown = statuses - {s.value for s in ProspectStatus}
        if unknown or not statuses:
            raise HTTPException(422, f"unknown status {sorted(unknown)}")

    # A brief is bounded by its company_limit, so the whole export fits in
    # memory and is built while the request session is still open.
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    for row in results.people:
        if str(row.prospect.status) not in statuses:
            continue
        cells = [
            row.organization.canonical_name, row.organization.primary_domain or "",
            row.prospect.full_name, row.prospect.title or "",
        ]
        for name in brief.wanted_fields or []:
            cells += row.fields.get(name, ("", ""))
        writer.writerow([_csv_safe(v) for v in cells])

    filename = f"brief-{brief_id}.csv"
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
