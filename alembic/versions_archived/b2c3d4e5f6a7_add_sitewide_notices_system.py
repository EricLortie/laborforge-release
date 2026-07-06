"""add_sitewide_notices_system

Revision ID: b2c3d4e5f6a7
Revises: 44d4248af5d8
Create Date: 2025-12-05 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


# revision identifiers, used by Alembic.
revision: str = 'b2c3d4e5f6a7'
down_revision: Union[str, Sequence[str], None] = '44d4248af5d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema - add sitewide notices tables."""
    # Create sitewide_notices table
    op.create_table('sitewide_notices',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('severity', sa.String(length=20), nullable=False, server_default='info'),
        sa.Column('priority', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('is_dismissable', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('action_url', sa.String(length=500), nullable=True),
        sa.Column('action_label', sa.String(length=100), nullable=True),
        sa.Column('action_buttons', JSONB(), nullable=False, server_default='[]'),
        sa.Column('notice_type', sa.String(length=50), nullable=False, server_default='announcement'),
        sa.Column('notice_metadata', JSONB(), nullable=False, server_default='{}'),
        sa.Column('starts_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_by_user_id', sa.Integer(), nullable=True),
        sa.Column('created_by_agent_id', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['created_by_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_sitewide_notices_active', 'sitewide_notices', ['is_active', 'ecosystem_id'], unique=False)
    op.create_index('idx_sitewide_notices_priority', 'sitewide_notices', ['priority', 'created_at'], unique=False)
    op.create_index(op.f('ix_sitewide_notices_ecosystem_id'), 'sitewide_notices', ['ecosystem_id'], unique=False)
    
    # Create user_notice_dismissals table
    op.create_table('user_notice_dismissals',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('notice_id', sa.Integer(), nullable=False),
        sa.Column('dismissed_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['notice_id'], ['sitewide_notices.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'notice_id', name='uq_user_notice_dismissal')
    )
    op.create_index('idx_user_dismissals', 'user_notice_dismissals', ['user_id', 'notice_id'], unique=False)
    op.create_index(op.f('ix_user_notice_dismissals_user_id'), 'user_notice_dismissals', ['user_id'], unique=False)
    op.create_index(op.f('ix_user_notice_dismissals_notice_id'), 'user_notice_dismissals', ['notice_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema - remove sitewide notices tables."""
    # Drop user_notice_dismissals
    op.drop_index(op.f('ix_user_notice_dismissals_notice_id'), table_name='user_notice_dismissals')
    op.drop_index(op.f('ix_user_notice_dismissals_user_id'), table_name='user_notice_dismissals')
    op.drop_index('idx_user_dismissals', table_name='user_notice_dismissals')
    op.drop_table('user_notice_dismissals')
    
    # Drop sitewide_notices
    op.drop_index(op.f('ix_sitewide_notices_ecosystem_id'), table_name='sitewide_notices')
    op.drop_index('idx_sitewide_notices_priority', table_name='sitewide_notices')
    op.drop_index('idx_sitewide_notices_active', table_name='sitewide_notices')
    op.drop_table('sitewide_notices')
