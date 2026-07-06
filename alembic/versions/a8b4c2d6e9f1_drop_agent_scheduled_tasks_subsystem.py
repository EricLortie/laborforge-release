"""drop agent_scheduled_tasks subsystem

§6.4 retirement per docs/architecture/SCHEDULING_AUDIT_AND_CLEANUP.md.

The agent_scheduled_tasks table was authored as a per-agent self-
scheduling surface (with approval gating + audit). The full subsystem
was wired through TaskSchedulingService + 4 HTTP routes + the
AgentScheduledTask ORM model + audit logging. But:

- No client ever called the 4 HTTP routes (no frontend code, no MCP
  tool wrapping the writer, no workflow auto-generation).
- The generic `tasks` table covers the substantive mechanics
  (recurring cadence + per-agent targeting + cron schedule), and
  is what the dispatcher in modules/tasks/scheduled_tasks.py
  actually fires.
- Any future ad-hoc agent-task approval gating belongs on the
  `task_approvals` table (purpose-built state machine, dormant-but-
  correct per §6.8).
- `agent_interaction_audit_service` had a JOIN against this table
  that returned zero rows because workflow_executions.task_id FKs
  to `tasks(id)`, not `agent_scheduled_tasks(id)` — a latent bug
  separately fixed in this PR.

The companion code removal (HTTP routes, service methods, DTOs,
ORM model, models/__init__ exports) lands together with this
migration so the deploy is atomic.

Down-revision is set to d7e2f1a9c4b3 (current head at branch time).
If main has advanced before this PR merges, the merge will surface
multiple heads and the user needs to rebase / regenerate via
``docker exec laborforge-dev-api-1 alembic revision --autogenerate
-m drop_agent_scheduled_tasks_subsystem`` from a non-worktree
checkout.

Revision ID: a8b4c2d6e9f1
Revises: d7e2f1a9c4b3
Create Date: 2026-06-04 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'a8b4c2d6e9f1'
down_revision: Union[str, None] = 'd7e2f1a9c4b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Drop the agent_scheduled_tasks table and all its indexes.

    Postgres DROP TABLE cascades to indexes automatically; explicit
    drop_index calls are unnecessary and would fail if any index name
    has drifted from the original create_index migrations
    (e7f8a9b0c1d2 created some; f3bbe1af27d4 created additional ones
    with slightly different naming).
    """
    op.drop_table('agent_scheduled_tasks')


def downgrade() -> None:
    """Recreate the agent_scheduled_tasks table.

    Recreates the schema as it existed at the point of the §6.4
    retirement — combining the original creation
    (e7f8a9b0c1d2) and the column-comment additions
    (f3bbe1af27d4). All indexes from both migrations restored.
    """
    op.create_table(
        'agent_scheduled_tasks',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('task_uuid', sa.String(length=36), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('created_by_agent_id', sa.Integer(), nullable=False,
                  comment='Agent that created this task'),
        sa.Column('target_agent_id', sa.Integer(), nullable=True,
                  comment='Target agent (null = self)'),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('instructions', sa.Text(), nullable=True,
                  comment='Instructions for the target agent'),
        sa.Column('task_type', sa.String(length=50),
                  server_default='reminder', nullable=False,
                  comment='Task type: reminder, check, delegation, report'),
        sa.Column('priority', sa.String(length=20),
                  server_default='normal', nullable=False,
                  comment='Priority: low, normal, high, critical'),
        sa.Column('schedule', sa.String(length=100), nullable=False,
                  comment="Cron expression (e.g., '0 9 * * MON-FRI')"),
        sa.Column('timezone', sa.String(length=50),
                  server_default='UTC', nullable=False),
        sa.Column('next_run', sa.TIMESTAMP(timezone=True), nullable=True,
                  comment='Next scheduled execution time'),
        sa.Column('last_run', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('max_executions', sa.Integer(), nullable=True,
                  comment='Maximum number of executions (null = unlimited)'),
        sa.Column('execution_count', sa.Integer(),
                  server_default='0', nullable=False),
        sa.Column('expires_at', sa.TIMESTAMP(timezone=True), nullable=True,
                  comment='Task expiration time'),
        sa.Column('status', sa.String(length=20),
                  server_default='active', nullable=False,
                  comment='Status: active, paused, completed, cancelled, expired'),
        sa.Column('requires_approval', sa.Boolean(),
                  server_default='false', nullable=False),
        sa.Column('approval_status', sa.String(length=20), nullable=True,
                  comment='Approval status: pending, approved, rejected'),
        sa.Column('approved_by_user_id', sa.Integer(), nullable=True),
        sa.Column('approved_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('input_data', postgresql.JSONB(astext_type=sa.Text()),
                  nullable=True, comment='Input data for task execution'),
        sa.Column('tags', postgresql.JSONB(astext_type=sa.Text()),
                  nullable=True, comment='Task tags for organization'),
        sa.Column('skill_id', sa.Integer(), nullable=True,
                  comment='Execute via skill (optional)'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['approved_by_user_id'], ['users.id']),
        sa.ForeignKeyConstraint(
            ['created_by_agent_id'], ['agents.id'], ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['skill_id'], ['skills.id'], ondelete='SET NULL'
        ),
        sa.ForeignKeyConstraint(
            ['target_agent_id'], ['agents.id'], ondelete='SET NULL'
        ),
        sa.PrimaryKeyConstraint('id'),
    )
    # Indexes from the original creation (e7f8a9b0c1d2).
    op.create_index(
        op.f('ix_agent_scheduled_tasks_task_uuid'),
        'agent_scheduled_tasks', ['task_uuid'], unique=True,
    )
    op.create_index(
        'ix_agent_scheduled_task_ecosystem',
        'agent_scheduled_tasks', ['ecosystem_id'], unique=False,
    )
    op.create_index(
        'ix_agent_scheduled_task_creator',
        'agent_scheduled_tasks', ['created_by_agent_id'], unique=False,
    )
    op.create_index(
        'ix_agent_scheduled_task_target',
        'agent_scheduled_tasks', ['target_agent_id'], unique=False,
    )
    op.create_index(
        'ix_agent_scheduled_task_next_run',
        'agent_scheduled_tasks', ['next_run'], unique=False,
    )
    op.create_index(
        'ix_agent_scheduled_task_status',
        'agent_scheduled_tasks', ['status'], unique=False,
    )
    # Additional indexes from f3bbe1af27d4 (custom-fields migration —
    # which also added indexes on this table for query performance).
    op.create_index(
        op.f('ix_agent_scheduled_tasks_created_by_agent_id'),
        'agent_scheduled_tasks', ['created_by_agent_id'], unique=False,
    )
    op.create_index(
        op.f('ix_agent_scheduled_tasks_ecosystem_id'),
        'agent_scheduled_tasks', ['ecosystem_id'], unique=False,
    )
    op.create_index(
        op.f('ix_agent_scheduled_tasks_next_run'),
        'agent_scheduled_tasks', ['next_run'], unique=False,
    )
