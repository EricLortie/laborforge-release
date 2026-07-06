"""
VM Health Tasks

Celery tasks for automated VM health monitoring, cleanup, and cost tracking.

Key Features:
- Periodic health checks for running VMs
- Automatic termination of expired VMs
- Quota usage monitoring and alerts
- Cost tracking and burn rate alerts

Scheduled via Celery Beat:
- Health checks: every 5 minutes
- Expired VM cleanup: every 15 minutes
- Cost alerts: hourly

Note: These tasks only run when VM provisioning is enabled (LABORFORGE_ENV=local).
"""

import logging
import os
from datetime import datetime, timezone
from typing import Dict, Any, List

from celery import shared_task

from modules.celery_app import celery_llm_priority_context

logger = logging.getLogger(__name__)


def is_vm_provisioning_enabled() -> bool:
    """
    Check if VM provisioning is enabled for the current environment.

    VM provisioning is only available in 'local' environment (developer workstations).
    It requires Docker-in-Docker access which isn't available in cloud deployments.
    """
    env = os.environ.get("LABORFORGE_ENV", "dev").lower()
    # VM provisioning is only in LOCAL_SERVERS, not DEV or PROD
    return env == "local"

# Alerting thresholds
QUOTA_WARNING_THRESHOLD = 0.8  # 80% usage
QUOTA_CRITICAL_THRESHOLD = 0.95  # 95% usage
HOURLY_BURN_RATE_WARNING = 1.0  # $1/hour burn rate warning
HOURLY_BURN_RATE_CRITICAL = 5.0  # $5/hour burn rate critical


@shared_task(
    name="modules.tasks.vm_health_tasks.check_vm_health",
    bind=True,
    max_retries=2,
    default_retry_delay=60,
    queue="default",
)
def check_vm_health(self) -> Dict[str, Any]:
    """
    Perform health checks on all running VMs across all ecosystems.

    This task runs every 5 minutes to:
    1. Check connectivity to running VMs
    2. Identify VMs past their expiration time
    3. Flag VMs with health issues

    Returns:
        Dict containing health check results summary
    """
    # Skip if VM provisioning isn't enabled for this environment
    if not is_vm_provisioning_enabled():
        return {"status": "skipped", "reason": "VM provisioning not enabled (requires LABORFORGE_ENV=local)"}

    import asyncio
    from modules.database import SessionLocal
    from modules.models import Ecosystem, VMInstance
    from modules.services.metrics.vm_provisioning import VMHealthChecker

    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "ecosystems_checked": 0,
        "vms_checked": 0,
        "healthy": 0,
        "unhealthy": 0,
        "expired": 0,
        "unreachable": 0,
        "errors": [],
    }

    try:
        with celery_llm_priority_context("default"):
            db = SessionLocal()
            try:
                # Get all platform ecosystems with running VMs
                # Use subquery to avoid JSON column comparison issues with distinct()
                from sqlalchemy import distinct as sa_distinct, or_, select
                ecosystem_ids_subquery = select(sa_distinct(VMInstance.ecosystem_id)).where(
                    VMInstance.status.in_(["running", "ready"])
                ).scalar_subquery()

                from modules.platform_ecosystem_constants import VM_GAME_INFRA_ECOSYSTEM_SLUGS

                ecosystems_with_vms = db.query(Ecosystem).filter(
                    or_(
                        Ecosystem.is_platform == True,  # noqa: E712
                        Ecosystem.slug.in_(VM_GAME_INFRA_ECOSYSTEM_SLUGS),
                    ),
                    Ecosystem.is_active == True,  # noqa: E712
                    Ecosystem.id.in_(ecosystem_ids_subquery),
                ).all()

                results["ecosystems_checked"] = len(ecosystems_with_vms)

                if not ecosystems_with_vms:
                    logger.debug("[VM_HEALTH] No ecosystems with running VMs found")
                    return results

                for ecosystem in ecosystems_with_vms:
                    try:
                        checker = VMHealthChecker(db, ecosystem.id)
                        ecosystem_results = asyncio.run(checker.check_all_running_vms())

                        results["vms_checked"] += ecosystem_results.get("total", 0)
                        results["healthy"] += ecosystem_results.get("healthy", 0)
                        results["unhealthy"] += ecosystem_results.get("unhealthy", 0)
                        results["expired"] += ecosystem_results.get("expired", 0)
                        results["unreachable"] += ecosystem_results.get("unreachable", 0)

                        # Log warnings for unhealthy VMs
                        for detail in ecosystem_results.get("details", []):
                            if not detail.get("healthy"):
                                logger.warning(
                                    f"[VM_HEALTH] Unhealthy VM: {detail.get('name')} "
                                    f"(id={detail.get('vm_id')}) in ecosystem {ecosystem.slug}: "
                                    f"{detail.get('status')}"
                                )

                    except Exception as e:
                        logger.error(f"[VM_HEALTH] Failed to check ecosystem {ecosystem.slug}: {e}")
                        results["errors"].append({
                            "ecosystem": ecosystem.slug,
                            "error": str(e),
                        })

                logger.info(
                    f"[VM_HEALTH] Checked {results['vms_checked']} VMs: "
                    f"{results['healthy']} healthy, {results['unhealthy']} unhealthy, "
                    f"{results['expired']} expired, {results['unreachable']} unreachable"
                )

            finally:
                db.close()

    except Exception as e:
        logger.error(f"[VM_HEALTH] Task failed: {e}")
        results["errors"].append({"task": "check_vm_health", "error": str(e)})

    return results


