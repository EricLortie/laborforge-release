"""
Diagnostics Tasks

Celery tasks for scheduled health monitoring and diagnostic operations.
These tasks integrate with the Diagnostics MCP Server and store results
in the DiagnosticHistory table for trending and alerting.
"""

import logging
from datetime import datetime, timedelta, timezone

from celery import shared_task

from modules.database import SessionLocal
from modules.models import DiagnosticHistory

logger = logging.getLogger(__name__)


@shared_task(
    name="modules.tasks.diagnostics_tasks.scheduled_health_check",
    bind=True,
    max_retries=1,
    default_retry_delay=60,
    autoretry_for=(Exception,),
    retry_backoff=True,
)
def scheduled_health_check(self):
    """
    Run a quick health check and store results in DiagnosticHistory.

    This task runs every 5 minutes and checks:
    - Database connectivity
    - Redis connectivity
    - Celery worker status
    - API responsiveness

    Results are stored for historical trending and alerting.
    """
    # PlatformIntegrityService runs cross-tenant checks (notably
    # ``memory.storage_limits``) that aggregate over ``agent_memories``
    # without setting ``app.ecosystem_id``. Under the RLS-bound
    # ``laborforge_app`` role the policy fail-closes and reports
    # "0 total memories across 0 ecosystems" while the row count is
    # actually in the hundreds — same regression class as PR #691.
    # Use ``laborforge_admin`` (BYPASSRLS) for integrity tasks.
    from modules.database import AdminSessionLocal
    db = AdminSessionLocal()
    start_time = datetime.now(timezone.utc)

    try:
        logger.info("Running scheduled health check...")

        # Import here to avoid circular imports
        from modules.services.platform_integrity_service import PlatformIntegrityService

        # Run quick check
        service = PlatformIntegrityService(db)
        result = service.run_quick_check()
        from modules.services.external_mcp_readiness_service import run_external_mcp_readiness_probe
        external_probe = run_external_mcp_readiness_probe(db)

        duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

        # Determine overall status — core infra only. External MCP readiness is
        # tracked separately (scheduled_external_mcp_readiness_check) and must not
        # mark the platform unhealthy when internal MCP fleet is fine.
        core_ok = (
            getattr(result, 'database_ok', False) and
            getattr(result, 'redis_ok', False) and
            getattr(result, 'celery_ok', False)
        )

        external_ready = external_probe.status == "healthy"

        if core_ok:
            status = "healthy"
        elif getattr(result, 'database_ok', False):
            status = "degraded"
        else:
            status = "unhealthy"

        internal_mcp_status = "unknown"
        try:
            from modules.services.mcp_fleet_health import collect_mcp_fleet_health

            fleet = collect_mcp_fleet_health(db)
            internal_mcp_status = fleet.fleet_status
        except Exception:
            pass

        # Build summary
        summary = {
            "database_ok": getattr(result, 'database_ok', False),
            "redis_ok": getattr(result, 'redis_ok', False),
            "celery_ok": getattr(result, 'celery_ok', False),
            "external_mcp_ready": external_ready,
            "internal_mcp_fleet_status": internal_mcp_status,
            "checks_passed": sum([
                1 for ok in [
                    getattr(result, 'database_ok', False),
                    getattr(result, 'redis_ok', False),
                    getattr(result, 'celery_ok', False),
                ] if ok
            ]),
            "checks_total": 3,
        }

        # Store in history
        history_entry = DiagnosticHistory(
            diagnostic_type="health_quick",
            scope="platform",
            status=status,
            duration_ms=duration_ms,
            summary=summary,
            checks=external_probe.checks,
            metrics={
                "external_mcp_probe": external_probe.metrics,
                "internal_mcp_fleet_status": internal_mcp_status,
            },
            triggered_by="scheduled",
        )
        db.add(history_entry)
        db.commit()

        logger.info(
            "Scheduled health check complete: status=%s duration=%dms external_mcp_ready=%s",
            status, duration_ms, external_ready
        )

        # Alert if unhealthy
        if status == "unhealthy":
            _trigger_health_alert(db, history_entry)

        return {
            "status": status,
            "duration_ms": duration_ms,
            "summary": summary,
            "history_id": history_entry.id,
        }

    except Exception as e:
        logger.error("Scheduled health check failed: %s", str(e), exc_info=True)

        # Still record the failure
        try:
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            history_entry = DiagnosticHistory(
                diagnostic_type="health_quick",
                scope="platform",
                status="error",
                duration_ms=duration_ms,
                summary={"error": str(e)},
                checks=[],
                triggered_by="scheduled",
            )
            db.add(history_entry)
            db.commit()
        except Exception:
            pass

        raise
    finally:
        db.close()


