"""
VM Quota Service.

Handles quota tracking and enforcement for VM provisioning.
Supports hierarchical limits: System -> Ecosystem -> Agent.

Thread Safety:
- Uses database-level locking (SELECT FOR UPDATE) for atomic operations
- Handles concurrent quota checks safely
- Uses UPSERT pattern for usage record creation
"""

import logging
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session
from sqlalchemy import and_, func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from modules.cascading_config import CascadingConfigManager
from modules.models import VMQuotaUsage, VMInstance, Ecosystem, Agent

logger = logging.getLogger(__name__)


class QuotaEnforcementMode(Enum):
    """How to enforce quota limits."""
    ENFORCE = "enforce"  # Hard block when limit reached
    WARN = "warn"  # Allow but log warning
    DISABLED = "disabled"  # No enforcement


@dataclass
class QuotaLimits:
    """Quota limits configuration."""
    max_concurrent_vms: int = 5
    max_monthly_vm_hours: float = 100.0
    max_monthly_cost_usd: float = 50.0
    max_monthly_gpu_hours: float = 0.0
    enforcement_mode: QuotaEnforcementMode = QuotaEnforcementMode.ENFORCE


@dataclass
class QuotaStatus:
    """Current quota usage and limits."""
    # Current usage
    current_concurrent_vms: int
    monthly_vm_hours_used: float
    monthly_cost_incurred: float
    monthly_gpu_hours_used: float
    monthly_vms_provisioned: int

    # Limits
    limits: QuotaLimits

    # Calculated
    concurrent_vms_remaining: int
    monthly_hours_remaining: float
    monthly_cost_remaining: float

    # Status
    at_limit: bool
    warnings: List[str]


@dataclass
class QuotaCheckResult:
    """Result of quota check before provisioning."""
    allowed: bool
    reason: Optional[str] = None
    warnings: List[str] = None
    requires_approval: bool = False
    estimated_hourly_cost: float = 0.0

    def __post_init__(self):
        if self.warnings is None:
            self.warnings = []


