"""add_agent_tool_configs_table

Revision ID: 9e3bf66fb505
Revises: 8fabcc061415
Create Date: 2026-01-10 13:17:34.613591

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9e3bf66fb505'
down_revision: Union[str, Sequence[str], None] = '8fabcc061415'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Create agent_tool_configs table for per-agent tool prompt customization
    op.create_table('agent_tool_configs',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('agent_id', sa.Integer(), nullable=False),
    sa.Column('tool_name', sa.String(length=200), nullable=False),
    sa.Column('is_enabled', sa.Boolean(), nullable=False),
    sa.Column('when_to_use_prompt', sa.Text(), nullable=True),
    sa.Column('how_to_use_prompt', sa.Text(), nullable=True),
    sa.Column('system_prompt_addition', sa.Text(), nullable=True),
    sa.Column('config_overrides', sa.JSON(), nullable=True),
    sa.Column('priority', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('agent_id', 'tool_name', name='uq_agent_tool_config')
    )
    op.create_index(op.f('ix_agent_tool_configs_agent_id'), 'agent_tool_configs', ['agent_id'], unique=False)
    op.create_index(op.f('ix_agent_tool_configs_tool_name'), 'agent_tool_configs', ['tool_name'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_agent_tool_configs_tool_name'), table_name='agent_tool_configs')
    op.drop_index(op.f('ix_agent_tool_configs_agent_id'), table_name='agent_tool_configs')
    op.drop_table('agent_tool_configs')
