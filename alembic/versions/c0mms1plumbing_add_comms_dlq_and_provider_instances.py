"""add_comms_dlq_and_provider_instances

Revision ID: c0mms1plumbing
Revises: s5r7q9m2p0x1
Create Date: 2026-04-25 00:00:00.000000

External-comms Phase 0 plumbing tables.

Adds:
- comms_dead_letter: per-tenant DLQ for failed comms sends
- comms_provider_instances: per-(ecosystem, channel, provider) config + health

See docs/architecture/EXTERNAL_COMMS_PHASE0_PLUMBING.md.

NOTE FOR REVIEWER: down_revision is set to s5r7q9m2p0x1 (the most recent
"real DB head" tagged in tree). If `alembic heads` reports a different
head on dev after merge, update down_revision to match before running
`alembic upgrade head`. Per CLAUDE.md, prefer regenerating with
`alembic revision --autogenerate` if the merge tree has shifted.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c0mms1plumbing'
down_revision: Union[str, Sequence[str], None] = 's5r7q9m2p0x1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create comms_dead_letter + comms_provider_instances."""

    # =========================================================================
    # comms_dead_letter
    # =========================================================================
    op.create_table(
        'comms_dead_letter',
        sa.Column('id', sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('channel', sa.String(length=32), nullable=False,
                  comment="'email' | 'sms' | 'whatsapp' | etc."),
        sa.Column('provider_name', sa.String(length=64), nullable=False,
                  comment="'sendgrid' | 'twilio_whatsapp' | etc."),
        sa.Column('idempotency_key', sa.String(length=128), nullable=False),
        sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  comment='Original send arguments — replayed by drain_comms_dlq.'),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('error_kind', sa.String(length=32), nullable=True,
                  comment="'transient' | 'permanent' | 'rate_limit'"),
        sa.Column('retry_count', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('max_retries', sa.Integer(), server_default=sa.text('5'), nullable=False),
        sa.Column('next_retry_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('state', sa.String(length=16), server_default=sa.text("'pending'"), nullable=False,
                  comment="'pending' | 'retrying' | 'permanently_failed' | 'resolved'"),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.Column('last_retry_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('resolved_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.UniqueConstraint(
            'ecosystem_id', 'channel', 'provider_name', 'idempotency_key',
            name='uq_comms_dlq_idempotency',
        ),
    )
    op.create_index(
        'idx_comms_dlq_pending', 'comms_dead_letter',
        ['next_retry_at'],
        unique=False,
        postgresql_where=sa.text("state = 'pending'"),
    )
    op.create_index(
        'idx_comms_dlq_tenant', 'comms_dead_letter',
        ['ecosystem_id', 'channel'],
        unique=False,
    )

    # =========================================================================
    # comms_provider_instances
    # =========================================================================
    op.create_table(
        'comms_provider_instances',
        sa.Column('id', sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('channel', sa.String(length=32), nullable=False),
        sa.Column('provider_name', sa.String(length=64), nullable=False),
        sa.Column('config', postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('secrets_ref', sa.String(length=128), nullable=False,
                  comment='Pointer into ecosystem.secrets — never raw secret here.'),
        sa.Column('state', sa.String(length=16), server_default=sa.text("'pending'"), nullable=False,
                  comment="'pending' | 'healthy' | 'degraded' | 'unreachable' | 'misconfigured'"),
        sa.Column('available_capabilities', postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('declared_capabilities', postgresql.JSONB(astext_type=sa.Text()),
                  server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('last_health_check', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('last_latency_ms', sa.Float(), nullable=True),
        sa.Column('enabled', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.UniqueConstraint(
            'ecosystem_id', 'channel', 'provider_name',
            name='uq_comms_provider_instance',
        ),
    )
    op.create_index(
        'idx_comms_provider_state', 'comms_provider_instances',
        ['state'], unique=False,
    )
    op.create_index(
        'idx_comms_provider_tenant_channel', 'comms_provider_instances',
        ['ecosystem_id', 'channel'], unique=False,
    )


def downgrade() -> None:
    """Drop comms_provider_instances + comms_dead_letter."""
    op.drop_index('idx_comms_provider_tenant_channel', table_name='comms_provider_instances')
    op.drop_index('idx_comms_provider_state', table_name='comms_provider_instances')
    op.drop_table('comms_provider_instances')

    op.drop_index('idx_comms_dlq_tenant', table_name='comms_dead_letter')
    op.drop_index('idx_comms_dlq_pending', table_name='comms_dead_letter')
    op.drop_table('comms_dead_letter')