@shared_task(
    name="modules.tasks.diagnostics_tasks.scheduled_external_mcp_readiness_check",
    bind=True,
    max_retries=1,
    default_retry_delay=120,
    autoretry_for=(Exception,),
    retry_backoff=True,
)
def scheduled_external_mcp_readiness_check(self):
    """
    Run a dedicated external MCP integration readiness probe.

    Persists results in DiagnosticHistory so integrity/status surfaces can
    reason over trends and repeated failures.
    """
    db = SessionLocal()
    start_time = datetime.now(timezone.utc)

    try:
        logger.info("Running scheduled external MCP readiness probe...")
        from modules.services.external_mcp_readiness_service import run_external_mcp_readiness_probe

        probe = run_external_mcp_readiness_probe(db)
        duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

        history_entry = DiagnosticHistory(
            diagnostic_type="external_mcp_readiness",
            scope="platform",
            status=probe.status,
            duration_ms=duration_ms,
            summary=probe.summary,
            checks=probe.checks,
            metrics=probe.metrics,
            triggered_by="scheduled",
        )
        db.add(history_entry)
        db.commit()

        logger.info(
            "Scheduled external MCP readiness probe complete: status=%s duration=%dms",
            probe.status,
            duration_ms,
        )

        if probe.status in {"degraded", "unhealthy"}:
            _trigger_health_alert(db, history_entry)

        return {
            "status": probe.status,
            "duration_ms": duration_ms,
            "summary": probe.summary,
            "history_id": history_entry.id,
        }
    except Exception as e:
        logger.error("Scheduled external MCP readiness probe failed: %s", str(e), exc_info=True)
        # The probe raised mid-flight, which may have left the SQLAlchemy
        # session in a failed-transaction state. Rolling back explicitly
        # before any follow-up writes avoids the
        # "PendingRollbackError: transaction has been rolled back" cascade
        # that showed up in post-reset logs.
        try:
            db.rollback()
        except Exception:
            pass
        try:
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            history_entry = DiagnosticHistory(
                diagnostic_type="external_mcp_readiness",
                scope="platform",
                status="error",
                duration_ms=duration_ms,
                summary={"error": str(e)},
                checks=[],
                metrics={},
                triggered_by="scheduled",
            )
            db.add(history_entry)
            db.commit()
        except Exception:
            pass
        raise
    finally:
        db.close()


