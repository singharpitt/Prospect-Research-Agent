"""deals, template country, and the template an email came from

Revision ID: 7a4c9e13d6b2
Revises: 5e8d2b71c4a9
Create Date: 2027-01-02 09:00:00.000000+00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '7a4c9e13d6b2'
down_revision: Union[str, None] = '5e8d2b71c4a9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('deals',
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('organization_id', sa.UUID(), nullable=False),
    sa.Column('stage', sa.String(length=32), nullable=False),
    sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_deals_organization_id_organizations'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_deals')),
    sa.UniqueConstraint('organization_id', name=op.f('uq_deals_organization_id'))
    )
    op.add_column('email_templates', sa.Column('country_code', sa.String(length=2), nullable=True))
    op.add_column('contact_events', sa.Column('template_name', sa.String(length=128), nullable=True))


def downgrade() -> None:
    op.drop_column('contact_events', 'template_name')
    op.drop_column('email_templates', 'country_code')
    op.drop_table('deals')