@shared_task(
    name="modules.tasks.vm_health_tasks.cleanup_expired_vms",
    bind=True,
    max_retries=2,
    default_retry_delay=120,
    queue="default",
)
def cleanup_expired_vms(self, dry_run: bool = False) -> Dict[str, Any]:
    """
    Find and terminate VMs past their expiration time.

    This task runs every 15 minutes to enforce VM lifetime limits.
    By default, performs actual termination. Set dry_run=True for audit mode.

    Args:
        dry_run: If True, only report what would be terminated

    Returns:
        Dict containing cleanup results
    """
    # Skip if VM provisioning isn't enabled for this environment
    if not is_vm_provisioning_enabled():
        return {"status": "skipped", "reason": "VM provisioning not enabled (requires LABORFORGE_ENV=local)"}

    import asyncio
    from modules.database import SessionLocal
    from modules.models import Ecosystem, VMInstance
    from modules.services.metrics.vm_provisioning import VMHealthChecker
    from modules.services.vm_quota_service import VMQuotaService

    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dry_run": dry_run,
        "ecosystems_checked": 0,
        "expired_found": 0,
        "terminated": 0,
        "failed": 0,
        "cost_recovered": 0.0,
        "errors": [],
    }

    try:
        with celery_llm_priority_context("default"):
            db = SessionLocal()
            try:
                # Get all platform ecosystems
                platform_ecosystems = db.query(Ecosystem).filter(
                    Ecosystem.is_platform == True,  # noqa: E712
                    Ecosystem.is_active == True,  # noqa: E712
                ).all()

                results["ecosystems_checked"] = len(platform_ecosystems)

                for ecosystem in platform_ecosystems:
                    try:
                        checker = VMHealthChecker(db, ecosystem.id)
                        cleanup_results = asyncio.run(
                            checker.cleanup_expired_vms(dry_run=dry_run)
                        )

                        results["expired_found"] += cleanup_results.get("found", 0)
                        results["terminated"] += cleanup_results.get("terminated", 0)
                        results["failed"] += cleanup_results.get("failed", 0)

                        # Calculate cost recovery (stopped hourly costs)
                        for detail in cleanup_results.get("details", []):
                            if detail.get("action") == "terminated":
                                # Find VM to get hourly cost
                                vm = db.query(VMInstance).filter(
                                    VMInstance.id == detail.get("vm_id")
                                ).first()
                                if vm and vm.hourly_cost_usd:
                                    results["cost_recovered"] += float(vm.hourly_cost_usd)

                        # Log terminations
                        for detail in cleanup_results.get("details", []):
                            action = detail.get("action")
                            if action == "terminated":
                                logger.info(
                                    f"[VM_CLEANUP] Terminated expired VM: {detail.get('name')} "
                                    f"(id={detail.get('vm_id')}) - overdue by {detail.get('hours_overdue')}h"
                                )
                            elif action == "terminate_failed" or action == "error":
                                logger.error(
                                    f"[VM_CLEANUP] Failed to terminate VM: {detail.get('name')} "
                                    f"(id={detail.get('vm_id')}): {detail.get('error', 'unknown')}"
                                )

                    except Exception as e:
                        logger.error(f"[VM_CLEANUP] Failed for ecosystem {ecosystem.slug}: {e}")
                        results["errors"].append({
                            "ecosystem": ecosystem.slug,
                            "error": str(e),
                        })

                results["cost_recovered"] = round(results["cost_recovered"], 4)

                if results["terminated"] > 0:
                    logger.info(
                        f"[VM_CLEANUP] Terminated {results['terminated']} expired VMs, "
                        f"recovering ~${results['cost_recovered']}/hour"
                    )

            finally:
                db.close()

    except Exception as e:
        logger.error(f"[VM_CLEANUP] Task failed: {e}")
        results["errors"].append({"task": "cleanup_expired_vms", "error": str(e)})

    return results


