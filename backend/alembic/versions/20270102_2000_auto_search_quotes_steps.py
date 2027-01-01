"""automatic searches, quotes, and templates for WhatsApp, calls and follow-ups

Revision ID: 9b1e5f27a8c3
Revises: 7a4c9e13d6b2
Create Date: 2027-01-02 20:00:00.000000+00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '9b1e5f27a8c3'
down_revision: Union[str, None] = '7a4c9e13d6b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('auto_searches',
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('name', sa.String(length=128), nullable=False),
    sa.Column('country_code', sa.String(length=2), nullable=False),
    sa.Column('places', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('queries', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('done', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('per_day', sa.Integer(), server_default='2', nullable=False),
    sa.Column('shopify_only', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('enabled', sa.Boolean(), server_default='true', nullable=False),
    sa.Column('icp_profile_key', sa.String(length=64), nullable=True),
    sa.Column('brief_id', sa.UUID(), nullable=True),
    sa.Column('last_run_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.ForeignKeyConstraint(['brief_id'], ['briefs.id'], name=op.f('fk_auto_searches_brief_id_briefs'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_auto_searches')),
    sa.UniqueConstraint('name', name=op.f('uq_auto_searches_name'))
    )
    op.add_column('deals', sa.Column('quote', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('email_templates', sa.Column('channel', sa.String(length=32), server_default='email', nullable=False))
    op.add_column('email_templates', sa.Column('step', sa.Integer(), server_default='1', nullable=False))


def downgrade() -> None:
    op.drop_column('email_templates', 'step')
    op.drop_column('email_templates', 'channel')
    op.drop_column('deals', 'quote')
    op.drop_table('auto_searches')
