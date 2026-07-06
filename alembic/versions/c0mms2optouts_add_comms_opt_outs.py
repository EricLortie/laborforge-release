"""add_comms_opt_outs

Revision ID: c0mms2optouts
Revises: c0mms1plumbing
Create Date: 2026-04-25 00:00:00.000000

Recipient-level opt-out registry for outbound comms.

See docs/architecture/EXTERNAL_COMMS_PRODUCTION_HARDENING.md item P0-1.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c0mms2optouts'
down_revision: Union[str, Sequence[str], None] = 'c0mms1plumbing'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'comms_opt_outs',
        sa.Column('id', sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('channel', sa.String(length=32), nullable=False,
                  comment="'sms' | 'whatsapp' | 'email' | etc."),
        sa.Column('recipient_address', sa.String(length=255), nullable=False,
                  comment='E.164 for phone channels, lowercase for email, chat_id for telegram.'),
        sa.Column('opted_out_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.Column('source', sa.String(length=32), server_default=sa.text("'inbound_keyword'"),
                  nullable=False, comment="'inbound_keyword' | 'admin' | 'webhook' | 'api'"),
        sa.Column('reason', sa.String(length=255), nullable=True),
        sa.Column('inbound_message_id', sa.String(length=128), nullable=True),
        sa.Column('revoked_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('revoked_source', sa.String(length=32), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.UniqueConstraint(
            'ecosystem_id', 'channel', 'recipient_address',
            name='uq_comms_opt_out_recipient',
        ),
    )
    op.create_index(
        'idx_comms_opt_out_lookup', 'comms_opt_outs',
        ['ecosystem_id', 'channel', 'recipient_address'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index('idx_comms_opt_out_lookup', table_name='comms_opt_outs')
    op.drop_table('comms_opt_outs')
