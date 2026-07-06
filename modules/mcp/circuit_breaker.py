"""
MCP Circuit Breaker

Implements circuit breaker pattern for MCP server instances with degradation system integration.
When an MCP server repeatedly fails health checks, the circuit opens (server is disabled).
When health checks pass again, the circuit closes (server is re-enabled).

This integrates with the existing degradation system (DegradationState/DegradationEvent)
to provide consistent monitoring across agents, ecosystems, and MCP instances.

Uses existing validation infrastructure from modules/mcp/validation.py for health checks.
"""

import logging
from datetime import datetime, timezone
from typing import Optional, Dict, Any
from dataclasses import dataclass, field
from collections import defaultdict

from sqlalchemy.orm import Session

from modules.models import (
    MCPServerInstance,
    MCPServerDefinition,
    DegradationState,
    DegradationEvent,
)
from modules.database import SessionLocal
from modules.services.degradation_thresholds import (
    DegradationScope,
    DegradationStatus,
    MCP_INSTANCE_THRESHOLDS,
)
from modules.mcp.validation import get_server_criticality, ServerCriticality
from modules.mcp.constants import MCPServerStatus

logger = logging.getLogger(__name__)


@dataclass
class CircuitState:
    """Tracks circuit breaker state for an MCP instance."""
    instance_id: int
    consecutive_failures: int = 0
    consecutive_successes: int = 0
    last_failure_time: Optional[datetime] = None
    last_success_time: Optional[datetime] = None
    is_open: bool = False  # True = circuit is open (server disabled)
    half_open: bool = False  # True = testing if server recovered
    opened_at: Optional[datetime] = None  # When the circuit was last opened (for cooldown)


