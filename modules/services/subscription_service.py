"""
Subscription Service

Multi-tenant service for managing subscription configurations, tiers, and usage tracking.

This service provides:
- CRUD operations for subscription configs and tiers
- Subscription lifecycle management (create, change tier, cancel)
- Usage tracking and limit checking
- Integration with budget enforcement
"""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session
from sqlalchemy import and_

from modules.models import (
    SubscriptionConfig,
    SubscriptionTier,
    EcosystemSubscription,
    SubscriptionUsageRecord,
    Ecosystem,
    Agent,
)

logger = logging.getLogger(__name__)


class SubscriptionService:
    """
    Service for managing subscription system.

    Provides multi-tenant operations for subscription configuration,
    tier management, and usage tracking.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        user_id: Optional[int] = None,
    ):
        """
        Initialize the service.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem ID
            user_id: Optional user ID for attribution
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id

    # =========================================================================
    # CONFIG OPERATIONS
    # =========================================================================

    def get_config(self) -> Optional[SubscriptionConfig]:
        """
        Get subscription config for the current ecosystem.

        Returns:
            SubscriptionConfig if exists, None otherwise
        """
        return (
            self.db.query(SubscriptionConfig)
            .filter(SubscriptionConfig.ecosystem_id == self.ecosystem_id)
            .first()
        )

    def get_or_create_config(self) -> SubscriptionConfig:
        """
        Get existing config or create a new one.

        Returns:
            SubscriptionConfig (existing or newly created)
        """
        config = self.get_config()
        if config:
            return config

        config = SubscriptionConfig(
            ecosystem_id=self.ecosystem_id,
            is_enabled=False,
            created_by_user_id=self.user_id,
        )
        self.db.add(config)
        self.db.commit()
        self.db.refresh(config)
        logger.info(f"Created subscription config for ecosystem {self.ecosystem_id}")
        return config

    def update_config(self, **kwargs) -> SubscriptionConfig:
        """
        Update subscription config.

        Args:
            **kwargs: Fields to update

        Returns:
            Updated SubscriptionConfig
        """
        config = self.get_or_create_config()

        allowed_fields = {
            'is_enabled', 'billing_email', 'billing_name',
            'overage_policy', 'grace_period_days', 'features_enabled',
        }

        for key, value in kwargs.items():
            if key in allowed_fields:
                setattr(config, key, value)

        self.db.commit()
        self.db.refresh(config)
        logger.info(f"Updated subscription config {config.id}")
        return config

    # =========================================================================
    # TIER OPERATIONS (Platform-wide, not per-ecosystem)
    # =========================================================================

    def list_available_tiers(self, include_inactive: bool = False) -> List[SubscriptionTier]:
        """
        List all available subscription tiers.

        Args:
            include_inactive: Include inactive tiers

        Returns:
            List of SubscriptionTier
        """
        query = self.db.query(SubscriptionTier)

        if not include_inactive:
            query = query.filter(SubscriptionTier.is_active == True)

        return query.order_by(SubscriptionTier.sort_order, SubscriptionTier.price_monthly_usd).all()

    def get_tier_by_slug(self, slug: str) -> Optional[SubscriptionTier]:
        """
        Get a subscription tier by slug.

        Args:
            slug: Tier slug (e.g., 'starter', 'team')

        Returns:
            SubscriptionTier if found
        """
        return (
            self.db.query(SubscriptionTier)
            .filter(SubscriptionTier.slug == slug)
            .first()
        )

    def get_tier_by_id(self, tier_id: int) -> Optional[SubscriptionTier]:
        """
        Get a subscription tier by ID.

        Args:
            tier_id: Tier ID

        Returns:
            SubscriptionTier if found
        """
        return (
            self.db.query(SubscriptionTier)
            .filter(SubscriptionTier.id == tier_id)
            .first()
        )

    # =========================================================================
    # SUBSCRIPTION OPERATIONS
    # =========================================================================

    def get_active_subscription(self) -> Optional[EcosystemSubscription]:
        """
        Get the active subscription for this ecosystem.

        Returns:
            EcosystemSubscription if exists
        """
        return (
            self.db.query(EcosystemSubscription)
            .filter(EcosystemSubscription.ecosystem_id == self.ecosystem_id)
            .first()
        )

    def create_subscription(
        self,
        tier_id: int,
        billing_interval: str = "monthly",
        stripe_subscription_id: Optional[str] = None,
    ) -> EcosystemSubscription:
        """
        Create a new subscription for this ecosystem.

        Args:
            tier_id: Subscription tier ID
            billing_interval: 'monthly' or 'yearly'
            stripe_subscription_id: Stripe subscription ID if from Stripe checkout

        Returns:
            Created EcosystemSubscription

        Raises:
            ValueError: If subscription already exists
        """
        existing = self.get_active_subscription()
        if existing:
            raise ValueError(f"Ecosystem {self.ecosystem_id} already has a subscription")

        tier = self.get_tier_by_id(tier_id)
        if not tier:
            raise ValueError(f"Tier {tier_id} not found")

        now = datetime.now(timezone.utc)

        subscription = EcosystemSubscription(
            ecosystem_id=self.ecosystem_id,
            tier_id=tier_id,
            billing_interval=billing_interval,
            stripe_subscription_id=stripe_subscription_id,
            status="active",
            current_period_start=now,
            # Period end will be set by Stripe webhook
        )
        self.db.add(subscription)
        self.db.commit()
        self.db.refresh(subscription)

        # Sync budget limits from tier
        self._sync_budget_limits(subscription, tier)

        logger.info(
            f"Created subscription for ecosystem {self.ecosystem_id}: "
            f"tier={tier.slug}, interval={billing_interval}"
        )
        return subscription

    def change_tier(
        self,
        new_tier_id: int,
        immediate: bool = True,
    ) -> EcosystemSubscription:
        """
        Change the subscription tier.

        Args:
            new_tier_id: New tier ID
            immediate: Apply immediately (vs. at next billing cycle)

        Returns:
            Updated EcosystemSubscription

        Raises:
            ValueError: If no active subscription exists
        """
        subscription = self.get_active_subscription()
        if not subscription:
            raise ValueError(f"No subscription found for ecosystem {self.ecosystem_id}")

        new_tier = self.get_tier_by_id(new_tier_id)
        if not new_tier:
            raise ValueError(f"Tier {new_tier_id} not found")

        old_tier_id = subscription.tier_id
        subscription.tier_id = new_tier_id

        if immediate:
            # Reset usage counters when changing tier
            subscription.current_llm_spend_usd = Decimal("0")
            subscription.current_vm_hours_used = Decimal("0")
            subscription.current_platform_agent_calls = 0

            # Sync new budget limits
            self._sync_budget_limits(subscription, new_tier)

        self.db.commit()
        self.db.refresh(subscription)

        logger.info(
            f"Changed tier for ecosystem {self.ecosystem_id}: "
            f"{old_tier_id} -> {new_tier_id}"
        )
        return subscription

    def cancel_subscription(self, immediate: bool = False) -> EcosystemSubscription:
        """
        Cancel the subscription.

        Args:
            immediate: Cancel immediately (vs. at end of billing period)

        Returns:
            Updated EcosystemSubscription

        Raises:
            ValueError: If no active subscription exists
        """
        subscription = self.get_active_subscription()
        if not subscription:
            raise ValueError(f"No subscription found for ecosystem {self.ecosystem_id}")

        now = datetime.now(timezone.utc)
        subscription.canceled_at = now

        if immediate:
            subscription.status = "canceled"
        else:
            # Will be canceled at period end by Stripe webhook
            subscription.status = "active"  # Keep active until period ends

        self.db.commit()
        self.db.refresh(subscription)

        logger.info(
            f"Canceled subscription for ecosystem {self.ecosystem_id} "
            f"(immediate={immediate})"
        )
        return subscription

    # =========================================================================
    # USAGE TRACKING
    # =========================================================================

    def record_llm_usage(self, cost_usd: Decimal) -> None:
        """
        Record LLM cost usage against subscription.

        Args:
            cost_usd: Cost in USD
        """
        subscription = self.get_active_subscription()
        if not subscription or subscription.status != "active":
            return

        subscription.current_llm_spend_usd = (
            (subscription.current_llm_spend_usd or Decimal("0")) + cost_usd
        )
        self.db.commit()

    def record_vm_usage(self, hours: Decimal) -> None:
        """
        Record VM hours usage against subscription.

        Args:
            hours: VM hours used
        """
        subscription = self.get_active_subscription()
        if not subscription or subscription.status != "active":
            return

        subscription.current_vm_hours_used = (
            (subscription.current_vm_hours_used or Decimal("0")) + hours
        )
        self.db.commit()

    def record_platform_agent_call(self) -> None:
        """
        Record a platform agent call against subscription.
        """
        subscription = self.get_active_subscription()
        if not subscription or subscription.status != "active":
            return

        subscription.current_platform_agent_calls = (
            (subscription.current_platform_agent_calls or 0) + 1
        )
        self.db.commit()

    def get_current_usage(self) -> Dict[str, Any]:
        """
        Get current period usage for this ecosystem.

        Returns:
            Dict with usage metrics and limits
        """
        subscription = self.get_active_subscription()
        if not subscription:
            return {
                "has_subscription": False,
                "llm_spend_usd": 0,
                "vm_hours_used": 0,
                "platform_agent_calls": 0,
            }

        tier = subscription.tier

        return {
            "has_subscription": True,
            "tier_slug": tier.slug if tier else None,
            "status": subscription.status,
            "billing_interval": subscription.billing_interval,
            "current_period_start": subscription.current_period_start.isoformat() if subscription.current_period_start else None,
            "current_period_end": subscription.current_period_end.isoformat() if subscription.current_period_end else None,
            "llm_spend_usd": float(subscription.current_llm_spend_usd or 0),
            "llm_budget_usd": float(tier.llm_budget_monthly_usd) if tier and tier.llm_budget_monthly_usd else None,
            "llm_usage_pct": self._calc_usage_pct(
                subscription.current_llm_spend_usd,
                tier.llm_budget_monthly_usd if tier else None
            ),
            "vm_hours_used": float(subscription.current_vm_hours_used or 0),
            "vm_hours_limit": float(tier.vm_hours_monthly) if tier and tier.vm_hours_monthly else None,
            "vm_usage_pct": self._calc_usage_pct(
                subscription.current_vm_hours_used,
                tier.vm_hours_monthly if tier else None
            ),
            "platform_agent_calls": subscription.current_platform_agent_calls or 0,
            "platform_agent_calls_limit": tier.platform_agent_calls_monthly if tier else None,
            "platform_agent_usage_pct": self._calc_usage_pct(
                subscription.current_platform_agent_calls,
                tier.platform_agent_calls_monthly if tier else None
            ),
            "overage_charges_usd": float(subscription.overage_charges_usd or 0),
        }

    def _calc_usage_pct(self, used: Any, limit: Any) -> Optional[float]:
        """Calculate usage percentage."""
        if limit is None or limit == 0:
            return None
        if used is None:
            return 0.0
        return min(100.0, float(used) / float(limit) * 100)

    # =========================================================================
    # LIMIT CHECKING
    # =========================================================================

    def check_agent_limit(self) -> Tuple[bool, Optional[str]]:
        """
        Check if ecosystem can create more agents.

        Returns:
            Tuple of (allowed, reason_if_blocked)
        """
        subscription = self.get_active_subscription()
        if not subscription or subscription.status != "active":
            # No subscription = no limit (free tier behavior)
            return True, None

        tier = subscription.tier
        if not tier or tier.max_agents is None:
            # Unlimited agents
            return True, None

        # Count current agents
        agent_count = (
            self.db.query(Agent)
            .filter(
                Agent.ecosystem_id == self.ecosystem_id,
                Agent.is_platform_agent == False,
            )
            .count()
        )

        if agent_count >= tier.max_agents:
            return False, f"Agent limit reached: {agent_count}/{tier.max_agents}. Upgrade to create more agents."

        return True, None

    def check_llm_budget(self) -> Tuple[bool, Optional[str]]:
        """
        Check if ecosystem can make LLM calls.

        Returns:
            Tuple of (allowed, reason_if_blocked)
        """
        subscription = self.get_active_subscription()
        if not subscription or subscription.status != "active":
            return True, None

        tier = subscription.tier
        if not tier or tier.llm_budget_monthly_usd is None:
            return True, None

        config = self.get_config()
        overage_policy = config.overage_policy if config else "hard_cap"

        current_spend = subscription.current_llm_spend_usd or Decimal("0")
        if current_spend >= tier.llm_budget_monthly_usd:
            if overage_policy == "hard_cap":
                return False, f"LLM budget exceeded: ${current_spend}/${tier.llm_budget_monthly_usd}"

        return True, None

    def get_effective_limits(self) -> Dict[str, Any]:
        """
        Get effective resource limits for this ecosystem.

        Returns:
            Dict with all resource limits from subscription tier
        """
        subscription = self.get_active_subscription()
        if not subscription:
            return {
                "has_subscription": False,
                "max_agents": None,  # Unlimited
                "llm_budget_monthly_usd": None,
                "vm_hours_monthly": None,
                "platform_agent_calls_monthly": None,
                "max_mcp_servers": None,
                "max_members": None,
                "features": {},
            }

        tier = subscription.tier
        if not tier:
            return {"has_subscription": True, "tier_missing": True}

        return {
            "has_subscription": True,
            "tier_slug": tier.slug,
            "tier_name": tier.name,
            "max_agents": tier.max_agents,
            "llm_budget_monthly_usd": float(tier.llm_budget_monthly_usd) if tier.llm_budget_monthly_usd else None,
            "vm_hours_monthly": float(tier.vm_hours_monthly) if tier.vm_hours_monthly else None,
            "platform_agent_calls_monthly": tier.platform_agent_calls_monthly,
            "max_mcp_servers": tier.max_mcp_servers,
            "max_members": tier.max_members,
            "max_storage_gb": float(tier.max_storage_gb) if tier.max_storage_gb else None,
            "features": tier.features or {},
        }

    # =========================================================================
    # INTERNAL HELPERS
    # =========================================================================

    def _sync_budget_limits(
        self,
        subscription: EcosystemSubscription,
        tier: SubscriptionTier,
    ) -> None:
        """
        Sync budget limits from subscription tier to EcosystemBudget.

        This integrates with the existing budget enforcement system.
        """
        try:
            from modules.services.budget_enforcement_service import BudgetEnforcementService

            budget_service = BudgetEnforcementService(self.db)

            # Only sync if tier has LLM budget defined
            if tier.llm_budget_monthly_usd is not None:
                config = self.get_config()
                auto_halt = config.overage_policy == "hard_cap" if config else True

                budget_service.set_budget_limits(
                    ecosystem_id=self.ecosystem_id,
                    monthly_limit_usd=tier.llm_budget_monthly_usd,
                    auto_halt=auto_halt,
                    enabled=True,
                )
                logger.info(
                    f"Synced budget limit for ecosystem {self.ecosystem_id}: "
                    f"${tier.llm_budget_monthly_usd}/mo"
                )
        except Exception as e:
            logger.error(f"Failed to sync budget limits: {e}")


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================


def get_subscription_service(
    db: Session,
    ecosystem_id: int,
    user_id: Optional[int] = None,
) -> SubscriptionService:
    """
    Factory function to create a SubscriptionService.

    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        user_id: Optional user ID

    Returns:
        SubscriptionService instance
    """
    return SubscriptionService(db, ecosystem_id, user_id)