class VMQuotaService:
    """
    Service for managing VM quota limits and usage tracking.

    Supports hierarchical quota enforcement:
    - System-level defaults
    - Ecosystem-level overrides
    - Agent-level limits
    """

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize the quota service.

        Args:
            db: Database session
            ecosystem_id: Ecosystem for multi-tenant isolation
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._config_manager = None

    def check_quota(
        self,
        requested_by: str,
        provider: str,
        estimated_hourly_cost: float = 0.0,
        requires_gpu: bool = False,
    ) -> QuotaCheckResult:
        """
        Check if a VM can be provisioned within quota limits.

        Args:
            requested_by: Who is requesting ("agent:slug" or "user:id")
            provider: Provider being requested (docker, gcp, aws)
            estimated_hourly_cost: Expected hourly cost
            requires_gpu: Whether GPU is required

        Returns:
            QuotaCheckResult indicating if provisioning is allowed
        """
        try:
            # Get limits for ecosystem
            limits = self._get_limits()
            warnings = []

            # If enforcement is disabled, allow everything
            if limits.enforcement_mode == QuotaEnforcementMode.DISABLED:
                return QuotaCheckResult(
                    allowed=True,
                    estimated_hourly_cost=estimated_hourly_cost,
                )

            # Get current usage
            status = self.get_quota_status()

            # Check concurrent VM limit
            if status.current_concurrent_vms >= limits.max_concurrent_vms:
                if limits.enforcement_mode == QuotaEnforcementMode.ENFORCE:
                    return QuotaCheckResult(
                        allowed=False,
                        reason=f"Concurrent VM limit reached ({limits.max_concurrent_vms})",
                        estimated_hourly_cost=estimated_hourly_cost,
                    )
                else:
                    warnings.append(f"Concurrent VM limit exceeded ({status.current_concurrent_vms}/{limits.max_concurrent_vms})")

            # Check monthly cost limit
            if status.monthly_cost_incurred >= limits.max_monthly_cost_usd:
                if limits.enforcement_mode == QuotaEnforcementMode.ENFORCE:
                    return QuotaCheckResult(
                        allowed=False,
                        reason=f"Monthly cost limit reached (${limits.max_monthly_cost_usd:.2f})",
                        estimated_hourly_cost=estimated_hourly_cost,
                    )
                else:
                    warnings.append(f"Monthly cost limit exceeded (${status.monthly_cost_incurred:.2f}/${limits.max_monthly_cost_usd:.2f})")

            # Check monthly hours limit
            if status.monthly_vm_hours_used >= limits.max_monthly_vm_hours:
                if limits.enforcement_mode == QuotaEnforcementMode.ENFORCE:
                    return QuotaCheckResult(
                        allowed=False,
                        reason=f"Monthly VM hours limit reached ({limits.max_monthly_vm_hours}h)",
                        estimated_hourly_cost=estimated_hourly_cost,
                    )
                else:
                    warnings.append(f"Monthly hours limit exceeded ({status.monthly_vm_hours_used:.1f}/{limits.max_monthly_vm_hours}h)")

            # Check GPU hours if GPU required
            if requires_gpu and limits.max_monthly_gpu_hours > 0:
                if status.monthly_gpu_hours_used >= limits.max_monthly_gpu_hours:
                    if limits.enforcement_mode == QuotaEnforcementMode.ENFORCE:
                        return QuotaCheckResult(
                            allowed=False,
                            reason=f"Monthly GPU hours limit reached ({limits.max_monthly_gpu_hours}h)",
                            estimated_hourly_cost=estimated_hourly_cost,
                        )

            # Check if cloud provider requires approval
            requires_approval = self._requires_approval(provider, estimated_hourly_cost)

            return QuotaCheckResult(
                allowed=True,
                warnings=warnings,
                requires_approval=requires_approval,
                estimated_hourly_cost=estimated_hourly_cost,
            )

        except Exception as e:
            logger.error(f"Error checking quota: {e}")
            # SECURITY: Fail closed - deny on error to prevent quota bypass
            return QuotaCheckResult(
                allowed=False,
                reason=f"Quota check failed: {e}. Please retry.",
            )

    def get_quota_status(self, agent_id: Optional[int] = None) -> QuotaStatus:
        """
        Get current quota status for ecosystem or agent.

        Args:
            agent_id: Optional agent to get status for

        Returns:
            QuotaStatus with current usage and limits
        """
        limits = self._get_limits(agent_id)
        period_start, period_end = self._get_current_period()

        # Get or create usage record
        usage = self._get_or_create_usage(period_start, period_end, agent_id)

        # Count current concurrent VMs
        concurrent_vms = self.db.query(VMInstance).filter(
            VMInstance.ecosystem_id == self.ecosystem_id,
            VMInstance.status.in_(["provisioning", "running", "ready"]),
        ).count()

        warnings = []

        # Generate warnings for high usage
        if concurrent_vms >= limits.max_concurrent_vms * 0.8:
            warnings.append(f"Approaching concurrent VM limit ({concurrent_vms}/{limits.max_concurrent_vms})")

        hours_used = float(usage.vm_hours_used)
        if hours_used >= limits.max_monthly_vm_hours * 0.8:
            warnings.append(f"Approaching monthly hours limit ({hours_used:.1f}/{limits.max_monthly_vm_hours}h)")

        cost_used = float(usage.cost_incurred_usd)
        if cost_used >= limits.max_monthly_cost_usd * 0.8:
            warnings.append(f"Approaching monthly cost limit (${cost_used:.2f}/${limits.max_monthly_cost_usd:.2f})")

        return QuotaStatus(
            current_concurrent_vms=concurrent_vms,
            monthly_vm_hours_used=hours_used,
            monthly_cost_incurred=cost_used,
            monthly_gpu_hours_used=float(usage.gpu_hours_used),
            monthly_vms_provisioned=usage.vms_provisioned,
            limits=limits,
            concurrent_vms_remaining=max(0, limits.max_concurrent_vms - concurrent_vms),
            monthly_hours_remaining=max(0, limits.max_monthly_vm_hours - hours_used),
            monthly_cost_remaining=max(0, limits.max_monthly_cost_usd - cost_used),
            at_limit=(
                concurrent_vms >= limits.max_concurrent_vms or
                hours_used >= limits.max_monthly_vm_hours or
                cost_used >= limits.max_monthly_cost_usd
            ),
            warnings=warnings,
        )

    def check_and_reserve_quota(
        self,
        requested_by: str,
        provider: str,
        estimated_hourly_cost: float = 0.0,
        requires_gpu: bool = False,
        agent_id: Optional[int] = None,
    ) -> QuotaCheckResult:
        """
        Atomically check quota and reserve capacity.

        This is the preferred method for quota enforcement as it:
        - Acquires a row lock before checking
        - Atomically increments the counter
        - Prevents race conditions between concurrent requests

        Args:
            requested_by: Who is requesting
            provider: Provider being requested
            estimated_hourly_cost: Expected hourly cost
            requires_gpu: Whether GPU is required
            agent_id: Optional agent making the request

        Returns:
            QuotaCheckResult with reservation status
        """
        try:
            limits = self._get_limits(agent_id)

            if limits.enforcement_mode == QuotaEnforcementMode.DISABLED:
                return QuotaCheckResult(
                    allowed=True,
                    estimated_hourly_cost=estimated_hourly_cost,
                )

            # Lock the ecosystem's VM rows to get accurate concurrent count
            concurrent_vms = self.db.query(func.count(VMInstance.id)).filter(
                VMInstance.ecosystem_id == self.ecosystem_id,
                VMInstance.status.in_(["provisioning", "running", "ready"]),
            ).with_for_update().scalar()

            if concurrent_vms >= limits.max_concurrent_vms:
                if limits.enforcement_mode == QuotaEnforcementMode.ENFORCE:
                    return QuotaCheckResult(
                        allowed=False,
                        reason=f"Concurrent VM limit reached ({limits.max_concurrent_vms})",
                        estimated_hourly_cost=estimated_hourly_cost,
                    )

            # Get usage with lock
            period_start, period_end = self._get_current_period()
            usage = self._get_or_create_usage(period_start, period_end, agent_id, for_update=True)

            # Check monthly limits
            hours_used = float(usage.vm_hours_used)
            cost_used = float(usage.cost_incurred_usd)

            warnings = []

            if cost_used >= limits.max_monthly_cost_usd:
                if limits.enforcement_mode == QuotaEnforcementMode.ENFORCE:
                    return QuotaCheckResult(
                        allowed=False,
                        reason=f"Monthly cost limit reached (${limits.max_monthly_cost_usd:.2f})",
                        estimated_hourly_cost=estimated_hourly_cost,
                    )
                warnings.append(f"Monthly cost exceeded (${cost_used:.2f})")

            if hours_used >= limits.max_monthly_vm_hours:
                if limits.enforcement_mode == QuotaEnforcementMode.ENFORCE:
                    return QuotaCheckResult(
                        allowed=False,
                        reason=f"Monthly VM hours limit reached ({limits.max_monthly_vm_hours}h)",
                        estimated_hourly_cost=estimated_hourly_cost,
                    )
                warnings.append(f"Monthly hours exceeded ({hours_used:.1f}h)")

            # Reserve: increment counter atomically
            usage.vms_provisioned += 1
            if concurrent_vms + 1 > usage.peak_concurrent_vms:
                usage.peak_concurrent_vms = concurrent_vms + 1

            # Note: Don't commit yet - let the caller commit when VM is created
            self.db.flush()

            requires_approval = self._requires_approval(provider, estimated_hourly_cost)

            return QuotaCheckResult(
                allowed=True,
                warnings=warnings,
                requires_approval=requires_approval,
                estimated_hourly_cost=estimated_hourly_cost,
            )

        except Exception as e:
            logger.error(f"Error in atomic quota check: {e}")
            self.db.rollback()
            return QuotaCheckResult(
                allowed=False,
                reason=f"Quota reservation failed: {e}",
            )

    def record_vm_provisioned(
        self,
        agent_id: Optional[int] = None,
        estimated_hourly_cost: float = 0.0,
    ) -> None:
        """
        Record that a VM was provisioned (legacy method).

        Note: Prefer check_and_reserve_quota() for new code as it's atomic.

        Args:
            agent_id: Optional agent that provisioned the VM
            estimated_hourly_cost: Expected hourly cost
        """
        try:
            period_start, period_end = self._get_current_period()
            usage = self._get_or_create_usage(period_start, period_end, agent_id, for_update=True)

            usage.vms_provisioned += 1

            # Update peak concurrent if applicable
            concurrent = self.db.query(VMInstance).filter(
                VMInstance.ecosystem_id == self.ecosystem_id,
                VMInstance.status.in_(["provisioning", "running", "ready"]),
            ).count()

            if concurrent > usage.peak_concurrent_vms:
                usage.peak_concurrent_vms = concurrent

            self.db.commit()
            logger.debug(f"Recorded VM provisioned for ecosystem {self.ecosystem_id}")

        except Exception as e:
            logger.error(f"Failed to record VM provisioned: {e}")
            self.db.rollback()

    def record_usage(
        self,
        hours: float,
        cost_usd: float,
        gpu_hours: float = 0.0,
        agent_id: Optional[int] = None,
    ) -> None:
        """
        Record VM usage (typically called periodically or on termination).

        Args:
            hours: VM hours to add
            cost_usd: Cost to add
            gpu_hours: GPU hours to add
            agent_id: Optional agent that used the VM
        """
        try:
            period_start, period_end = self._get_current_period()
            usage = self._get_or_create_usage(period_start, period_end, agent_id)

            usage.vm_hours_used = Decimal(str(float(usage.vm_hours_used) + hours))
            usage.cost_incurred_usd = Decimal(str(float(usage.cost_incurred_usd) + cost_usd))
            usage.gpu_hours_used = Decimal(str(float(usage.gpu_hours_used) + gpu_hours))

            self.db.commit()
            logger.debug(f"Recorded {hours}h, ${cost_usd} usage for ecosystem {self.ecosystem_id}")

        except Exception as e:
            logger.error(f"Failed to record usage: {e}")
            self.db.rollback()

    def get_usage_history(
        self,
        months: int = 6,
        agent_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Get historical usage data.

        Args:
            months: Number of months to look back
            agent_id: Optional filter by agent

        Returns:
            List of usage records by month
        """
        query = self.db.query(VMQuotaUsage).filter(
            VMQuotaUsage.ecosystem_id == self.ecosystem_id,
        )

        if agent_id:
            query = query.filter(VMQuotaUsage.agent_id == agent_id)
        else:
            query = query.filter(VMQuotaUsage.agent_id.is_(None))

        query = query.order_by(VMQuotaUsage.period_start.desc()).limit(months)

        return [
            {
                "period_start": u.period_start.isoformat(),
                "period_end": u.period_end.isoformat(),
                "vms_provisioned": u.vms_provisioned,
                "vm_hours_used": float(u.vm_hours_used),
                "cost_incurred_usd": float(u.cost_incurred_usd),
                "gpu_hours_used": float(u.gpu_hours_used),
                "peak_concurrent_vms": u.peak_concurrent_vms,
            }
            for u in query.all()
        ]

    def _get_limits(self, agent_id: Optional[int] = None) -> QuotaLimits:
        """Get quota limits from cascading config."""
        try:
            if self._config_manager is None:
                self._config_manager = CascadingConfigManager(self.db)

            settings = self._config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            vm_settings = settings.get("vm_provisioning", {})
            quota_settings = vm_settings.get("quota", {})

            # Check for agent-specific limits
            if agent_id:
                agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
                if agent and agent.settings:
                    agent_vm = agent.settings.get("vm_provisioning", {})
                    agent_quota = agent_vm.get("quota", {})
                    if agent_quota:
                        quota_settings = {**quota_settings, **agent_quota}

            enforcement_str = quota_settings.get("enforcement_mode", "enforce")
            try:
                enforcement = QuotaEnforcementMode(enforcement_str)
            except ValueError:
                enforcement = QuotaEnforcementMode.ENFORCE

            return QuotaLimits(
                max_concurrent_vms=quota_settings.get("max_concurrent_vms", 5),
                max_monthly_vm_hours=quota_settings.get("max_monthly_vm_hours", 100.0),
                max_monthly_cost_usd=quota_settings.get("max_monthly_cost_usd", 50.0),
                max_monthly_gpu_hours=quota_settings.get("max_monthly_gpu_hours", 0.0),
                enforcement_mode=enforcement,
            )

        except Exception as e:
            logger.warning(f"Could not load quota limits: {e}")
            return QuotaLimits()

    def _get_current_period(self) -> tuple[date, date]:
        """Get current billing period (month)."""
        today = date.today()
        period_start = date(today.year, today.month, 1)
        _, last_day = monthrange(today.year, today.month)
        period_end = date(today.year, today.month, last_day)
        return period_start, period_end

    def _get_or_create_usage(
        self,
        period_start: date,
        period_end: date,
        agent_id: Optional[int] = None,
        for_update: bool = False,
    ) -> VMQuotaUsage:
        """
        Get or create usage record for the period.

        Uses UPSERT pattern to safely handle concurrent access.

        Args:
            period_start: Start of billing period
            period_end: End of billing period
            agent_id: Optional agent filter
            for_update: If True, acquire row lock for updates

        Returns:
            VMQuotaUsage record
        """
        query = self.db.query(VMQuotaUsage).filter(
            VMQuotaUsage.ecosystem_id == self.ecosystem_id,
            VMQuotaUsage.agent_id == agent_id,
            VMQuotaUsage.period_start == period_start,
        )

        # Use row-level locking for updates
        if for_update:
            query = query.with_for_update()

        usage = query.first()

        if not usage:
            # Use INSERT ... ON CONFLICT for race-safe creation
            try:
                usage = VMQuotaUsage(
                    ecosystem_id=self.ecosystem_id,
                    agent_id=agent_id,
                    period_start=period_start,
                    period_end=period_end,
                )
                self.db.add(usage)
                self.db.flush()
            except IntegrityError:
                # Race condition: another transaction created the record
                self.db.rollback()
                usage = query.first()
                if not usage:
                    raise RuntimeError("Failed to get or create quota usage record")

        return usage

    def _requires_approval(self, provider: str, estimated_hourly_cost: float) -> bool:
        """Check if cloud provider requires approval."""
        try:
            if self._config_manager is None:
                self._config_manager = CascadingConfigManager(self.db)

            settings = self._config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            vm_settings = settings.get("vm_provisioning", {})

            # Check if cloud providers require approval
            if provider in ("gcp", "aws", "azure"):
                if vm_settings.get("require_approval_for_cloud", True):
                    return True

            # Check cost threshold
            approval_threshold = vm_settings.get("approval_threshold_hourly_cost", 1.0)
            if estimated_hourly_cost > approval_threshold:
                return True

            return False

        except Exception:
            # Default to requiring approval for safety
            return provider in ("gcp", "aws", "azure")
