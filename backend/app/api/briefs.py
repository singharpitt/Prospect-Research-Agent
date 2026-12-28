"""Brief endpoints: the operator's control surface for v2 searches.

CRUD over :class:`app.models.brief.Brief`, plus a read of its runs. Every
flexible field is validated through :mod:`app.core.brief`, so a Brief that the
API accepts is one the pipeline can run. Execution itself (``POST .../run``)
is intentionally not wired here: it arrives in Phase 2, and returning 501 now
lets the UI show the button without pretending a run happened.

All routes require the operator token, like the rest of the API.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require_token
from app.core.brief import BriefValidationError, validate_brief_config
from app.db import get_db
from app.jobq import enqueue
from app.models.brief import Brief, BriefRun, BriefRunStatus, BriefStatus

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
