"""add contact identity & trust layer (contacts / contact_channels / contact_verifications)

Revision ID: contactidentity01
Revises: donatedkeypool01
Create Date: 2026-06-20

Three new tables for the external contact identity & trust layer
(docs/architecture/EXTERNAL_CONTACT_IDENTITY_AND_TRUST.md). Plain CREATE TABLEs
(no pgvector / generated columns) plus tenant-isolation RLS policies — the RLS
SQL is hand-authored because autogenerate cannot emit policies.

``down_revision`` is pinned to the head at authoring time. This file was written
from a git worktree: **if another migration lands on main before this merges,
re-point ``down_revision`` to the new head (``alembic heads``) or add a merge
migration.** RLS GUC (app.ecosystem_id) is set globally per-transaction by
modules/database_rls.py, so the API (laborforge_app) is covered and workers use
the BYPASSRLS admin role.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "contactidentity01"
down_revision: Union[str, Sequence[str], None] = "donatedkeypool01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ("contacts", "contact_channels", "contact_verifications")


def upgrade() -> None:
    op.create_table(
        "contacts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ecosystem_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=16), server_default="person", nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=True),
        sa.Column("locale", sa.String(length=16), nullable=True),
        sa.Column("timezone", sa.String(length=64), nullable=True),
        sa.Column("trust_tier", sa.Integer(), server_default="0", nullable=False),
        sa.Column("contact_metadata", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["ecosystem_id"], ["ecosystems.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_contact_ecosystem", "contacts", ["ecosystem_id"])
    op.create_index("idx_contact_user", "contacts", ["user_id"])

    op.create_table(
        "contact_channels",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("contact_id", sa.Integer(), nullable=False),
        sa.Column("ecosystem_id", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("address", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("verification_method", sa.String(length=32), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verified_via", sa.String(length=128), nullable=True),
        sa.Column("consent_state", sa.String(length=16), server_default="none", nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consent_source", sa.String(length=64), nullable=True),
        sa.Column("consent_scope", sa.String(length=255), nullable=True),
        sa.Column("allowed_agent_ids", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("allowed_ecosystem_ids", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("capability_scopes", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("rate_limit_hint", sa.Integer(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["ecosystem_id"], ["ecosystems.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ecosystem_id", "channel", "address", name="uq_contact_channel_address"),
    )
    op.create_index("idx_contact_channel_lookup", "contact_channels", ["ecosystem_id", "channel", "address"])
    op.create_index("idx_contact_channel_contact", "contact_channels", ["contact_id"])

    op.create_table(
        "contact_verifications",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("ecosystem_id", sa.Integer(), nullable=False),
        sa.Column("contact_id", sa.Integer(), nullable=False),
        sa.Column("contact_channel_id", sa.Integer(), nullable=True),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("method", sa.String(length=32), nullable=False),
        sa.Column("code_hash", sa.String(length=128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="5", nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["ecosystem_id"], ["ecosystems.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["contact_channel_id"], ["contact_channels.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_contact_verification_contact", "contact_verifications", ["contact_id"])
    op.create_index("idx_contact_verification_ecosystem", "contact_verifications", ["ecosystem_id"])
    op.create_index("idx_contact_verification_codehash", "contact_verifications", ["code_hash"])

    # Tenant-isolation RLS (fail-closed; mirrors the memory-table pattern).
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table}
            USING (ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int)
            WITH CHECK (ecosystem_id = NULLIF(current_setting('app.ecosystem_id', true), '')::int)
            """
        )


def downgrade() -> None:
    for table in _TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_table("contact_verifications")
    op.drop_table("contact_channels")
    op.drop_table("contacts")
