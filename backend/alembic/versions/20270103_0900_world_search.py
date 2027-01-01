"""world search: settings and the searches done

Revision ID: c3d8a1f6b2e4
Revises: 9b1e5f27a8c3
Create Date: 2027-01-03 09:00:00.000000+00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = 'c3d8a1f6b2e4'
down_revision: Union[str, None] = '9b1e5f27a8c3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('world_search',
    sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('enabled', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('per_day', sa.Integer(), server_default='22', nullable=False),
    sa.Column('industries_off', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('countries_off', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('last_run_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_world_search'))
    )
    op.create_table('world_cells',
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('industry', sa.String(length=64), nullable=False),
    sa.Column('country_code', sa.String(length=2), nullable=False),
    sa.Column('city', sa.String(length=128), server_default='', nullable=False),
    sa.Column('query', sa.String(length=512), nullable=False),
    sa.Column('searched_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('websites_seen', sa.Integer(), server_default='0', nullable=False),
    sa.Column('domains', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_world_cells')),
    sa.UniqueConstraint('industry', 'country_code', 'city', name=op.f('uq_world_cells_industry_country_code_city'))
    )


def downgrade() -> None:
    op.drop_table('world_cells')
    op.drop_table('world_search')
