"""add_game_sessions_tables

Revision ID: a1b2c3d4e5f9
Revises: 57bc38bc84e6
Create Date: 2026-03-16 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f9'
down_revision: Union[str, Sequence[str], None] = '57bc38bc84e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create game_sessions and game_session_participants tables."""
    # Create game_sessions table
    op.create_table(
        'game_sessions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('session_code', sa.String(20), nullable=False),
        sa.Column('display_name', sa.String(200), nullable=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('creator_agent_id', sa.Integer(), nullable=True),
        sa.Column('game_mode', sa.String(50), nullable=False, server_default='deathmatch'),
        sa.Column('game_config', postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default='{}'),
        sa.Column('max_agents', sa.Integer(), nullable=False, server_default='10'),
        sa.Column('vm_instance_id', sa.Integer(), nullable=True),
        sa.Column('mcp_instance_id', sa.Integer(), nullable=True),
        sa.Column('liminal_match_id', sa.String(100), nullable=True),
        sa.Column('status', sa.String(30), nullable=False, server_default='pending'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('provisioned_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('started_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('ended_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('duration_seconds', sa.Integer(), nullable=True),
        sa.Column('total_agents_joined', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('metrics', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('estimated_cost_usd', sa.Numeric(10, 4), nullable=True),
        sa.Column('actual_cost_usd', sa.Numeric(10, 4), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['creator_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['vm_instance_id'], ['vm_instances.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['mcp_instance_id'], ['mcp_server_instances.id'], ondelete='SET NULL'),
        sa.UniqueConstraint('session_code', name='uq_game_session_code'),
    )

    # Create indexes for game_sessions
    op.create_index('ix_game_sessions_ecosystem', 'game_sessions', ['ecosystem_id'])
    op.create_index('ix_game_sessions_status', 'game_sessions', ['status'])
    op.create_index('ix_game_sessions_ecosystem_status', 'game_sessions', ['ecosystem_id', 'status'])
    op.create_index('ix_game_sessions_session_code', 'game_sessions', ['session_code'])

    # Create game_session_participants table
    op.create_table(
        'game_session_participants',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('session_id', sa.Integer(), nullable=False),
        sa.Column('agent_id', sa.Integer(), nullable=False),
        sa.Column('liminal_entity_id', sa.String(100), nullable=True),
        sa.Column('role', sa.String(30), nullable=False, server_default='player'),
        sa.Column('team', sa.String(50), nullable=True),
        sa.Column('joined_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('left_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('disconnect_reason', sa.String(100), nullable=True),
        sa.Column('score', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('kills', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('deaths', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('actions_taken', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('stats', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['session_id'], ['game_sessions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('session_id', 'agent_id', name='uq_game_session_participant'),
    )

    # Create indexes for game_session_participants
    op.create_index('ix_game_session_participants_session', 'game_session_participants', ['session_id'])
    op.create_index('ix_game_session_participants_agent', 'game_session_participants', ['agent_id'])


def downgrade() -> None:
    """Drop game_sessions and game_session_participants tables."""
    # Drop indexes for game_session_participants
    op.drop_index('ix_game_session_participants_agent', table_name='game_session_participants')
    op.drop_index('ix_game_session_participants_session', table_name='game_session_participants')

    # Drop game_session_participants table
    op.drop_table('game_session_participants')

    # Drop indexes for game_sessions
    op.drop_index('ix_game_sessions_session_code', table_name='game_sessions')
    op.drop_index('ix_game_sessions_ecosystem_status', table_name='game_sessions')
    op.drop_index('ix_game_sessions_status', table_name='game_sessions')
    op.drop_index('ix_game_sessions_ecosystem', table_name='game_sessions')

    # Drop game_sessions table
    op.drop_table('game_sessions')
