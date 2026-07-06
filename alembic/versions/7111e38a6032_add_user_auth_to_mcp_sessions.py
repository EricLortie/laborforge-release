"""Add user_id and auth_level to mcp_sessions for multi-tenant auth

Revision ID: 7111e38a6032
Revises: c67e7ba19c83
Create Date: 2026-02-08 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7111e38a6032'
down_revision: Union[str, Sequence[str], None] = 'c67e7ba19c83'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add user_id and auth_level columns to mcp_sessions."""
    # Add user_id column with FK to users table
    op.add_column(
        'mcp_sessions',
        sa.Column('user_id', sa.Integer(), nullable=True)
    )
    op.create_foreign_key(
        'fk_mcp_sessions_user_id',
        'mcp_sessions',
        'users',
        ['user_id'],
        ['id'],
        ondelete='SET NULL'
    )
    op.create_index(
        'ix_mcp_sessions_user_id',
        'mcp_sessions',
        ['user_id'],
        unique=False
    )

    # Add auth_level column
    op.add_column(
        'mcp_sessions',
        sa.Column(
            'auth_level',
            sa.String(20),
            nullable=False,
            server_default='anonymous'
        )
    )


def downgrade() -> None:
    """Remove user_id and auth_level columns from mcp_sessions."""
    op.drop_index('ix_mcp_sessions_user_id', table_name='mcp_sessions')
    op.drop_constraint('fk_mcp_sessions_user_id', 'mcp_sessions', type_='foreignkey')
    op.drop_column('mcp_sessions', 'user_id')
    op.drop_column('mcp_sessions', 'auth_level')