# Grace period before a container with no DB row is considered orphaned. Long
# enough to cover a slow provision (image pull, bootstrap install) without
# letting forgotten containers accumulate.
ORPHAN_REAP_GRACE_SECONDS = 3600


@shared_task(
    name="modules.tasks.vm_health_tasks.reap_orphan_vm_containers",
    bind=True,
    max_retries=1,
    default_retry_delay=120,
    queue="low_priority",
)
def reap_orphan_vm_containers(self, dry_run: bool = False) -> Dict[str, Any]:
    """
    Remove Docker containers labeled ``laborforge.vm=true`` that have no
    matching ``VMInstance`` DB row.

    ``cleanup_expired_vms`` only walks DB rows, so a provision that crashes
    after ``containers.create()`` but before the DB row is committed leaks a
    container forever. This task closes that gap by reconciling the Docker
    daemon against the DB.

    Only non-running containers older than ``ORPHAN_REAP_GRACE_SECONDS`` are
    reaped, so in-flight provisions are not disturbed.
    """
    if not is_vm_provisioning_enabled():
        return {"status": "skipped", "reason": "VM provisioning not enabled (requires LABORFORGE_ENV=local)"}

    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dry_run": dry_run,
        "candidates": 0,
        "reaped": 0,
        "skipped_running": 0,
        "skipped_in_grace": 0,
        "skipped_db_match": 0,
        "failed": 0,
        "details": [],
        "errors": [],
    }

    try:
        import docker
        client = docker.from_env()
    except Exception as e:
        logger.warning(f"[VM_REAP] Docker client unavailable, skipping: {e}")
        return {"status": "skipped", "reason": f"Docker unavailable: {e}"}

    try:
        from modules.database import SessionLocal
        from modules.models import VMInstance

        containers = client.containers.list(
            all=True, filters={"label": "laborforge.vm=true"}
        )

        db = SessionLocal()
        try:
            known_ids = {
                row[0] for row in db.query(VMInstance.instance_id).all() if row[0]
            }
        finally:
            db.close()

        now = datetime.now(timezone.utc)

        for container in containers:
            short_id = container.id[:12]
            name = container.name
            status = container.status

            if status == "running":
                results["skipped_running"] += 1
                continue

            if short_id in known_ids:
                results["skipped_db_match"] += 1
                continue

            labels = container.labels or {}
            created_at_str = labels.get("laborforge.created_at") or container.attrs.get("Created")
            container_age_seconds: float = float("inf")
            if created_at_str:
                try:
                    created_at = datetime.fromisoformat(
                        created_at_str.replace("Z", "+00:00")
                    )
                    container_age_seconds = (now - created_at).total_seconds()
                except Exception:
                    pass

            if container_age_seconds < ORPHAN_REAP_GRACE_SECONDS:
                results["skipped_in_grace"] += 1
                continue

            results["candidates"] += 1
            detail = {
                "container_id": short_id,
                "name": name,
                "status": status,
                "age_seconds": int(container_age_seconds) if container_age_seconds != float("inf") else None,
                "vm_name": labels.get("laborforge.vm_name"),
                "ecosystem_id": labels.get("laborforge.ecosystem_id"),
                "requested_by": labels.get("laborforge.requested_by"),
            }

            if dry_run:
                detail["action"] = "would_reap"
                results["details"].append(detail)
                continue

            try:
                container.remove(force=True)
                results["reaped"] += 1
                detail["action"] = "reaped"
                logger.info(
                    f"[VM_REAP] Reaped orphan container {name} ({short_id}) "
                    f"status={status} age={detail['age_seconds']}s "
                    f"requested_by={detail['requested_by']}"
                )
            except Exception as e:
                results["failed"] += 1
                detail["action"] = "reap_failed"
                detail["error"] = str(e)
                logger.error(
                    f"[VM_REAP] Failed to reap {name} ({short_id}): {e}"
                )
            results["details"].append(detail)

        if results["reaped"] > 0:
            logger.info(
                f"[VM_REAP] Reaped {results['reaped']} orphan VM containers "
                f"(failed={results['failed']}, in_grace={results['skipped_in_grace']}, "
                f"running={results['skipped_running']}, db_match={results['skipped_db_match']})"
            )

    except Exception as e:
        logger.error(f"[VM_REAP] Task failed: {e}")
        results["errors"].append({"task": "reap_orphan_vm_containers", "error": str(e)})

    return results


