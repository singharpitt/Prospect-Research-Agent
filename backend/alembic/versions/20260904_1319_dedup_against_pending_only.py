"""dedup against pending only

Revision ID: ef699a6f02d7
Revises: 336121977145
Create Date: 2026-09-04 13:19:44.477349+00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'ef699a6f02d7'
down_revision: Union[str, None] = '336121977145'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Autogenerate does not compare partial-index predicates, so this is written
    # by hand — the same blind spot that once dropped three pg_trgm indexes
    # (D-016). The predicate is the whole change: dedup now suppresses only
    # against a *pending* job, never a running one.
    op.drop_index("uq_jobs_dedup_outstanding", table_name="jobs")
    op.execute(
        "CREATE UNIQUE INDEX uq_jobs_dedup_outstanding ON jobs (dedup_key) "
        "WHERE dedup_key IS NOT NULL AND status = 'pending'"
    )


def downgrade() -> None:
    op.drop_index("uq_jobs_dedup_outstanding", table_name="jobs")
    op.execute(
        "CREATE UNIQUE INDEX uq_jobs_dedup_outstanding ON jobs (dedup_key) "
        "WHERE dedup_key IS NOT NULL AND status IN ('pending','running')"
    )
