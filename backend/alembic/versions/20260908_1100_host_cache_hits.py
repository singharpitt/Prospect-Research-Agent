"""host_health.total_cache_hits

Counts requests avoided by serving a recently stored copy, so that request
amplification stays continuously measurable rather than being fixed once.

Revision ID: c4a1f7d9b210
Revises: ef699a6f02d7
Create Date: 2026-09-08 11:00:00.000000+00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c4a1f7d9b210'
down_revision: Union[str, None] = 'ef699a6f02d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "host_health",
        sa.Column(
            "total_cache_hits",
            sa.BigInteger(),
            nullable=False,
            server_default="0",
        ),
    )


def downgrade() -> None:
    op.drop_column("host_health", "total_cache_hits")
