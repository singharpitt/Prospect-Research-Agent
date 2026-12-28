"""ICP profile endpoints: create and tune scoring profiles from the UI.

Each profile's ``definition`` is validated by constructing an
:class:`app.core.icp.ICPProfile` from it, so a malformed profile is refused
with a 400 at write time rather than stored to break the scorer later. Every
write refreshes the in-process profile cache, so the next organization scored
uses the new definition without a restart.

All routes require the operator token.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require_token
from app.core.icp import (
    DEFAULT_PROFILE,
    profile_from_definition,
    refresh_profiles_from_db,
)
from app.db import get_db
from app.models.icp import IcpProfileRow

router = APIRouter(prefix="/api", tags=["icp"], dependencies=[Depends(require_token)])


class IcpProfileIn(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    definition: dict
    is_default: bool = False


class IcpProfilePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    definition: dict | None = None
    is_default: bool | None = None


class IcpProfileOut(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    definition: dict
    is_default: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


def _validate_definition(definition: dict) -> dict:
    """Round-trip through ICPProfile so only a usable profile is stored."""
    try:
        profile = profile_from_definition(definition)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"invalid ICP definition: {exc}") from exc
    return profile.as_dict()


def _clear_other_defaults(db: Session, keep_id: uuid.UUID | None) -> None:
    rows = db.execute(
        select(IcpProfileRow).where(IcpProfileRow.is_default.is_(True))
    ).scalars().all()
    for row in rows:
        if row.id != keep_id:
            row.is_default = False


@router.get("/icp/profiles", response_model=list[IcpProfileOut])
def list_profiles(db: Session = Depends(get_db)) -> list[IcpProfileOut]:
    rows = db.execute(
        select(IcpProfileRow).order_by(IcpProfileRow.name)
    ).scalars().all()
    return [IcpProfileOut.model_validate(r) for r in rows]


@router.get("/icp/profiles/{key}", response_model=IcpProfileOut)
def get_profile_row(key: str, db: Session = Depends(get_db)) -> IcpProfileOut:
    row = db.execute(
        select(IcpProfileRow).where(IcpProfileRow.key == key)
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "icp profile not found")
    return IcpProfileOut.model_validate(row)


@router.post("/icp/profiles", response_model=IcpProfileOut, status_code=201)
def create_profile(body: IcpProfileIn, db: Session = Depends(get_db)) -> IcpProfileOut:
    definition = dict(body.definition)
    definition.setdefault("key", body.key)
    definition.setdefault("name", body.name)
    definition["key"] = body.key
    definition = _validate_definition(definition)

    exists = db.execute(
        select(IcpProfileRow).where(IcpProfileRow.key == body.key)
    ).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(409, f"a profile with key {body.key!r} already exists")

    row = IcpProfileRow(
        key=body.key, name=body.name, definition=definition, is_default=body.is_default
    )
    db.add(row)
    db.flush()
    if body.is_default:
        _clear_other_defaults(db, row.id)
    db.commit()
    db.refresh(row)
    refresh_profiles_from_db(db)
    return IcpProfileOut.model_validate(row)


@router.patch("/icp/profiles/{key}", response_model=IcpProfileOut)
def update_profile(
    key: str, body: IcpProfilePatch, db: Session = Depends(get_db)
) -> IcpProfileOut:
    row = db.execute(
        select(IcpProfileRow).where(IcpProfileRow.key == key)
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "icp profile not found")

    data = body.model_dump(exclude_unset=True)
    if "name" in data:
        row.name = data["name"]
    if "definition" in data:
        definition = dict(data["definition"])
        definition["key"] = row.key
        definition.setdefault("name", row.name)
        row.definition = _validate_definition(definition)
    if data.get("is_default"):
        row.is_default = True
        db.flush()
        _clear_other_defaults(db, row.id)
    elif "is_default" in data and data["is_default"] is False:
        row.is_default = False

    db.commit()
    db.refresh(row)
    refresh_profiles_from_db(db)
    return IcpProfileOut.model_validate(row)


@router.delete("/icp/profiles/{key}")
def delete_profile(key: str, db: Session = Depends(get_db)) -> dict:
    if key == DEFAULT_PROFILE.key:
        # The bundled default is the fallback the code relies on; its row may be
        # edited but not removed, so the UI always has a base profile to show.
        raise HTTPException(409, "the default profile cannot be deleted")
    row = db.execute(
        select(IcpProfileRow).where(IcpProfileRow.key == key)
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(404, "icp profile not found")
    db.delete(row)
    db.commit()
    refresh_profiles_from_db(db)
    return {"deleted": True, "key": key}
