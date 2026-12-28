"""Brief endpoints: the operator's control surface for v2 searches.

CRUD over :class:`app.models.brief.Brief`, plus a read of its runs. Every
flexible field is validated through :mod:`app.core.brief`, so a Brief that the
API accepts is one the pipeline can run. Execution itself (``POST .../run``)
is intentionally not wired here: it arrives in Phase 2, and returning 501 now
lets the UI show the button without pretending a run happened.

All routes require the operator token, like the rest of the API.
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require_token
from app.api.system import _csv_safe
from app.core.brief import BriefValidationError, validate_brief_config
from app.core.labels import email_label, label_present
from app.db import get_db
from app.jobq import enqueue
from app.models.brief import Brief, BriefRun, BriefRunStatus, BriefStatus
from app.models.evidence import Evidence, Source
from app.models.organization import Organization
from app.models.person import Person
from app.models.prospect import Prospect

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
    for key in ("name", "icp_profile_key", "size_is_hard_gate", "notes"):
        if key in data:
            setattr(brief, key, data[key])

    db.commit()
    db.refresh(brief)
    return BriefOut.of(brief)


@router.delete("/briefs/{brief_id}")
def delete_brief(brief_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    brief = _get_or_404(db, brief_id)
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
    brief = _get_or_404(db, brief_id)

    run = BriefRun(brief_id=brief.id, status=BriefRunStatus.RUNNING.value)
    db.add(run)
    db.flush()

    enqueue(
        db,
        "brief.run",
        {"brief_run_id": str(run.id), "brief_id": str(brief.id)},
        priority=70.0,
        dedup_key=f"brief.run:{run.id}",
    )
    db.commit()
    db.refresh(run)

    return BriefRunOut.model_validate(run)


# --- Export ---------------------------------------------------------------

#: How each wanted field is pulled from a prospect/person/org and labelled.
#: Keyed by the WantedField string value. Each entry is (header, getter) where
#: getter(prospect, person, org) -> (value, provenance_label).
def _field_extractors():
    return {
        "company_email": lambda p, _pe, _o: (p.company_email or "", label_present(p.company_email)),
        "phone": lambda p, _pe, _o: (p.phone or "", label_present(p.phone)),
        "linkedin_url": lambda _p, pe, _o: (
            (pe.linkedin_url if pe else "") or "",
            label_present(pe.linkedin_url if pe else None),
        ),
        "socials": lambda p, _pe, _o: (p.professional_url or "", label_present(p.professional_url)),
        "person_email": lambda p, _pe, _o: (
            p.email_address or "",
            email_label(p.email_address, p.email_status, p.email_acquisition),
        ),
        "address": lambda _p, _pe, o: (
            ((o.headquarters_address if o else "") or "").replace("\n", " "),
            label_present(o.headquarters_address if o else None),
        ),
        "booking_url": lambda p, _pe, _o: (p.booking_url or "", label_present(p.booking_url)),
    }


@router.get("/briefs/{brief_id}/export.csv")
def export_brief(
    brief_id: uuid.UUID,
    db: Session = Depends(get_db),
    status: str = "accepted",
) -> StreamingResponse:
    """Export a brief's results as CSV: one row per prospect, only the brief's
    wanted fields, each paired with a provenance label (verified/found/guessed).

    Companies are those the brief's own discovery source touched (joined through
    evidence), so the export reflects exactly what this brief produced. Blank
    values are kept on purpose — a blank with no label is an honest "not found",
    which is more useful than omitting the row.
    """
    brief = _get_or_404(db, brief_id)
    extractors = _field_extractors()
    wanted = [f for f in (brief.wanted_fields or []) if f in extractors]

    # Columns: identity, then each wanted field followed by its label column.
    columns = ["company", "domain", "full_name", "title"]
    for field in wanted:
        columns.append(field)
        columns.append(f"{field}_source")

    statuses = [s.strip() for s in status.split(",") if s.strip()]

    source = db.scalar(select(Source).where(Source.key == f"brief:{brief_id}"))
    org_ids: list[uuid.UUID] = []
    if source is not None:
        org_ids = list(
            db.execute(
                select(Evidence.organization_id)
                .where(Evidence.source_id == source.id, Evidence.organization_id.isnot(None))
                .distinct()
            ).scalars()
        )

    prospects: list[Prospect] = []
    if org_ids:
        query = select(Prospect).where(Prospect.organization_id.in_(org_ids))
        if statuses:
            query = query.where(Prospect.status.in_(statuses))
        prospects = list(
            db.execute(query.order_by(Prospect.confidence.desc(), Prospect.full_name)).scalars()
        )

    # A brief is bounded by its company_limit, so the whole export fits in
    # memory. Build it fully while the request session is still open — a
    # generator would run after the session closed (see system.py's export).
    org_cache: dict[uuid.UUID, Organization | None] = {}
    person_cache: dict[uuid.UUID, Person | None] = {}

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    for prospect in prospects:
        if prospect.organization_id not in org_cache:
            org_cache[prospect.organization_id] = db.get(Organization, prospect.organization_id)
        org = org_cache[prospect.organization_id]
        if prospect.person_id not in person_cache:
            person_cache[prospect.person_id] = db.get(Person, prospect.person_id)
        person = person_cache[prospect.person_id]

        row = [
            prospect.company_name,
            prospect.domain or "",
            prospect.full_name,
            prospect.title or "",
        ]
        for field in wanted:
            value, label = extractors[field](prospect, person, org)
            row.append(value)
            row.append(label)
        writer.writerow([_csv_safe(v) for v in row])

    filename = f"brief-{brief_id}.csv"
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
