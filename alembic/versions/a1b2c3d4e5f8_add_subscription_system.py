"""add subscription system

Revision ID: a1b2c3d4e5f8
Revises: d8e494cc7d9f
Create Date: 2026-03-07 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f8'
down_revision: Union[str, Sequence[str], None] = 'd8e494cc7d9f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Create subscription_tiers table (platform-wide tiers)
    op.create_table('subscription_tiers',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('slug', sa.String(length=50), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('price_monthly_usd', sa.DECIMAL(precision=10, scale=2), nullable=True),
        sa.Column('price_yearly_usd', sa.DECIMAL(precision=10, scale=2), nullable=True),
        sa.Column('stripe_product_id', sa.String(length=100), nullable=True),
        sa.Column('stripe_price_monthly_id', sa.String(length=100), nullable=True),
        sa.Column('stripe_price_yearly_id', sa.String(length=100), nullable=True),
        sa.Column('max_agents', sa.Integer(), nullable=True),
        sa.Column('llm_budget_monthly_usd', sa.DECIMAL(precision=10, scale=2), nullable=True),
        sa.Column('vm_hours_monthly', sa.DECIMAL(precision=10, scale=2), nullable=True),
        sa.Column('platform_agent_calls_monthly', sa.Integer(), nullable=True),
        sa.Column('max_mcp_servers', sa.Integer(), nullable=True),
        sa.Column('max_members', sa.Integer(), nullable=True),
        sa.Column('max_storage_gb', sa.DECIMAL(precision=10, scale=2), nullable=True),
        sa.Column('features', sa.JSON(), nullable=True),
        sa.Column('overage_rate_llm_per_dollar', sa.DECIMAL(precision=10, scale=4), nullable=True),
        sa.Column('overage_rate_vm_per_hour', sa.DECIMAL(precision=10, scale=4), nullable=True),
        sa.Column('sort_order', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('is_popular', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('is_custom', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('slug', name='uq_subscription_tier_slug')
    )
    op.create_index(op.f('ix_subscription_tiers_slug'), 'subscription_tiers', ['slug'], unique=False)
    op.create_index('ix_subscription_tier_active', 'subscription_tiers', ['is_active'], unique=False)

    # Create subscription_configs table (per-ecosystem config)
    op.create_table('subscription_configs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('is_enabled', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('billing_email', sa.String(length=255), nullable=True),
        sa.Column('billing_name', sa.String(length=255), nullable=True),
        sa.Column('overage_policy', sa.String(length=30), nullable=False, server_default='hard_cap'),
        sa.Column('grace_period_days', sa.Integer(), nullable=False, server_default='7'),
        sa.Column('stripe_customer_id', sa.String(length=100), nullable=True),
        sa.Column('features_enabled', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_by_user_id', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('ecosystem_id', name='uq_subscription_config_ecosystem')
    )
    op.create_index(op.f('ix_subscription_configs_ecosystem_id'), 'subscription_configs', ['ecosystem_id'], unique=False)
    op.create_index(op.f('ix_subscription_configs_stripe_customer_id'), 'subscription_configs', ['stripe_customer_id'], unique=False)

    # Create ecosystem_subscriptions table (active subscription per ecosystem)
    op.create_table('ecosystem_subscriptions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('tier_id', sa.Integer(), nullable=False),
        sa.Column('stripe_subscription_id', sa.String(length=100), nullable=True),
        sa.Column('stripe_status', sa.String(length=30), nullable=True),
        sa.Column('billing_interval', sa.String(length=10), nullable=False, server_default='monthly'),
        sa.Column('current_period_start', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('current_period_end', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('status', sa.String(length=30), nullable=False, server_default='active'),
        sa.Column('current_llm_spend_usd', sa.DECIMAL(precision=12, scale=4), nullable=False, server_default='0'),
        sa.Column('current_vm_hours_used', sa.DECIMAL(precision=10, scale=2), nullable=False, server_default='0'),
        sa.Column('current_platform_agent_calls', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('overage_charges_usd', sa.DECIMAL(precision=12, scale=4), nullable=False, server_default='0'),
        sa.Column('grace_period_started_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('suspended_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('canceled_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ),
        sa.ForeignKeyConstraint(['tier_id'], ['subscription_tiers.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('ecosystem_id', name='uq_ecosystem_subscription')
    )
    op.create_index(op.f('ix_ecosystem_subscriptions_ecosystem_id'), 'ecosystem_subscriptions', ['ecosystem_id'], unique=False)
    op.create_index(op.f('ix_ecosystem_subscriptions_tier_id'), 'ecosystem_subscriptions', ['tier_id'], unique=False)
    op.create_index('ix_ecosystem_subscription_status', 'ecosystem_subscriptions', ['status'], unique=False)
    op.create_index('ix_ecosystem_subscription_stripe', 'ecosystem_subscriptions', ['stripe_subscription_id'], unique=False)

    # Create subscription_usage_records table (detailed usage per billing period)
    op.create_table('subscription_usage_records',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('subscription_id', sa.Integer(), nullable=False),
        sa.Column('period_start', sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column('period_end', sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column('resource_type', sa.String(length=50), nullable=False),
        sa.Column('quantity_used', sa.DECIMAL(precision=12, scale=4), nullable=False, server_default='0'),
        sa.Column('quantity_limit', sa.DECIMAL(precision=12, scale=4), nullable=True),
        sa.Column('base_cost_usd', sa.DECIMAL(precision=12, scale=4), nullable=False, server_default='0'),
        sa.Column('overage_cost_usd', sa.DECIMAL(precision=12, scale=4), nullable=False, server_default='0'),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['subscription_id'], ['ecosystem_subscriptions.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_subscription_usage_records_subscription_id'), 'subscription_usage_records', ['subscription_id'], unique=False)
    op.create_index('ix_subscription_usage_period', 'subscription_usage_records', ['subscription_id', 'period_start'], unique=False)
    op.create_index('ix_subscription_usage_type', 'subscription_usage_records', ['resource_type'], unique=False)

    # Create subscription_billing_events table (Stripe webhook events)
    op.create_table('subscription_billing_events',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('stripe_event_id', sa.String(length=100), nullable=False),
        sa.Column('stripe_event_type', sa.String(length=100), nullable=False),
        sa.Column('event_data', sa.JSON(), nullable=False),
        sa.Column('processed', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('processed_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column('processing_error', sa.Text(), nullable=True),
        sa.Column('subscription_id', sa.Integer(), nullable=True),
        sa.Column('ecosystem_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['subscription_id'], ['ecosystem_subscriptions.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('stripe_event_id', name='uq_subscription_billing_event')
    )
    op.create_index(op.f('ix_subscription_billing_events_stripe_event_id'), 'subscription_billing_events', ['stripe_event_id'], unique=False)
    op.create_index('ix_subscription_billing_event_type', 'subscription_billing_events', ['stripe_event_type'], unique=False)
    op.create_index('ix_subscription_billing_event_processed', 'subscription_billing_events', ['processed'], unique=False)

    # Add platform agent tracking columns to unified_cost_records
    op.add_column('unified_cost_records', sa.Column('initiating_ecosystem_id', sa.Integer(), nullable=True))
    op.add_column('unified_cost_records', sa.Column('is_platform_agent_call', sa.Boolean(), nullable=False, server_default='false'))
    op.create_foreign_key(
        'fk_unified_cost_records_initiating_ecosystem',
        'unified_cost_records',
        'ecosystems',
        ['initiating_ecosystem_id'],
        ['id'],
        ondelete='SET NULL'
    )
    op.create_index('ix_unified_cost_records_initiating_ecosystem_id', 'unified_cost_records', ['initiating_ecosystem_id'], unique=False)
    op.create_index('ix_unified_cost_records_is_platform_agent_call', 'unified_cost_records', ['is_platform_agent_call'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    # Remove platform agent tracking columns from unified_cost_records
    op.drop_index('ix_unified_cost_records_is_platform_agent_call', table_name='unified_cost_records')
    op.drop_index('ix_unified_cost_records_initiating_ecosystem_id', table_name='unified_cost_records')
    op.drop_constraint('fk_unified_cost_records_initiating_ecosystem', 'unified_cost_records', type_='foreignkey')
    op.drop_column('unified_cost_records', 'is_platform_agent_call')
    op.drop_column('unified_cost_records', 'initiating_ecosystem_id')

    # Drop subscription_billing_events
    op.drop_index('ix_subscription_billing_event_processed', table_name='subscription_billing_events')
    op.drop_index('ix_subscription_billing_event_type', table_name='subscription_billing_events')
    op.drop_index(op.f('ix_subscription_billing_events_stripe_event_id'), table_name='subscription_billing_events')
    op.drop_table('subscription_billing_events')

    # Drop subscription_usage_records
    op.drop_index('ix_subscription_usage_type', table_name='subscription_usage_records')
    op.drop_index('ix_subscription_usage_period', table_name='subscription_usage_records')
    op.drop_index(op.f('ix_subscription_usage_records_subscription_id'), table_name='subscription_usage_records')
    op.drop_table('subscription_usage_records')

    # Drop ecosystem_subscriptions
    op.drop_index('ix_ecosystem_subscription_stripe', table_name='ecosystem_subscriptions')
    op.drop_index('ix_ecosystem_subscription_status', table_name='ecosystem_subscriptions')
    op.drop_index(op.f('ix_ecosystem_subscriptions_tier_id'), table_name='ecosystem_subscriptions')
    op.drop_index(op.f('ix_ecosystem_subscriptions_ecosystem_id'), table_name='ecosystem_subscriptions')
    op.drop_table('ecosystem_subscriptions')

    # Drop subscription_configs
    op.drop_index(op.f('ix_subscription_configs_stripe_customer_id'), table_name='subscription_configs')
    op.drop_index(op.f('ix_subscription_configs_ecosystem_id'), table_name='subscription_configs')
    op.drop_table('subscription_configs')

    # Drop subscription_tiers
    op.drop_index('ix_subscription_tier_active', table_name='subscription_tiers')
    op.drop_index(op.f('ix_subscription_tiers_slug'), table_name='subscription_tiers')
    op.drop_table('subscription_tiers')
