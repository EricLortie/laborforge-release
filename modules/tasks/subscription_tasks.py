"""
Subscription System Celery Tasks

Periodic tasks for subscription management:
- Usage aggregation and sync
- Limit monitoring and alerts
- Grace period expiration handling
"""

import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal

from modules.celery_app import celery_app
from modules.database import SessionLocal


@contextmanager
def get_db_session():
    """Context manager for database sessions in Celery tasks."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

logger = logging.getLogger(__name__)


@celery_app.task(name="modules.tasks.subscription_tasks.sync_subscription_usage")
def sync_subscription_usage():
    """
    Sync subscription usage from cost records.

    Aggregates LLM costs from UnifiedCostRecord to update
    subscription usage counters. Run hourly.
    """
    from modules.models import (
        EcosystemSubscription,
        UnifiedCostRecord,
        SubscriptionUsageRecord,
    )
    from sqlalchemy import func

    logger.info("Starting subscription usage sync")

    with get_db_session() as db:
        # Get all active subscriptions
        subscriptions = (
            db.query(EcosystemSubscription)
            .filter(EcosystemSubscription.status.in_(["active", "trialing", "grace_period"]))
            .all()
        )

        synced_count = 0

        for subscription in subscriptions:
            try:
                # Skip if no current period
                if not subscription.current_period_start:
                    continue

                # Aggregate LLM costs for this ecosystem in current period
                llm_spend = (
                    db.query(func.sum(UnifiedCostRecord.cost_usd))
                    .filter(
                        UnifiedCostRecord.ecosystem_id == subscription.ecosystem_id,
                        UnifiedCostRecord.created_at >= subscription.current_period_start,
                        UnifiedCostRecord.modality == "llm",
                    )
                    .scalar()
                ) or Decimal("0")

                # Aggregate platform agent calls
                platform_calls = (
                    db.query(func.count(UnifiedCostRecord.id))
                    .filter(
                        UnifiedCostRecord.initiating_ecosystem_id == subscription.ecosystem_id,
                        UnifiedCostRecord.is_platform_agent_call == True,
                        UnifiedCostRecord.created_at >= subscription.current_period_start,
                    )
                    .scalar()
                ) or 0

                # Update subscription counters
                subscription.current_llm_spend_usd = llm_spend
                subscription.current_platform_agent_calls = platform_calls

                synced_count += 1

            except Exception as e:
                logger.error(
                    f"Failed to sync usage for subscription {subscription.id}: {e}"
                )
                continue

        db.commit()
        logger.info(f"Subscription usage sync complete: {synced_count} subscriptions updated")

    return {"synced": synced_count}


@celery_app.task(name="modules.tasks.subscription_tasks.check_subscription_limits")
def check_subscription_limits():
    """
    Check subscription limits and send alerts.

    Monitors usage against limits and sends alerts when
    approaching thresholds (80%, 90%, 100%). Run hourly.
    """
    from modules.models import EcosystemSubscription
    from modules.services.diagnostic_alert_service import DiagnosticAlertService

    logger.info("Starting subscription limit check")

    alert_thresholds = [80, 90, 100]
    alerts_sent = 0

    with get_db_session() as db:
        subscriptions = (
            db.query(EcosystemSubscription)
            .filter(EcosystemSubscription.status.in_(["active", "trialing"]))
            .all()
        )

        for subscription in subscriptions:
            try:
                tier = subscription.tier
                if not tier:
                    continue

                alert_service = DiagnosticAlertService(db)

                # Check LLM budget
                if tier.llm_budget_monthly_usd and subscription.current_llm_spend_usd:
                    usage_pct = float(
                        subscription.current_llm_spend_usd / tier.llm_budget_monthly_usd * 100
                    )
                    for threshold in alert_thresholds:
                        if usage_pct >= threshold:
                            _send_usage_alert(
                                alert_service,
                                subscription.ecosystem_id,
                                "LLM Budget",
                                float(subscription.current_llm_spend_usd),
                                float(tier.llm_budget_monthly_usd),
                                threshold,
                            )
                            alerts_sent += 1
                            break

                # Check VM hours
                if tier.vm_hours_monthly and subscription.current_vm_hours_used:
                    usage_pct = float(
                        subscription.current_vm_hours_used / tier.vm_hours_monthly * 100
                    )
                    for threshold in alert_thresholds:
                        if usage_pct >= threshold:
                            _send_usage_alert(
                                alert_service,
                                subscription.ecosystem_id,
                                "VM Hours",
                                float(subscription.current_vm_hours_used),
                                float(tier.vm_hours_monthly),
                                threshold,
                            )
                            alerts_sent += 1
                            break

                # Check platform agent calls
                if tier.platform_agent_calls_monthly and subscription.current_platform_agent_calls:
                    usage_pct = (
                        subscription.current_platform_agent_calls
                        / tier.platform_agent_calls_monthly * 100
                    )
                    for threshold in alert_thresholds:
                        if usage_pct >= threshold:
                            _send_usage_alert(
                                alert_service,
                                subscription.ecosystem_id,
                                "Platform Agent Calls",
                                subscription.current_platform_agent_calls,
                                tier.platform_agent_calls_monthly,
                                threshold,
                            )
                            alerts_sent += 1
                            break

            except Exception as e:
                logger.error(
                    f"Failed to check limits for subscription {subscription.id}: {e}"
                )
                continue

        db.commit()
        logger.info(f"Subscription limit check complete: {alerts_sent} alerts sent")

    return {"alerts_sent": alerts_sent}


def _send_usage_alert(
    alert_service,
    ecosystem_id: int,
    resource_name: str,
    used: float,
    limit: float,
    threshold: int,
):
    """Send a usage alert via diagnostic service."""
    try:
        severity = "critical" if threshold >= 100 else "warning"

        alert_service.create_alert(
            title=f"Subscription {resource_name} at {threshold}%",
            message=(
                f"Ecosystem {ecosystem_id} has used {used:.2f} of {limit:.2f} "
                f"{resource_name} ({threshold}% of limit). "
                f"{'Usage is now blocked.' if threshold >= 100 else 'Consider upgrading.'}"
            ),
            severity=severity,
            ecosystem_id=ecosystem_id,
            category="subscription_usage",
            metadata={
                "resource": resource_name.lower().replace(" ", "_"),
                "used": used,
                "limit": limit,
                "threshold_pct": threshold,
            },
        )
    except Exception as e:
        logger.error(f"Failed to send usage alert: {e}")


@celery_app.task(name="modules.tasks.subscription_tasks.process_grace_period_expirations")
def process_grace_period_expirations():
    """
    Process expired grace periods and suspend ecosystems.

    Checks subscriptions in grace_period status and suspends
    those past their grace period. Run daily.
    """
    from modules.models import EcosystemSubscription, SubscriptionConfig
    from modules.services.subscription_enforcement_service import SubscriptionEnforcementService
    from datetime import timedelta

    logger.info("Processing grace period expirations")

    suspended_count = 0

    with get_db_session() as db:
        # Get subscriptions in grace period
        grace_subscriptions = (
            db.query(EcosystemSubscription)
            .filter(EcosystemSubscription.status == "grace_period")
            .all()
        )

        now = datetime.now(timezone.utc)

        for subscription in grace_subscriptions:
            try:
                if not subscription.grace_period_started_at:
                    continue

                # Get grace period days from config
                config = (
                    db.query(SubscriptionConfig)
                    .filter(SubscriptionConfig.ecosystem_id == subscription.ecosystem_id)
                    .first()
                )
                grace_days = config.grace_period_days if config else 7

                # Check if expired
                expiration = subscription.grace_period_started_at + timedelta(days=grace_days)
                if now > expiration:
                    # Suspend the ecosystem
                    enforcement = SubscriptionEnforcementService(
                        db, subscription.ecosystem_id
                    )
                    enforcement.suspend_ecosystem(reason="grace_period_expired")
                    suspended_count += 1

                    logger.warning(
                        f"Suspended ecosystem {subscription.ecosystem_id} - "
                        f"grace period expired"
                    )

            except Exception as e:
                logger.error(
                    f"Failed to process grace period for subscription {subscription.id}: {e}"
                )
                continue

        db.commit()
        logger.info(f"Grace period processing complete: {suspended_count} ecosystems suspended")

    return {"suspended": suspended_count}


@celery_app.task(name="modules.tasks.subscription_tasks.archive_billing_period")
def archive_billing_period(subscription_id: int):
    """
    Archive usage records for a completed billing period.

    Called when a new billing period starts (from webhook).
    Creates SubscriptionUsageRecord entries for analytics.
    """
    from modules.models import EcosystemSubscription, SubscriptionUsageRecord

    logger.info(f"Archiving billing period for subscription {subscription_id}")

    with get_db_session() as db:
        subscription = (
            db.query(EcosystemSubscription)
            .filter(EcosystemSubscription.id == subscription_id)
            .first()
        )

        if not subscription:
            logger.error(f"Subscription not found: {subscription_id}")
            return {"error": "Subscription not found"}

        tier = subscription.tier
        if not tier:
            return {"error": "Tier not found"}

        # Create usage records for the completed period
        records_created = 0

        # LLM spend
        if subscription.current_llm_spend_usd:
            record = SubscriptionUsageRecord(
                subscription_id=subscription_id,
                period_start=subscription.current_period_start,
                period_end=subscription.current_period_end or datetime.now(timezone.utc),
                resource_type="llm_spend",
                quantity_used=subscription.current_llm_spend_usd,
                quantity_limit=tier.llm_budget_monthly_usd,
                base_cost_usd=Decimal("0"),  # Included in subscription
                overage_cost_usd=subscription.overage_charges_usd or Decimal("0"),
            )
            db.add(record)
            records_created += 1

        # VM hours
        if subscription.current_vm_hours_used:
            record = SubscriptionUsageRecord(
                subscription_id=subscription_id,
                period_start=subscription.current_period_start,
                period_end=subscription.current_period_end or datetime.now(timezone.utc),
                resource_type="vm_hours",
                quantity_used=subscription.current_vm_hours_used,
                quantity_limit=tier.vm_hours_monthly,
            )
            db.add(record)
            records_created += 1

        # Platform agent calls
        if subscription.current_platform_agent_calls:
            record = SubscriptionUsageRecord(
                subscription_id=subscription_id,
                period_start=subscription.current_period_start,
                period_end=subscription.current_period_end or datetime.now(timezone.utc),
                resource_type="platform_agent_calls",
                quantity_used=Decimal(str(subscription.current_platform_agent_calls)),
                quantity_limit=Decimal(str(tier.platform_agent_calls_monthly)) if tier.platform_agent_calls_monthly else None,
            )
            db.add(record)
            records_created += 1

        db.commit()
        logger.info(
            f"Archived {records_created} usage records for subscription {subscription_id}"
        )

    return {"records_created": records_created}
