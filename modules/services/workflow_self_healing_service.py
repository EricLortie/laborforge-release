"""
Workflow Self-Healing Service

Implements auto-rollback and circuit breaker patterns for workflows.
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple
from decimal import Decimal

from sqlalchemy.orm import Session
from sqlalchemy import func, and_

from modules.models import (
    LangGraphWorkflow, WorkflowExecution, WorkflowVersion
)
from modules.services.version_service import VersionService

logger = logging.getLogger(__name__)


class WorkflowSelfHealingService:
    """
    Service for workflow self-healing capabilities.

    Implements:
    - Auto-rollback: Automatically rollback to previous version on high failure rates
    - Circuit breaker: Temporarily disable workflow execution on consecutive failures
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    # =========================================================================
    # AUTO-ROLLBACK
    # =========================================================================

    async def check_and_auto_rollback(
        self,
        workflow_id: int,
    ) -> Optional[Dict[str, Any]]:
        """
        Check if a workflow should be auto-rolled back and execute if needed.

        Returns rollback details if executed, None otherwise.
        """
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            return None

        if not workflow.auto_rollback_enabled:
            return None

        # Calculate failure rate within window
        failure_rate = self._calculate_failure_rate(
            workflow_id,
            window_minutes=workflow.auto_rollback_window_minutes
        )

        threshold = float(workflow.auto_rollback_threshold)

        if failure_rate >= threshold:
            logger.warning(
                f"Workflow {workflow_id} failure rate {failure_rate:.2%} exceeds threshold {threshold:.2%}"
            )

            # Find previous stable version
            previous_version = await self._find_previous_stable_version(workflow_id)

            if previous_version:
                # Execute rollback
                result = await self._execute_auto_rollback(
                    workflow_id,
                    previous_version,
                    failure_rate,
                    threshold,
                )
                return result
            else:
                logger.warning(f"No previous stable version found for workflow {workflow_id}")
                return None

        return None

    def _calculate_failure_rate(
        self,
        workflow_id: int,
        window_minutes: int,
    ) -> float:
        """Calculate failure rate within time window."""
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)

        total_query = self.db.query(func.count(WorkflowExecution.id)).filter(
            WorkflowExecution.workflow_id == workflow_id,
            WorkflowExecution.started_at >= cutoff,
            WorkflowExecution.status.in_(["completed", "failed"]),
        )

        failed_query = self.db.query(func.count(WorkflowExecution.id)).filter(
            WorkflowExecution.workflow_id == workflow_id,
            WorkflowExecution.started_at >= cutoff,
            WorkflowExecution.status == "failed",
        )

        total = total_query.scalar() or 0
        failed = failed_query.scalar() or 0

        if total == 0:
            return 0.0

        return failed / total

    async def _find_previous_stable_version(
        self,
        workflow_id: int,
    ) -> Optional[int]:
        """Find the most recent version with acceptable failure rate."""
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            return None

        current_version = workflow.version

        # Look at version history
        versions = self.db.query(WorkflowVersion).filter(
            WorkflowVersion.workflow_id == workflow_id,
            WorkflowVersion.version_number < current_version,
        ).order_by(WorkflowVersion.version_number.desc()).limit(5).all()

        threshold = float(workflow.auto_rollback_threshold)

        for version in versions:
            # Check if this version had stable executions
            # We look at executions that happened while this version was active
            # This is approximate - we'd need execution-version tracking for accuracy
            version_failure_rate = self._estimate_version_failure_rate(
                workflow_id,
                version.version_number,
            )

            if version_failure_rate < threshold:
                return version.version_number

        # If no stable version found, return previous version anyway
        if versions:
            return versions[0].version_number

        return None

    def _estimate_version_failure_rate(
        self,
        workflow_id: int,
        version_number: int,
    ) -> float:
        """
        Estimate failure rate for a specific version.

        Note: This is approximate. For accuracy, we'd need to track
        which version each execution ran against.
        """
        # Get version deployment time
        version = self.db.query(WorkflowVersion).filter(
            WorkflowVersion.workflow_id == workflow_id,
            WorkflowVersion.version_number == version_number,
        ).first()

        if not version:
            return 1.0  # Unknown = assume bad

        # Get next version (or now)
        next_version = self.db.query(WorkflowVersion).filter(
            WorkflowVersion.workflow_id == workflow_id,
            WorkflowVersion.version_number > version_number,
        ).order_by(WorkflowVersion.version_number.asc()).first()

        start_time = version.created_at
        end_time = next_version.created_at if next_version else datetime.now(timezone.utc)

        # Query executions in this time window
        total = self.db.query(func.count(WorkflowExecution.id)).filter(
            WorkflowExecution.workflow_id == workflow_id,
            WorkflowExecution.started_at >= start_time,
            WorkflowExecution.started_at < end_time,
            WorkflowExecution.status.in_(["completed", "failed"]),
        ).scalar() or 0

        failed = self.db.query(func.count(WorkflowExecution.id)).filter(
            WorkflowExecution.workflow_id == workflow_id,
            WorkflowExecution.started_at >= start_time,
            WorkflowExecution.started_at < end_time,
            WorkflowExecution.status == "failed",
        ).scalar() or 0

        if total == 0:
            return 0.0  # No data = assume stable

        return failed / total

    async def _execute_auto_rollback(
        self,
        workflow_id: int,
        target_version: int,
        current_failure_rate: float,
        threshold: float,
    ) -> Dict[str, Any]:
        """Execute auto-rollback to previous version."""
        version_service = VersionService(self.db, user_id=None)

        try:
            await version_service.rollback(
                entity_type="workflow",
                entity_id=workflow_id,
                workspace="production",
                reason=f"Auto-rollback triggered: failure rate {current_failure_rate:.2%} exceeded threshold {threshold:.2%}",
            )

            result = {
                "action": "auto_rollback",
                "workflow_id": workflow_id,
                "target_version": target_version,
                "failure_rate": current_failure_rate,
                "threshold": threshold,
                "success": True,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

            logger.info(f"Auto-rollback executed for workflow {workflow_id} to version {target_version}")
            return result

        except Exception as e:
            logger.error(f"Auto-rollback failed for workflow {workflow_id}: {e}")
            return {
                "action": "auto_rollback",
                "workflow_id": workflow_id,
                "target_version": target_version,
                "failure_rate": current_failure_rate,
                "threshold": threshold,
                "success": False,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

    def enable_auto_rollback(
        self,
        workflow_id: int,
        threshold: float = 0.3,
        window_minutes: int = 60,
    ) -> LangGraphWorkflow:
        """Enable auto-rollback for a workflow."""
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        workflow.auto_rollback_enabled = True
        workflow.auto_rollback_threshold = Decimal(str(threshold))
        workflow.auto_rollback_window_minutes = window_minutes

        self.db.commit()
        self.db.refresh(workflow)

        logger.info(f"Enabled auto-rollback for workflow {workflow_id}")
        return workflow

    def disable_auto_rollback(self, workflow_id: int) -> LangGraphWorkflow:
        """Disable auto-rollback for a workflow."""
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        workflow.auto_rollback_enabled = False

        self.db.commit()
        self.db.refresh(workflow)

        logger.info(f"Disabled auto-rollback for workflow {workflow_id}")
        return workflow

    # =========================================================================
    # CIRCUIT BREAKER
    # =========================================================================

    def check_circuit_breaker(self, workflow_id: int) -> Tuple[bool, str]:
        """
        Check if workflow execution should be blocked by circuit breaker.

        Returns:
            (is_blocked, state) - True if blocked, False if allowed
        """
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            return False, "unknown"

        if not workflow.circuit_breaker_enabled:
            return False, "disabled"

        state = workflow.circuit_breaker_state

        if state == "closed":
            return False, "closed"

        if state == "open":
            # Check if reset timeout has passed
            if workflow.circuit_breaker_last_failure:
                reset_time = workflow.circuit_breaker_last_failure + timedelta(
                    seconds=workflow.circuit_breaker_reset_seconds
                )
                if datetime.now(timezone.utc) >= reset_time:
                    # Transition to half-open
                    workflow.circuit_breaker_state = "half_open"
                    self.db.commit()
                    return False, "half_open"

            return True, "open"

        if state == "half_open":
            # Allow one execution to test
            return False, "half_open"

        return False, state

    def record_execution_result(
        self,
        workflow_id: int,
        success: bool,
    ) -> Dict[str, Any]:
        """
        Record execution result for circuit breaker tracking.

        Returns circuit breaker state after update.
        """
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            return {"error": "Workflow not found"}

        if not workflow.circuit_breaker_enabled:
            return {"state": "disabled"}

        state_before = workflow.circuit_breaker_state
        state_after = state_before

        if success:
            # Success - reset failure count
            if state_before == "half_open":
                # Test passed - close circuit
                workflow.circuit_breaker_state = "closed"
                workflow.circuit_breaker_failure_count = 0
                state_after = "closed"
                logger.info(f"Circuit breaker closed for workflow {workflow_id}")

            elif state_before == "closed":
                # Normal success - reset failure count
                workflow.circuit_breaker_failure_count = 0

        else:
            # Failure - increment failure count
            workflow.circuit_breaker_failure_count += 1
            workflow.circuit_breaker_last_failure = datetime.now(timezone.utc)

            if state_before == "half_open":
                # Test failed - reopen circuit
                workflow.circuit_breaker_state = "open"
                state_after = "open"
                logger.warning(f"Circuit breaker reopened for workflow {workflow_id}")

            elif state_before == "closed":
                # Check if we should trip the circuit
                if workflow.circuit_breaker_failure_count >= workflow.circuit_breaker_max_failures:
                    workflow.circuit_breaker_state = "open"
                    state_after = "open"
                    logger.warning(
                        f"Circuit breaker tripped for workflow {workflow_id} "
                        f"({workflow.circuit_breaker_failure_count} consecutive failures)"
                    )

        self.db.commit()

        return {
            "workflow_id": workflow_id,
            "state_before": state_before,
            "state_after": state_after,
            "failure_count": workflow.circuit_breaker_failure_count,
            "max_failures": workflow.circuit_breaker_max_failures,
        }

    def enable_circuit_breaker(
        self,
        workflow_id: int,
        max_failures: int = 5,
        reset_seconds: int = 300,
    ) -> LangGraphWorkflow:
        """Enable circuit breaker for a workflow."""
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        workflow.circuit_breaker_enabled = True
        workflow.circuit_breaker_max_failures = max_failures
        workflow.circuit_breaker_reset_seconds = reset_seconds
        workflow.circuit_breaker_state = "closed"
        workflow.circuit_breaker_failure_count = 0

        self.db.commit()
        self.db.refresh(workflow)

        logger.info(f"Enabled circuit breaker for workflow {workflow_id}")
        return workflow

    def disable_circuit_breaker(self, workflow_id: int) -> LangGraphWorkflow:
        """Disable circuit breaker for a workflow."""
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        workflow.circuit_breaker_enabled = False
        workflow.circuit_breaker_state = "closed"
        workflow.circuit_breaker_failure_count = 0

        self.db.commit()
        self.db.refresh(workflow)

        logger.info(f"Disabled circuit breaker for workflow {workflow_id}")
        return workflow

    def reset_circuit_breaker(self, workflow_id: int) -> LangGraphWorkflow:
        """Manually reset circuit breaker to closed state."""
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        workflow.circuit_breaker_state = "closed"
        workflow.circuit_breaker_failure_count = 0

        self.db.commit()
        self.db.refresh(workflow)

        logger.info(f"Reset circuit breaker for workflow {workflow_id}")
        return workflow

    def get_circuit_breaker_status(self, workflow_id: int) -> Dict[str, Any]:
        """Get detailed circuit breaker status."""
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        return {
            "workflow_id": workflow_id,
            "enabled": workflow.circuit_breaker_enabled,
            "state": workflow.circuit_breaker_state,
            "failure_count": workflow.circuit_breaker_failure_count,
            "max_failures": workflow.circuit_breaker_max_failures,
            "reset_seconds": workflow.circuit_breaker_reset_seconds,
            "last_failure": workflow.circuit_breaker_last_failure.isoformat() if workflow.circuit_breaker_last_failure else None,
        }

    # =========================================================================
    # HEALTH OVERVIEW
    # =========================================================================

    def get_workflow_health(self, workflow_id: int) -> Dict[str, Any]:
        """Get comprehensive health status for a workflow."""
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        # Calculate recent failure rate
        failure_rate_1h = self._calculate_failure_rate(workflow_id, 60)
        failure_rate_24h = self._calculate_failure_rate(workflow_id, 1440)

        # Get recent executions
        recent_executions = self.db.query(WorkflowExecution).filter(
            WorkflowExecution.workflow_id == workflow_id,
        ).order_by(WorkflowExecution.started_at.desc()).limit(10).all()

        recent_status = [
            {"id": e.id, "status": e.status, "started_at": e.started_at.isoformat()}
            for e in recent_executions
        ]

        # Determine overall health
        if workflow.circuit_breaker_state == "open":
            health_status = "critical"
        elif failure_rate_1h >= 0.5:
            health_status = "critical"
        elif failure_rate_1h >= float(workflow.auto_rollback_threshold):
            health_status = "warning"
        elif failure_rate_24h >= 0.1:
            health_status = "degraded"
        else:
            health_status = "healthy"

        return {
            "workflow_id": workflow_id,
            "workflow_name": workflow.name,
            "health_status": health_status,
            "failure_rate_1h": failure_rate_1h,
            "failure_rate_24h": failure_rate_24h,
            "auto_rollback": {
                "enabled": workflow.auto_rollback_enabled,
                "threshold": float(workflow.auto_rollback_threshold) if workflow.auto_rollback_threshold else None,
                "window_minutes": workflow.auto_rollback_window_minutes,
            },
            "circuit_breaker": {
                "enabled": workflow.circuit_breaker_enabled,
                "state": workflow.circuit_breaker_state,
                "failure_count": workflow.circuit_breaker_failure_count,
                "max_failures": workflow.circuit_breaker_max_failures,
            },
            "recent_executions": recent_status,
        }
