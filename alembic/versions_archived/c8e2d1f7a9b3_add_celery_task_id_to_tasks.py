"""add_celery_task_id_to_tasks

Revision ID: c8e2d1f7a9b3
Revises: f4ea06df68b0
Create Date: 2025-11-12 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = 'c8e2d1f7a9b3'
down_revision: Union[str, Sequence[str], None] = 'f4ea06df68b0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add celery_task_id field to tasks table for distributed task tracking."""
    bind = op.get_bind()
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())
    if "tasks" not in tables:
        return

    cols = {c["name"] for c in inspector.get_columns("tasks")}
    if "celery_task_id" not in cols:
        op.add_column('tasks', sa.Column('celery_task_id', sa.String(), nullable=True))

    existing_indexes = {ix.get("name") for ix in inspector.get_indexes("tasks")}
    if "ix_tasks_celery_task_id" not in existing_indexes:
        op.create_index(
            'ix_tasks_celery_task_id',
            'tasks',
            ['celery_task_id'],
            unique=False
        )


def downgrade() -> None:
    """Remove celery_task_id field from tasks table."""
    # Drop index
    op.drop_index('ix_tasks_celery_task_id', table_name='tasks')
    
    # Drop column
    op.drop_column('tasks', 'celery_task_id')

