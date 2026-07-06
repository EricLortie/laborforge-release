"""add gapless_sequences table

Creates the platform's gapless ordered-integer issuance primitive
(see ``docs/architecture/GAPLESS_SEQUENCES_PLAN.md`` from PR #483).

Single new table — ``gapless_sequences`` — per-ecosystem,
per-purpose monotonic counter consumed by
:class:`GaplessSequenceService`. Donation receipts (PR adding this
migration), subscription invoices (Phase B), per-action receipts
(Phase C), audit logs all draw from the same primitive.

The columns + unique constraint + composite index match the
SQLAlchemy model in ``modules/models/gapless_sequence.py``. Unique
on ``(ecosystem_id, sequence_kind, period_key)`` so the same
(eco, kind) can have parallel sequences when ``period_key``
restarts (e.g. yearly restart for donation receipts).

The autogenerate run also surfaced unrelated local-DB drift
(indexes/FKs from earlier PRs not actually applied locally, a
varchar-width alter on ``comms_strategy_dispatch_log``). Those
have been stripped from this migration — they're separate
tickets and would land idempotently on a CI / production DB with
all main-line migrations applied. Same trim as PR #479 did.

Note on #483 history: the foundation PR introduced the
GaplessSequence model + service but the autogen step was
deferred (worktree restriction at the time). This migration
backfills that gap as part of the first PR that actually USES
the sequencer (donation receipt issuance via
:class:`DonationReceiptService`).

Revision ID: afcbca27c524
Revises: b7137440c516
Create Date: 2026-06-02 11:05:45.877234

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'afcbca27c524'
down_revision: Union[str, Sequence[str], None] = 'b7137440c516'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'gapless_sequences',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('sequence_kind', sa.String(length=64), nullable=False),
        sa.Column('period_key', sa.String(length=32), nullable=False),
        sa.Column('current_value', sa.BigInteger(), nullable=False),
        sa.Column('last_issued_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_consumer_ref', sa.String(length=128), nullable=True),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'ecosystem_id', 'sequence_kind', 'period_key',
            name='uq_gapless_sequence_eco_kind_period',
        ),
    )
    op.create_index(
        'ix_gapless_sequence_eco_kind',
        'gapless_sequences',
        ['ecosystem_id', 'sequence_kind'],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_gapless_sequence_eco_kind', table_name='gapless_sequences')
    op.drop_table('gapless_sequences')
