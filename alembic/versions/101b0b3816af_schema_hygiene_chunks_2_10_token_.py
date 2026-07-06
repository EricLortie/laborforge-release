"""schema hygiene chunks 2-5 + provider_config NOT NULL: token hashing + is_active rename + provider_config tightening

Revision ID: 101b0b3816af
Revises: d04ab1e0f5e3
Create Date: 2026-05-09 19:02:25.648664

Hand-edited from the autogen output.

Autogen produced an add+keep pattern for renamed columns (would have left
``enabled`` as a dead column alongside the new ``is_active``). This file
uses ``ALTER COLUMN ... RENAME COLUMN`` instead, which preserves data and
doesn't leave behind dead bytes.

Token plaintext columns are dropped and hash columns added in their
place. The four affected tables are empty in the dev environment this
runs against; the migration is written to tolerate that, and a fresh
``lf reset`` will reseed via the new helpers
(``modules.security.token_security``).

CHECK constraints from chunks 3, 6, 7, 8, 9 are intentionally NOT
included here — they're additive and can land in a follow-up migration
once the seed proves the rest of the chunk work is healthy.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '101b0b3816af'
down_revision: Union[str, Sequence[str], None] = 'd04ab1e0f5e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# ---------------------------------------------------------------------------
# Column rename map for chunk-5 (`enabled` / `is_enabled` → `is_active`).
#
# 22 columns across 22 tables. Each entry is
# (table_name, old_column_name, existing_nullable). We use
# ``ALTER TABLE ... RENAME COLUMN`` (via ``op.alter_column(..., new_column_name=...)``)
# rather than add+drop so existing rows survive and we don't have to
# wrestle with NOT NULL adds on populated tables.
# ---------------------------------------------------------------------------
_IS_ACTIVE_RENAMES: list[tuple[str, str, bool]] = [
    # (table, old name, existing_nullable)
    ("agent_external_accounts", "enabled", False),
    ("agent_mcp_permissions", "enabled", False),
    ("agent_tool_configs", "is_enabled", False),
    ("agents", "enabled", True),
    ("comms_provider_instances", "enabled", False),
    ("donation_configs", "is_enabled", False),
    ("donation_tiers", "is_enabled", False),
    ("ecosystem_budgets", "enabled", False),
    ("ecosystem_task_configs", "enabled", False),
    ("external_agent_access", "enabled", True),
    ("link_platforms", "enabled", False),
    ("mcp_discovered_prompts", "enabled", False),
    ("mcp_discovered_resources", "enabled", False),
    ("mcp_discovered_tools", "enabled", False),
    ("mcp_server_instances", "enabled", False),
    ("mcp_server_oauth_connections", "enabled", False),
    ("osprey_integration_config", "enabled", False),
    ("payment_providers", "is_enabled", False),
    ("resource_trigger_rules", "enabled", False),
    ("site_password_protection", "enabled", False),
    ("skill_registries", "is_enabled", False),
    ("terminal_policies", "enabled", True),
]


def upgrade() -> None:
    """Upgrade schema."""

    # ─────────────────────────────────────────────────────────────────────
    # Chunk 5: rename ``enabled`` / ``is_enabled`` → ``is_active`` (×22)
    # ─────────────────────────────────────────────────────────────────────
    for table, old_name, existing_nullable in _IS_ACTIVE_RENAMES:
        op.alter_column(
            table,
            old_name,
            new_column_name="is_active",
            existing_type=sa.Boolean(),
            existing_nullable=existing_nullable,
        )

    # ─────────────────────────────────────────────────────────────────────
    # Chunk 5 follow-up: index column-references move from the old
    # column name to ``is_active``. ``ALTER COLUMN ... RENAME COLUMN``
    # automatically rewrites indexes Postgres knows about, so most of
    # these are no-ops. The ones autogen flagged are listed here for
    # completeness; they're idempotent against an already-renamed index.
    # ─────────────────────────────────────────────────────────────────────
    # (Postgres auto-updates index column refs on rename — nothing to do.)

    # ─────────────────────────────────────────────────────────────────────
    # Chunk 2: token hashing. Drop the four plaintext columns and add
    # the matching ``*_hash`` columns. All four target tables are empty
    # in dev; on a populated DB they'd need a backfill step here, but
    # per the reset-and-test plan we accept the empty state.
    # ─────────────────────────────────────────────────────────────────────

    # User.api_key (plaintext) → User.api_key_hash
    op.drop_column("users", "api_key")
    op.add_column(
        "users",
        sa.Column("api_key_hash", sa.String(length=255), nullable=True),
    )
    op.create_index(
        op.f("ix_users_api_key_hash"),
        "users",
        ["api_key_hash"],
        unique=True,
    )

    # Conversation.share_link_token → share_link_token_hash
    op.drop_column("conversations", "share_link_token")
    op.add_column(
        "conversations",
        sa.Column("share_link_token_hash", sa.String(length=255), nullable=True),
    )
    op.create_index(
        op.f("ix_conversations_share_link_token_hash"),
        "conversations",
        ["share_link_token_hash"],
        unique=True,
    )

    # PendingInvite.token (NOT NULL) → token_hash (NOT NULL)
    # Table is empty; safe to drop & re-add as NOT NULL with no
    # server_default. Index name preserved.
    op.drop_index("ix_pending_invites_token", table_name="pending_invites")
    op.drop_column("pending_invites", "token")
    op.add_column(
        "pending_invites",
        sa.Column("token_hash", sa.String(length=255), nullable=False),
    )
    op.create_index(
        op.f("ix_pending_invites_token_hash"),
        "pending_invites",
        ["token_hash"],
        unique=True,
    )

    # PendingAgentInvite.registration_token (unique, NOT NULL) →
    # registration_token_hash (unique, NOT NULL).
    op.drop_index(
        "idx_pending_agent_invite_token",
        table_name="pending_agent_invites",
    )
    op.drop_column("pending_agent_invites", "registration_token")
    op.add_column(
        "pending_agent_invites",
        sa.Column(
            "registration_token_hash",
            sa.String(length=255),
            nullable=False,
        ),
    )
    op.create_index(
        "idx_pending_agent_invite_token",
        "pending_agent_invites",
        ["registration_token_hash"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_pending_agent_invites_registration_token_hash",
        "pending_agent_invites",
        ["registration_token_hash"],
    )

    # ─────────────────────────────────────────────────────────────────────
    # Chunk 4: tighten provider_config to NOT NULL with empty-dict
    # server-side default. The two tables previously allowed NULL; the
    # new shape (``Column(JSONB, nullable=False, default=dict)``) gets
    # backed by a Postgres-side default so existing rows with NULL
    # backfill cleanly.
    # ─────────────────────────────────────────────────────────────────────
    op.execute(
        "UPDATE ecosystem_secrets_config SET provider_config = '{}'::jsonb "
        "WHERE provider_config IS NULL"
    )
    op.alter_column(
        "ecosystem_secrets_config",
        "provider_config",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=False,
        server_default=sa.text("'{}'::jsonb"),
    )

    op.execute(
        "UPDATE oauth_provider_configs SET provider_config = '{}'::jsonb "
        "WHERE provider_config IS NULL"
    )
    op.alter_column(
        "oauth_provider_configs",
        "provider_config",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=False,
        server_default=sa.text("'{}'::jsonb"),
    )

    # ─────────────────────────────────────────────────────────────────────
    # Site-password-protection: index on ``is_active`` (the renamed col).
    # The column was already renamed above; this just adds the lookup
    # index that the model declares.
    # ─────────────────────────────────────────────────────────────────────
    op.create_index(
        op.f("ix_site_password_protection_is_active"),
        "site_password_protection",
        ["is_active"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema (reverse the above)."""

    op.drop_index(
        op.f("ix_site_password_protection_is_active"),
        table_name="site_password_protection",
    )

    # provider_config back to nullable
    op.alter_column(
        "oauth_provider_configs",
        "provider_config",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=True,
        server_default=None,
    )
    op.alter_column(
        "ecosystem_secrets_config",
        "provider_config",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=True,
        server_default=None,
    )

    # Token plaintext restoration (data is gone — empty columns).
    op.drop_constraint(
        "uq_pending_agent_invites_registration_token_hash",
        "pending_agent_invites",
        type_="unique",
    )
    op.drop_index(
        "idx_pending_agent_invite_token",
        table_name="pending_agent_invites",
    )
    op.drop_column("pending_agent_invites", "registration_token_hash")
    op.add_column(
        "pending_agent_invites",
        sa.Column("registration_token", sa.String(length=255), nullable=False),
    )
    op.create_index(
        "idx_pending_agent_invite_token",
        "pending_agent_invites",
        ["registration_token"],
        unique=False,
    )

    op.drop_index(
        op.f("ix_pending_invites_token_hash"),
        table_name="pending_invites",
    )
    op.drop_column("pending_invites", "token_hash")
    op.add_column(
        "pending_invites",
        sa.Column("token", sa.String(), nullable=False),
    )
    op.create_index(
        "ix_pending_invites_token",
        "pending_invites",
        ["token"],
        unique=True,
    )

    op.drop_index(
        op.f("ix_conversations_share_link_token_hash"),
        table_name="conversations",
    )
    op.drop_column("conversations", "share_link_token_hash")
    op.add_column(
        "conversations",
        sa.Column("share_link_token", sa.String(length=64), nullable=True),
    )

    op.drop_index(op.f("ix_users_api_key_hash"), table_name="users")
    op.drop_column("users", "api_key_hash")
    op.add_column(
        "users",
        sa.Column("api_key", sa.String(), nullable=True),
    )

    # Reverse the 22 is_active renames.
    for table, old_name, existing_nullable in _IS_ACTIVE_RENAMES:
        op.alter_column(
            table,
            "is_active",
            new_column_name=old_name,
            existing_type=sa.Boolean(),
            existing_nullable=existing_nullable,
        )
