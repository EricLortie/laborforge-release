"""add classification_patterns to ecosystem_commitments

Revision ID: db663ab85fa2
Revises: b4d9c2e7f1a8
Create Date: 2026-06-01 14:14:22.538898

Adds a JSONB column to ``ecosystem_commitments`` that holds the
no-LLM auto-classifier's keyword patterns for the commitment_type
this row represents. Co-located with body / grounded_in so patterns
version with the commitment they classify. Nullable: rows without
patterns fall back to the hardcoded defaults in
``modules.services.condition_auto_classifier_service``.

Trim notes: autogenerate also picked up unrelated drift (an index
backfill on condition_resolutions, a VARCHAR-vs-String type-change on
comms_strategy_dispatch_log.intent_id, etc). Those are real but
out-of-scope for this PR — left for a dedicated drift-cleanup
migration so this one stays narrowly about classification_patterns.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'db663ab85fa2'
down_revision: Union[str, Sequence[str], None] = 'b4d9c2e7f1a8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add classification_patterns JSONB column to ecosystem_commitments."""
    op.add_column(
        'ecosystem_commitments',
        sa.Column(
            'classification_patterns',
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    """Drop classification_patterns column."""
    op.drop_column('ecosystem_commitments', 'classification_patterns')
