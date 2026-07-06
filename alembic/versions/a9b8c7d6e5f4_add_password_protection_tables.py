"""add_password_protection_tables

Revision ID: a9b8c7d6e5f4
Revises: 14aeebef756a
Create Date: 2026-02-14 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a9b8c7d6e5f4'
down_revision: Union[str, Sequence[str], None] = '14aeebef756a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Create site_password_protection table
    op.create_table(
        'site_password_protection',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('password_hash', sa.String(length=255), nullable=True),
        sa.Column('protection_mode', sa.String(length=20), nullable=False, server_default='view_only'),
        sa.Column('bypass_authenticated', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('bypass_superuser', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('allowed_paths', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='[]'),
        sa.Column('message', sa.Text(), nullable=True),
        sa.Column('expected_launch_date', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('unlock_duration_hours', sa.Integer(), nullable=False, server_default='24'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_site_password_protection_enabled', 'site_password_protection', ['enabled'], unique=False)

    # Create password_unlock_sessions table
    op.create_table(
        'password_unlock_sessions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('scope', sa.String(length=20), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('ip_address', sa.String(length=45), nullable=True),
        sa.Column('user_agent', sa.Text(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('idx_password_unlock_sessions_token_hash', 'password_unlock_sessions', ['token_hash'], unique=True)
    op.create_index('idx_password_unlock_sessions_scope', 'password_unlock_sessions', ['scope'], unique=False)
    op.create_index('idx_password_unlock_sessions_ecosystem_id', 'password_unlock_sessions', ['ecosystem_id'], unique=False)
    op.create_index('idx_password_unlock_sessions_expires_at', 'password_unlock_sessions', ['expires_at'], unique=False)
    op.create_index('idx_password_unlock_sessions_is_active', 'password_unlock_sessions', ['is_active'], unique=False)

    # Add password_protection_hash column to ecosystems table
    op.add_column('ecosystems', sa.Column('password_protection_hash', sa.String(length=255), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    # Remove password_protection_hash column from ecosystems
    op.drop_column('ecosystems', 'password_protection_hash')

    # Drop password_unlock_sessions table
    op.drop_index('idx_password_unlock_sessions_is_active', table_name='password_unlock_sessions')
    op.drop_index('idx_password_unlock_sessions_expires_at', table_name='password_unlock_sessions')
    op.drop_index('idx_password_unlock_sessions_ecosystem_id', table_name='password_unlock_sessions')
    op.drop_index('idx_password_unlock_sessions_scope', table_name='password_unlock_sessions')
    op.drop_index('idx_password_unlock_sessions_token_hash', table_name='password_unlock_sessions')
    op.drop_table('password_unlock_sessions')

    # Drop site_password_protection table
    op.drop_index('idx_site_password_protection_enabled', table_name='site_password_protection')
    op.drop_table('site_password_protection')
