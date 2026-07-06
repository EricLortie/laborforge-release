"""add_workflow_discovery_and_parallel_execution

Revision ID: d6a1f511a59c
Revises: 0a61559c241b
Create Date: 2026-02-19 17:10:44.536547

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd6a1f511a59c'
down_revision: Union[str, Sequence[str], None] = '0a61559c241b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Phase 4: Workflow discovery and fork tracking columns
    op.add_column('langgraph_workflows', sa.Column('forked_from_id', sa.Integer(), nullable=True))
    op.add_column('langgraph_workflows', sa.Column('fork_depth', sa.Integer(), server_default='0', nullable=False))
    op.add_column('langgraph_workflows', sa.Column('tags', sa.JSON(), server_default='[]', nullable=False))
    op.add_column('langgraph_workflows', sa.Column('preview_image_url', sa.String(length=512), nullable=True))
    op.add_column('langgraph_workflows', sa.Column('complexity_rating', sa.Integer(), nullable=True))
    op.add_column('langgraph_workflows', sa.Column('estimated_cost_per_run', sa.Numeric(precision=10, scale=4), nullable=True))
    op.add_column('langgraph_workflows', sa.Column('required_capabilities', sa.JSON(), server_default='[]', nullable=False))
    op.add_column('langgraph_workflows', sa.Column('supported_providers', sa.JSON(), server_default='[]', nullable=False))
    op.create_foreign_key('fk_workflow_forked_from', 'langgraph_workflows', 'langgraph_workflows', ['forked_from_id'], ['id'], ondelete='SET NULL')

    # Phase 2: Parallel execution tracking columns
    op.add_column('workflow_executions', sa.Column('parent_execution_id', sa.Integer(), nullable=True))
    op.add_column('workflow_executions', sa.Column('spawn_index', sa.Integer(), nullable=True))
    op.add_column('workflow_executions', sa.Column('is_subworkflow', sa.Boolean(), server_default='false', nullable=False))
    op.create_index(op.f('ix_workflow_executions_parent_execution_id'), 'workflow_executions', ['parent_execution_id'], unique=False)
    op.create_foreign_key('fk_execution_parent', 'workflow_executions', 'workflow_executions', ['parent_execution_id'], ['id'], ondelete='CASCADE')


def downgrade() -> None:
    """Downgrade schema."""
    # Drop parallel execution columns
    op.drop_constraint('fk_execution_parent', 'workflow_executions', type_='foreignkey')
    op.drop_index(op.f('ix_workflow_executions_parent_execution_id'), table_name='workflow_executions')
    op.drop_column('workflow_executions', 'is_subworkflow')
    op.drop_column('workflow_executions', 'spawn_index')
    op.drop_column('workflow_executions', 'parent_execution_id')

    # Drop discovery and fork columns
    op.drop_constraint('fk_workflow_forked_from', 'langgraph_workflows', type_='foreignkey')
    op.drop_column('langgraph_workflows', 'supported_providers')
    op.drop_column('langgraph_workflows', 'required_capabilities')
    op.drop_column('langgraph_workflows', 'estimated_cost_per_run')
    op.drop_column('langgraph_workflows', 'complexity_rating')
    op.drop_column('langgraph_workflows', 'preview_image_url')
    op.drop_column('langgraph_workflows', 'tags')
    op.drop_column('langgraph_workflows', 'fork_depth')
    op.drop_column('langgraph_workflows', 'forked_from_id')
