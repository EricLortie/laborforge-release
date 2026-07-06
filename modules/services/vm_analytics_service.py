"""
VM Template Analytics Service.

Tracks VM provisioning patterns and aggregates metrics for:
- Template popularity and usage trends
- Success rates and failure patterns
- Resource consumption optimization
- Value assessment for template curation
"""

import logging
from datetime import datetime, timezone, timedelta, date
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import func, and_, distinct
from sqlalchemy.orm import Session

from modules.models import (
    VMTemplateUsage,
    VMTemplateAnalytics,
    VMInstance,
    Agent,
)

logger = logging.getLogger(__name__)


class VMAnalyticsService:
    """Service for tracking and analyzing VM template usage."""

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id

    # =========================================================================
    # Usage Tracking
    # =========================================================================

    def record_provision_start(
        self,
        template_id: Optional[str],
        category: Optional[str],
        provider: str,
        agent_id: Optional[int],
        vm_instance_id: Optional[int] = None,
        custom_spec: Optional[Dict[str, Any]] = None,
        purpose: Optional[str] = None,
    ) -> VMTemplateUsage:
        """
        Record the start of a VM provisioning attempt.

        Call this when provisioning begins to track timing.
        """
        usage = VMTemplateUsage(
            template_id=template_id,
            category=category,
            provider=provider,
            ecosystem_id=self.ecosystem_id,
            agent_id=agent_id,
            vm_instance_id=vm_instance_id,
            custom_spec=custom_spec,
            purpose=purpose,
            status="provisioning",
        )
        self.db.add(usage)
        self.db.flush()

        logger.debug(
            f"Recording VM provision start: template={template_id}, "
            f"agent={agent_id}, ecosystem={self.ecosystem_id}"
        )
        return usage

    def record_provision_success(
        self,
        usage_id: int,
        vm_instance_id: int,
        provision_duration_ms: int,
        ready_duration_ms: Optional[int] = None,
    ) -> None:
        """Record successful VM provisioning."""
        usage = self.db.query(VMTemplateUsage).filter(
            VMTemplateUsage.id == usage_id
        ).first()

        if usage:
            usage.status = "success"
            usage.vm_instance_id = vm_instance_id
            usage.provision_duration_ms = provision_duration_ms
            usage.ready_duration_ms = ready_duration_ms
            self.db.flush()

            logger.info(
                f"VM provision success: template={usage.template_id}, "
                f"duration={provision_duration_ms}ms"
            )

    def record_provision_failure(
        self,
        usage_id: int,
        error_message: str,
        status: str = "failed",
    ) -> None:
        """Record failed VM provisioning."""
        usage = self.db.query(VMTemplateUsage).filter(
            VMTemplateUsage.id == usage_id
        ).first()

        if usage:
            usage.status = status  # failed, timeout, quota_exceeded
            usage.error_message = error_message
            self.db.flush()

            logger.warning(
                f"VM provision {status}: template={usage.template_id}, "
                f"error={error_message[:100]}"
            )

    def record_vm_termination(
        self,
        vm_instance_id: int,
        total_runtime_seconds: int,
        cpu_seconds_used: Optional[float] = None,
        memory_gb_seconds_used: Optional[float] = None,
        actions_executed: int = 0,
        task_completed: Optional[bool] = None,
    ) -> None:
        """Record VM termination and final metrics."""
        usage = self.db.query(VMTemplateUsage).filter(
            VMTemplateUsage.vm_instance_id == vm_instance_id
        ).first()

        if usage:
            usage.terminated_at = datetime.now(timezone.utc)
            usage.total_runtime_seconds = total_runtime_seconds
            usage.cpu_seconds_used = Decimal(str(cpu_seconds_used)) if cpu_seconds_used else None
            usage.memory_gb_seconds_used = Decimal(str(memory_gb_seconds_used)) if memory_gb_seconds_used else None
            usage.actions_executed = actions_executed
            usage.task_completed = task_completed
            self.db.flush()

            logger.info(
                f"VM terminated: template={usage.template_id}, "
                f"runtime={total_runtime_seconds}s, actions={actions_executed}"
            )

    def record_quick_provision(
        self,
        template_id: Optional[str],
        category: Optional[str],
        provider: str,
        agent_id: Optional[int],
        vm_instance_id: int,
        success: bool,
        provision_duration_ms: int,
        error_message: Optional[str] = None,
        purpose: Optional[str] = None,
        custom_spec: Optional[Dict[str, Any]] = None,
    ) -> VMTemplateUsage:
        """
        Quick one-call method to record a completed provision event.

        Use this for simpler tracking without separate start/success calls.
        """
        usage = VMTemplateUsage(
            template_id=template_id,
            category=category,
            provider=provider,
            ecosystem_id=self.ecosystem_id,
            agent_id=agent_id,
            vm_instance_id=vm_instance_id if success else None,
            custom_spec=custom_spec,
            purpose=purpose,
            status="success" if success else "failed",
            error_message=error_message,
            provision_duration_ms=provision_duration_ms,
        )
        self.db.add(usage)
        self.db.flush()
        return usage

    # =========================================================================
    # Analytics Queries
    # =========================================================================

    def get_template_stats(
        self,
        template_id: str,
        days: int = 30,
    ) -> Dict[str, Any]:
        """Get usage statistics for a specific template."""
        since = datetime.now(timezone.utc) - timedelta(days=days)

        query = self.db.query(VMTemplateUsage).filter(
            VMTemplateUsage.template_id == template_id,
            VMTemplateUsage.created_at >= since,
        )

        if self.ecosystem_id:
            query = query.filter(VMTemplateUsage.ecosystem_id == self.ecosystem_id)

        usages = query.all()

        if not usages:
            return {
                "template_id": template_id,
                "total_provisions": 0,
                "success_rate": None,
                "avg_runtime_seconds": None,
            }

        total = len(usages)
        successful = sum(1 for u in usages if u.status == "success")
        runtimes = [u.total_runtime_seconds for u in usages if u.total_runtime_seconds]
        provision_times = [u.provision_duration_ms for u in usages if u.provision_duration_ms]

        return {
            "template_id": template_id,
            "period_days": days,
            "total_provisions": total,
            "successful_provisions": successful,
            "failed_provisions": total - successful,
            "success_rate": successful / total if total > 0 else None,
            "avg_provision_ms": sum(provision_times) / len(provision_times) if provision_times else None,
            "avg_runtime_seconds": sum(runtimes) / len(runtimes) if runtimes else None,
            "total_runtime_seconds": sum(runtimes),
            "total_actions": sum(u.actions_executed or 0 for u in usages),
            "unique_agents": len(set(u.agent_id for u in usages if u.agent_id)),
        }

    def get_category_breakdown(
        self,
        days: int = 30,
    ) -> List[Dict[str, Any]]:
        """Get usage breakdown by template category."""
        since = datetime.now(timezone.utc) - timedelta(days=days)

        query = self.db.query(
            VMTemplateUsage.category,
            func.count(VMTemplateUsage.id).label("total"),
            func.count(
                func.nullif(VMTemplateUsage.status != "success", True)
            ).label("successful"),
            func.sum(VMTemplateUsage.total_runtime_seconds).label("total_runtime"),
            func.count(distinct(VMTemplateUsage.agent_id)).label("unique_agents"),
        ).filter(
            VMTemplateUsage.created_at >= since,
            VMTemplateUsage.category.isnot(None),
        )

        if self.ecosystem_id:
            query = query.filter(VMTemplateUsage.ecosystem_id == self.ecosystem_id)

        results = query.group_by(VMTemplateUsage.category).all()

        return [
            {
                "category": r.category,
                "total_provisions": r.total,
                "successful_provisions": r.successful,
                "success_rate": r.successful / r.total if r.total > 0 else None,
                "total_runtime_seconds": r.total_runtime or 0,
                "unique_agents": r.unique_agents,
            }
            for r in results
        ]

    def get_top_templates(
        self,
        limit: int = 10,
        days: int = 30,
        sort_by: str = "usage",  # usage, success_rate, runtime
    ) -> List[Dict[str, Any]]:
        """Get top templates by various metrics."""
        since = datetime.now(timezone.utc) - timedelta(days=days)

        query = self.db.query(
            VMTemplateUsage.template_id,
            VMTemplateUsage.category,
            func.count(VMTemplateUsage.id).label("total"),
            func.count(
                func.nullif(VMTemplateUsage.status != "success", True)
            ).label("successful"),
            func.avg(VMTemplateUsage.provision_duration_ms).label("avg_provision_ms"),
            func.avg(VMTemplateUsage.total_runtime_seconds).label("avg_runtime"),
            func.sum(VMTemplateUsage.actions_executed).label("total_actions"),
        ).filter(
            VMTemplateUsage.created_at >= since,
            VMTemplateUsage.template_id.isnot(None),
        )

        if self.ecosystem_id:
            query = query.filter(VMTemplateUsage.ecosystem_id == self.ecosystem_id)

        query = query.group_by(VMTemplateUsage.template_id, VMTemplateUsage.category)

        # Apply sorting
        if sort_by == "success_rate":
            query = query.order_by(
                (func.count(func.nullif(VMTemplateUsage.status != "success", True)) /
                 func.count(VMTemplateUsage.id)).desc()
            )
        elif sort_by == "runtime":
            query = query.order_by(func.sum(VMTemplateUsage.total_runtime_seconds).desc())
        else:  # usage
            query = query.order_by(func.count(VMTemplateUsage.id).desc())

        results = query.limit(limit).all()

        return [
            {
                "template_id": r.template_id,
                "category": r.category,
                "total_provisions": r.total,
                "successful_provisions": r.successful,
                "success_rate": r.successful / r.total if r.total > 0 else None,
                "avg_provision_ms": float(r.avg_provision_ms) if r.avg_provision_ms else None,
                "avg_runtime_seconds": float(r.avg_runtime) if r.avg_runtime else None,
                "total_actions": r.total_actions or 0,
            }
            for r in results
        ]

    def get_failure_analysis(
        self,
        days: int = 7,
    ) -> Dict[str, Any]:
        """Analyze recent failures for debugging and optimization."""
        since = datetime.now(timezone.utc) - timedelta(days=days)

        query = self.db.query(VMTemplateUsage).filter(
            VMTemplateUsage.created_at >= since,
            VMTemplateUsage.status != "success",
        )

        if self.ecosystem_id:
            query = query.filter(VMTemplateUsage.ecosystem_id == self.ecosystem_id)

        failures = query.all()

        # Group by status
        by_status = {}
        for f in failures:
            by_status.setdefault(f.status, []).append(f)

        # Group by template
        by_template = {}
        for f in failures:
            key = f.template_id or "custom"
            by_template.setdefault(key, []).append(f)

        # Common error patterns
        error_patterns = {}
        for f in failures:
            if f.error_message:
                # Extract first 50 chars as pattern
                pattern = f.error_message[:50]
                error_patterns[pattern] = error_patterns.get(pattern, 0) + 1

        return {
            "total_failures": len(failures),
            "period_days": days,
            "by_status": {s: len(fs) for s, fs in by_status.items()},
            "by_template": {t: len(fs) for t, fs in by_template.items()},
            "common_errors": sorted(
                error_patterns.items(),
                key=lambda x: x[1],
                reverse=True,
            )[:10],
        }

    def get_agent_usage(
        self,
        agent_id: int,
        days: int = 30,
    ) -> Dict[str, Any]:
        """Get VM usage patterns for a specific agent."""
        since = datetime.now(timezone.utc) - timedelta(days=days)

        usages = self.db.query(VMTemplateUsage).filter(
            VMTemplateUsage.agent_id == agent_id,
            VMTemplateUsage.created_at >= since,
        ).all()

        if not usages:
            return {
                "agent_id": agent_id,
                "total_provisions": 0,
            }

        # Favorite templates
        template_counts = {}
        for u in usages:
            key = u.template_id or "custom"
            template_counts[key] = template_counts.get(key, 0) + 1

        favorite_templates = sorted(
            template_counts.items(),
            key=lambda x: x[1],
            reverse=True,
        )[:5]

        total = len(usages)
        successful = sum(1 for u in usages if u.status == "success")
        runtimes = [u.total_runtime_seconds for u in usages if u.total_runtime_seconds]

        return {
            "agent_id": agent_id,
            "period_days": days,
            "total_provisions": total,
            "successful_provisions": successful,
            "success_rate": successful / total if total > 0 else None,
            "total_runtime_seconds": sum(runtimes),
            "total_actions": sum(u.actions_executed or 0 for u in usages),
            "favorite_templates": [
                {"template_id": t, "count": c} for t, c in favorite_templates
            ],
        }

    # =========================================================================
    # Aggregation (for background tasks)
    # =========================================================================

    def aggregate_daily_stats(
        self,
        target_date: Optional[date] = None,
    ) -> int:
        """
        Aggregate daily statistics into VMTemplateAnalytics.

        Called by background task to pre-compute metrics.
        Returns number of records created/updated.
        """
        if target_date is None:
            target_date = (datetime.now(timezone.utc) - timedelta(days=1)).date()

        start_dt = datetime.combine(target_date, datetime.min.time()).replace(tzinfo=timezone.utc)
        end_dt = datetime.combine(target_date, datetime.max.time()).replace(tzinfo=timezone.utc)

        # Get all template usage for the day
        usages = self.db.query(VMTemplateUsage).filter(
            VMTemplateUsage.created_at >= start_dt,
            VMTemplateUsage.created_at <= end_dt,
        ).all()

        if not usages:
            return 0

        # Group by (template_id, ecosystem_id)
        groups = {}
        for u in usages:
            key = (u.template_id or "custom", u.ecosystem_id)
            groups.setdefault(key, []).append(u)

        records_updated = 0

        for (template_id, ecosystem_id), group_usages in groups.items():
            total = len(group_usages)
            successful = sum(1 for u in group_usages if u.status == "success")
            runtimes = [u.total_runtime_seconds for u in group_usages if u.total_runtime_seconds]
            provision_times = [u.provision_duration_ms for u in group_usages if u.provision_duration_ms]

            # Find or create analytics record
            analytics = self.db.query(VMTemplateAnalytics).filter(
                VMTemplateAnalytics.template_id == template_id,
                VMTemplateAnalytics.ecosystem_id == ecosystem_id,
                VMTemplateAnalytics.period_start == target_date,
            ).first()

            if not analytics:
                analytics = VMTemplateAnalytics(
                    template_id=template_id,
                    category=group_usages[0].category,
                    ecosystem_id=ecosystem_id,
                    period_start=target_date,
                    period_end=target_date,
                )
                self.db.add(analytics)

            # Update metrics
            analytics.total_provisions = total
            analytics.successful_provisions = successful
            analytics.failed_provisions = total - successful
            analytics.unique_agents = len(set(u.agent_id for u in group_usages if u.agent_id))
            analytics.avg_provision_duration_ms = (
                sum(provision_times) // len(provision_times) if provision_times else None
            )
            analytics.avg_runtime_seconds = (
                sum(runtimes) // len(runtimes) if runtimes else None
            )
            analytics.total_runtime_seconds = sum(runtimes)
            analytics.total_cpu_seconds = Decimal(str(
                sum(float(u.cpu_seconds_used or 0) for u in group_usages)
            ))
            analytics.total_memory_gb_seconds = Decimal(str(
                sum(float(u.memory_gb_seconds_used or 0) for u in group_usages)
            ))
            analytics.total_actions_executed = sum(u.actions_executed or 0 for u in group_usages)
            analytics.success_rate = Decimal(str(successful / total)) if total > 0 else None

            # Calculate value score (0-100)
            # Factors: success rate (40%), usage volume (30%), agent diversity (30%)
            success_component = (successful / total) * 40 if total > 0 else 0
            volume_component = min(total / 10, 1.0) * 30  # Cap at 10 provisions
            diversity_component = min(analytics.unique_agents / 5, 1.0) * 30  # Cap at 5 agents
            analytics.value_score = Decimal(str(
                success_component + volume_component + diversity_component
            ))

            records_updated += 1

        self.db.flush()
        logger.info(f"Aggregated VM analytics for {target_date}: {records_updated} records")
        return records_updated

    def get_template_recommendations(
        self,
        purpose: Optional[str] = None,
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        """
        Get template recommendations based on historical success.

        Used to help agents choose optimal templates.
        """
        # Get recent analytics (last 30 days)
        since = (datetime.now(timezone.utc) - timedelta(days=30)).date()

        query = self.db.query(
            VMTemplateAnalytics.template_id,
            VMTemplateAnalytics.category,
            func.sum(VMTemplateAnalytics.total_provisions).label("total"),
            func.avg(VMTemplateAnalytics.success_rate).label("avg_success"),
            func.avg(VMTemplateAnalytics.value_score).label("avg_value"),
        ).filter(
            VMTemplateAnalytics.period_start >= since,
        )

        if self.ecosystem_id:
            query = query.filter(
                (VMTemplateAnalytics.ecosystem_id == self.ecosystem_id) |
                (VMTemplateAnalytics.ecosystem_id.is_(None))
            )

        results = query.group_by(
            VMTemplateAnalytics.template_id,
            VMTemplateAnalytics.category,
        ).order_by(
            func.avg(VMTemplateAnalytics.value_score).desc()
        ).limit(limit).all()

        return [
            {
                "template_id": r.template_id,
                "category": r.category,
                "total_provisions": int(r.total or 0),
                "avg_success_rate": float(r.avg_success) if r.avg_success else None,
                "value_score": float(r.avg_value) if r.avg_value else None,
                "recommendation_reason": _get_recommendation_reason(r),
            }
            for r in results
        ]


def _get_recommendation_reason(result) -> str:
    """Generate human-readable recommendation reason."""
    reasons = []

    if result.avg_success and float(result.avg_success) > 0.9:
        reasons.append("high success rate")
    if result.total and int(result.total) > 20:
        reasons.append("frequently used")
    if result.avg_value and float(result.avg_value) > 70:
        reasons.append("high value score")

    if reasons:
        return f"Recommended due to {', '.join(reasons)}"
    return "Based on recent usage patterns"
