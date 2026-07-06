"""add tool approval gate metadata and ecosystem rules

Revision ID: 1549202e7825
Revises: aud1tappnd
Create Date: 2026-05-29 16:00:49.661425

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '1549202e7825'
down_revision: Union[str, Sequence[str], None] = 'aud1tappnd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema.

    Adds the tool-approval gate's persistent surface:

    * ``mcp_discovered_tools.approval_required`` (bool, default false),
      ``approval_tags`` (jsonb), ``approval_context`` (text) — synced
      from the ``@mcp_tool(approval_required=...)`` decorator metadata
      during tool discovery. The dispatcher reads these to decide
      whether a call needs to route through ``ApprovalGateService``.
    * ``ecosystem_tool_approval_rules`` table — per-tenant auto-approve
      / auto-deny / always-require-human rules pattern-matched against
      the call's (tool_name, server_name, tags, agent) tuple.
    """
    # mcp_discovered_tools — three new columns for decorator metadata sync
    op.add_column(
        'mcp_discovered_tools',
        sa.Column(
            'approval_required',
            sa.Boolean(),
            server_default='false',
            nullable=False,
        ),
    )
    op.add_column(
        'mcp_discovered_tools',
        sa.Column(
            'approval_tags',
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )
    op.add_column(
        'mcp_discovered_tools',
        sa.Column('approval_context', sa.Text(), nullable=True),
    )

    # ecosystem_tool_approval_rules — per-tenant auto-policy table
    op.create_table(
        'ecosystem_tool_approval_rules',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('tool_name_pattern', sa.String(length=300), nullable=False),
        sa.Column(
            'required_tags',
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            'agent_filter',
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column('action', sa.String(length=40), nullable=False),
        sa.Column('reason_template', sa.Text(), nullable=True),
        sa.Column('priority', sa.Integer(), nullable=False, server_default='0'),
        sa.Column(
            'is_active',
            sa.Boolean(),
            nullable=False,
            server_default='true',
        ),
        sa.Column('created_by_user_id', sa.Integer(), nullable=True),
        sa.Column(
            'created_at',
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column(
            'updated_at',
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id']),
        sa.ForeignKeyConstraint(
            ['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        op.f('ix_ecosystem_tool_approval_rules_ecosystem_id'),
        'ecosystem_tool_approval_rules',
        ['ecosystem_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_ecosystem_tool_approval_rules_is_active'),
        'ecosystem_tool_approval_rules',
        ['is_active'],
        unique=False,
    )
    op.create_index(
        op.f('ix_ecosystem_tool_approval_rules_tool_name_pattern'),
        'ecosystem_tool_approval_rules',
        ['tool_name_pattern'],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema — reverses both shapes."""
    op.drop_index(
        op.f('ix_ecosystem_tool_approval_rules_tool_name_pattern'),
        table_name='ecosystem_tool_approval_rules',
    )
    op.drop_index(
        op.f('ix_ecosystem_tool_approval_rules_is_active'),
        table_name='ecosystem_tool_approval_rules',
    )
    op.drop_index(
        op.f('ix_ecosystem_tool_approval_rules_ecosystem_id'),
        table_name='ecosystem_tool_approval_rules',
    )
    op.drop_table('ecosystem_tool_approval_rules')
    op.drop_column('mcp_discovered_tools', 'approval_context')
    op.drop_column('mcp_discovered_tools', 'approval_tags')
    op.drop_column('mcp_discovered_tools', 'approval_required')
