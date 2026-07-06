"""Add tool_approval_requests table

Revision ID: appr0v4lg4te
Revises: b8r0wsr1n0w
Create Date: 2026-05-22

!!! REGENERATE-BEFORE-MERGE !!!

Authored in a worktree off the current head. Per
``feedback_alembic_in_worktrees.md`` in the user's memory notes,
``down_revision`` here will go stale if other migrations land on main
between PR open and merge. Before merging:

    docker exec laborforge-dev-api-1 alembic revision \
        --autogenerate -m "add tool_approval_requests table"

…then replace this file. The body is purely additive CREATE TABLE +
CREATE INDEX; autogen output will match modulo the revision link.

Why
====

Persists ``ToolApprovalRequest`` rows — one per gated tool-call
evaluation. Backs ``ApprovalGateService`` (P4 of the tenant-publishing
roadmap). The graph executor (in a follow-up PR) calls into the
gate service before invoking any tool flagged with
``@mcp_tool(approval_required=True)``; the row tracks the request
state through to approval/denial/timeout.

Schema is purely additive — no foreign-key reshaping, no data
backfill, no NOT NULL constraints on existing tables. Safe to run
concurrently in prod.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers
revision = 'appr0v4lg4te'
down_revision = 'b8r0wsr1n0w'  # REGENERATE if main moved
branch_labels = None
depends_on = None


def upgrade():
    """Create tool_approval_requests + indexes."""
    op.create_table(
        'tool_approval_requests',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('request_id', sa.String(length=64), nullable=False),
        sa.Column(
            'ecosystem_id',
            sa.Integer(),
            sa.ForeignKey('ecosystems.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column(
            'agent_id',
            sa.Integer(),
            sa.ForeignKey('agents.id', ondelete='CASCADE'),
            nullable=False,
        ),
        sa.Column(
            'conversation_id',
            sa.Integer(),
            sa.ForeignKey('conversations.id', ondelete='SET NULL'),
            nullable=True,
        ),
        sa.Column('tool_name', sa.String(length=255), nullable=False),
        sa.Column('server_name', sa.String(length=255), nullable=True),
        sa.Column(
            'tool_args',
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column('approval_context', sa.Text(), nullable=True),
        sa.Column(
            'status', sa.String(length=16),
            nullable=False, server_default='pending',
        ),
        sa.Column(
            'approver_user_id',
            sa.Integer(),
            sa.ForeignKey('users.id', ondelete='SET NULL'),
            nullable=True,
        ),
        sa.Column('decision_source', sa.String(length=32), nullable=True),
        sa.Column('decision_reason', sa.Text(), nullable=True),
        sa.Column(
            'requested_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('notification_id', sa.String(length=128), nullable=True),
        sa.Column(
            'tags',
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
    )

    op.create_index(
        'ix_tool_approval_requests_request_id',
        'tool_approval_requests',
        ['request_id'],
        unique=True,
    )
    op.create_index(
        'ix_tool_approval_requests_ecosystem_id',
        'tool_approval_requests',
        ['ecosystem_id'],
    )
    op.create_index(
        'ix_tool_approval_requests_agent_id',
        'tool_approval_requests',
        ['agent_id'],
    )
    op.create_index(
        'ix_tool_approval_requests_ecosystem_status',
        'tool_approval_requests',
        ['ecosystem_id', 'status'],
    )
    op.create_index(
        'ix_tool_approval_requests_agent_status',
        'tool_approval_requests',
        ['agent_id', 'status'],
    )
    op.create_index(
        'ix_tool_approval_requests_conversation',
        'tool_approval_requests',
        ['conversation_id'],
    )
    op.create_index(
        'ix_tool_approval_requests_expires_at',
        'tool_approval_requests',
        ['expires_at'],
    )


def downgrade():
    op.drop_index('ix_tool_approval_requests_expires_at', table_name='tool_approval_requests')
    op.drop_index('ix_tool_approval_requests_conversation', table_name='tool_approval_requests')
    op.drop_index('ix_tool_approval_requests_agent_status', table_name='tool_approval_requests')
    op.drop_index('ix_tool_approval_requests_ecosystem_status', table_name='tool_approval_requests')
    op.drop_index('ix_tool_approval_requests_agent_id', table_name='tool_approval_requests')
    op.drop_index('ix_tool_approval_requests_ecosystem_id', table_name='tool_approval_requests')
    op.drop_index('ix_tool_approval_requests_request_id', table_name='tool_approval_requests')
    op.drop_table('tool_approval_requests')
