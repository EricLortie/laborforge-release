"""
Provider Fallback Tasks

Celery tasks for handling provider fallback operations in the background.
These tasks are triggered when a provider circuit breaker trips and
ecosystems need to be switched to healthy fallback providers.
"""

import logging
from typing import Optional

from modules.celery_app import celery_app
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


@celery_app.task(
    name="modules.tasks.provider_fallback_tasks.trigger_ecosystem_fallback",
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    queue="high_priority",
)
def trigger_ecosystem_fallback(
    self,
    ecosystem_id: int,
    failed_provider: str,
    reason: str,
) -> dict:
    """
    Trigger provider fallback for a specific ecosystem.

    Called by the provider health service when a provider circuit opens.
    Attempts to switch all agents in the ecosystem to a healthy fallback provider.

    Args:
        ecosystem_id: ID of the ecosystem to switch
        failed_provider: The provider that has failed
        reason: Reason for the switch

    Returns:
        Dict with switch results
    """
    import asyncio

    db = SessionLocal()
    try:
        from modules.services.ecosystem_provider_fallback import (
            EcosystemProviderFallbackService,
        )

        logger.info(
            f"[FALLBACK_TASK] Processing fallback for ecosystem {ecosystem_id}, "
            f"failed provider: {failed_provider}"
        )

        fallback_service = EcosystemProviderFallbackService(db, ecosystem_id)

        # Run async method
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            result = loop.run_until_complete(
                fallback_service.auto_fallback_ecosystem(
                    ecosystem_id=ecosystem_id,
                    failed_provider=failed_provider,
                    reason=f"Auto-fallback: {reason}",
                )
            )
        finally:
            loop.close()

        if result.success:
            logger.info(
                f"[FALLBACK_TASK] Successfully switched ecosystem {ecosystem_id} "
                f"from {failed_provider} to {result.new_provider}, "
                f"agents switched: {result.agents_switched}"
            )
        else:
            logger.warning(
                f"[FALLBACK_TASK] Fallback failed for ecosystem {ecosystem_id}: "
                f"{result.reason}"
            )

        return {
            "success": result.success,
            "ecosystem_id": result.ecosystem_id,
            "original_provider": result.original_provider,
            "new_provider": result.new_provider,
            "agents_switched": result.agents_switched,
            "agents_failed": result.agents_failed,
            "reason": result.reason,
        }

    except Exception as e:
        logger.error(
            f"[FALLBACK_TASK] Error processing fallback for ecosystem {ecosystem_id}: {e}",
            exc_info=True,
        )

        # Retry on transient errors
        if self.request.retries < self.max_retries:
            raise self.retry(exc=e)

        return {
            "success": False,
            "ecosystem_id": ecosystem_id,
            "error": str(e),
        }
    finally:
        db.close()


@celery_app.task(
    name="modules.tasks.provider_fallback_tasks.check_provider_recovery",
    bind=True,
    queue="default",
)
def check_provider_recovery(self, provider: str) -> dict:
    """
    Check if a provider has recovered and rollback any temporary fallbacks.

    Called periodically or when a provider's circuit breaker closes.

    Args:
        provider: Provider name to check

    Returns:
        Dict with recovery check results
    """
    import asyncio

    db = SessionLocal()
    try:
        from modules.services.provider_health_service import ProviderHealthService
        from modules.services.ecosystem_provider_fallback import (
            EcosystemProviderFallbackService,
        )
        from modules.models import Agent, Ecosystem

        health_service = ProviderHealthService(db)

        # Check if provider is now healthy
        if not health_service.is_healthy(provider):
            logger.info(
                f"[RECOVERY_CHECK] Provider {provider} is still unhealthy, skipping rollback"
            )
            return {
                "provider": provider,
                "recovered": False,
                "reason": "provider_still_unhealthy",
            }

        logger.info(
            f"[RECOVERY_CHECK] Provider {provider} has recovered, checking for rollbacks"
        )

        # Find ecosystems that were switched away from this provider
        # Look for agents with provider_switch_history mentioning this provider
        affected_count = 0
        rollback_count = 0

        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()

        for ecosystem in ecosystems:
            fallback_service = EcosystemProviderFallbackService(db, ecosystem.id)

            # Check if any agents were switched from this provider
            agents = (
                db.query(Agent)
                .filter(
                    Agent.ecosystem_id == ecosystem.id,
                    Agent.enabled == True,
                )
                .all()
            )

            for agent in agents:
                settings = agent.settings or {}
                history = settings.get("provider_switch_history", [])

                # Check if the last switch was from this provider
                if history and history[-1].get("original") == provider:
                    affected_count += 1

            if affected_count > 0:
                # Attempt rollback
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                try:
                    result = loop.run_until_complete(
                        fallback_service.rollback_provider_switch(ecosystem.id)
                    )
                    if result.get("success"):
                        rollback_count += result.get("rolled_back", 0)
                finally:
                    loop.close()

        logger.info(
            f"[RECOVERY_CHECK] Provider {provider} recovery complete: "
            f"{rollback_count} agents rolled back"
        )

        return {
            "provider": provider,
            "recovered": True,
            "affected_count": affected_count,
            "rollback_count": rollback_count,
        }

    except Exception as e:
        logger.error(
            f"[RECOVERY_CHECK] Error checking recovery for {provider}: {e}",
            exc_info=True,
        )
        return {
            "provider": provider,
            "recovered": False,
            "error": str(e),
        }
    finally:
        db.close()
