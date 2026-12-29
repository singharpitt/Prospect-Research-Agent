"""person reviews

Revision ID: 3c1f0a9d5e27
Revises: 7b5a910bd3c6
Create Date: 2026-12-29 12:00:00.000000+00:00
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '3c1f0a9d5e27'
down_revision: Union[str, None] = '7b5a910bd3c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('person_reviews',
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('person_id', sa.UUID(), nullable=False),
    sa.Column('decision', sa.Enum('keep', 'research', 'not_fit', name='reviewdecision', native_enum=False, length=32), nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('closed_reason', sa.String(length=32), nullable=True),
    sa.Column('replaced_id', sa.UUID(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['person_id'], ['people.id'], name=op.f('fk_person_reviews_person_id_people'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['replaced_id'], ['person_reviews.id'], name=op.f('fk_person_reviews_replaced_id_person_reviews'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_person_reviews'))
    )
    op.create_index(op.f('ix_person_reviews_person_id'), 'person_reviews', ['person_id'], unique=False)
    op.create_index('uq_person_reviews_open', 'person_reviews', ['person_id'], unique=True, postgresql_where=sa.text('closed_at IS NULL'))


def downgrade() -> None:
    op.drop_index('uq_person_reviews_open', table_name='person_reviews', postgresql_where=sa.text('closed_at IS NULL'))
    op.drop_index(op.f('ix_person_reviews_person_id'), table_name='person_reviews')
    op.drop_table('person_reviews')