@shared_task(
    name="modules.tasks.diagnostics_tasks.scheduled_comprehensive_audit",
    bind=True,
    max_retries=1,
    default_retry_delay=300,
)
def scheduled_comprehensive_audit(self):
    """
    Run a comprehensive health audit and store results in DiagnosticHistory.

    This task runs every 4 hours and performs a full system audit including:
    - All health checks
    - Provider health
    - Resource utilization
    - Error pattern analysis

    Results are stored for trending and compliance.
    """
    # Comprehensive audit runs the full ~100-check integrity suite,
    # including ``memory.storage_limits`` which aggregates across
    # ``agent_memories``. Same RLS rationale as ``run_scheduled_health_check``
    # above — use ``laborforge_admin`` (BYPASSRLS) so cross-tenant
    # checks see real rows.
    from modules.database import AdminSessionLocal
    db = AdminSessionLocal()
    start_time = datetime.now(timezone.utc)

    try:
        logger.info("Running scheduled comprehensive audit...")

        from modules.services.platform_integrity_service import PlatformIntegrityService

        # Run full integrity check
        service = PlatformIntegrityService(db)
        report = service.run_and_persist(scope="platform", mode="light")

        duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

        # Map integrity status to diagnostic status
        status_map = {
            "pass": "healthy",
            "warn": "degraded",
            "fail": "unhealthy",
        }
        status = status_map.get(report.status, "error")

        # Build summary from report
        summary = report.summary if hasattr(report, 'summary') else {}
        checks = report.checks if hasattr(report, 'checks') else []

        # Get resource metrics
        metrics = _get_resource_metrics()

        # Store in history
        history_entry = DiagnosticHistory(
            diagnostic_type="health_comprehensive",
            scope="platform",
            status=status,
            duration_ms=duration_ms,
            summary=summary,
            checks=checks,
            metrics=metrics,
            triggered_by="scheduled",
        )
        db.add(history_entry)
        db.commit()

        logger.info(
            "Scheduled comprehensive audit complete: status=%s duration=%dms checks=%d",
            status, duration_ms, len(checks)
        )

        # Alert if unhealthy
        if status == "unhealthy":
            _trigger_health_alert(db, history_entry)

        return {
            "status": status,
            "duration_ms": duration_ms,
            "checks_count": len(checks),
            "integrity_report_id": report.id if hasattr(report, 'id') else None,
            "history_id": history_entry.id,
        }

    except Exception as e:
        logger.error("Scheduled comprehensive audit failed: %s", str(e), exc_info=True)

        # Record the failure
        try:
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            history_entry = DiagnosticHistory(
                diagnostic_type="health_comprehensive",
                scope="platform",
                status="error",
                duration_ms=duration_ms,
                summary={"error": str(e)},
                checks=[],
                triggered_by="scheduled",
            )
            db.add(history_entry)
            db.commit()
        except Exception:
            pass

        raise
    finally:
        db.close()


@shared_task(
    name="modules.tasks.diagnostics_tasks.cleanup_diagnostic_history",
    bind=True,
)
def cleanup_diagnostic_history(self, days_to_keep: int = 30):
    """
    Cleanup old diagnostic history records.

    Args:
        days_to_keep: Number of days of history to retain (default 30)
    """
    db = SessionLocal()

    try:
        logger.info("Cleaning up diagnostic history older than %d days...", days_to_keep)

        cutoff_date = datetime.now(timezone.utc) - timedelta(days=days_to_keep)

        # Delete old records
        deleted_count = db.query(DiagnosticHistory).filter(
            DiagnosticHistory.created_at < cutoff_date
        ).delete(synchronize_session=False)

        db.commit()

        logger.info("Deleted %d old diagnostic history records", deleted_count)

        return {"deleted_count": deleted_count}

    except Exception as e:
        logger.error("Failed to cleanup diagnostic history: %s", str(e), exc_info=True)
        db.rollback()
        raise
    finally:
        db.close()


def _get_resource_metrics() -> dict:
    """
    Get current resource metrics for storage.
    """
    try:
        import psutil

        return {
            "cpu_percent": psutil.cpu_percent(interval=1),
            "memory_percent": psutil.virtual_memory().percent,
            "disk_percent": psutil.disk_usage('/').percent,
        }
    except Exception as e:
        logger.warning("Failed to get resource metrics: %s", e)
        return {}


def _trigger_health_alert(db, history_entry: DiagnosticHistory) -> None:
    """
    Trigger an alert for unhealthy status.

    Uses DiagnosticAlertService to send alerts through configured channels.
    """
    try:
        from modules.services.diagnostic_alert_service import DiagnosticAlertService

        logger.warning(
            "HEALTH ALERT: Platform health is %s - diagnostic_id=%d",
            history_entry.status,
            history_entry.id
        )

        # Use the alert service
        alert_service = DiagnosticAlertService(db)
        alert_id = alert_service.send_health_alert(
            status=history_entry.status,
            summary=history_entry.summary,
            diagnostic_id=history_entry.id,
        )

        # Mark alert as generated
        history_entry.alert_generated = True
        if alert_id:
            history_entry.alert_id = alert_id
        db.commit()

        logger.info("Health alert triggered: notification_id=%s", alert_id)

    except Exception as e:
        logger.error("Failed to trigger health alert: %s", e, exc_info=True)
        # Make sure a failed alert write doesn't poison the session for the
        # caller that's about to add more history rows.
        try:
            db.rollback()
        except Exception:
            pass
