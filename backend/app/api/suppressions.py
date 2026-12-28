"""Do-not-contact (suppression) endpoints.

The suppression table was read by the pipeline but never writable through any
interface. These endpoints close that gap so an operator -- or a person
exercising a GDPR/erasure request -- can add, list and remove a suppression
without hand-writing SQL. Every route requires the operator token, like the
rest of the API: the list names people who asked not to be contacted, which is
exactly the data that must not leak.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_token
from app.core.suppression import (
    VALID_ENTRY_TYPES,
    SuppressionError,
    add_suppression,
    list_suppressions,
    remove_suppression,
)
from app.db import get_db

router = APIRouter(prefix="/api", tags=["suppressions"], dependencies=[Depends(require_token)])


class SuppressionIn(BaseModel):
    entry_type: str = Field(description="one of: email, domain, organization, person")
    value: str = Field(description="the address, domain, organization UUID or person name")
    reason: str | None = Field(default=None, description="why this was suppressed")
    created_by: str | None = Field(default=None, description="who added it")


class SuppressionOut(BaseModel):
    id: uuid.UUID
    entry_type: str
    value_normalized: str
    reason: str | None
    created_by: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


@router.get("/suppressions", response_model=list[SuppressionOut])
def get_suppressions(
    entry_type: str | None = None, db: Session = Depends(get_db)
) -> list[SuppressionOut]:
    try:
        rows = list_suppressions(db, entry_type)
    except SuppressionError as exc:
        raise HTTPException(400, str(exc)) from exc
    return [SuppressionOut.model_validate(row) for row in rows]


@router.post("/suppressions", response_model=SuppressionOut, status_code=201)
def create_suppression(
    body: SuppressionIn, db: Session = Depends(get_db)
) -> SuppressionOut:
    try:
        entry = add_suppression(
            db,
            body.entry_type,
            body.value,
            reason=body.reason,
            created_by=body.created_by,
        )
        db.commit()
    except SuppressionError as exc:
        raise HTTPException(400, str(exc)) from exc
    return SuppressionOut.model_validate(entry)


@router.delete("/suppressions")
def delete_suppression(
    entry_type: str, value: str, db: Session = Depends(get_db)
) -> dict[str, object]:
    try:
        removed = remove_suppression(db, entry_type, value)
        db.commit()
    except SuppressionError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not removed:
        raise HTTPException(404, "no matching suppression")
    return {"removed": True, "entry_type": entry_type}