@shared_task(
    name="modules.tasks.vm_health_tasks.check_vm_quota_alerts",
    bind=True,
    max_retries=1,
    default_retry_delay=300,
    queue="default",
)
def check_vm_quota_alerts(self) -> Dict[str, Any]:
    """
    Check VM quota usage and generate alerts for high utilization.

    This task runs hourly to:
    1. Check quota utilization across ecosystems
    2. Calculate current burn rate
    3. Generate alerts for high usage

    Returns:
        Dict containing quota alert results
    """
    # Skip if VM provisioning isn't enabled for this environment
    if not is_vm_provisioning_enabled():
        return {"status": "skipped", "reason": "VM provisioning not enabled (requires LABORFORGE_ENV=local)"}

    from modules.database import SessionLocal
    from modules.models import Ecosystem, VMQuotaUsage, VMInstance
    from sqlalchemy import func

    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "ecosystems_checked": 0,
        "warnings": [],
        "critical": [],
        "hourly_burn_rate": 0.0,
        "active_vms": 0,
        "errors": [],
    }

    try:
        with celery_llm_priority_context("default"):
            db = SessionLocal()
            try:
                # Calculate total hourly burn rate
                burn_rate = db.query(func.sum(VMInstance.hourly_cost_usd)).filter(
                    VMInstance.status.in_(["running", "ready"])
                ).scalar() or 0

                results["hourly_burn_rate"] = round(float(burn_rate), 4)

                # Count active VMs
                results["active_vms"] = db.query(VMInstance).filter(
                    VMInstance.status.in_(["running", "ready"])
                ).count()

                # Alert on high burn rate
                if results["hourly_burn_rate"] >= HOURLY_BURN_RATE_CRITICAL:
                    alert = {
                        "type": "burn_rate_critical",
                        "hourly_rate": results["hourly_burn_rate"],
                        "daily_projected": round(results["hourly_burn_rate"] * 24, 2),
                        "monthly_projected": round(results["hourly_burn_rate"] * 24 * 30, 2),
                    }
                    results["critical"].append(alert)
                    logger.error(
                        f"[VM_QUOTA] CRITICAL: Hourly burn rate ${results['hourly_burn_rate']:.2f}/hr "
                        f"(~${alert['monthly_projected']:.2f}/month projected)"
                    )
                elif results["hourly_burn_rate"] >= HOURLY_BURN_RATE_WARNING:
                    alert = {
                        "type": "burn_rate_warning",
                        "hourly_rate": results["hourly_burn_rate"],
                        "daily_projected": round(results["hourly_burn_rate"] * 24, 2),
                    }
                    results["warnings"].append(alert)
                    logger.warning(
                        f"[VM_QUOTA] WARNING: Hourly burn rate ${results['hourly_burn_rate']:.2f}/hr"
                    )

                # Check quota usage per ecosystem
                quota_usages = db.query(VMQuotaUsage).all()
                results["ecosystems_checked"] = len(quota_usages)

                for usage in quota_usages:
                    ecosystem = db.query(Ecosystem).filter(
                        Ecosystem.id == usage.ecosystem_id
                    ).first()
                    ecosystem_slug = ecosystem.slug if ecosystem else f"id:{usage.ecosystem_id}"

                    # Check concurrent VM limit
                    if usage.current_concurrent_vms > 0:
                        # Get ecosystem limits from settings
                        max_concurrent = 10  # Default
                        if ecosystem and ecosystem.settings:
                            vm_settings = ecosystem.settings.get("vm_provisioning", {})
                            max_concurrent = vm_settings.get("max_concurrent_vms", 10)

                        utilization = usage.current_concurrent_vms / max_concurrent

                        if utilization >= QUOTA_CRITICAL_THRESHOLD:
                            results["critical"].append({
                                "type": "concurrent_vms_critical",
                                "ecosystem": ecosystem_slug,
                                "current": usage.current_concurrent_vms,
                                "max": max_concurrent,
                                "utilization": round(utilization * 100, 1),
                            })
                            logger.error(
                                f"[VM_QUOTA] CRITICAL: {ecosystem_slug} at "
                                f"{usage.current_concurrent_vms}/{max_concurrent} concurrent VMs"
                            )
                        elif utilization >= QUOTA_WARNING_THRESHOLD:
                            results["warnings"].append({
                                "type": "concurrent_vms_warning",
                                "ecosystem": ecosystem_slug,
                                "current": usage.current_concurrent_vms,
                                "max": max_concurrent,
                                "utilization": round(utilization * 100, 1),
                            })
                            logger.warning(
                                f"[VM_QUOTA] WARNING: {ecosystem_slug} at "
                                f"{usage.current_concurrent_vms}/{max_concurrent} concurrent VMs"
                            )

                logger.info(
                    f"[VM_QUOTA] Checked {results['ecosystems_checked']} ecosystems: "
                    f"{len(results['warnings'])} warnings, {len(results['critical'])} critical"
                )

            finally:
                db.close()

    except Exception as e:
        logger.error(f"[VM_QUOTA] Task failed: {e}")
        results["errors"].append({"task": "check_vm_quota_alerts", "error": str(e)})

    return results


