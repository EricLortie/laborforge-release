"""add_skill_execution_id_to_unified_cost_records

Revision ID: b5c6d7e8f9a0
Revises: 24af1dc48838
Create Date: 2026-02-07 15:30:00.000000

Adds skill_execution_id column to unified_cost_records table
for tracking costs associated with skill executions.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b5c6d7e8f9a0'
down_revision: Union[str, Sequence[str], None] = '24af1dc48838'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add skill_execution_id column to unified_cost_records."""
    # Check if column already exists (handles fresh installs where the original
    # migration was updated to include this column)
    connection = op.get_bind()
    result = connection.execute(sa.text(
        """
        SELECT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_name = 'unified_cost_records'
            AND column_name = 'skill_execution_id'
        )
        """
    ))
    column_exists = result.scalar()

    if not column_exists:
        # Add the column
        op.add_column(
            'unified_cost_records',
            sa.Column('skill_execution_id', sa.Integer(), nullable=True)
        )

        # Add foreign key constraint
        op.create_foreign_key(
            'fk_ucr_skill_execution_id',
            'unified_cost_records',
            'skill_executions',
            ['skill_execution_id'],
            ['id'],
            ondelete='SET NULL'
        )

        # Add index for efficient lookups
        op.create_index(
            'ix_unified_cost_records_skill_execution_id',
            'unified_cost_records',
            ['skill_execution_id'],
            unique=False
        )


def downgrade() -> None:
    """Remove skill_execution_id column from unified_cost_records."""
    # Check if column exists before trying to drop
    connection = op.get_bind()
    result = connection.execute(sa.text(
        """
        SELECT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_name = 'unified_cost_records'
            AND column_name = 'skill_execution_id'
        )
        """
    ))
    column_exists = result.scalar()

    if column_exists:
        op.drop_index('ix_unified_cost_records_skill_execution_id', table_name='unified_cost_records')
        op.drop_constraint('fk_ucr_skill_execution_id', 'unified_cost_records', type_='foreignkey')
        op.drop_column('unified_cost_records', 'skill_execution_id')
