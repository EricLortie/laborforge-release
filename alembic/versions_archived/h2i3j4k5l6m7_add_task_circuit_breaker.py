"""Add circuit breaker fields to Task model

Adds fields for tracking consecutive failures and circuit breaker state
to prevent retry storms on persistently failing tasks.

Revision ID: h2i3j4k5l6m7
Revises: g1h2i3j4k5l6
Create Date: 2026-01-21 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'h2i3j4k5l6m7'
down_revision: Union[str, Sequence[str], None] = 'g1h2i3j4k5l6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def column_exists(table_name: str, column_name: str) -> bool:
    """Check if a column exists in a table."""
    conn = op.get_bind()
    result = conn.execute(sa.text("""
        SELECT EXISTS (
            SELECT FROM information_schema.columns
            WHERE table_name = :table_name AND column_name = :column_name
        )
    """), {"table_name": table_name, "column_name": column_name})
    return result.scalar()


def upgrade() -> None:
    # Add circuit breaker tracking columns to tasks table
    if not column_exists('tasks', 'consecutive_failures'):
        op.add_column('tasks',
            sa.Column('consecutive_failures', sa.Integer(), nullable=False, server_default='0')
        )

    if not column_exists('tasks', 'circuit_breaker_status'):
        op.add_column('tasks',
            sa.Column('circuit_breaker_status', sa.String(20), nullable=False, server_default='closed')
        )

    if not column_exists('tasks', 'circuit_opened_at'):
        op.add_column('tasks',
            sa.Column('circuit_opened_at', sa.TIMESTAMP(timezone=True), nullable=True)
        )

    if not column_exists('tasks', 'last_failure_at'):
        op.add_column('tasks',
            sa.Column('last_failure_at', sa.TIMESTAMP(timezone=True), nullable=True)
        )

    if not column_exists('tasks', 'total_failures'):
        op.add_column('tasks',
            sa.Column('total_failures', sa.Integer(), nullable=False, server_default='0')
        )

    # Create index for finding open circuits
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_tasks_circuit_breaker_status
        ON tasks (circuit_breaker_status)
        WHERE circuit_breaker_status != 'closed'
    """)


def downgrade() -> None:
    op.execute('DROP INDEX IF EXISTS ix_tasks_circuit_breaker_status')
    op.drop_column('tasks', 'total_failures')
    op.drop_column('tasks', 'last_failure_at')
    op.drop_column('tasks', 'circuit_opened_at')
    op.drop_column('tasks', 'circuit_breaker_status')
    op.drop_column('tasks', 'consecutive_failures')
