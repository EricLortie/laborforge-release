"""
VM Lifecycle Celery Tasks.

Background tasks for VM lifecycle management:
- Usage tracking and cost calculation
- Auto-termination of expired VMs
- Quota cleanup
- Health monitoring
"""

import logging
import asyncio
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="vm_lifecycle.track_usage",
    autoretry_for=(Exception,),
    retry_kwargs={"max_retries": 2, "countdown": 30},
)
def track_vm_usage(self, ecosystem_id: int = None) -> Dict[str, Any]:
    """
    Track VM usage and update costs.

    Runs periodically (e.g., every 5 minutes) to:
    - Update total_cost_usd for running VMs
    - Record usage in quota tracking
    - Update peak concurrent VM counts

    Args:
        ecosystem_id: Optional ecosystem to track. If None, tracks all.

    Returns:
        Summary of tracked VMs
    """
    from modules.database import SessionLocal
    from modules.models import VMInstance as VMInstanceModel
    from modules.services.vm_quota_service import VMQuotaService

    db = SessionLocal()
    try:
        query = db.query(VMInstanceModel).filter(
            VMInstanceModel.status.in_(["running", "ready", "provisioning"]),
        )

        if ecosystem_id:
            query = query.filter(VMInstanceModel.ecosystem_id == ecosystem_id)

        vms = query.all()

        tracked = 0
        total_hours = 0.0
        total_cost = 0.0

        now = datetime.now(timezone.utc)

        for vm in vms:
            if not vm.created_at:
                continue

            # Calculate hours since creation or last update
            if vm.extra_data and vm.extra_data.get("last_usage_tracked_at"):
                last_tracked = datetime.fromisoformat(vm.extra_data["last_usage_tracked_at"])
            else:
                last_tracked = vm.created_at

            hours_since = (now - last_tracked).total_seconds() / 3600

            if hours_since < 0.01:  # Less than ~36 seconds
                continue

            # Calculate cost for this period
            period_cost = float(vm.hourly_cost_usd) * hours_since

            # Update VM total cost
            vm.total_cost_usd = float(vm.total_cost_usd or 0) + period_cost

            # Update last tracked time
            if not vm.extra_data:
                vm.extra_data = {}
            vm.extra_data["last_usage_tracked_at"] = now.isoformat()

            # Track in quota service
            try:
                quota_service = VMQuotaService(db, vm.ecosystem_id)
                quota_service.record_usage(
                    hours=hours_since,
                    cost_usd=period_cost,
                    agent_id=vm.requested_by_agent_id,
                )
            except Exception as e:
                logger.warning(f"Failed to record quota usage for VM {vm.id}: {e}")

            tracked += 1
            total_hours += hours_since
            total_cost += period_cost

        db.commit()

        logger.info(
            f"Tracked usage for {tracked} VMs: {total_hours:.2f} hours, ${total_cost:.4f}"
        )

        return {
            "status": "success",
            "vms_tracked": tracked,
            "total_hours": total_hours,
            "total_cost": total_cost,
        }

    except Exception as e:
        logger.error(f"Failed to track VM usage: {e}")
        db.rollback()
        raise

    finally:
        db.close()


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="vm_lifecycle.terminate_expired",
    autoretry_for=(Exception,),
    retry_kwargs={"max_retries": 2, "countdown": 60},
)
def terminate_expired_vms(self) -> Dict[str, Any]:
    """
    Terminate VMs that have exceeded their lifetime.

    Runs periodically to enforce max_lifetime_seconds on VMs.

    Returns:
        Summary of terminated VMs
    """
    from modules.database import SessionLocal
    from modules.models import VMInstance as VMInstanceModel
    from modules.providers.vm_provisioning import VMProviderFactory

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)

        # Find VMs past their expiration
        expired_vms = db.query(VMInstanceModel).filter(
            VMInstanceModel.status.in_(["running", "ready", "stopped"]),
            VMInstanceModel.expires_at.isnot(None),
            VMInstanceModel.expires_at < now,
        ).all()

        terminated = 0
        errors = []

        for vm in expired_vms:
            try:
                # Terminate via provider
                provider = VMProviderFactory.get_provider(vm.provider, vm.ecosystem_id)
                success = asyncio.run(provider.terminate_instance(vm.instance_id))

                if success:
                    vm.status = "terminated"
                    vm.terminated_at = now

                    # Calculate final cost
                    if vm.created_at and vm.hourly_cost_usd > 0:
                        hours = (now - vm.created_at).total_seconds() / 3600
                        vm.total_cost_usd = float(vm.hourly_cost_usd) * hours

                    terminated += 1
                    logger.info(
                        f"Terminated expired VM {vm.id} ({vm.instance_id}) "
                        f"in ecosystem {vm.ecosystem_id}"
                    )
                else:
                    errors.append({"vm_id": vm.id, "error": "Provider termination failed"})

            except Exception as e:
                logger.error(f"Failed to terminate VM {vm.id}: {e}")
                errors.append({"vm_id": vm.id, "error": str(e)})

        db.commit()

        return {
            "status": "success",
            "vms_terminated": terminated,
            "errors": errors,
        }

    except Exception as e:
        logger.error(f"Failed to terminate expired VMs: {e}")
        db.rollback()
        raise

    finally:
        db.close()


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="vm_lifecycle.cleanup_tokens",
    autoretry_for=(Exception,),
    retry_kwargs={"max_retries": 2, "countdown": 60},
)
def cleanup_expired_bootstrap_tokens(self) -> Dict[str, Any]:
    """
    Clean up expired bootstrap tokens.

    Runs periodically to remove tokens expired more than 24 hours ago.

    Returns:
        Number of tokens deleted
    """
    from modules.database import SessionLocal
    from modules.models import VMBootstrapToken

    db = SessionLocal()
    try:
        # Delete tokens expired more than 24 hours ago
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

        result = db.query(VMBootstrapToken).filter(
            VMBootstrapToken.expires_at < cutoff,
        ).delete(synchronize_session=False)

        db.commit()

        if result > 0:
            logger.info(f"Cleaned up {result} expired bootstrap tokens")

        return {
            "status": "success",
            "tokens_deleted": result,
        }

    except Exception as e:
        logger.error(f"Failed to cleanup bootstrap tokens: {e}")
        db.rollback()
        raise

    finally:
        db.close()


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="vm_lifecycle.sync_status",
    autoretry_for=(Exception,),
    retry_kwargs={"max_retries": 2, "countdown": 30},
)
def sync_vm_status(self, ecosystem_id: int = None) -> Dict[str, Any]:
    """
    Sync VM status with providers.

    Runs periodically to ensure database status matches provider reality.
    Detects VMs that have stopped/terminated unexpectedly.

    Args:
        ecosystem_id: Optional ecosystem to sync. If None, syncs all.

    Returns:
        Summary of status changes
    """
    from modules.database import SessionLocal
    from modules.models import VMInstance as VMInstanceModel
    from modules.providers.vm_provisioning import VMProviderFactory

    db = SessionLocal()
    try:
        query = db.query(VMInstanceModel).filter(
            VMInstanceModel.status.in_(["running", "ready", "provisioning", "stopped"]),
        )

        if ecosystem_id:
            query = query.filter(VMInstanceModel.ecosystem_id == ecosystem_id)

        vms = query.all()

        synced = 0
        changed = 0

        for vm in vms:
            try:
                provider = VMProviderFactory.get_provider(vm.provider, vm.ecosystem_id)
                current_instance = asyncio.run(provider.get_instance(vm.instance_id))

                if current_instance is None:
                    # VM no longer exists at provider
                    if vm.status != "terminated":
                        vm.status = "terminated"
                        vm.terminated_at = datetime.now(timezone.utc)
                        changed += 1
                        logger.warning(
                            f"VM {vm.id} ({vm.instance_id}) no longer exists at provider, "
                            f"marking as terminated"
                        )
                elif current_instance.status != vm.status:
                    old_status = vm.status
                    vm.status = current_instance.status
                    changed += 1
                    logger.info(
                        f"VM {vm.id} status changed: {old_status} -> {current_instance.status}"
                    )

                synced += 1

            except Exception as e:
                logger.debug(f"Could not sync VM {vm.id}: {e}")

        db.commit()

        return {
            "status": "success",
            "vms_synced": synced,
            "status_changes": changed,
        }

    except Exception as e:
        logger.error(f"Failed to sync VM status: {e}")
        db.rollback()
        raise

    finally:
        db.close()


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="vm_lifecycle.health_check",
)
def vm_health_check(self, vm_id: int) -> Dict[str, Any]:
    """
    Check health of a specific VM.

    Can be triggered on-demand or as part of monitoring.

    Args:
        vm_id: VM database ID to check

    Returns:
        Health status information
    """
    from modules.database import SessionLocal
    from modules.models import VMInstance as VMInstanceModel
    from modules.providers.vm_provisioning import VMProviderFactory

    db = SessionLocal()
    try:
        vm = db.query(VMInstanceModel).filter(VMInstanceModel.id == vm_id).first()

        if not vm:
            return {"status": "error", "error": "VM not found"}

        if vm.status == "terminated":
            return {"status": "success", "health": "terminated"}

        try:
            provider = VMProviderFactory.get_provider(vm.provider, vm.ecosystem_id)
            current_instance = asyncio.run(provider.get_instance(vm.instance_id))

            if current_instance is None:
                return {
                    "status": "success",
                    "health": "not_found",
                    "message": "VM not found at provider",
                }

            return {
                "status": "success",
                "health": "ok" if current_instance.status in ("running", "ready") else current_instance.status,
                "provider_status": current_instance.status,
                "private_ip": current_instance.private_ip,
                "public_ip": current_instance.public_ip,
            }

        except Exception as e:
            return {
                "status": "error",
                "health": "unknown",
                "error": str(e),
            }

    finally:
        db.close()
