"""add plugin_executions table (plugin quotas + oversight)

Revision ID: d9c2f1a8b3e5
Revises: c8e1a4d70b2f
Create Date: 2026-07-04

Phase 4 of the tenant plugin system (docs/plans/TENANT_PLUGIN_SYSTEM.md §4): the
``plugin_executions`` log that backs per-ecosystem quotas + oversight tiers.

Hand-authored against head c8e1a4d70b2f (container runs main, not this worktree).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d9c2f1a8b3e5"
down_revision: Union[str, Sequence[str], None] = "c8e1a4d70b2f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "plugin_executions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("plugin_id", sa.Integer(), nullable=True),
        sa.Column("ecosystem_id", sa.Integer(), nullable=True),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("entry_point", sa.String(length=100), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="running"),
        sa.Column("risk_tier", sa.String(length=20), nullable=True),
        sa.Column("executor", sa.String(length=40), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("caller_agent_id", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("completed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["plugin_id"], ["tenant_plugins.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ecosystem_id"], ["ecosystems.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_plugin_executions_plugin_id", "plugin_executions", ["plugin_id"], unique=False)
    op.create_index("ix_plugin_executions_ecosystem_id", "plugin_executions", ["ecosystem_id"], unique=False)
    op.create_index("ix_plugin_executions_started_at", "plugin_executions", ["started_at"], unique=False)
    op.create_index("ix_plugin_exec_eco_started", "plugin_executions", ["ecosystem_id", "started_at"], unique=False)
    op.create_index("ix_plugin_exec_status", "plugin_executions", ["status"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_plugin_exec_status", table_name="plugin_executions")
    op.drop_index("ix_plugin_exec_eco_started", table_name="plugin_executions")
    op.drop_index("ix_plugin_executions_started_at", table_name="plugin_executions")
    op.drop_index("ix_plugin_executions_ecosystem_id", table_name="plugin_executions")
    op.drop_index("ix_plugin_executions_plugin_id", table_name="plugin_executions")
    op.drop_table("plugin_executions")
