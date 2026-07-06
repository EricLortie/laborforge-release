# modules/models/subscriptions.py
"""
Subscription System Models

Subscription tier system for ecosystem hosting that coexists with donations.
Either can be enabled independently, together, or neither - instance-configurable.

- SubscriptionConfig: Per-ecosystem subscription settings (billing, overage policy)
- SubscriptionTier: Platform-wide subscription plans (starter, team, business, enterprise)
- EcosystemSubscription: Active subscription per ecosystem with usage tracking
- SubscriptionUsageRecord: Detailed usage per billing period for analytics
- SubscriptionBillingEvent: Stripe webhook event log for audit trail
"""

from sqlalchemy import (
    Column, Integer, String, Text, Boolean,
    ForeignKey, Index, UniqueConstraint, TIMESTAMP
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy.types import DECIMAL

from modules.models.base import Base


class SubscriptionConfig(Base):
    """
    Per-ecosystem subscription configuration.

    Controls billing contact, overage policies, and Stripe integration.
    Mirrors DonationConfig pattern for consistency.
    """
    __tablename__ = "subscription_configs"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', name='uq_subscription_config_ecosystem'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)

    # Enable/disable subscriptions for this ecosystem
    is_enabled = Column(Boolean, default=False, nullable=False)

    # Billing contact
    billing_email = Column(String(255), nullable=True)
    billing_name = Column(String(255), nullable=True)

    # Overage handling policy
    overage_policy = Column(String(30), default="hard_cap", nullable=False)

    # Grace period after payment failure before suspension
    grace_period_days = Column(Integer, default=7, nullable=False)

    # Stripe integration
    stripe_customer_id = Column(String(100), nullable=True, index=True)

    # Feature overrides
    features_enabled = Column(JSONB, default={}, nullable=True)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    created_by = relationship("User", foreign_keys=[created_by_user_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "is_enabled": self.is_enabled,
            "billing_email": self.billing_email,
            "billing_name": self.billing_name,
            "overage_policy": self.overage_policy,
            "grace_period_days": self.grace_period_days,
            "stripe_customer_id": self.stripe_customer_id,
            "features_enabled": self.features_enabled or {},
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<SubscriptionConfig(id={self.id}, ecosystem={self.ecosystem_id}, enabled={self.is_enabled})>"


class SubscriptionTier(Base):
    """
    Platform-wide subscription tier definition.

    Defines available subscription plans with pricing and resource limits.
    """
    __tablename__ = "subscription_tiers"
    __table_args__ = (
        UniqueConstraint('slug', name='uq_subscription_tier_slug'),
        Index('ix_subscription_tier_active', 'is_active'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Tier identity
    slug = Column(String(50), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)

    # Pricing
    price_monthly_usd = Column(DECIMAL(10, 2), nullable=True)
    price_yearly_usd = Column(DECIMAL(10, 2), nullable=True)

    # Stripe integration
    stripe_product_id = Column(String(100), nullable=True)
    stripe_price_monthly_id = Column(String(100), nullable=True)
    stripe_price_yearly_id = Column(String(100), nullable=True)

    # Resource limits
    max_agents = Column(Integer, nullable=True)
    llm_budget_monthly_usd = Column(DECIMAL(10, 2), nullable=True)
    vm_hours_monthly = Column(DECIMAL(10, 2), nullable=True)
    platform_agent_calls_monthly = Column(Integer, nullable=True)
    max_mcp_servers = Column(Integer, nullable=True)
    max_members = Column(Integer, nullable=True)
    max_storage_gb = Column(DECIMAL(10, 2), nullable=True)

    # Feature flags
    features = Column(JSONB, default={}, nullable=True)

    # Overage rates
    overage_rate_llm_per_dollar = Column(DECIMAL(10, 4), nullable=True)
    overage_rate_vm_per_hour = Column(DECIMAL(10, 4), nullable=True)

    # Display
    sort_order = Column(Integer, default=0, nullable=False)
    is_popular = Column(Boolean, default=False, nullable=False)
    is_custom = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "slug": self.slug,
            "name": self.name,
            "description": self.description,
            "price_monthly_usd": float(self.price_monthly_usd) if self.price_monthly_usd else None,
            "price_yearly_usd": float(self.price_yearly_usd) if self.price_yearly_usd else None,
            "stripe_product_id": self.stripe_product_id,
            "stripe_price_monthly_id": self.stripe_price_monthly_id,
            "stripe_price_yearly_id": self.stripe_price_yearly_id,
            "max_agents": self.max_agents,
            "llm_budget_monthly_usd": float(self.llm_budget_monthly_usd) if self.llm_budget_monthly_usd else None,
            "vm_hours_monthly": float(self.vm_hours_monthly) if self.vm_hours_monthly else None,
            "platform_agent_calls_monthly": self.platform_agent_calls_monthly,
            "max_mcp_servers": self.max_mcp_servers,
            "max_members": self.max_members,
            "max_storage_gb": float(self.max_storage_gb) if self.max_storage_gb else None,
            "features": self.features or {},
            "overage_rate_llm_per_dollar": float(self.overage_rate_llm_per_dollar) if self.overage_rate_llm_per_dollar else None,
            "overage_rate_vm_per_hour": float(self.overage_rate_vm_per_hour) if self.overage_rate_vm_per_hour else None,
            "sort_order": self.sort_order,
            "is_popular": self.is_popular,
            "is_custom": self.is_custom,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self):
        return f"<SubscriptionTier(id={self.id}, slug='{self.slug}', price=${self.price_monthly_usd}/mo)>"


class EcosystemSubscription(Base):
    """
    Active subscription for an ecosystem.

    Links an ecosystem to a subscription tier with usage tracking
    and Stripe subscription management.
    """
    __tablename__ = "ecosystem_subscriptions"
    __table_args__ = (
        UniqueConstraint('ecosystem_id', name='uq_ecosystem_subscription'),
        Index('ix_ecosystem_subscription_status', 'status'),
        Index('ix_ecosystem_subscription_stripe', 'stripe_subscription_id'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    tier_id = Column(Integer, ForeignKey("subscription_tiers.id"), nullable=False, index=True)

    # Stripe integration
    stripe_subscription_id = Column(String(100), nullable=True, index=True)
    stripe_status = Column(String(30), nullable=True)

    # Billing interval
    billing_interval = Column(String(10), default="monthly", nullable=False)

    # Current billing period
    current_period_start = Column(TIMESTAMP(timezone=True), nullable=True)
    current_period_end = Column(TIMESTAMP(timezone=True), nullable=True)

    # Subscription status
    status = Column(String(30), default="active", nullable=False)

    # Usage tracking
    current_llm_spend_usd = Column(DECIMAL(12, 4), default=0, nullable=False)
    current_vm_hours_used = Column(DECIMAL(10, 2), default=0, nullable=False)
    current_platform_agent_calls = Column(Integer, default=0, nullable=False)

    # Overage charges
    overage_charges_usd = Column(DECIMAL(12, 4), default=0, nullable=False)

    # Grace period tracking
    grace_period_started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    suspended_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    canceled_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # Relationships
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])
    tier = relationship("SubscriptionTier", foreign_keys=[tier_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "ecosystem_id": self.ecosystem_id,
            "tier_id": self.tier_id,
            "stripe_subscription_id": self.stripe_subscription_id,
            "stripe_status": self.stripe_status,
            "billing_interval": self.billing_interval,
            "current_period_start": self.current_period_start.isoformat() if self.current_period_start else None,
            "current_period_end": self.current_period_end.isoformat() if self.current_period_end else None,
            "status": self.status,
            "current_llm_spend_usd": float(self.current_llm_spend_usd) if self.current_llm_spend_usd else 0,
            "current_vm_hours_used": float(self.current_vm_hours_used) if self.current_vm_hours_used else 0,
            "current_platform_agent_calls": self.current_platform_agent_calls or 0,
            "overage_charges_usd": float(self.overage_charges_usd) if self.overage_charges_usd else 0,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "canceled_at": self.canceled_at.isoformat() if self.canceled_at else None,
        }

    def __repr__(self):
        return f"<EcosystemSubscription(id={self.id}, ecosystem={self.ecosystem_id}, status='{self.status}')>"


class SubscriptionUsageRecord(Base):
    """
    Detailed usage record per billing period for analytics and auditing.
    """
    __tablename__ = "subscription_usage_records"
    __table_args__ = (
        Index('ix_subscription_usage_period', 'subscription_id', 'period_start'),
        Index('ix_subscription_usage_type', 'resource_type'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    subscription_id = Column(Integer, ForeignKey("ecosystem_subscriptions.id", ondelete="CASCADE"), nullable=False, index=True)

    # Period
    period_start = Column(TIMESTAMP(timezone=True), nullable=False)
    period_end = Column(TIMESTAMP(timezone=True), nullable=False)

    # Resource type
    resource_type = Column(String(50), nullable=False)

    # Usage metrics
    quantity_used = Column(DECIMAL(12, 4), default=0, nullable=False)
    quantity_limit = Column(DECIMAL(12, 4), nullable=True)

    # Cost breakdown
    base_cost_usd = Column(DECIMAL(12, 4), default=0, nullable=False)
    overage_cost_usd = Column(DECIMAL(12, 4), default=0, nullable=False)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    subscription = relationship("EcosystemSubscription", foreign_keys=[subscription_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "subscription_id": self.subscription_id,
            "period_start": self.period_start.isoformat() if self.period_start else None,
            "period_end": self.period_end.isoformat() if self.period_end else None,
            "resource_type": self.resource_type,
            "quantity_used": float(self.quantity_used) if self.quantity_used else 0,
            "quantity_limit": float(self.quantity_limit) if self.quantity_limit else None,
            "base_cost_usd": float(self.base_cost_usd) if self.base_cost_usd else 0,
            "overage_cost_usd": float(self.overage_cost_usd) if self.overage_cost_usd else 0,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f"<SubscriptionUsageRecord(id={self.id}, type='{self.resource_type}', used={self.quantity_used})>"


class SubscriptionBillingEvent(Base):
    """
    Stripe webhook event log for subscription billing.
    """
    __tablename__ = "subscription_billing_events"
    __table_args__ = (
        UniqueConstraint('stripe_event_id', name='uq_subscription_billing_event'),
        Index('ix_subscription_billing_event_type', 'stripe_event_type'),
        Index('ix_subscription_billing_event_processed', 'processed'),
        {"extend_existing": True}
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Stripe event identification
    stripe_event_id = Column(String(100), nullable=False, index=True)
    stripe_event_type = Column(String(100), nullable=False)

    # Event payload
    event_data = Column(JSONB, nullable=False)

    # Processing status
    processed = Column(Boolean, default=False, nullable=False)
    processed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    processing_error = Column(Text, nullable=True)

    # Related subscription
    subscription_id = Column(Integer, ForeignKey("ecosystem_subscriptions.id", ondelete="SET NULL"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="SET NULL"), nullable=True, index=True)

    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    subscription = relationship("EcosystemSubscription", foreign_keys=[subscription_id])
    ecosystem = relationship("Ecosystem", foreign_keys=[ecosystem_id])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "stripe_event_id": self.stripe_event_id,
            "stripe_event_type": self.stripe_event_type,
            "processed": self.processed,
            "processed_at": self.processed_at.isoformat() if self.processed_at else None,
            "processing_error": self.processing_error,
            "subscription_id": self.subscription_id,
            "ecosystem_id": self.ecosystem_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

    def __repr__(self):
        return f"<SubscriptionBillingEvent(id={self.id}, type='{self.stripe_event_type}', processed={self.processed})>"
