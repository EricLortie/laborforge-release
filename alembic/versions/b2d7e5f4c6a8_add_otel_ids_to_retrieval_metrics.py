"""add_otel_ids_to_retrieval_metrics

Correlate memory retrieval metric rows with OTEL traces. Every
`memory.retrieve` span now writes its trace_id + span_id into the
corresponding retrieval_metrics row, so a slow/failed retrieval can be jumped
to in Jaeger from the admin dashboard (and vice versa).

Revision ID: b2d7e5f4c6a8
Revises: a1c7r8e5f9d2
Create Date: 2026-04-16 17:00:00.000000
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b2d7e5f4c6a8'
down_revision: Union[str, Sequence[str], None] = 'a1c7r8e5f9d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add trace correlation columns to retrieval_metrics.

    Stored as char-encoded hex (32 + 16 chars respectively) rather than
    bytea — simpler for dashboards/queries, and the row is small enough that
    the extra bytes are irrelevant.
    """
    op.add_column(
        'retrieval_metrics',
        sa.Column('otel_trace_id', sa.String(length=32), nullable=True),
    )
    op.add_column(
        'retrieval_metrics',
        sa.Column('otel_span_id', sa.String(length=16), nullable=True),
    )
    # Lookup by trace_id is the common "jump from Jaeger back to the metric"
    # query. Span_id doesn't need an index — it's read, not searched.
    op.create_index(
        'ix_retrieval_metrics_otel_trace_id',
        'retrieval_metrics',
        ['otel_trace_id'],
    )


def downgrade() -> None:
    op.drop_index('ix_retrieval_metrics_otel_trace_id', table_name='retrieval_metrics')
    op.drop_column('retrieval_metrics', 'otel_span_id')
    op.drop_column('retrieval_metrics', 'otel_trace_id')
