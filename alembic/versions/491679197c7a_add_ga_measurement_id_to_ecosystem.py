"""add_ga_measurement_id_to_ecosystem

Revision ID: 491679197c7a
Revises: bb618f4df24d
Create Date: 2026-01-25 18:30:41.221006

"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '491679197c7a'
down_revision: Union[str, Sequence[str], None] = '688daef425f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add ga_measurement_id column to ecosystems table."""
    bind = op.get_bind()
    inspector = inspect(bind)

    # Check if column already exists (idempotent)
    columns = [c["name"] for c in inspector.get_columns("ecosystems")]
    if "ga_measurement_id" not in columns:
        op.add_column('ecosystems', sa.Column('ga_measurement_id', sa.String(length=20), nullable=True))


def downgrade() -> None:
    """Remove ga_measurement_id column from ecosystems table."""
    bind = op.get_bind()
    inspector = inspect(bind)

    # Check if column exists before dropping (idempotent)
    columns = [c["name"] for c in inspector.get_columns("ecosystems")]
    if "ga_measurement_id" in columns:
        op.drop_column('ecosystems', 'ga_measurement_id')
