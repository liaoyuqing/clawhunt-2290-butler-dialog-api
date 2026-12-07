"""butler memberships

Revision ID: 3f9c1b7a2d41
Revises: 87242c2352ea
Create Date: 2026-12-07 10:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '3f9c1b7a2d41'
down_revision: Union[str, None] = '87242c2352ea'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('butler_memberships',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('site_id', sa.UUID(), nullable=False),
    sa.Column('member_id', sa.UUID(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('created_by', sa.UUID(), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("status IN ('active', 'disabled')", name='ck_butler_memberships_status'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_butler_memberships_member_id', 'butler_memberships', ['member_id'], unique=False)
    op.create_index('ix_butler_memberships_org_id', 'butler_memberships', ['org_id'], unique=False)
    op.create_index('ix_butler_memberships_site_id', 'butler_memberships', ['site_id'], unique=False)
    op.create_index('uq_butler_memberships_active', 'butler_memberships', ['org_id', 'site_id', 'member_id'], unique=True, postgresql_where=sa.text('deleted_at IS NULL'))


def downgrade() -> None:
    op.drop_index('uq_butler_memberships_active', table_name='butler_memberships', postgresql_where=sa.text('deleted_at IS NULL'))
    op.drop_index('ix_butler_memberships_site_id', table_name='butler_memberships')
    op.drop_index('ix_butler_memberships_org_id', table_name='butler_memberships')
    op.drop_index('ix_butler_memberships_member_id', table_name='butler_memberships')
    op.drop_table('butler_memberships')
