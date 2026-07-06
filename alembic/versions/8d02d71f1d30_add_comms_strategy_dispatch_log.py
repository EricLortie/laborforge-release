"""add comms_strategy_dispatch_log

Revision ID: 8d02d71f1d30
Revises: 6ee31601a693
Create Date: 2026-05-06 00:18:06.258787

Adds an append-only audit + dedup table for comms strategy lane dispatches.
Replaces the prior pattern of overloading the `tasks` table for this purpose.

Why
---
The Task table was being used as a dual-purpose audit log + dispatchable-work
queue for comms_strategy_lane rows. That conflation produced four bugs:

  1. The `schedule` column was set to the literal string "comms_strategy"
     (a category tag, not a cron expression). The recovery system tried to
     parse it via croniter and crashed mid-batch with CroniterBadCronError.
  2. Phantom-queued rows had NULL `scheduled_for` (only `next_run` was set
     by the strategy service). `find_stuck_scheduled_tasks` filtered on
     `scheduled_for < cutoff` and missed them — 883 rows accumulated and
     saturated the platform's `active_total >= 75` backpressure check,
     blocking ALL other scheduled-task dispatch.
  3. `recover_stale_recurring_tasks` revived failed rows without resetting
     `retry_count`, so revived rows immediately re-failed in the next stuck
     check, creating a zombie loop that orphaned 15+ recurring system tasks.
  4. The threshold monitor counted these audit-row failures as real
     execution failures and tripped `ecosystem.task_failure_rate`
     degradation across many ecosystems.

This migration introduces the dedicated audit table. The service layer
refactor in the same change set redirects writes to it. The Task table is
reserved for actual dispatchable work going forward.

Surface notes
-------------
- Dedup is enforced by UNIQUE(ecosystem_id, lane_key, window_key). The
  service uses INSERT-or-conflict instead of SELECT-then-INSERT, closing a
  small race that used to allow duplicate dispatches when two beat workers
  fired the same window.
- `triggered_by` distinguishes cadence ticks from transition-driven
  dispatches (degradation_started/recovered, manual). This enables the
  event-driven incident lanes that fire once on transition rather than
  repeatedly while degradation state is active.
- `workflow_execution_id` FK gives the workflow-mode dispatch an explicit
  back-reference to the WorkflowExecution it queued, so audits can join
  through to actual execution outcome without parsing JSONB.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '8d02d71f1d30'
down_revision: Union[str, Sequence[str], None] = '6ee31601a693'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create comms_strategy_dispatch_log."""
    op.create_table(
        'comms_strategy_dispatch_log',
        sa.Column('id', sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),

        # Lane identity
        sa.Column('strategy_slug', sa.String(length=128), nullable=False),
        sa.Column('lane_key', sa.String(length=128), nullable=False),
        sa.Column('window_key', sa.String(length=255), nullable=False),
        sa.Column('message_class', sa.String(length=64), nullable=True),
        sa.Column('phase', sa.String(length=64), nullable=True),

        # Dispatch outcome
        sa.Column('status', sa.String(length=32), nullable=False,
                  comment="'completed' | 'queued' | 'deferred' | 'failed'"),
        sa.Column('dispatch_mode', sa.String(length=32), nullable=True,
                  comment="'direct_service' | 'workflow'"),
        sa.Column('workflow_slug', sa.String(length=255), nullable=True),
        sa.Column('workflow_execution_id', sa.Integer(), nullable=True),

        # Audience / channels
        sa.Column('audience', sa.String(length=64), nullable=True),
        sa.Column('channels', postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('blocked_channels', postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'[]'::jsonb"), nullable=False),

        # Trigger context
        sa.Column('triggered_by', sa.String(length=64), nullable=True,
                  comment="'cadence' | 'phase' | 'degradation_started' | 'degradation_recovered' | 'manual'"),
        sa.Column('triggered_event_id', sa.Integer(), nullable=True,
                  comment="Optional link to DegradationEvent.id for transition-driven dispatches"),

        # Outcome / error
        sa.Column('deferred_reason', sa.String(length=255), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('outcome', postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('intent_id', sa.String(length=64), nullable=True),
        sa.Column('recipient_count', sa.Integer(), nullable=True),

        sa.Column('created_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.text('now()'), nullable=False),

        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workflow_execution_id'], ['workflow_executions.id'],
                                ondelete='SET NULL'),
        sa.UniqueConstraint(
            'ecosystem_id', 'lane_key', 'window_key',
            name='uq_comms_dispatch_window',
        ),
    )

    op.create_index(
        'idx_comms_dispatch_recent', 'comms_strategy_dispatch_log',
        ['ecosystem_id', 'created_at'], unique=False,
    )
    op.create_index(
        'idx_comms_dispatch_status', 'comms_strategy_dispatch_log',
        ['status', 'created_at'], unique=False,
    )
    op.create_index(
        'idx_comms_dispatch_strategy', 'comms_strategy_dispatch_log',
        ['strategy_slug', 'lane_key'], unique=False,
    )


def downgrade() -> None:
    """Drop comms_strategy_dispatch_log."""
    op.drop_index('idx_comms_dispatch_strategy', table_name='comms_strategy_dispatch_log')
    op.drop_index('idx_comms_dispatch_status', table_name='comms_strategy_dispatch_log')
    op.drop_index('idx_comms_dispatch_recent', table_name='comms_strategy_dispatch_log')
    op.drop_table('comms_strategy_dispatch_log')
