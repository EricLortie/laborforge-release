"""add skills.backend column (plugin-backed skills)

Revision ID: c8e1a4d70b2f
Revises: b7f3a2c9d1e4
Create Date: 2026-07-04

Phase 3 of the tenant plugin system (docs/plans/TENANT_PLUGIN_SYSTEM.md §3): a
nullable ``backend`` column on ``skills``. When set (format
``plugin:<slug>.<entry_point>``) the skill computes via a tenant plugin instead
of prompting an LLM. Nullable, so existing skills are unaffected.

Hand-authored against head b7f3a2c9d1e4 (the dev container runs the main
checkout, not this worktree). Run `alembic revision --autogenerate` in the
container to confirm an empty diff.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c8e1a4d70b2f"
down_revision: Union[str, Sequence[str], None] = "b7f3a2c9d1e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("skills", sa.Column("backend", sa.String(length=200), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("skills", "backend")
