"""
Subscription System Seeder

Seeds subscription tiers from the subscriptions.yaml configuration file.
Tiers are platform-wide and available to all ecosystems.
"""

import logging
from decimal import Decimal
from typing import Any, Dict, Optional

import yaml
from sqlalchemy.orm import Session

from modules.models import SubscriptionTier

logger = logging.getLogger(__name__)


def seed_subscriptions(db: Session, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Seed subscription tiers from YAML.

    Args:
        db: Database session
        ecosystem_id: Optional ecosystem ID (not used for tiers, but
                      can be used for ecosystem-specific configs)

    Returns:
        Dict with seeding results
    """
    from modules.import_path_resolver import get_system_path

    results = {
        "tiers_created": 0,
        "tiers_updated": 0,
        "errors": [],
    }

    # Load YAML
    yaml_path = get_system_path() / "subscriptions.yaml"
    if not yaml_path.exists():
        logger.warning(f"Subscriptions YAML not found at {yaml_path}")
        results["errors"].append(f"YAML not found: {yaml_path}")
        return results

    try:
        with open(yaml_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except Exception as e:
        logger.error(f"Failed to load subscriptions.yaml: {e}")
        results["errors"].append(str(e))
        return results

    if not data:
        logger.warning("Empty subscriptions.yaml")
        return results

    # Get Stripe config for price IDs
    stripe_config = data.get("stripe_config", {})
    overage_rates = data.get("overage_rates", {})

    # Seed tiers
    for tier_data in data.get("default_tiers", []):
        slug = tier_data.get("slug")
        if not slug:
            continue

        try:
            existing = (
                db.query(SubscriptionTier)
                .filter(SubscriptionTier.slug == slug)
                .first()
            )

            # Get Stripe IDs for this tier
            tier_stripe = stripe_config.get(slug, {})

            if existing:
                # Update existing tier
                _update_tier(existing, tier_data, tier_stripe, overage_rates)
                results["tiers_updated"] += 1
                logger.debug(f"Updated subscription tier: {slug}")
            else:
                # Create new tier
                tier = _create_tier(tier_data, tier_stripe, overage_rates)
                db.add(tier)
                results["tiers_created"] += 1
                logger.debug(f"Created subscription tier: {slug}")

        except Exception as e:
            logger.error(f"Failed to seed tier {slug}: {e}")
            results["errors"].append(f"Tier {slug}: {str(e)}")
            continue

    try:
        db.commit()
        logger.info(
            f"Subscription seeding complete: "
            f"{results['tiers_created']} tiers created, "
            f"{results['tiers_updated']} tiers updated"
        )
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to commit subscription seeding: {e}")
        results["errors"].append(str(e))

    return results


def _create_tier(
    tier_data: Dict[str, Any],
    stripe_config: Dict[str, Any],
    overage_rates: Dict[str, Any],
) -> SubscriptionTier:
    """Create a new subscription tier from YAML data."""
    return SubscriptionTier(
        slug=tier_data.get("slug"),
        name=tier_data.get("name", tier_data.get("slug", "").title()),
        description=tier_data.get("description"),
        price_monthly_usd=_to_decimal(tier_data.get("price_monthly_usd")),
        price_yearly_usd=_to_decimal(tier_data.get("price_yearly_usd")),
        stripe_product_id=stripe_config.get("product_id"),
        stripe_price_monthly_id=stripe_config.get("price_monthly_id"),
        stripe_price_yearly_id=stripe_config.get("price_yearly_id"),
        max_agents=tier_data.get("max_agents"),
        llm_budget_monthly_usd=_to_decimal(tier_data.get("llm_budget_monthly_usd")),
        vm_hours_monthly=_to_decimal(tier_data.get("vm_hours_monthly")),
        platform_agent_calls_monthly=tier_data.get("platform_agent_calls_monthly"),
        max_mcp_servers=tier_data.get("max_mcp_servers"),
        max_members=tier_data.get("max_members"),
        max_storage_gb=_to_decimal(tier_data.get("max_storage_gb")),
        features=tier_data.get("features", {}),
        overage_rate_llm_per_dollar=_to_decimal(overage_rates.get("llm_per_dollar")),
        overage_rate_vm_per_hour=_to_decimal(overage_rates.get("vm_per_hour")),
        sort_order=tier_data.get("sort_order", 0),
        is_popular=tier_data.get("is_popular", False),
        is_custom=tier_data.get("is_custom", False),
        is_active=True,
    )


def _update_tier(
    tier: SubscriptionTier,
    tier_data: Dict[str, Any],
    stripe_config: Dict[str, Any],
    overage_rates: Dict[str, Any],
) -> None:
    """Update an existing tier with new data."""
    tier.name = tier_data.get("name", tier.name)
    tier.description = tier_data.get("description", tier.description)
    tier.price_monthly_usd = _to_decimal(tier_data.get("price_monthly_usd"))
    tier.price_yearly_usd = _to_decimal(tier_data.get("price_yearly_usd"))

    # Update Stripe IDs if provided
    if stripe_config.get("product_id"):
        tier.stripe_product_id = stripe_config["product_id"]
    if stripe_config.get("price_monthly_id"):
        tier.stripe_price_monthly_id = stripe_config["price_monthly_id"]
    if stripe_config.get("price_yearly_id"):
        tier.stripe_price_yearly_id = stripe_config["price_yearly_id"]

    # Update limits
    tier.max_agents = tier_data.get("max_agents")
    tier.llm_budget_monthly_usd = _to_decimal(tier_data.get("llm_budget_monthly_usd"))
    tier.vm_hours_monthly = _to_decimal(tier_data.get("vm_hours_monthly"))
    tier.platform_agent_calls_monthly = tier_data.get("platform_agent_calls_monthly")
    tier.max_mcp_servers = tier_data.get("max_mcp_servers")
    tier.max_members = tier_data.get("max_members")
    tier.max_storage_gb = _to_decimal(tier_data.get("max_storage_gb"))

    # Update features
    tier.features = tier_data.get("features", tier.features)

    # Update overage rates
    if overage_rates.get("llm_per_dollar"):
        tier.overage_rate_llm_per_dollar = _to_decimal(overage_rates["llm_per_dollar"])
    if overage_rates.get("vm_per_hour"):
        tier.overage_rate_vm_per_hour = _to_decimal(overage_rates["vm_per_hour"])

    # Update display settings
    tier.sort_order = tier_data.get("sort_order", tier.sort_order)
    tier.is_popular = tier_data.get("is_popular", tier.is_popular)
    tier.is_custom = tier_data.get("is_custom", tier.is_custom)


def _to_decimal(value: Any) -> Optional[Decimal]:
    """Convert value to Decimal, handling None."""
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (ValueError, TypeError):
        return None


def seed_subscriptions_for_ecosystem(
    db: Session,
    ecosystem_id: int,
    tier_slug: Optional[str] = None,
    enable: bool = False,
) -> Dict[str, Any]:
    """
    Initialize subscription config for a specific ecosystem.

    Args:
        db: Database session
        ecosystem_id: Target ecosystem ID
        tier_slug: Optional tier to assign (if provided)
        enable: Whether to enable subscriptions

    Returns:
        Dict with results
    """
    from modules.models import SubscriptionConfig, EcosystemSubscription

    # Check if config already exists
    existing_config = (
        db.query(SubscriptionConfig)
        .filter(SubscriptionConfig.ecosystem_id == ecosystem_id)
        .first()
    )

    if not existing_config:
        # Create config
        config = SubscriptionConfig(
            ecosystem_id=ecosystem_id,
            is_enabled=enable,
        )
        db.add(config)
        db.flush()

    # Assign tier if specified
    if tier_slug:
        tier = (
            db.query(SubscriptionTier)
            .filter(SubscriptionTier.slug == tier_slug)
            .first()
        )

        if tier:
            existing_sub = (
                db.query(EcosystemSubscription)
                .filter(EcosystemSubscription.ecosystem_id == ecosystem_id)
                .first()
            )

            if not existing_sub:
                from datetime import datetime, timezone

                subscription = EcosystemSubscription(
                    ecosystem_id=ecosystem_id,
                    tier_id=tier.id,
                    status="active",
                    billing_interval="monthly",
                    current_period_start=datetime.now(timezone.utc),
                )
                db.add(subscription)

    try:
        db.commit()
        return {"status": "success", "ecosystem_id": ecosystem_id}
    except Exception as e:
        db.rollback()
        return {"status": "error", "error": str(e)}
