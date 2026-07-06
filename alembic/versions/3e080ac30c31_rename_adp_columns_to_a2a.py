"""Rename adp columns to a2a

Revision ID: 3e080ac30c31
Revises: d3e4f5g6h7i8
Create Date: 2026-02-12 23:42:09.698219

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '3e080ac30c31'
down_revision: Union[str, Sequence[str], None] = 'd3e4f5g6h7i8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema - rename ADP columns to A2A."""
    # Rename ecosystems columns from adp_* to a2a_*
    op.alter_column('ecosystems', 'adp_enabled', new_column_name='a2a_enabled')
    op.alter_column('ecosystems', 'adp_public_discovery', new_column_name='a2a_public_discovery')
    op.alter_column('ecosystems', 'adp_public_agent_ids', new_column_name='a2a_public_agent_ids')
    op.alter_column('ecosystems', 'adp_allowed_ecosystems', new_column_name='a2a_allowed_ecosystems')
    op.alter_column('ecosystems', 'adp_require_auth', new_column_name='a2a_require_auth')

    # Rename federated_peers column
    op.alter_column('federated_peers', 'adp_enabled', new_column_name='a2a_enabled')

    # Rename peer_agent_cache column
    op.alter_column('peer_agent_cache', 'raw_adp_data', new_column_name='raw_a2a_data')

    # Drop the adp_cache table (no longer needed)
    op.drop_table('adp_cache')


def downgrade() -> None:
    """Downgrade schema - rename A2A columns back to ADP."""
    # Rename ecosystems columns back
    op.alter_column('ecosystems', 'a2a_enabled', new_column_name='adp_enabled')
    op.alter_column('ecosystems', 'a2a_public_discovery', new_column_name='adp_public_discovery')
    op.alter_column('ecosystems', 'a2a_public_agent_ids', new_column_name='adp_public_agent_ids')
    op.alter_column('ecosystems', 'a2a_allowed_ecosystems', new_column_name='adp_allowed_ecosystems')
    op.alter_column('ecosystems', 'a2a_require_auth', new_column_name='adp_require_auth')

    # Rename federated_peers column back
    op.alter_column('federated_peers', 'a2a_enabled', new_column_name='adp_enabled')

    # Rename peer_agent_cache column back
    op.alter_column('peer_agent_cache', 'raw_a2a_data', new_column_name='raw_adp_data')

    # Recreate the adp_cache table
    op.create_table(
        'adp_cache',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('skill_id', sa.String(255), nullable=False),
        sa.Column('skill_data', postgresql.JSONB(), nullable=True),
        sa.Column('cached_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_adp_cache_ecosystem_id', 'adp_cache', ['ecosystem_id'])
    op.create_index('ix_adp_cache_skill_id', 'adp_cache', ['skill_id'])
