"""add_agent_messaging_bindings

Revision ID: c0mms3binding
Revises: c0mms2optouts
Create Date: 2026-04-25 00:00:00.000000

Per-agent binding to a Phase 1 messaging provider instance — the
inbound dispatcher uses this to look up which agent should handle an
incoming message.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'c0mms3binding'
down_revision: Union[str, Sequence[str], None] = 'c0mms2optouts'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'agent_messaging_bindings',
        sa.Column('id', sa.Integer(), autoincrement=True, primary_key=True),
        sa.Column('agent_id', sa.Integer(), nullable=False),
        sa.Column('comms_provider_instance_id', sa.Integer(), nullable=False),
        sa.Column('channel_address', sa.String(length=255), nullable=True,
                  comment="The 'our' inbound address (Twilio number, Telegram bot username). "
                          "NULL = any address on this provider instance."),
        sa.Column('can_read', sa.Boolean(),
                  server_default=sa.text('true'), nullable=False),
        sa.Column('can_post', sa.Boolean(),
                  server_default=sa.text('true'), nullable=False),
        sa.Column('can_reply', sa.Boolean(),
                  server_default=sa.text('true'), nullable=False),
        sa.Column('is_primary', sa.Boolean(),
                  server_default=sa.text('false'), nullable=False),
        sa.Column('binding_config', postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(
            ['comms_provider_instance_id'], ['comms_provider_instances.id'],
            ondelete='CASCADE',
        ),
        sa.UniqueConstraint(
            'agent_id', 'comms_provider_instance_id', 'channel_address',
            name='uq_agent_messaging_binding',
        ),
    )
    op.create_index(
        'idx_agent_messaging_lookup', 'agent_messaging_bindings',
        ['comms_provider_instance_id', 'channel_address'],
        unique=False,
    )
    op.create_index(
        'ix_agent_messaging_bindings_agent_id', 'agent_messaging_bindings',
        ['agent_id'], unique=False,
    )
    op.create_index(
        'ix_agent_messaging_bindings_comms_provider_instance_id',
        'agent_messaging_bindings',
        ['comms_provider_instance_id'], unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_agent_messaging_bindings_comms_provider_instance_id',
                  table_name='agent_messaging_bindings')
    op.drop_index('ix_agent_messaging_bindings_agent_id',
                  table_name='agent_messaging_bindings')
    op.drop_index('idx_agent_messaging_lookup',
                  table_name='agent_messaging_bindings')
    op.drop_table('agent_messaging_bindings')