class MCPCircuitBreaker:
    """
    Circuit breaker for MCP server instances.

    Integrates with the degradation system to provide:
    - Automatic disabling after consecutive failures
    - Degradation state tracking
    - Event logging for audit trail
    - Automatic recovery when health is restored

    Thresholds are configured in MCP_INSTANCE_THRESHOLDS.
    """

    # Thresholds from degradation_thresholds.py
    FAILURES_BEFORE_DEGRADED = int(MCP_INSTANCE_THRESHOLDS["consecutive_failures"].warning_threshold)
    FAILURES_BEFORE_DISABLED = int(MCP_INSTANCE_THRESHOLDS["consecutive_failures"].critical_threshold)
    # Require 5 consecutive successes before auto-recovery.  Lower values
    # (e.g. 2) can be gamed: an attacker who noticed an MCP instance was
    # disabled because of payload errors can send a couple of trivial
    # requests that happen to succeed at the health-check level but still
    # fail on real tool invocations.  Five successes across a time window
    # is a much higher bar and matches the cooldown model used elsewhere
    # in the platform.
    SUCCESSES_BEFORE_RECOVERY = 5

    # Minimum time that must elapse between the circuit opening and an
    # auto-recovery attempt.  Prevents rapid flap-and-recover cycles.
    MIN_SECONDS_BEFORE_RECOVERY = 60

    def __init__(self, db: Optional[Session] = None):
        self.db = db
        self._states: Dict[int, CircuitState] = defaultdict(lambda: CircuitState(instance_id=0))

    def _get_state(self, instance_id: int) -> CircuitState:
        """Get or create circuit state for an instance."""
        if instance_id not in self._states:
            self._states[instance_id] = CircuitState(instance_id=instance_id)
        return self._states[instance_id]

    def record_success(self, instance_id: int) -> Dict[str, Any]:
        """
        Record a successful health check.

        If circuit is open/half-open and we get enough consecutive successes,
        close the circuit and re-enable the server.

        Returns:
            Dict with circuit state info
        """
        state = self._get_state(instance_id)
        state.consecutive_failures = 0
        state.consecutive_successes += 1
        state.last_success_time = datetime.now(timezone.utc)

        recovery_pending = state.is_open or state.half_open
        close_session = False
        session = self.db
        if session is None:
            session = SessionLocal()
            close_session = True

        try:
            if not recovery_pending:
                instance = session.query(MCPServerInstance).filter(
                    MCPServerInstance.id == instance_id
                ).first()
                degradation_state = session.query(DegradationState).filter(
                    DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
                    DegradationState.entity_id == instance_id,
                ).first()

                recovery_pending = bool(
                    (instance and (not instance.enabled or instance.status != MCPServerStatus.HEALTHY.value))
                    or (
                        degradation_state
                        and degradation_state.status != DegradationStatus.HEALTHY.value
                    )
                )

                if recovery_pending:
                    # Persisted degradation can outlive in-memory circuit state after a process restart.
                    # Re-enter half-open recovery mode so healthy checks can clear stale degradation records.
                    state.half_open = True
        finally:
            if close_session:
                session.close()

        result = {
            "instance_id": instance_id,
            "action": "success_recorded",
            "consecutive_successes": state.consecutive_successes,
            "circuit_was_open": state.is_open or recovery_pending,
        }

        # Check for recovery
        if recovery_pending or state.is_open or state.half_open:
            # Cooldown: refuse to auto-recover within MIN_SECONDS_BEFORE_RECOVERY
            # of the circuit opening.  This prevents rapid flap-and-recover
            # cycles when a degraded instance accidentally succeeds a few
            # health checks before its actual problem is resolved.
            cooldown_active = False
            if state.opened_at is not None:
                elapsed = (datetime.now(timezone.utc) - state.opened_at).total_seconds()
                cooldown_active = elapsed < self.MIN_SECONDS_BEFORE_RECOVERY

            if (
                state.consecutive_successes >= self.SUCCESSES_BEFORE_RECOVERY
                and not cooldown_active
            ):
                self._close_circuit(instance_id)
                result["action"] = "circuit_closed"
                result["recovered"] = True
                logger.info(
                    "[MCP_CIRCUIT] Circuit CLOSED for instance %s after %s consecutive successes",
                    instance_id,
                    state.consecutive_successes
                )
            else:
                # Enter half-open state
                state.half_open = True
                result["action"] = "half_open"

        return result

    def record_failure(self, instance_id: int, error: Optional[str] = None) -> Dict[str, Any]:
        """
        Record a failed health check.

        If we hit the threshold, open the circuit and disable the server.

        Returns:
            Dict with circuit state info
        """
        state = self._get_state(instance_id)
        state.consecutive_failures += 1
        state.consecutive_successes = 0
        state.last_failure_time = datetime.now(timezone.utc)
        state.half_open = False  # Reset half-open on failure

        result = {
            "instance_id": instance_id,
            "action": "failure_recorded",
            "consecutive_failures": state.consecutive_failures,
            "circuit_open": state.is_open,
            "error": error,
        }

        # Check thresholds
        if not state.is_open:
            if state.consecutive_failures >= self.FAILURES_BEFORE_DISABLED:
                self._open_circuit(instance_id, error)
                result["action"] = "circuit_opened"
                result["circuit_open"] = True
                logger.warning(
                    "[MCP_CIRCUIT] Circuit OPENED for instance %s after %s consecutive failures: %s",
                    instance_id,
                    state.consecutive_failures,
                    error
                )
            elif state.consecutive_failures >= self.FAILURES_BEFORE_DEGRADED:
                self._mark_degraded(instance_id, error)
                result["action"] = "marked_degraded"
                logger.warning(
                    "[MCP_CIRCUIT] Instance %s DEGRADED after %s consecutive failures",
                    instance_id,
                    state.consecutive_failures
                )

        return result

    def _open_circuit(self, instance_id: int, error: Optional[str] = None):
        """
        Open the circuit breaker (disable the MCP server instance).

        Creates DegradationState and DegradationEvent entries.
        """
        state = self._get_state(instance_id)
        state.is_open = True
        state.opened_at = datetime.now(timezone.utc)

        close_session = False
        if self.db is None:
            self.db = SessionLocal()
            close_session = True

        try:
            # Get instance and definition for logging
            instance = self.db.query(MCPServerInstance).filter(
                MCPServerInstance.id == instance_id
            ).first()

            if not instance:
                logger.error("[MCP_CIRCUIT] Instance %s not found", instance_id)
                return

            definition = self.db.query(MCPServerDefinition).filter(
                MCPServerDefinition.id == instance.definition_id
            ).first()
            server_name = definition.name if definition else "unknown"
            criticality = get_server_criticality(server_name)

            # Disable the instance
            previous_status = instance.status
            instance.enabled = False
            new_status = MCPServerStatus.DISABLED.value
            instance.status = new_status
            instance.last_error = f"Circuit breaker opened: {error}"

            # Log status transition
            logger.warning(
                "[MCP_STATUS] Server %d (%s): %s -> %s (circuit breaker opened: %s)",
                instance.id, server_name, previous_status, new_status, error
            )

            # Create or update DegradationState
            degradation_state = self.db.query(DegradationState).filter(
                DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
                DegradationState.entity_id == instance_id
            ).first()

            now = datetime.now(timezone.utc)

            if degradation_state:
                previous_status = degradation_state.status
                degradation_state.status = DegradationStatus.DISABLED.value
                degradation_state.reason = f"Circuit breaker opened after {state.consecutive_failures} consecutive failures"
                degradation_state.triggered_by = "circuit_breaker"
                degradation_state.disabled_at = now
                degradation_state.trigger_metrics = {
                    "consecutive_failures": state.consecutive_failures,
                    "last_error": error,
                    "criticality": criticality.value,
                }
                degradation_state.threshold_key = "mcp_instance.consecutive_failures"
                degradation_state.threshold_value = self.FAILURES_BEFORE_DISABLED
                degradation_state.actual_value = state.consecutive_failures
            else:
                previous_status = None
                degradation_state = DegradationState(
                    scope=DegradationScope.MCP_INSTANCE.value,
                    entity_id=instance_id,
                    status=DegradationStatus.DISABLED.value,
                    reason=f"Circuit breaker opened after {state.consecutive_failures} consecutive failures",
                    triggered_by="circuit_breaker",
                    disabled_at=now,
                    trigger_metrics={
                        "consecutive_failures": state.consecutive_failures,
                        "last_error": error,
                        "criticality": criticality.value,
                        "server_name": server_name,
                        "instance_name": instance.instance_name,
                    },
                    threshold_key="mcp_instance.consecutive_failures",
                    threshold_value=self.FAILURES_BEFORE_DISABLED,
                    actual_value=state.consecutive_failures,
                    recovery_mode="auto",
                )
                self.db.add(degradation_state)

            # Create DegradationEvent
            event = DegradationEvent(
                scope=DegradationScope.MCP_INSTANCE.value,
                entity_id=instance_id,
                previous_status=previous_status,
                new_status=DegradationStatus.DISABLED.value,
                event_type="circuit_open",
                reason=f"Circuit breaker opened: {error}",
                triggered_by="circuit_breaker",
                threshold_key="mcp_instance.consecutive_failures",
                threshold_value=self.FAILURES_BEFORE_DISABLED,
                actual_value=state.consecutive_failures,
                metrics_snapshot={
                    "consecutive_failures": state.consecutive_failures,
                    "last_error": error,
                    "server_name": server_name,
                    "instance_name": instance.instance_name,
                    "criticality": criticality.value,
                },
                actor_type="system",
            )
            self.db.add(event)
            self.db.commit()

            logger.info(
                "[MCP_CIRCUIT] Created degradation records for instance %s (%s)",
                instance_id,
                server_name
            )

        except Exception as e:
            logger.error("[MCP_CIRCUIT] Error opening circuit: %s", e, exc_info=True)
            self.db.rollback()
        finally:
            if close_session:
                self.db.close()
                self.db = None

    def _mark_degraded(self, instance_id: int, error: Optional[str] = None):
        """
        Mark an instance as degraded (warning state before circuit opens).

        Creates/updates DegradationState with degraded status.
        """
        close_session = False
        if self.db is None:
            self.db = SessionLocal()
            close_session = True

        try:
            instance = self.db.query(MCPServerInstance).filter(
                MCPServerInstance.id == instance_id
            ).first()

            if not instance:
                return

            state = self._get_state(instance_id)

            # Update instance status (but don't disable yet)
            instance.status = "degraded"
            instance.last_error = error

            # Create or update DegradationState
            degradation_state = self.db.query(DegradationState).filter(
                DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
                DegradationState.entity_id == instance_id
            ).first()

            now = datetime.now(timezone.utc)

            if degradation_state:
                if degradation_state.status != DegradationStatus.DEGRADED.value:
                    previous_status = degradation_state.status
                    degradation_state.status = DegradationStatus.DEGRADED.value
                    degradation_state.reason = f"Health check failures: {state.consecutive_failures} consecutive"
                    degradation_state.degraded_at = now

                    # Create event for state change
                    event = DegradationEvent(
                        scope=DegradationScope.MCP_INSTANCE.value,
                        entity_id=instance_id,
                        previous_status=previous_status,
                        new_status=DegradationStatus.DEGRADED.value,
                        event_type="degradation",
                        reason=f"Health check failures approaching threshold",
                        triggered_by="circuit_breaker",
                        threshold_key="mcp_instance.consecutive_failures",
                        threshold_value=self.FAILURES_BEFORE_DEGRADED,
                        actual_value=state.consecutive_failures,
                        actor_type="system",
                    )
                    self.db.add(event)
            else:
                degradation_state = DegradationState(
                    scope=DegradationScope.MCP_INSTANCE.value,
                    entity_id=instance_id,
                    status=DegradationStatus.DEGRADED.value,
                    reason=f"Health check failures: {state.consecutive_failures} consecutive",
                    triggered_by="circuit_breaker",
                    degraded_at=now,
                    threshold_key="mcp_instance.consecutive_failures",
                    threshold_value=self.FAILURES_BEFORE_DEGRADED,
                    actual_value=state.consecutive_failures,
                    recovery_mode="auto",
                )
                self.db.add(degradation_state)

                # Create initial event
                event = DegradationEvent(
                    scope=DegradationScope.MCP_INSTANCE.value,
                    entity_id=instance_id,
                    previous_status=None,
                    new_status=DegradationStatus.DEGRADED.value,
                    event_type="degradation",
                    reason=f"Health check failures approaching threshold",
                    triggered_by="circuit_breaker",
                    actor_type="system",
                )
                self.db.add(event)

            self.db.commit()

        except Exception as e:
            logger.error("[MCP_CIRCUIT] Error marking degraded: %s", e)
            self.db.rollback()
        finally:
            if close_session:
                self.db.close()
                self.db = None

    def _close_circuit(self, instance_id: int):
        """
        Close the circuit breaker (re-enable the MCP server instance).

        Updates DegradationState to healthy and creates recovery event.
        """
        state = self._get_state(instance_id)
        state.is_open = False
        state.half_open = False
        state.consecutive_failures = 0

        close_session = False
        if self.db is None:
            self.db = SessionLocal()
            close_session = True

        try:
            instance = self.db.query(MCPServerInstance).filter(
                MCPServerInstance.id == instance_id
            ).first()

            if not instance:
                return

            # Re-enable the instance
            previous_status = instance.status
            instance_name = instance.instance_name
            instance.enabled = True
            new_status = MCPServerStatus.HEALTHY.value
            instance.status = new_status
            instance.last_error = None

            # Log status transition
            logger.info(
                "[MCP_STATUS] Server %d (%s): %s -> %s (circuit breaker recovery)",
                instance.id, instance_name, previous_status, new_status
            )

            # Update DegradationState
            degradation_state = self.db.query(DegradationState).filter(
                DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
                DegradationState.entity_id == instance_id
            ).first()

            now = datetime.now(timezone.utc)

            if degradation_state:
                previous_status = degradation_state.status
                degradation_state.status = DegradationStatus.HEALTHY.value
                degradation_state.recovered_at = now
                degradation_state.recovered_by = "circuit_breaker_auto"
                degradation_state.recovery_attempts += 1
                degradation_state.last_recovery_attempt_at = now

                # Create recovery event
                event = DegradationEvent(
                    scope=DegradationScope.MCP_INSTANCE.value,
                    entity_id=instance_id,
                    previous_status=previous_status,
                    new_status=DegradationStatus.HEALTHY.value,
                    event_type="recovery",
                    reason=f"Circuit breaker closed after {state.consecutive_successes} consecutive successes",
                    triggered_by="circuit_breaker",
                    actor_type="system",
                    metrics_snapshot={
                        "consecutive_successes": state.consecutive_successes,
                        "recovery_time": now.isoformat(),
                    },
                )
                self.db.add(event)

            self.db.commit()

            logger.info(
                "[MCP_CIRCUIT] Circuit closed, instance %s re-enabled",
                instance_id
            )

        except Exception as e:
            logger.error("[MCP_CIRCUIT] Error closing circuit: %s", e)
            self.db.rollback()
        finally:
            if close_session:
                self.db.close()
                self.db = None

    def get_circuit_state(self, instance_id: int) -> Dict[str, Any]:
        """Get current circuit state for an instance."""
        state = self._get_state(instance_id)
        return {
            "instance_id": instance_id,
            "is_open": state.is_open,
            "half_open": state.half_open,
            "consecutive_failures": state.consecutive_failures,
            "consecutive_successes": state.consecutive_successes,
            "last_failure_time": state.last_failure_time.isoformat() if state.last_failure_time else None,
            "last_success_time": state.last_success_time.isoformat() if state.last_success_time else None,
            "failures_until_open": max(0, self.FAILURES_BEFORE_DISABLED - state.consecutive_failures),
        }

    def is_circuit_open(self, instance_id: int) -> bool:
        """Check if circuit is open for an instance."""
        return self._get_state(instance_id).is_open


# Global singleton instance
_circuit_breaker: Optional[MCPCircuitBreaker] = None


def get_circuit_breaker() -> MCPCircuitBreaker:
    """Get the global circuit breaker instance."""
    global _circuit_breaker
    if _circuit_breaker is None:
        _circuit_breaker = MCPCircuitBreaker()
    return _circuit_breaker
