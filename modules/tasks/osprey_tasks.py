"""
Celery tasks for Osprey policy integration.

Tasks:
- flush_outbox: publish pending outbox events
- consume_verdicts: pull/heartbeat verdict ingest
- reconcile_failed_actions: retry failed action executions
- health_check: verify transport and pipeline health
- replay_events: admin-triggered event replay for an ecosystem
"""

import logging
from typing import Dict, Any

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(name="modules.tasks.osprey_tasks.flush_outbox")
def flush_outbox() -> Dict[str, Any]:
    """Flush pending outbox events to Osprey transport."""
    from modules.database import SessionLocal
    from modules.integrations.osprey.publisher import Publisher
    from modules.services.periodic_task_health_service import (
        record_periodic_task_failure,
        record_periodic_task_success,
    )

    db = SessionLocal()
    try:
        publisher = Publisher(db)
        stats = publisher.flush(limit=1000)
        if stats["published"] or stats["failed"]:
            logger.info("Osprey outbox flush: %s", stats)
        record_periodic_task_success(
            task_name="modules.tasks.osprey_tasks.flush_outbox",
            task_id=None,
            runtime_ms=None,
        )
        return stats
    except Exception as e:
        logger.error("Osprey outbox flush failed: %s", e)
        record_periodic_task_failure(
            task_name="modules.tasks.osprey_tasks.flush_outbox",
            task_id=None,
            runtime_ms=None,
            error=str(e),
            exception_type=type(e).__name__,
        )
        return {"error": str(e)}
    finally:
        db.close()


@shared_task(name="modules.tasks.osprey_tasks.consume_verdicts")
def consume_verdicts() -> Dict[str, Any]:
    """Heartbeat task for verdict consumption.

    In the MVP transport model (internal bridge), verdicts arrive via
    the internal API endpoint. This task handles any pull-based
    consumption when an external stream adapter is configured.
    """
    logger.debug("Osprey verdict consumer heartbeat (no-op for internal transport)")
    return {"status": "ok", "transport": "internal"}


@shared_task(name="modules.tasks.osprey_tasks.reconcile_failed_actions")
def reconcile_failed_actions() -> Dict[str, Any]:
    """Retry failed action executions that are eligible for reconciliation."""
    from modules.database import SessionLocal
    from modules.models import OspreyActionExecution

    db = SessionLocal()
    try:
        failed = (
            db.query(OspreyActionExecution)
            .filter(OspreyActionExecution.status == "failed")
            .limit(50)
            .all()
        )
        if not failed:
            return {"reconciled": 0}

        logger.info("Found %d failed Osprey actions to reconcile", len(failed))
        reconciled = 0
        for action in failed:
            try:
                from modules.integrations.osprey.enforcement_service import EnforcementService
                svc = EnforcementService(db)
                svc.retry_action(action)
                reconciled += 1
            except Exception as e:
                logger.warning("Failed to reconcile action %s: %s", action.id, e)

        db.commit()
        return {"reconciled": reconciled, "total_failed": len(failed)}
    except Exception as e:
        logger.error("Osprey reconciliation failed: %s", e)
        return {"error": str(e)}
    finally:
        db.close()


@shared_task(name="modules.tasks.osprey_tasks.health_check")
def health_check() -> Dict[str, Any]:
    """Check Osprey transport and pipeline health."""
    from modules.database import SessionLocal
    from modules.integrations.osprey.health_service import HealthService

    db = SessionLocal()
    try:
        svc = HealthService(db)
        health = svc.get_health()
        if not health.get("transport_healthy"):
            logger.warning("Osprey transport unhealthy: %s", health)
        return health
    except Exception as e:
        logger.error("Osprey health check failed: %s", e)
        return {"error": str(e), "transport_healthy": False}
    finally:
        db.close()


@shared_task(name="modules.tasks.osprey_tasks.replay_events")
def replay_events(ecosystem_id: int) -> Dict[str, Any]:
    """Admin-triggered replay of published events for an ecosystem."""
    from modules.database import SessionLocal
    from modules.models import OspreyEventOutbox

    db = SessionLocal()
    try:
        published = (
            db.query(OspreyEventOutbox)
            .filter(
                OspreyEventOutbox.ecosystem_id == ecosystem_id,
                OspreyEventOutbox.publish_status == "published",
            )
            .all()
        )
        replayed = 0
        for row in published:
            row.publish_status = "pending"
            row.attempt_count = 0
            row.last_error = None
            replayed += 1

        db.commit()
        logger.info("Replayed %d events for ecosystem %d", replayed, ecosystem_id)
        return {"replayed": replayed, "ecosystem_id": ecosystem_id}
    except Exception as e:
        logger.error("Osprey replay failed for ecosystem %d: %s", ecosystem_id, e)
        return {"error": str(e)}
    finally:
        db.close()
