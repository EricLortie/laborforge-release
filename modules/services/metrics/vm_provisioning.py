"""
VM Provisioning Metrics Collector

Collects metrics from VMInstance, VMQuotaUsage, and VMBootstrapToken tables
for monitoring VM resource usage, costs, and security.
"""

import logging
from typing import Dict, Any
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.services.metrics.base import BaseMetricsCollector

logger = logging.getLogger(__name__)


class VMMetricsCollector(BaseMetricsCollector):
    """
    Collector for VM provisioning and usage metrics.

    Tracks:
    - VM instance counts and states
    - Resource utilization (CPUs, memory)
    - Cost tracking
    - Quota usage
    - Bootstrap token status
    - Provider breakdown
    """

    def collect(self, time_range: str = "24h") -> Dict[str, Any]:
        """
        Collect VM provisioning metrics.

        Args:
            time_range: Time window for temporal metrics

        Returns:
            Dictionary with VM instance, quota, and security metrics
        """
        from modules.models import (
            VMInstance, VMQuotaUsage, VMBootstrapToken
        )

        cutoff = self._cutoff_for_window(time_range)

        # VM Instance counts
        vms_total = self._safe_count(
            "vms_total",
            lambda: self.db.query(VMInstance).count()
        )

        vms_running = self._safe_count(
            "vms_running",
            lambda: self.db.query(VMInstance).filter(
                VMInstance.status.in_(["running", "ready"])
            ).count()
        )

        vms_stopped = self._safe_count(
            "vms_stopped",
            lambda: self.db.query(VMInstance).filter(
                VMInstance.status == "stopped"
            ).count()
        )

        vms_terminated = self._safe_count(
            "vms_terminated",
            lambda: self.db.query(VMInstance).filter(
                VMInstance.status == "terminated"
            ).count()
        )

        vms_provisioning = self._safe_count(
            "vms_provisioning",
            lambda: self.db.query(VMInstance).filter(
                VMInstance.status == "provisioning"
            ).count()
        )

        vms_error = self._safe_count(
            "vms_error",
            lambda: self.db.query(VMInstance).filter(
                VMInstance.status == "error"
            ).count()
        )

        # VMs provisioned in time window
        vms_provisioned_recent = self._safe_count(
            "vms_provisioned_recent",
            lambda: self.db.query(VMInstance).filter(
                VMInstance.created_at >= cutoff
            ).count()
        )

        # VMs terminated in time window
        vms_terminated_recent = self._safe_count(
            "vms_terminated_recent",
            lambda: self.db.query(VMInstance).filter(
                VMInstance.terminated_at >= cutoff
            ).count()
        )

        # Resource utilization (running VMs)
        resource_metrics = None
        try:
            resource_metrics = self.db.query(
                func.sum(VMInstance.cpus).label("total_cpus"),
                func.sum(VMInstance.memory_gb).label("total_memory_gb"),
                func.sum(VMInstance.disk_gb).label("total_disk_gb"),
            ).filter(
                VMInstance.status.in_(["running", "ready"])
            ).first()
        except Exception as e:
            logger.warning(f"Failed to get VM resource metrics: {e}")
            self.db.rollback()

        total_cpus_used = int(resource_metrics.total_cpus or 0) if resource_metrics else 0
        total_memory_gb_used = int(resource_metrics.total_memory_gb or 0) if resource_metrics else 0
        total_disk_gb_used = int(resource_metrics.total_disk_gb or 0) if resource_metrics else 0

        # Cost metrics
        total_cost_usd = self._safe_float(
            "total_cost_usd",
            lambda: float(
                self.db.query(func.sum(VMInstance.total_cost_usd)).scalar() or 0
            ),
            default=0.0
        )

        recent_cost_usd = self._safe_float(
            "recent_cost_usd",
            lambda: float(
                self.db.query(func.sum(VMInstance.total_cost_usd)).filter(
                    VMInstance.created_at >= cutoff
                ).scalar() or 0
            ),
            default=0.0
        )

        # Current hourly burn rate (running VMs)
        hourly_burn_rate = self._safe_float(
            "hourly_burn_rate",
            lambda: float(
                self.db.query(func.sum(VMInstance.hourly_cost_usd)).filter(
                    VMInstance.status.in_(["running", "ready"])
                ).scalar() or 0
            ),
            default=0.0
        )

        # Provider breakdown
        vms_by_provider: Dict[str, int] = {}
        try:
            provider_counts = self.db.query(
                VMInstance.provider,
                func.count(VMInstance.id).label("count")
            ).filter(
                VMInstance.status.in_(["running", "ready", "stopped"])
            ).group_by(VMInstance.provider).all()

            for provider, count in provider_counts:
                if provider:
                    vms_by_provider[provider] = int(count or 0)
        except Exception as e:
            logger.warning(f"Failed to get VMs by provider: {e}")
            self.db.rollback()

        # Template usage
        vms_by_template: Dict[str, int] = {}
        try:
            template_counts = self.db.query(
                VMInstance.template_id,
                func.count(VMInstance.id).label("count")
            ).filter(
                VMInstance.template_id.isnot(None),
                VMInstance.created_at >= cutoff
            ).group_by(VMInstance.template_id).all()

            for template_id, count in template_counts:
                if template_id:
                    vms_by_template[template_id] = int(count or 0)
        except Exception as e:
            logger.warning(f"Failed to get VMs by template: {e}")
            self.db.rollback()

        # Quota usage metrics
        quotas_total = self._safe_count(
            "quotas_total",
            lambda: self.db.query(VMQuotaUsage).count()
        )

        # Aggregate quota usage
        quota_metrics = None
        try:
            quota_metrics = self.db.query(
                func.sum(VMQuotaUsage.peak_concurrent_vms).label("total_concurrent"),
                func.sum(VMQuotaUsage.vm_hours_used).label("total_hours"),
                func.sum(VMQuotaUsage.cost_incurred_usd).label("total_cost"),
                func.sum(VMQuotaUsage.vms_provisioned).label("total_provisioned"),
            ).first()
        except Exception as e:
            logger.warning(f"Failed to get quota metrics: {e}")
            self.db.rollback()

        total_concurrent_vms = int(quota_metrics.total_concurrent or 0) if quota_metrics else 0
        total_monthly_hours = float(quota_metrics.total_hours or 0) if quota_metrics else 0.0
        total_monthly_cost = float(quota_metrics.total_cost or 0) if quota_metrics else 0.0
        total_monthly_provisioned = int(quota_metrics.total_provisioned or 0) if quota_metrics else 0

        # Bootstrap token metrics
        tokens_total = self._safe_count(
            "tokens_total",
            lambda: self.db.query(VMBootstrapToken).count()
        )

        tokens_active = self._safe_count(
            "tokens_active",
            lambda: self.db.query(VMBootstrapToken).filter(
                VMBootstrapToken.consumed == False,  # noqa: E712
                VMBootstrapToken.expires_at > datetime.now(timezone.utc)
            ).count()
        )

        tokens_consumed = self._safe_count(
            "tokens_consumed",
            lambda: self.db.query(VMBootstrapToken).filter(
                VMBootstrapToken.consumed_at.isnot(None)
            ).count()
        )

        tokens_expired = self._safe_count(
            "tokens_expired",
            lambda: self.db.query(VMBootstrapToken).filter(
                VMBootstrapToken.consumed_at.is_(None),
                VMBootstrapToken.expires_at <= datetime.now(timezone.utc)
            ).count()
        )

        # VMBootstrapToken has no revocation concept (one-time tokens are
        # consumed or expire); keep the key for dashboard compatibility.
        tokens_revoked = 0

        # Tokens created in time window
        tokens_created_recent = self._safe_count(
            "tokens_created_recent",
            lambda: self.db.query(VMBootstrapToken).filter(
                VMBootstrapToken.created_at >= cutoff
            ).count()
        )

        # Control mode breakdown
        control_modes: Dict[str, int] = {}
        try:
            mode_counts = self.db.query(
                VMBootstrapToken.control_mode,
                func.count(VMBootstrapToken.id).label("count")
            ).filter(
                VMBootstrapToken.consumed == False,  # noqa: E712
                VMBootstrapToken.expires_at > datetime.now(timezone.utc)
            ).group_by(VMBootstrapToken.control_mode).all()

            for mode, count in mode_counts:
                if mode:
                    control_modes[mode] = int(count or 0)
        except Exception as e:
            logger.warning(f"Failed to get control mode breakdown: {e}")
            self.db.rollback()

        # Expiring soon (next hour)
        hour_later = datetime.now(timezone.utc) + timedelta(hours=1)
        vms_expiring_soon = self._safe_count(
            "vms_expiring_soon",
            lambda: self.db.query(VMInstance).filter(
                VMInstance.status.in_(["running", "ready"]),
                VMInstance.expires_at.isnot(None),
                VMInstance.expires_at <= hour_later
            ).count()
        )

        return {
            # Instance counts
            "vms_total": vms_total,
            "vms_running": vms_running,
            "vms_stopped": vms_stopped,
            "vms_terminated": vms_terminated,
            "vms_provisioning": vms_provisioning,
            "vms_error": vms_error,
            "vms_provisioned_recent": vms_provisioned_recent,
            "vms_terminated_recent": vms_terminated_recent,
            "vms_expiring_soon": vms_expiring_soon,
            # Resources
            "total_cpus_used": total_cpus_used,
            "total_memory_gb_used": total_memory_gb_used,
            "total_disk_gb_used": total_disk_gb_used,
            # Costs
            "total_cost_usd": round(total_cost_usd, 4),
            "recent_cost_usd": round(recent_cost_usd, 4),
            "hourly_burn_rate": round(hourly_burn_rate, 4),
            # Providers
            "vms_by_provider": vms_by_provider,
            "vms_by_template": vms_by_template,
            # Quotas
            "quotas_total": quotas_total,
            "total_concurrent_vms": total_concurrent_vms,
            "total_monthly_hours": round(total_monthly_hours, 2),
            "total_monthly_cost": round(total_monthly_cost, 4),
            "total_monthly_provisioned": total_monthly_provisioned,
            # Tokens
            "tokens_total": tokens_total,
            "tokens_active": tokens_active,
            "tokens_consumed": tokens_consumed,
            "tokens_expired": tokens_expired,
            "tokens_revoked": tokens_revoked,
            "tokens_created_recent": tokens_created_recent,
            "control_modes": control_modes,
            # Metadata
            "time_range": time_range,
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }

    def get_public_metrics(self, full_metrics: Dict[str, Any]) -> Dict[str, Any]:
        """
        Filter to public-safe VM metrics.

        Shows aggregate counts without cost details or security info.
        """
        return {
            # Public: only counts, no costs
            "vmsRunning": full_metrics.get("vms_running", 0),
            "vmsStopped": full_metrics.get("vms_stopped", 0),
            "vmsError": full_metrics.get("vms_error", 0),
            "totalCpusUsed": full_metrics.get("total_cpus_used", 0),
            "totalMemoryGbUsed": full_metrics.get("total_memory_gb_used", 0),
            "vmsByProvider": full_metrics.get("vms_by_provider", {}),
        }


