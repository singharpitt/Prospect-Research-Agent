"""The world search: its one settings row, and each search it has done."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, Str64, Str128, Str512, TimestampMixin, uuid_pk


class WorldSearch(Base, TimestampMixin):
    """The settings. There is one row, with id 1."""

    __tablename__ = "world_search"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, default=1)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false")
    per_day: Mapped[int] = mapped_column(Integer, nullable=False, default=22, server_default="22")
    industries_off: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    countries_off: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class WorldCell(Base, TimestampMixin):
    """One search done. A cell not searched yet has no row."""

    __tablename__ = "world_cells"
    __table_args__ = (UniqueConstraint("industry", "country_code", "city"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    industry: Mapped[str] = mapped_column(Str64, nullable=False)
    country_code: Mapped[str] = mapped_column(String(2), nullable=False)
    #: Empty for the whole country.
    city: Mapped[str] = mapped_column(Str128, nullable=False, default="", server_default="")
    query: Mapped[str] = mapped_column(Str512, nullable=False)
    searched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now())
    websites_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    #: Websites kept from this search.
    domains: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
