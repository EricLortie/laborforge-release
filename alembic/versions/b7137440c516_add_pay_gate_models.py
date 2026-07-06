"""add pay-gate models

Adds the persistence layer for the pay-gate primitive (PR #478):

* ``payment_gate_requests`` table — one row per gated payment
  evaluation. Lifecycle: pending | paid | placeholder_acknowledged |
  cancelled | expired | errored. Parallel shape to
  ``tool_approval_requests`` (PR #458's approval-gate primitive).
* Six ``payment_*`` columns on ``mcp_discovered_tools`` — populated
  at discovery time from the @mcp_tool decorator's payment metadata,
  read at call time by the dispatcher to route through
  ``PaymentGateService.gate_payment_call``.

The autogenerate run also surfaced unrelated local-DB drift (indexes,
FKs, a varchar-width alter on comms_strategy_dispatch_log). Those
changes are NOT part of this PR — they're a different ticket. They've
been stripped from this migration so the file only contains the
pay-gate additions. On a CI / production DB with all main-line
migrations actually applied, autogen would emit just these.

Revision ID: b7137440c516
Revises: db663ab85fa2
Create Date: 2026-06-01 16:01:36.717593

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b7137440c516'
down_revision: Union[str, Sequence[str], None] = 'db663ab85fa2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # ------------------------------------------------------------------
    # payment_gate_requests — one row per gated payment evaluation.
    # ------------------------------------------------------------------
    op.create_table(
        'payment_gate_requests',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('request_id', sa.String(length=64), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('agent_id', sa.Integer(), nullable=True),
        sa.Column('conversation_id', sa.Integer(), nullable=True),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('guest_session_id', sa.String(length=128), nullable=True),
        sa.Column('tool_name', sa.String(length=255), nullable=True),
        sa.Column('server_name', sa.String(length=255), nullable=True),
        sa.Column('output_key', sa.String(length=255), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('amount_cents', sa.Integer(), nullable=False),
        sa.Column('currency_code', sa.String(length=8), server_default='usd', nullable=False),
        sa.Column('basis', sa.String(length=32), server_default='flat', nullable=False),
        sa.Column('basis_detail', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=32), server_default='pending', nullable=False),
        sa.Column('decision_source', sa.String(length=32), nullable=True),
        sa.Column('decision_reason', sa.Text(), nullable=True),
        sa.Column('payment_provider', sa.String(length=32), nullable=True),
        sa.Column('payment_provider_reference', sa.String(length=255), nullable=True),
        sa.Column('payment_received_cents', sa.Integer(), nullable=True),
        sa.Column('requested_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tags', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('payment_metadata', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_payment_gate_requests_agent_id'), 'payment_gate_requests', ['agent_id'], unique=False)
    op.create_index('ix_payment_gate_requests_agent_status', 'payment_gate_requests', ['agent_id', 'status'], unique=False)
    op.create_index('ix_payment_gate_requests_conversation', 'payment_gate_requests', ['conversation_id'], unique=False)
    op.create_index(op.f('ix_payment_gate_requests_ecosystem_id'), 'payment_gate_requests', ['ecosystem_id'], unique=False)
    op.create_index('ix_payment_gate_requests_ecosystem_status', 'payment_gate_requests', ['ecosystem_id', 'status'], unique=False)
    op.create_index('ix_payment_gate_requests_expires_at', 'payment_gate_requests', ['expires_at'], unique=False)
    op.create_index('ix_payment_gate_requests_guest', 'payment_gate_requests', ['guest_session_id'], unique=False)
    op.create_index('ix_payment_gate_requests_request_id', 'payment_gate_requests', ['request_id'], unique=True)
    op.create_index('ix_payment_gate_requests_user', 'payment_gate_requests', ['user_id'], unique=False)

    # ------------------------------------------------------------------
    # mcp_discovered_tools — six payment_* columns mirror approval_*.
    # Populated by tool_discovery._sync_tools_to_database at discovery
    # time from _meta.laborforge.payment on the wire.
    # ------------------------------------------------------------------
    op.add_column('mcp_discovered_tools', sa.Column('payment_required', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('mcp_discovered_tools', sa.Column('payment_cents', sa.Integer(), nullable=True))
    op.add_column('mcp_discovered_tools', sa.Column('payment_currency', sa.String(length=8), nullable=True))
    op.add_column('mcp_discovered_tools', sa.Column('payment_description', sa.Text(), nullable=True))
    op.add_column('mcp_discovered_tools', sa.Column('payment_basis', sa.String(length=32), nullable=True))
    op.add_column('mcp_discovered_tools', sa.Column('payment_tags', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('mcp_discovered_tools', 'payment_tags')
    op.drop_column('mcp_discovered_tools', 'payment_basis')
    op.drop_column('mcp_discovered_tools', 'payment_description')
    op.drop_column('mcp_discovered_tools', 'payment_currency')
    op.drop_column('mcp_discovered_tools', 'payment_cents')
    op.drop_column('mcp_discovered_tools', 'payment_required')
    op.drop_index('ix_payment_gate_requests_user', table_name='payment_gate_requests')
    op.drop_index('ix_payment_gate_requests_request_id', table_name='payment_gate_requests')
    op.drop_index('ix_payment_gate_requests_guest', table_name='payment_gate_requests')
    op.drop_index('ix_payment_gate_requests_expires_at', table_name='payment_gate_requests')
    op.drop_index('ix_payment_gate_requests_ecosystem_status', table_name='payment_gate_requests')
    op.drop_index(op.f('ix_payment_gate_requests_ecosystem_id'), table_name='payment_gate_requests')
    op.drop_index('ix_payment_gate_requests_conversation', table_name='payment_gate_requests')
    op.drop_index('ix_payment_gate_requests_agent_status', table_name='payment_gate_requests')
    op.drop_index(op.f('ix_payment_gate_requests_agent_id'), table_name='payment_gate_requests')
    op.drop_table('payment_gate_requests')
