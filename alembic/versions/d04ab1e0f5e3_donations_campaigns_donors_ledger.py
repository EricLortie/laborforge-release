"""donations: campaigns, donors, ledger; tier recurrence, crypto fields, stripe connect cols

Revision ID: d04ab1e0f5e3
Revises: 348dbca685ab
Create Date: 2026-05-09 00:00:00.000000

Foundation for tenant donation campaigns + crypto-ready ledger + donor wall.

This migration is intentionally additive only. It:
  - Adds 3 new tables (donation_campaigns, donation_donors, donation_ledger_entries)
  - Adds 7 new columns to existing tables (donation_tiers, payment_providers, ecosystems)
  - Adds indexes following post-chunk-1b convention (ecosystem_id indexed,
    FKs to ecosystems use ON DELETE CASCADE)

Chained off chunk 1b (348dbca685ab) — was originally authored against
chunk 1 (851d05854240) but rebased to land cleanly after chunks 1b/2/3
merged on main. No DDL conflicts: chunk 1b adds CASCADE+indexes to
*existing* donation tables (donation_configs, donation_events) which
this migration does NOT modify. New tables defined here already use the
same CASCADE convention 1b is enforcing.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'd04ab1e0f5e3'
down_revision: Union[str, Sequence[str], None] = '348dbca685ab'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # ------------------------------------------------------------------
    # 1. Additive columns on existing tables
    # ------------------------------------------------------------------
    # DonationTier — recurrence interval ("once" | "weekly" | "monthly" | "yearly")
    op.add_column(
        'donation_tiers',
        sa.Column('recurrence_interval', sa.String(length=20), nullable=False, server_default='once'),
    )

    # PaymentProvider — crypto fields (wallet address, chain, QR-code URI).
    # All nullable: non-crypto providers leave these NULL.
    op.add_column('payment_providers', sa.Column('wallet_address', sa.String(length=200), nullable=True))
    op.add_column('payment_providers', sa.Column('wallet_chain', sa.String(length=50), nullable=True))
    op.add_column('payment_providers', sa.Column('qr_code_uri', sa.String(length=1000), nullable=True))

    # Ecosystem — Stripe Connect groundwork (dormant; UI for onboarding ships later).
    op.add_column('ecosystems', sa.Column('stripe_connected_account_id', sa.String(length=64), nullable=True))
    op.add_column('ecosystems', sa.Column('stripe_connected_account_status', sa.String(length=20), nullable=True))
    op.add_column('ecosystems', sa.Column('platform_donation_fee_bps', sa.Integer(), nullable=True))
    op.create_index(
        op.f('ix_ecosystems_stripe_connected_account_id'),
        'ecosystems',
        ['stripe_connected_account_id'],
        unique=False,
    )

    # ------------------------------------------------------------------
    # 2. donation_campaigns
    # ------------------------------------------------------------------
    op.create_table(
        'donation_campaigns',
        sa.Column('id', sa.Integer(), nullable=False, autoincrement=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('slug', sa.String(length=80), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('image_url', sa.String(length=500), nullable=True),
        sa.Column('target_amount', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('currency', sa.String(length=3), nullable=False, server_default='USD'),
        sa.Column('starts_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('ends_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('theme_color', sa.String(length=20), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('is_featured', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('sort_order', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('stretch_goals', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('total_raised_cached', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0'),
        sa.Column('donor_count_cached', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_donation_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('created_by_user_id', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('ecosystem_id', 'slug', name='uq_donation_campaign_eco_slug'),
    )
    op.create_index(
        op.f('ix_donation_campaigns_ecosystem_id'), 'donation_campaigns', ['ecosystem_id'], unique=False
    )
    op.create_index(
        'ix_donation_campaigns_active', 'donation_campaigns', ['ecosystem_id', 'is_active'], unique=False
    )

    # ------------------------------------------------------------------
    # 3. donation_donors
    # ------------------------------------------------------------------
    op.create_table(
        'donation_donors',
        sa.Column('id', sa.Integer(), nullable=False, autoincrement=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('display_name', sa.String(length=120), nullable=True),
        sa.Column('email', sa.String(length=255), nullable=True),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('message', sa.Text(), nullable=True),
        sa.Column('public_attribution', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('show_amount', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('wants_tax_receipt', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('receipt_address', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            'total_donated_usd_cached', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0'
        ),
        sa.Column('donation_count_cached', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('first_donation_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('last_donation_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('ecosystem_id', 'email', name='uq_donation_donor_eco_email'),
    )
    op.create_index(
        op.f('ix_donation_donors_ecosystem_id'), 'donation_donors', ['ecosystem_id'], unique=False
    )
    op.create_index(op.f('ix_donation_donors_email'), 'donation_donors', ['email'], unique=False)
    op.create_index(op.f('ix_donation_donors_user_id'), 'donation_donors', ['user_id'], unique=False)
    op.create_index(
        'ix_donation_donors_eco_total',
        'donation_donors',
        ['ecosystem_id', 'total_donated_usd_cached'],
        unique=False,
    )

    # ------------------------------------------------------------------
    # 4. donation_ledger_entries
    # ------------------------------------------------------------------
    op.create_table(
        'donation_ledger_entries',
        sa.Column('id', sa.Integer(), nullable=False, autoincrement=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('donor_id', sa.Integer(), nullable=True),
        sa.Column('campaign_id', sa.Integer(), nullable=True),
        sa.Column('tier_id', sa.Integer(), nullable=True),
        sa.Column('provider_id', sa.Integer(), nullable=True),
        sa.Column('donation_event_id', sa.Integer(), nullable=True),
        sa.Column('provider_type', sa.String(length=50), nullable=False),
        sa.Column('external_transaction_id', sa.String(length=255), nullable=False),
        # 8 decimals so ETH/BTC/SOL precision survives without lossy casts
        sa.Column('gross_amount', sa.Numeric(precision=20, scale=8), nullable=False),
        sa.Column('currency', sa.String(length=10), nullable=False),
        sa.Column('fx_rate_to_usd', sa.Numeric(precision=20, scale=8), nullable=True),
        sa.Column('gross_amount_usd', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column(
            'provider_fee_usd', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0'
        ),
        sa.Column(
            'platform_fee_usd', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0'
        ),
        sa.Column(
            'tenant_payout_usd', sa.Numeric(precision=12, scale=2), nullable=False, server_default='0'
        ),
        sa.Column('is_recurring', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('subscription_external_id', sa.String(length=255), nullable=True),
        sa.Column('state', sa.String(length=20), nullable=False, server_default='pending'),
        sa.Column('settled_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('refunded_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('refund_reason', sa.Text(), nullable=True),
        sa.Column('receipt_number', sa.String(length=40), nullable=True),
        sa.Column('receipt_issued_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('settlement_metadata', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.text('now()')),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['donor_id'], ['donation_donors.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['campaign_id'], ['donation_campaigns.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['tier_id'], ['donation_tiers.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['provider_id'], ['payment_providers.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['donation_event_id'], ['donation_events.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'provider_type', 'external_transaction_id', name='uq_donation_ledger_provider_txn'
        ),
        sa.UniqueConstraint('receipt_number', name='uq_donation_ledger_receipt_number'),
    )
    op.create_index(
        op.f('ix_donation_ledger_entries_ecosystem_id'),
        'donation_ledger_entries',
        ['ecosystem_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_donation_ledger_entries_state'), 'donation_ledger_entries', ['state'], unique=False
    )
    op.create_index(
        op.f('ix_donation_ledger_entries_subscription_external_id'),
        'donation_ledger_entries',
        ['subscription_external_id'],
        unique=False,
    )
    op.create_index(
        'ix_donation_ledger_eco_state_settled',
        'donation_ledger_entries',
        ['ecosystem_id', 'state', 'settled_at'],
        unique=False,
    )
    op.create_index(
        'ix_donation_ledger_eco_campaign',
        'donation_ledger_entries',
        ['ecosystem_id', 'campaign_id'],
        unique=False,
    )
    op.create_index(
        'ix_donation_ledger_donor', 'donation_ledger_entries', ['donor_id'], unique=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    # donation_ledger_entries
    op.drop_index('ix_donation_ledger_donor', table_name='donation_ledger_entries')
    op.drop_index('ix_donation_ledger_eco_campaign', table_name='donation_ledger_entries')
    op.drop_index('ix_donation_ledger_eco_state_settled', table_name='donation_ledger_entries')
    op.drop_index(
        op.f('ix_donation_ledger_entries_subscription_external_id'),
        table_name='donation_ledger_entries',
    )
    op.drop_index(op.f('ix_donation_ledger_entries_state'), table_name='donation_ledger_entries')
    op.drop_index(
        op.f('ix_donation_ledger_entries_ecosystem_id'), table_name='donation_ledger_entries'
    )
    op.drop_table('donation_ledger_entries')

    # donation_donors
    op.drop_index('ix_donation_donors_eco_total', table_name='donation_donors')
    op.drop_index(op.f('ix_donation_donors_user_id'), table_name='donation_donors')
    op.drop_index(op.f('ix_donation_donors_email'), table_name='donation_donors')
    op.drop_index(op.f('ix_donation_donors_ecosystem_id'), table_name='donation_donors')
    op.drop_table('donation_donors')

    # donation_campaigns
    op.drop_index('ix_donation_campaigns_active', table_name='donation_campaigns')
    op.drop_index(op.f('ix_donation_campaigns_ecosystem_id'), table_name='donation_campaigns')
    op.drop_table('donation_campaigns')

    # ecosystems columns
    op.drop_index(op.f('ix_ecosystems_stripe_connected_account_id'), table_name='ecosystems')
    op.drop_column('ecosystems', 'platform_donation_fee_bps')
    op.drop_column('ecosystems', 'stripe_connected_account_status')
    op.drop_column('ecosystems', 'stripe_connected_account_id')

    # payment_providers columns
    op.drop_column('payment_providers', 'qr_code_uri')
    op.drop_column('payment_providers', 'wallet_chain')
    op.drop_column('payment_providers', 'wallet_address')

    # donation_tiers columns
    op.drop_column('donation_tiers', 'recurrence_interval')
