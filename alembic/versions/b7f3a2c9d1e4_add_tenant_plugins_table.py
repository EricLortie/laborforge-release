"""add tenant_plugins table

Revision ID: b7f3a2c9d1e4
Revises: e23080a81385
Create Date: 2026-07-04

Phase 1 of the tenant plugin system (docs/plans/TENANT_PLUGIN_SYSTEM.md): the
``tenant_plugins`` table backing the ``TenantPlugin`` ORM entity. Ingestion +
audit + versioning only — no execution. Columns mirror PluginPackageManifest.

NOTE: hand-authored against head e23080a81385 because the dev container runs the
main checkout, not this worktree, so `alembic revision --autogenerate` cannot see
the model from here. It was written to match the ORM model column-for-column; run
`alembic revision --autogenerate` in the container after checkout to confirm it
produces an empty diff (regenerate if the container reports drift).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "b7f3a2c9d1e4"
down_revision: Union[str, Sequence[str], None] = "e23080a81385"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "tenant_plugins",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        # Identity
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("canonical_id", sa.String(length=512), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        # Multi-tenancy
        sa.Column("ecosystem_id", sa.Integer(), nullable=True),
        sa.Column("target_ecosystem", sa.String(length=100), nullable=True),
        sa.Column("is_platform_agent", sa.Boolean(), nullable=False, server_default=sa.false()),
        # Auditable contract
        sa.Column("runtime", sa.String(length=50), nullable=False, server_default="python3.11"),
        sa.Column("entry_points", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("requested_capabilities", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("egress_allowlist", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("limits", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("source_files", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("source_checksum", sa.String(length=64), nullable=True),
        # Audit / approval
        sa.Column("risk_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("approval_state", sa.String(length=20), nullable=False, server_default="pending"),
        # Lifecycle / degradation
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("disabled_by", sa.String(length=50), nullable=True),
        sa.Column("disabled_reason", sa.Text(), nullable=True),
        # Versioning
        sa.Column("version", sa.String(length=20), nullable=False, server_default="1.0.0"),
        # Store / discovery
        sa.Column("visibility", sa.String(length=20), nullable=False, server_default="ecosystem"),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("published_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("listed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("tags", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        # Audit trail / runtime bookkeeping
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.TIMESTAMP(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_executed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("execution_count", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["ecosystem_id"], ["ecosystems.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ecosystem_id", "slug", name="uq_tenant_plugin_ecosystem_slug"),
    )
    op.create_index("ix_tenant_plugins_slug", "tenant_plugins", ["slug"], unique=False)
    op.create_index("ix_tenant_plugins_canonical_id", "tenant_plugins", ["canonical_id"], unique=False)
    op.create_index("ix_tenant_plugins_ecosystem_id", "tenant_plugins", ["ecosystem_id"], unique=False)
    op.create_index("ix_tenant_plugin_approval_state", "tenant_plugins", ["approval_state"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_tenant_plugin_approval_state", table_name="tenant_plugins")
    op.drop_index("ix_tenant_plugins_ecosystem_id", table_name="tenant_plugins")
    op.drop_index("ix_tenant_plugins_canonical_id", table_name="tenant_plugins")
    op.drop_index("ix_tenant_plugins_slug", table_name="tenant_plugins")
    op.drop_table("tenant_plugins")