@shared_task(
    name="modules.tasks.vm_health_tasks.collect_vm_metrics",
    bind=True,
    max_retries=1,
    default_retry_delay=60,
    queue="default",
)
def collect_vm_metrics(self) -> Dict[str, Any]:
    """
    Collect VM metrics for dashboard snapshots.

    This task runs periodically to gather VM-related metrics
    that are stored in the dashboard snapshot.

    Returns:
        Dict containing collected VM metrics
    """
    # Skip if VM provisioning isn't enabled for this environment
    if not is_vm_provisioning_enabled():
        return {"status": "skipped", "reason": "VM provisioning not enabled (requires LABORFORGE_ENV=local)"}

    from modules.database import SessionLocal
    from modules.services.metrics.vm_provisioning import VMMetricsCollector

    results = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "success": False,
        "metrics": {},
        "errors": [],
    }

    try:
        with celery_llm_priority_context("default"):
            db = SessionLocal()
            try:
                collector = VMMetricsCollector(db)
                metrics = collector.collect(time_range="24h")

                results["success"] = True
                results["metrics"] = metrics

                logger.info(
                    f"[VM_METRICS] Collected: {metrics.get('vms_running', 0)} running VMs, "
                    f"${metrics.get('hourly_burn_rate', 0):.4f}/hr burn rate"
                )

            finally:
                db.close()

    except Exception as e:
        logger.error(f"[VM_METRICS] Task failed: {e}")
        results["errors"].append({"task": "collect_vm_metrics", "error": str(e)})

    return results
