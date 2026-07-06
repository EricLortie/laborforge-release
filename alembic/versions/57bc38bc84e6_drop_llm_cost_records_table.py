"""drop_llm_cost_records_table

Revision ID: 57bc38bc84e6
Revises: h1i2j3k4l5m6
Create Date: 2026-03-16 21:09:11.827325

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '57bc38bc84e6'
down_revision: Union[str, Sequence[str], None] = 'h1i2j3k4l5m6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema.

    Drop the llm_cost_records table - all cost tracking now uses unified_cost_records.
    """
    # Drop indexes first
    op.drop_index('ix_llm_cost_records_ecosystem_created', table_name='llm_cost_records', if_exists=True)
    op.drop_index('ix_llm_cost_records_provider_model', table_name='llm_cost_records', if_exists=True)
    op.drop_index('ix_llm_cost_records_message_id', table_name='llm_cost_records', if_exists=True)
    op.drop_index('ix_llm_cost_records_ecosystem_id', table_name='llm_cost_records', if_exists=True)
    op.drop_index('ix_llm_cost_records_conversation_id', table_name='llm_cost_records', if_exists=True)
    op.drop_index('ix_llm_cost_records_provider', table_name='llm_cost_records', if_exists=True)
    op.drop_index('ix_llm_cost_records_model_name', table_name='llm_cost_records', if_exists=True)
    op.drop_index('ix_llm_cost_records_pricing_status', table_name='llm_cost_records', if_exists=True)
    op.drop_index('ix_llm_cost_records_created_at', table_name='llm_cost_records', if_exists=True)

    # Drop the table
    op.drop_table('llm_cost_records', if_exists=True)


def downgrade() -> None:
    """Downgrade schema.

    Recreate llm_cost_records table if needed to rollback.
    Note: Data will be lost - only use for rollback in development.
    """
    op.create_table(
        'llm_cost_records',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('message_id', sa.Integer(), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('conversation_id', sa.Integer(), nullable=True),
        sa.Column('provider', sa.String(100), nullable=True),
        sa.Column('model_name', sa.String(255), nullable=True),
        sa.Column('input_tokens', sa.Integer(), nullable=True),
        sa.Column('output_tokens', sa.Integer(), nullable=True),
        sa.Column('total_tokens', sa.Integer(), nullable=True),
        sa.Column('computed_cost_usd', sa.Numeric(12, 8), nullable=True),
        sa.Column('pricing_status', sa.String(20), nullable=False, server_default='unknown'),
        sa.Column('pricing_source', sa.String(50), nullable=True),
        sa.Column('computed_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('cost_metadata', sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['message_id'], ['messages.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='SET NULL'),
        sa.UniqueConstraint('message_id', name='uq_llm_cost_records_message_id'),
    )
    op.create_index('ix_llm_cost_records_ecosystem_created', 'llm_cost_records', ['ecosystem_id', 'created_at'])
    op.create_index('ix_llm_cost_records_provider_model', 'llm_cost_records', ['provider', 'model_name'])
    op.create_index('ix_llm_cost_records_message_id', 'llm_cost_records', ['message_id'])
    op.create_index('ix_llm_cost_records_pricing_status', 'llm_cost_records', ['pricing_status'])
    op.create_index('ix_llm_cost_records_created_at', 'llm_cost_records', ['created_at'])
