"""Add error_type and error_details to messages for structured error tracking

Revision ID: a1b2c3d4e5f6
Revises: b0b20cf8e458
Create Date: 2026-02-02

This migration adds structured error tracking fields to the messages table.
Part of Phase 4 (Intelligent Detection) of the self-healing system.

These fields replace heuristic text matching with structured error data:
- error_type: Categorizes the error (rate_limit, auth, transient, budget, tool_error)
- error_details: JSON with structured error info (provider, message, retry_after, etc.)
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a1b2c3d4e5f6'
down_revision = 'b0b20cf8e458'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add error tracking columns to messages table
    op.add_column(
        'messages',
        sa.Column('error_type', sa.String(50), nullable=True)
    )
    op.add_column(
        'messages',
        sa.Column('error_details', sa.JSON(), nullable=True)
    )

    # Add index on error_type for efficient querying of errors
    op.create_index(
        'ix_messages_error_type',
        'messages',
        ['error_type'],
        postgresql_where=sa.text("error_type IS NOT NULL")
    )


def downgrade() -> None:
    op.drop_index('ix_messages_error_type', table_name='messages')
    op.drop_column('messages', 'error_details')
    op.drop_column('messages', 'error_type')