class VMHealthChecker:
    """
    Active health checking for VM instances.

    Performs:
    - Connectivity checks to running VMs
    - Resource monitoring
    - Expiration enforcement
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    async def check_vm_health(self, vm_instance_id: int) -> Dict[str, Any]:
        """
        Check health of a specific VM.

        Args:
            vm_instance_id: Database ID of the VM

        Returns:
            Health status dict
        """
        from modules.models import VMInstance
        from modules.providers.vm_provisioning import VMProviderFactory

        vm = self.db.query(VMInstance).filter(
            VMInstance.id == vm_instance_id,
            VMInstance.ecosystem_id == self.ecosystem_id,
        ).first()

        if not vm:
            return {"status": "error", "error": "VM not found"}

        if vm.status not in ("running", "ready"):
            return {
                "status": "not_running",
                "vm_status": vm.status,
                "healthy": False,
            }

        try:
            provider = VMProviderFactory.get_provider(vm.provider, self.ecosystem_id)
            instance_info = await provider.get_instance_info(vm.instance_id)

            if not instance_info:
                return {
                    "status": "unreachable",
                    "healthy": False,
                    "recommendation": "Consider terminating or investigating",
                }

            # Check if VM should be expired
            if vm.expires_at and vm.expires_at <= datetime.now(timezone.utc):
                return {
                    "status": "expired",
                    "healthy": False,
                    "recommendation": "VM has exceeded its lifetime, should be terminated",
                    "expires_at": vm.expires_at.isoformat(),
                }

            return {
                "status": "healthy",
                "healthy": True,
                "provider_status": instance_info.status,
                "private_ip": instance_info.private_ip,
                "public_ip": instance_info.public_ip,
            }

        except Exception as e:
            logger.error(f"Failed to check VM health for {vm_instance_id}: {e}")
            return {
                "status": "check_failed",
                "healthy": False,
                "error": str(e),
            }

    async def check_all_running_vms(self) -> Dict[str, Any]:
        """
        Check health of all running VMs in the ecosystem.

        Returns:
            Summary of health checks
        """
        from modules.models import VMInstance

        vms = self.db.query(VMInstance).filter(
            VMInstance.ecosystem_id == self.ecosystem_id,
            VMInstance.status.in_(["running", "ready"]),
        ).all()

        results = {
            "total": len(vms),
            "healthy": 0,
            "unhealthy": 0,
            "expired": 0,
            "unreachable": 0,
            "details": [],
        }

        for vm in vms:
            health = await self.check_vm_health(vm.id)
            results["details"].append({
                "vm_id": vm.id,
                "instance_id": vm.instance_id,
                "name": vm.name,
                **health,
            })

            if health.get("healthy"):
                results["healthy"] += 1
            elif health.get("status") == "expired":
                results["expired"] += 1
            elif health.get("status") == "unreachable":
                results["unreachable"] += 1
            else:
                results["unhealthy"] += 1

        results["checked_at"] = datetime.now(timezone.utc).isoformat()
        return results

    async def cleanup_expired_vms(self, dry_run: bool = True) -> Dict[str, Any]:
        """
        Find and optionally terminate expired VMs.

        Args:
            dry_run: If True, only report what would be terminated

        Returns:
            Cleanup results
        """
        from modules.models import VMInstance
        from modules.providers.vm_provisioning import VMProviderFactory

        now = datetime.now(timezone.utc)
        expired_vms = self.db.query(VMInstance).filter(
            VMInstance.ecosystem_id == self.ecosystem_id,
            VMInstance.status.in_(["running", "ready"]),
            VMInstance.expires_at.isnot(None),
            VMInstance.expires_at <= now,
        ).all()

        results = {
            "found": len(expired_vms),
            "terminated": 0,
            "failed": 0,
            "dry_run": dry_run,
            "details": [],
        }

        for vm in expired_vms:
            detail = {
                "vm_id": vm.id,
                "instance_id": vm.instance_id,
                "name": vm.name,
                "expired_at": vm.expires_at.isoformat(),
                "hours_overdue": round((now - vm.expires_at).total_seconds() / 3600, 2),
            }

            if not dry_run:
                try:
                    provider = VMProviderFactory.get_provider(vm.provider, self.ecosystem_id)
                    success = await provider.terminate_instance(vm.instance_id)

                    if success:
                        vm.status = "terminated"
                        vm.terminated_at = now
                        detail["action"] = "terminated"
                        results["terminated"] += 1
                    else:
                        detail["action"] = "terminate_failed"
                        results["failed"] += 1
                except Exception as e:
                    logger.error(f"Failed to terminate expired VM {vm.id}: {e}")
                    detail["action"] = "error"
                    detail["error"] = str(e)
                    results["failed"] += 1
            else:
                detail["action"] = "would_terminate"

            results["details"].append(detail)

        if not dry_run and results["terminated"] > 0:
            self.db.commit()

        results["checked_at"] = now.isoformat()
        return results
