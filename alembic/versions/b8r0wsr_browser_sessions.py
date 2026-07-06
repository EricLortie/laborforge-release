"""Add browser_sessions table

Revision ID: b8r0wsr1n0w
Revises: m3rg3heads2026
Create Date: 2026-05-22

!!! REGENERATE-BEFORE-MERGE !!!

Authored in a worktree off the current head. Per
``feedback_alembic_in_worktrees.md`` in the user's memory notes,
``down_revision`` here will go stale if other migrations land on main
between PR open and merge. Before merging:

    docker exec laborforge-dev-api-1 alembic revision \
        --autogenerate -m "add browser_sessions table"

…then replace this file. The body is purely additive CREATE TABLE +
CREATE INDEX; the autogen output will match modulo the revision link.

Why
====

Persists ``BrowserSession`` rows for the platform's browser MCP
session-continuity primitive (P2 of the tenant-publishing roadmap).
Backs ``BrowserSessionService``. Used by browser MCP tools that
thread a ``session_id`` across calls so multi-step browser flows
(login → publish, sign-up → verify) can carry state.

Schema is purely additive — no foreign-key reshaping, no data
backfill, no NOT NULL constraints on existing tables. Safe to run
concurrently in prod.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers
revision = 'b8r0wsr1n0w'
down_revision = 'm3rg3heads2026'  # REGENERATE if main moved
branch_labels = None
depends_on = None


def upgrade():
    """Create browser_sessions table + indexes."""
    op.create_table(
        'browser_sessions',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('session_id', sa.String(length=64), nullable=False),
        sa.Column(
            'ecosystem_id',
            sa.Integer(),
            sa.ForeignKey('ecosystems.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column(
            'agent_id',
            sa.Integer(),
            sa.ForeignKey('agents.id', ondelete='SET NULL'),
            nullable=True,
        ),
        sa.Column(
            'conversation_id',
            sa.Integer(),
            sa.ForeignKey('conversations.id', ondelete='SET NULL'),
            nullable=True,
        ),
        sa.Column('backend', sa.String(length=32), nullable=False),
        sa.Column('backend_session_id', sa.String(length=512), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False, server_default='active'),
        sa.Column(
            'state',
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column(
            'last_used_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
    )

    op.create_index(
        'ix_browser_sessions_session_id',
        'browser_sessions',
        ['session_id'],
        unique=True,
    )
    op.create_index(
        'ix_browser_sessions_ecosystem_id',
        'browser_sessions',
        ['ecosystem_id'],
    )
    op.create_index(
        'ix_browser_sessions_agent_id',
        'browser_sessions',
        ['agent_id'],
    )
    op.create_index(
        'ix_browser_sessions_conversation_id',
        'browser_sessions',
        ['conversation_id'],
    )
    op.create_index(
        'ix_browser_sessions_ecosystem_status',
        'browser_sessions',
        ['ecosystem_id', 'status'],
    )
    op.create_index(
        'ix_browser_sessions_agent_status',
        'browser_sessions',
        ['agent_id', 'status'],
    )
    op.create_index(
        'ix_browser_sessions_expires_at',
        'browser_sessions',
        ['expires_at'],
    )


def downgrade():
    op.drop_index('ix_browser_sessions_expires_at', table_name='browser_sessions')
    op.drop_index('ix_browser_sessions_agent_status', table_name='browser_sessions')
    op.drop_index('ix_browser_sessions_ecosystem_status', table_name='browser_sessions')
    op.drop_index('ix_browser_sessions_conversation_id', table_name='browser_sessions')
    op.drop_index('ix_browser_sessions_agent_id', table_name='browser_sessions')
    op.drop_index('ix_browser_sessions_ecosystem_id', table_name='browser_sessions')
    op.drop_index('ix_browser_sessions_session_id', table_name='browser_sessions')
    op.drop_table('browser_sessions')
