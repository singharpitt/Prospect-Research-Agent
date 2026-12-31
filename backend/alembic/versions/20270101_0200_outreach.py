"""outreach: contact events, email templates, web searches

Revision ID: 5e8d2b71c4a9
Revises: 3c1f0a9d5e27
Create Date: 2027-01-01 02:00:00.000000+00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '5e8d2b71c4a9'
down_revision: Union[str, None] = '3c1f0a9d5e27'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _base() -> list[sa.Column]:
    return [
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    ]


def upgrade() -> None:
    op.create_table('contact_events',
    *_base(),
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('person_name', sa.String(length=255), nullable=True),
    sa.Column('channel', sa.String(length=32), nullable=False),
    sa.Column('outcome', sa.String(length=32), nullable=False),
    sa.Column('address', sa.String(length=255), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('follow_up_on', sa.Date(), nullable=True),
    sa.Column('subject', sa.String(length=512), nullable=True),
    sa.Column('body', sa.Text(), nullable=True),
    sa.Column('undone_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_contact_events_organization_id_organizations'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_contact_events'))
    )
    op.create_index(op.f('ix_contact_events_organization_id'), 'contact_events', ['organization_id'])
    op.create_index('ix_contact_events_latest', 'contact_events', ['organization_id', 'channel', 'created_at'])

    op.create_table('email_templates',
    *_base(),
    sa.Column('name', sa.String(length=128), nullable=False),
    sa.Column('subject', sa.String(length=512), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('signature', sa.Text(), server_default='', nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_email_templates')),
    sa.UniqueConstraint('name', name=op.f('uq_email_templates_name'))
    )

    op.create_table('web_searches',
    *_base(),
    sa.Column('provider', sa.String(length=32), nullable=False),
    sa.Column('query_key', sa.String(length=512), nullable=False),
    sa.Column('results', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('credits', sa.Integer(), server_default='1', nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_web_searches'))
    )
    op.create_index(op.f('ix_web_searches_query_key'), 'web_searches', ['query_key'])


def downgrade() -> None:
    op.drop_table('web_searches')
    op.drop_table('email_templates')
    op.drop_table('contact_events')
