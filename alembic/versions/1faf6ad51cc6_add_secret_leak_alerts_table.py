"""add secret_leak_alerts table

Revision ID: 1faf6ad51cc6
Revises: v3r1fy3m41l
Create Date: 2026-05-24 17:22:26.875790

═════════════════════════════════════════════════════════════════════════
REGENERATE-BEFORE-MERGE
─────────────────────────────────────────────────────────────────────────
This migration was authored on a branch off main. If more migrations
land on main between now and merge, ``down_revision`` here may not be
the actual head at merge time. Before merging:

  1. Rebase onto current main.
  2. Drop this file.
  3. Re-run ``docker exec laborforge-dev-api-1 alembic revision
     --autogenerate -m "add secret_leak_alerts table"``.
  4. Strip any drift the autogen pulls in unrelated to
     ``secret_leak_alerts`` (it tends to catch existing model-vs-DB
     drift on every run — those are not this PR's scope).

This file's downgrade was also hand-cleaned: it only drops the new
table and its indexes; the autogen had unrelated downgrade clauses
that would otherwise revert other tables. Don't restore them in
the regen.
═════════════════════════════════════════════════════════════════════════
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '1faf6ad51cc6'
down_revision: Union[str, Sequence[str], None] = 'v3r1fy3m41l'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema — create secret_leak_alerts.

    Phase-1 secret-leak detection. One row per detection from
    ``SecretDetector.scan_text``. Status lifecycle: open → scrubbed
    or open → dismissed; both terminal.
    """
    op.create_table(
        'secret_leak_alerts',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        # Source: where the secret was found.
        sa.Column('source_table', sa.String(length=64), nullable=False),
        sa.Column('source_id', sa.Integer(), nullable=False),
        sa.Column('source_column', sa.String(length=64), nullable=False),
        sa.Column('source_path', sa.String(length=255), server_default='', nullable=False),
        # The detection.
        sa.Column('span_start', sa.Integer(), nullable=False),
        sa.Column('span_end', sa.Integer(), nullable=False),
        sa.Column('suspected_shape', sa.String(length=64), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=False),
        sa.Column('preview', sa.String(length=255), nullable=False),
        sa.Column('detector_note', sa.Text(), nullable=True),
        sa.Column('detector_version', sa.String(length=32), nullable=False),
        # Resolution.
        sa.Column('status', sa.String(length=16), server_default='open', nullable=False),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('resolved_by_user_id', sa.Integer(), nullable=True),
        sa.Column('resolved_by_agent_id', sa.Integer(), nullable=True),
        sa.Column('resolution_reason', sa.Text(), nullable=True),
        # Scrub bookkeeping.
        sa.Column('scrub_credential_namespace', sa.String(length=64), nullable=True),
        sa.Column('scrub_credential_identifier', sa.String(length=128), nullable=True),
        sa.Column('scrub_token', sa.String(length=255), nullable=True),
        # Metadata.
        sa.Column('extra', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('notification_id', sa.String(length=128), nullable=True),
        # Timestamps.
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['resolved_by_agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['resolved_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        op.f('ix_secret_leak_alerts_ecosystem_id'),
        'secret_leak_alerts',
        ['ecosystem_id'],
        unique=False,
    )
    op.create_index(
        'ix_secret_leak_alerts_ecosystem_status',
        'secret_leak_alerts',
        ['ecosystem_id', 'status'],
        unique=False,
    )
    op.create_index(
        'ix_secret_leak_alerts_source',
        'secret_leak_alerts',
        ['source_table', 'source_id'],
        unique=False,
    )
    op.create_index(
        'ix_secret_leak_alerts_status_created',
        'secret_leak_alerts',
        ['status', 'created_at'],
        unique=False,
    )
    op.create_index(
        'uq_secret_leak_alerts_span',
        'secret_leak_alerts',
        ['source_table', 'source_id', 'span_start', 'span_end', 'suspected_shape'],
        unique=True,
    )


def downgrade() -> None:
    """Downgrade schema — drop secret_leak_alerts and its indexes."""
    op.drop_index('uq_secret_leak_alerts_span', table_name='secret_leak_alerts')
    op.drop_index('ix_secret_leak_alerts_status_created', table_name='secret_leak_alerts')
    op.drop_index('ix_secret_leak_alerts_source', table_name='secret_leak_alerts')
    op.drop_index('ix_secret_leak_alerts_ecosystem_status', table_name='secret_leak_alerts')
    op.drop_index(op.f('ix_secret_leak_alerts_ecosystem_id'), table_name='secret_leak_alerts')
    op.drop_table('secret_leak_alerts')
