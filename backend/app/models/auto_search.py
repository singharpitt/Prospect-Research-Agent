"""A search the worker repeats by itself."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Str64, Str128, TimestampMixin, uuid_pk


class AutoSearch(Base, TimestampMixin):
    __tablename__ = "auto_searches"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(Str128, nullable=False, unique=True)
    country_code: Mapped[str] = mapped_column(String(2), nullable=False)
    #: A website must name one of these. Empty accepts any place.
    places: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    #: Search texts in order, and those already searched.
    queries: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    done: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=2, server_default="2")
    shopify_only: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false")
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true")
    icp_profile_key: Mapped[str | None] = mapped_column(Str64, nullable=True)
    #: The brief that reads and holds what was found.
    brief_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("briefs.id", ondelete="SET NULL"), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
