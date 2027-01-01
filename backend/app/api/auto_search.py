"""Automatic and world searches: what they look for, on or off, and how they went."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import require_token
from app.config import get_settings
from app.core import company_search, world, world_search
from app.core.auto_search import EVERY, SHARE, enqueue_plan, waiting
from app.db import get_db
from app.models.auto_search import AutoSearch
from app.models.icp import IcpProfileRow

router = APIRouter(prefix="/api", tags=["auto-search"], dependencies=[Depends(require_token)])


def _lines(values: list[str], longest: int) -> list[str]:
    clean = dict.fromkeys(" ".join(v.split()) for v in values)
    return [v[:longest] for v in clean if v]


class AutoSearchIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    country_code: str = Field(pattern="^[A-Z]{2}$")
    places: list[str] = Field(default_factory=list, max_length=100)
    queries: list[str] = Field(min_length=1, max_length=500)
    per_day: int = Field(2, ge=1, le=10)
    shopify_only: bool = False
    enabled: bool = True
    icp_profile_key: str | None = Field(None, max_length=64)

    @field_validator("places")
    @classmethod
    def _places(cls, values: list[str]) -> list[str]:
        return _lines(values, 80)

    @field_validator("queries")
    @classmethod
    def _queries(cls, values: list[str]) -> list[str]:
        lines = _lines(values, 300)
        if not lines:
            raise ValueError("write at least one search")
        return lines


class AutoSearchOut(BaseModel):
    id: uuid.UUID
    name: str
    country_code: str
    places: list[str]
    queries: list[str]
    per_day: int
    shopify_only: bool
    enabled: bool
    icp_profile_key: str | None
    brief_id: uuid.UUID | None
    last_run_at: datetime | None
    last_result: dict | None
    #: Searches not done yet, and when the next ones start.
    left: int
    next_run_at: datetime | None


def _out(plan: AutoSearch) -> AutoSearchOut:
    left = len(waiting(plan))
    return AutoSearchOut(
        **{f: getattr(plan, f) for f in AutoSearchOut.model_fields if f not in ("left", "next_run_at")},
        left=left,
        next_run_at=plan.last_run_at + EVERY if plan.last_run_at and plan.enabled and left else None,
    )


def _get(db: Session, plan_id: uuid.UUID) -> AutoSearch:
    plan = db.get(AutoSearch, plan_id)
    if plan is None:
        raise HTTPException(404, "automatic search not found")
    return plan


def _save(db: Session, plan: AutoSearch, body: AutoSearchIn) -> AutoSearchOut:
    if body.icp_profile_key and db.scalar(
        select(IcpProfileRow.id).where(IcpProfileRow.key == body.icp_profile_key)
    ) is None:
        raise HTTPException(422, "no such scoring profile")
    for key, value in body.model_dump().items():
        setattr(plan, key, value)
    db.add(plan)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "An automatic search with this name exists already.") from exc
    db.refresh(plan)
    return _out(plan)


@router.get("/auto-searches", response_model=list[AutoSearchOut])
def list_auto_searches(db: Session = Depends(get_db)) -> list[AutoSearchOut]:
    return [_out(p) for p in db.scalars(select(AutoSearch).order_by(AutoSearch.created_at))]


@router.post("/auto-searches", response_model=AutoSearchOut, status_code=201)
def create_auto_search(body: AutoSearchIn, db: Session = Depends(get_db)) -> AutoSearchOut:
    return _save(db, AutoSearch(done=[]), body)


@router.put("/auto-searches/{plan_id}", response_model=AutoSearchOut)
def update_auto_search(
    plan_id: uuid.UUID, body: AutoSearchIn, db: Session = Depends(get_db)
) -> AutoSearchOut:
    return _save(db, _get(db, plan_id), body)


@router.delete("/auto-searches/{plan_id}")
def delete_auto_search(plan_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, bool]:
    """Removes the plan. Its brief and companies stay."""
    db.delete(_get(db, plan_id))
    db.commit()
    return {"deleted": True}


@router.post("/auto-searches/{plan_id}/run", status_code=202)
def run_auto_search_now(plan_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, bool]:
    plan = _get(db, plan_id)
    if not waiting(plan):
        raise HTTPException(409, "Every search in this list is done. Add more first.")
    if not enqueue_plan(db, plan, by_hand=True):
        raise HTTPException(409, "This search is running already.")
    db.commit()
    return {"started": True}


# --- the whole world ---------------------------------------------------------


class AreaOut(BaseModel):
    """One industry or country: what was searched and what came of it."""

    key: str
    name: str
    searches: int = 0
    websites: int = 0
    companies: int = 0


class GroupOut(BaseModel):
    name: str
    industries: list[AreaOut]


class WorldOut(BaseModel):
    enabled: bool
    per_day: int
    industries_off: list[str]
    countries_off: list[str]
    used: int
    limit: int
    #: World searches stop here, so that the rest of the month stays for you.
    stops_at: int
    searched: int
    #: Countries and industries that are on and not yet searched once.
    first_pass_left: int
    running: bool
    last_run_at: datetime | None
    last_result: dict | None
    next_run_at: datetime | None
    groups: list[GroupOut]
    countries: list[AreaOut]


class WorldIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    per_day: int = Field(ge=1, le=30)
    industries_off: list[str] = Field(max_length=200)
    countries_off: list[str] = Field(max_length=300)

    @field_validator("industries_off")
    @classmethod
    def _industries(cls, values: list[str]) -> list[str]:
        if set(values) - set(world.INDUSTRY):
            raise ValueError("no such industry")
        return list(dict.fromkeys(values))

    @field_validator("countries_off")
    @classmethod
    def _countries(cls, values: list[str]) -> list[str]:
        if set(values) - set(world.COUNTRY):
            raise ValueError("no such country")
        return list(dict.fromkeys(values))


def _world(db: Session) -> WorldOut:
    row = world_search.settings_row(db)
    industries = {i.key: AreaOut(key=i.key, name=i.name) for i in world.INDUSTRIES}
    countries = {c.code: AreaOut(key=c.code, name=c.name) for c in world.COUNTRIES}
    done = world_search.history(db)
    for cell, reachable in done:
        # A key since taken out of the catalogue has no row to add to.
        for area in (industries.get(cell.industry), countries.get(cell.country_code)):
            if area:
                area.searches += 1
                area.websites += len(cell.domains)
                area.companies += reachable
    first = {(c.industry, c.country_code) for c, _ in done if not c.city}
    limit = get_settings().search_monthly_limit
    return WorldOut(
        enabled=row.enabled, per_day=row.per_day, industries_off=row.industries_off,
        countries_off=row.countries_off, used=company_search.used_this_month(db), limit=limit,
        stops_at=int(limit * SHARE), searched=len(done),
        first_pass_left=sum(
            (i, c) not in first
            for i in industries if i not in row.industries_off
            for c in countries if c not in row.countries_off
        ),
        running=world_search.is_searching(db), last_run_at=row.last_run_at,
        last_result={k: v for k, v in row.last_result.items() if k != "unread"}
        if row.last_result else None,
        next_run_at=row.last_run_at + EVERY if row.enabled and row.last_run_at else None,
        groups=[
            GroupOut(name=group, industries=[
                industries[i.key] for i in world.INDUSTRIES if i.group == group])
            for group in dict.fromkeys(i.group for i in world.INDUSTRIES)
        ],
        countries=sorted(countries.values(), key=lambda c: c.name),
    )


@router.get("/world-search", response_model=WorldOut)
def get_world_search(db: Session = Depends(get_db)) -> WorldOut:
    return _world(db)


@router.put("/world-search", response_model=WorldOut)
def update_world_search(body: WorldIn, db: Session = Depends(get_db)) -> WorldOut:
    row = world_search.settings_row(db)
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    db.add(row)
    db.commit()
    return _world(db)


@router.post("/world-search/run", status_code=202)
def run_world_search_now(db: Session = Depends(get_db)) -> dict[str, bool]:
    if not world_search.enqueue_world(db, by_hand=True):
        raise HTTPException(409, "The world search is running already.")
    db.commit()
    return {"started": True}
