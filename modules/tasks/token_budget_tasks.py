"""
Token Budget Reset Tasks

Celery tasks for managing agent token budgets:
- Daily budget reset (midnight UTC)
- Hourly counter reset (for burst detection)
"""

import logging
from typing import Dict, Any

from modules.celery_app import celery_app
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    name="modules.tasks.token_budget_tasks.reset_daily_token_budgets",
    queue="low_priority",
    max_retries=3,
    default_retry_delay=60,
)
def reset_daily_token_budgets(self) -> Dict[str, Any]:
    """
    Reset daily token budgets for all agents.

    Scheduled to run at midnight UTC via Celery Beat.
    """
    logger.info("Starting daily token budget reset")

    db = SessionLocal()
    try:
        from modules.services.token_budget_service import TokenBudgetService

        service = TokenBudgetService(db)
        result = service.reset_daily_budgets()

        logger.info(f"Daily token budget reset complete: {result}")
        return result

    except Exception as e:
        logger.error(f"Error in daily token budget reset: {e}")
        raise self.retry(exc=e)
    finally:
        db.close()


@celery_app.task(
    bind=True,
    name="modules.tasks.token_budget_tasks.reset_daily_ecosystem_budgets",
    queue="low_priority",
    max_retries=3,
    default_retry_delay=60,
)
def reset_daily_ecosystem_budgets(self) -> Dict[str, Any]:
    """Proactively roll over per-ecosystem cost budgets at the daily boundary.

    EcosystemBudget rollover is otherwise lazy: it only happens when an LLM call
    triggers ``BudgetEnforcementService._check_and_reset_periods``. An ecosystem
    that is idle — or HALTED, so it makes no calls — never resets and stays
    stale/halted until the next call attempt. This midnight beat resets every
    enabled budget so the daily cap behaves like a true per-day cap and a
    ``daily_exceeded`` halt lifts on schedule rather than on next-traffic.
    Idempotent (``_check_and_reset_periods`` no-ops when already current).
    """
    logger.info("Starting daily ecosystem budget reset")

    db = SessionLocal()
    try:
        from modules.models import EcosystemBudget
        from modules.services.budget_enforcement_service import BudgetEnforcementService

        service = BudgetEnforcementService(db)
        budgets = (
            db.query(EcosystemBudget).filter(EcosystemBudget.enabled.is_(True)).all()
        )
        unhalted = 0
        for budget in budgets:
            was_halted = bool(budget.is_halted)
            service._check_and_reset_periods(budget)
            if was_halted and not budget.is_halted:
                unhalted += 1
        result = {"budgets_checked": len(budgets), "unhalted": unhalted}
        logger.info(f"Daily ecosystem budget reset complete: {result}")
        return result

    except Exception as e:
        logger.error(f"Error in daily ecosystem budget reset: {e}")
        raise self.retry(exc=e)
    finally:
        db.close()


@celery_app.task(
    bind=True,
    name="modules.tasks.token_budget_tasks.reset_hourly_token_counters",
    queue="low_priority",
    max_retries=3,
    default_retry_delay=60,
)
def reset_hourly_token_counters(self) -> Dict[str, Any]:
    """
    Reset hourly token counters for burst detection.

    Scheduled to run every hour via Celery Beat.
    """
    logger.debug("Starting hourly token counter reset")

    db = SessionLocal()
    try:
        from modules.services.token_budget_service import TokenBudgetService

        service = TokenBudgetService(db)
        result = service.reset_hourly_counters()

        logger.debug(f"Hourly token counter reset complete: {result}")
        return result

    except Exception as e:
        logger.error(f"Error in hourly token counter reset: {e}")
        raise self.retry(exc=e)
    finally:
        db.close()
