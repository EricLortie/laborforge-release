"""
Subscription Enforcement Service

Enforces subscription-level resource limits:
- Agent creation limits
- LLM budget limits
- VM quota limits
- Platform agent call limits

Integrates with the subscription system to check and enforce limits
before resource-consuming operations.
"""

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from modules.models import (
    SubscriptionConfig,
    SubscriptionTier,
    EcosystemSubscription,
    Ecosystem,
    Agent,
)

logger = logging.getLogger(__name__)


class SubscriptionEnforcementService:
    """
    Service for enforcing subscription limits.

    Provides checks before resource-consuming operations and
    handles grace periods and suspensions.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
    ):
        """
        Initialize the service.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem ID
        """
        self.db = db
        self.ecosystem_id = ecosystem_id

    # =========================================================================
    # LIMIT CHECKS
    # =========================================================================

    def check_can_create_agent(self) -> Tuple[bool, Optional[str]]:
        """
        Check if ecosystem can create a new agent.

        Returns:
            Tuple of (allowed, reason_if_blocked)
        """
        subscription = self._get_subscription()
        if not subscription:
            # No subscription = no limit (free tier)
            return True, None

        if subscription.status not in ("active", "trialing"):
            return False, f"Subscription is {subscription.status}. Please update your payment method."

        tier = subscription.tier
        if not tier or tier.max_agents is None:
            # Unlimited agents
            return True, None

        # Count current non-system agents
        agent_count = (
            self.db.query(Agent)
            .filter(
                Agent.ecosystem_id == self.ecosystem_id,
                Agent.is_platform_agent == False,
            )
            .count()
        )

        if agent_count >= tier.max_agents:
            return False, (
                f"Agent limit reached ({agent_count}/{tier.max_agents}). "
                f"Upgrade your subscription to create more agents."
            )

        return True, None

    def check_can_make_llm_call(self, estimated_cost_usd: Decimal = Decimal("0")) -> Tuple[bool, Optional[str]]:
        """
        Check if ecosystem can make an LLM call.

        Args:
            estimated_cost_usd: Estimated cost of the call (optional)

        Returns:
            Tuple of (allowed, reason_if_blocked)
        """
        subscription = self._get_subscription()
        if not subscription:
            return True, None

        if subscription.status not in ("active", "trialing"):
            return False, f"Subscription is {subscription.status}. Please update your payment method."

        tier = subscription.tier
        if not tier or tier.llm_budget_monthly_usd is None:
            return True, None

        config = self._get_config()
        overage_policy = config.overage_policy if config else "hard_cap"

        current_spend = subscription.current_llm_spend_usd or Decimal("0")
        projected_spend = current_spend + estimated_cost_usd

        if projected_spend > tier.llm_budget_monthly_usd:
            if overage_policy == "hard_cap":
                remaining = max(Decimal("0"), tier.llm_budget_monthly_usd - current_spend)
                return False, (
                    f"LLM budget exhausted (${current_spend:.2f}/${tier.llm_budget_monthly_usd:.2f}). "
                    f"Remaining: ${remaining:.2f}. Upgrade to continue."
                )

        return True, None

    def check_can_use_vm(self, hours_requested: Decimal = Decimal("1")) -> Tuple[bool, Optional[str]]:
        """
        Check if ecosystem can provision VM hours.

        Args:
            hours_requested: Hours of VM time requested

        Returns:
            Tuple of (allowed, reason_if_blocked)
        """
        subscription = self._get_subscription()
        if not subscription:
            return True, None

        if subscription.status not in ("active", "trialing"):
            return False, f"Subscription is {subscription.status}. Please update your payment method."

        tier = subscription.tier
        if not tier or tier.vm_hours_monthly is None:
            return True, None

        config = self._get_config()
        overage_policy = config.overage_policy if config else "hard_cap"

        current_hours = subscription.current_vm_hours_used or Decimal("0")
        projected_hours = current_hours + hours_requested

        if projected_hours > tier.vm_hours_monthly:
            if overage_policy == "hard_cap":
                remaining = max(Decimal("0"), tier.vm_hours_monthly - current_hours)
                return False, (
                    f"VM hours exhausted ({current_hours:.1f}/{tier.vm_hours_monthly:.1f} hrs). "
                    f"Remaining: {remaining:.1f} hrs. Upgrade to continue."
                )

        return True, None

    def check_can_invoke_platform_agent(self) -> Tuple[bool, Optional[str]]:
        """
        Check if ecosystem can invoke a platform agent.

        Returns:
            Tuple of (allowed, reason_if_blocked)
        """
        subscription = self._get_subscription()
        if not subscription:
            return True, None

        if subscription.status not in ("active", "trialing"):
            return False, f"Subscription is {subscription.status}. Please update your payment method."

        tier = subscription.tier
        if not tier or tier.platform_agent_calls_monthly is None:
            return True, None

        config = self._get_config()
        overage_policy = config.overage_policy if config else "hard_cap"

        current_calls = subscription.current_platform_agent_calls or 0

        if current_calls >= tier.platform_agent_calls_monthly:
            if overage_policy == "hard_cap":
                return False, (
                    f"Platform agent call limit reached ({current_calls}/{tier.platform_agent_calls_monthly}). "
                    f"Upgrade to continue."
                )

        return True, None

    def check_can_add_mcp_server(self) -> Tuple[bool, Optional[str]]:
        """
        Check if ecosystem can add an MCP server.

        Returns:
            Tuple of (allowed, reason_if_blocked)
        """
        subscription = self._get_subscription()
        if not subscription:
            return True, None

        if subscription.status not in ("active", "trialing"):
            return False, f"Subscription is {subscription.status}."

        tier = subscription.tier
        if not tier or tier.max_mcp_servers is None:
            return True, None

        # Count current MCP servers
        from modules.models import MCPServerDefinition
        mcp_count = (
            self.db.query(MCPServerDefinition)
            .filter(MCPServerDefinition.ecosystem_id == self.ecosystem_id)
            .count()
        )

        if mcp_count >= tier.max_mcp_servers:
            return False, (
                f"MCP server limit reached ({mcp_count}/{tier.max_mcp_servers}). "
                f"Upgrade to add more servers."
            )

        return True, None

    def check_feature_enabled(self, feature_key: str) -> Tuple[bool, Optional[str]]:
        """
        Check if a feature is enabled for this subscription.

        Args:
            feature_key: Feature key (e.g., 'federation', 'api_access')

        Returns:
            Tuple of (enabled, reason_if_disabled)
        """
        subscription = self._get_subscription()
        if not subscription:
            # No subscription - check if it's a free feature
            return True, None

        tier = subscription.tier
        if not tier:
            return True, None

        features = tier.features or {}

        # Also check config overrides
        config = self._get_config()
        feature_overrides = config.features_enabled or {} if config else {}

        # Config overrides take precedence
        if feature_key in feature_overrides:
            return feature_overrides[feature_key], None

        if not features.get(feature_key, False):
            return False, (
                f"Feature '{feature_key}' is not available on the {tier.name} tier. "
                f"Upgrade to access this feature."
            )

        return True, None

    # =========================================================================
    # SYNC OPERATIONS
    # =========================================================================

    def sync_budget_limits(self) -> None:
        """
        Sync subscription limits to EcosystemBudget.

        Called when subscription is created or tier changes.
        """
        subscription = self._get_subscription()
        if not subscription:
            return

        tier = subscription.tier
        if not tier or tier.llm_budget_monthly_usd is None:
            return

        try:
            from modules.services.budget_enforcement_service import BudgetEnforcementService

            config = self._get_config()
            auto_halt = config.overage_policy == "hard_cap" if config else True

            budget_service = BudgetEnforcementService(self.db)
            budget_service.set_budget_limits(
                ecosystem_id=self.ecosystem_id,
                monthly_limit_usd=tier.llm_budget_monthly_usd,
                auto_halt=auto_halt,
                enabled=True,
            )
            logger.info(
                f"Synced LLM budget limit for ecosystem {self.ecosystem_id}: "
                f"${tier.llm_budget_monthly_usd}/mo"
            )
        except Exception as e:
            logger.error(f"Failed to sync budget limits: {e}")

    def sync_vm_quota_limits(self) -> None:
        """
        Sync subscription VM limits to ecosystem settings.

        Called when subscription is created or tier changes.
        """
        subscription = self._get_subscription()
        if not subscription:
            return

        tier = subscription.tier
        if not tier or tier.vm_hours_monthly is None:
            return

        try:
            # Update ecosystem settings for VM quota
            ecosystem = (
                self.db.query(Ecosystem)
                .filter(Ecosystem.id == self.ecosystem_id)
                .first()
            )
            if ecosystem:
                settings = ecosystem.settings or {}
                vm_settings = settings.get("vm_provisioning", {})
                vm_settings["max_monthly_vm_hours"] = float(tier.vm_hours_monthly)
                settings["vm_provisioning"] = vm_settings
                ecosystem.settings = settings
                self.db.commit()

                logger.info(
                    f"Synced VM quota for ecosystem {self.ecosystem_id}: "
                    f"{tier.vm_hours_monthly} hrs/mo"
                )
        except Exception as e:
            logger.error(f"Failed to sync VM quota limits: {e}")

    # =========================================================================
    # GRACE PERIOD & SUSPENSION
    # =========================================================================

    def enter_grace_period(self) -> None:
        """
        Enter grace period after payment failure.
        """
        subscription = self._get_subscription()
        if not subscription or subscription.status != "active":
            return

        config = self._get_config()
        grace_days = config.grace_period_days if config else 7

        subscription.status = "grace_period"
        subscription.grace_period_started_at = datetime.now(timezone.utc)

        self.db.commit()
        logger.warning(
            f"Ecosystem {self.ecosystem_id} entered grace period "
            f"({grace_days} days)"
        )

    def check_grace_period_expired(self) -> bool:
        """
        Check if grace period has expired.

        Returns:
            True if grace period expired and should suspend
        """
        subscription = self._get_subscription()
        if not subscription or subscription.status != "grace_period":
            return False

        if not subscription.grace_period_started_at:
            return False

        config = self._get_config()
        grace_days = config.grace_period_days if config else 7

        expiration = subscription.grace_period_started_at + timedelta(days=grace_days)
        return datetime.now(timezone.utc) > expiration

    def suspend_ecosystem(self, reason: str = "payment_failed") -> None:
        """
        Suspend ecosystem due to subscription issues.

        Args:
            reason: Suspension reason
        """
        subscription = self._get_subscription()
        if not subscription:
            return

        subscription.status = "suspended"
        subscription.suspended_at = datetime.now(timezone.utc)

        # Disable ecosystem
        ecosystem = (
            self.db.query(Ecosystem)
            .filter(Ecosystem.id == self.ecosystem_id)
            .first()
        )
        if ecosystem:
            ecosystem.is_active = False
            # Store suspension reason in settings
            settings = ecosystem.settings or {}
            settings["suspension_reason"] = reason
            settings["suspended_at"] = datetime.now(timezone.utc).isoformat()
            ecosystem.settings = settings

        self.db.commit()
        logger.warning(f"Suspended ecosystem {self.ecosystem_id}: {reason}")

    def unsuspend_ecosystem(self) -> None:
        """
        Unsuspend ecosystem after payment resolved.
        """
        subscription = self._get_subscription()
        if not subscription or subscription.status != "suspended":
            return

        subscription.status = "active"
        subscription.suspended_at = None
        subscription.grace_period_started_at = None

        # Re-enable ecosystem
        ecosystem = (
            self.db.query(Ecosystem)
            .filter(Ecosystem.id == self.ecosystem_id)
            .first()
        )
        if ecosystem:
            ecosystem.is_active = True
            settings = ecosystem.settings or {}
            settings.pop("suspension_reason", None)
            settings.pop("suspended_at", None)
            ecosystem.settings = settings

        self.db.commit()
        logger.info(f"Unsuspended ecosystem {self.ecosystem_id}")

    # =========================================================================
    # HELPERS
    # =========================================================================

    def _get_subscription(self) -> Optional[EcosystemSubscription]:
        """Get active subscription for this ecosystem."""
        return (
            self.db.query(EcosystemSubscription)
            .filter(EcosystemSubscription.ecosystem_id == self.ecosystem_id)
            .first()
        )

    def _get_config(self) -> Optional[SubscriptionConfig]:
        """Get subscription config for this ecosystem."""
        return (
            self.db.query(SubscriptionConfig)
            .filter(SubscriptionConfig.ecosystem_id == self.ecosystem_id)
            .first()
        )


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================


def get_subscription_enforcement_service(
    db: Session,
    ecosystem_id: int,
) -> SubscriptionEnforcementService:
    """
    Factory function to create a SubscriptionEnforcementService.

    Args:
        db: Database session
        ecosystem_id: Ecosystem ID

    Returns:
        SubscriptionEnforcementService instance
    """
    return SubscriptionEnforcementService(db, ecosystem_id)
