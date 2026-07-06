"""
Tool-Level Circuit Breaker Service

Provides persistent circuit breaker state for individual MCP tools.
This is separate from MCP instance-level circuit breaking - a single tool
can be broken while other tools on the same server work fine.

Key behaviors:
1. Tracks consecutive failures per tool
2. Opens circuit after threshold breaches (default: 5 consecutive failures)
3. Tools with open circuits are filtered from agent tool discovery
4. Automatic recovery probing after timeout (default: 5 minutes)
5. Closes circuit after successful recovery probes (default: 2 successes)

Integration points:
- MCPToolWrapper._log_tool_call() calls record_call() on each execution
- MCPToolFactory.create_tools_for_agent() filters out tools with open circuits
- Recovery probing happens automatically when tool is attempted after timeout
"""

import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_

from modules.models import ToolCircuitBreaker, MCPServerInstance
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


class ToolCircuitBreakerService:
    """
    Service for managing tool-level circuit breakers.

    This service handles:
    - Recording tool call successes/failures
    - Opening/closing circuits based on thresholds
    - Filtering tools for agent discovery
    - Recovery probing
    """

    # Last-resort fallbacks. Authoritative values live in cascading_config
    # under `circuit_breakers.mcp_tool` (per ecosystem). These class
    # attributes are referenced only when the cascading lookup fails.
    DEFAULT_FAILURE_THRESHOLD = 5
    DEFAULT_RECOVERY_TIMEOUT_SECONDS = 300  # 5 minutes
    # Require N consecutive successes before auto-recovery of a tool.
    # Lower values can be gamed by a few trivial successful invocations
    # while the underlying issue persists.
    DEFAULT_RECOVERY_SUCCESS_THRESHOLD = 5

    def _resolve_mcp_breaker_defaults(self, ecosystem_id: Optional[int]) -> Dict[str, int]:
        """Return (failure_threshold, recovery_timeout_s, success_threshold) from cascading_config."""
        from modules.runtime_tuning import resolve_path

        fallback = {
            "failure_threshold": self.DEFAULT_FAILURE_THRESHOLD,
            "recovery_timeout_seconds": self.DEFAULT_RECOVERY_TIMEOUT_SECONDS,
            "recovery_success_threshold": self.DEFAULT_RECOVERY_SUCCESS_THRESHOLD,
        }
        mcp_cfg = resolve_path(
            "circuit_breaker", "mcp_tool", ecosystem_id, self._get_db() if ecosystem_id else None, fallback
        )
        if not isinstance(mcp_cfg, dict) or not mcp_cfg:
            return fallback
        return {
            "failure_threshold": int(mcp_cfg.get("failure_threshold", fallback["failure_threshold"])),
            "recovery_timeout_seconds": int(mcp_cfg.get("recovery_timeout_seconds", fallback["recovery_timeout_seconds"])),
            "recovery_success_threshold": int(mcp_cfg.get("recovery_success_threshold", fallback["recovery_success_threshold"])),
        }

    def __init__(self, db: Optional[Session] = None):
        self.db = db
        self._owns_db = False

    def _get_db(self) -> Session:
        """Get or create database session."""
        if self.db is None:
            self.db = SessionLocal()
            self._owns_db = True
        return self.db

    def _close_db(self):
        """Close database session if we own it."""
        if self._owns_db and self.db:
            self.db.close()
            self.db = None
            self._owns_db = False

    def get_or_create_circuit(
        self,
        mcp_instance_id: int,
        tool_name: str,
        ecosystem_id: Optional[int] = None
    ) -> ToolCircuitBreaker:
        """
        Get existing circuit breaker record or create a new one.

        Args:
            mcp_instance_id: MCP server instance ID
            tool_name: Name of the tool
            ecosystem_id: Optional ecosystem scope

        Returns:
            ToolCircuitBreaker instance
        """
        db = self._get_db()

        circuit = db.query(ToolCircuitBreaker).filter(
            ToolCircuitBreaker.mcp_instance_id == mcp_instance_id,
            ToolCircuitBreaker.tool_name == tool_name,
            ToolCircuitBreaker.ecosystem_id == ecosystem_id
        ).first()

        if not circuit:
            defaults = self._resolve_mcp_breaker_defaults(ecosystem_id)
            circuit = ToolCircuitBreaker(
                mcp_instance_id=mcp_instance_id,
                tool_name=tool_name,
                ecosystem_id=ecosystem_id,
                state="closed",
                failure_threshold=defaults["failure_threshold"],
                recovery_timeout_seconds=defaults["recovery_timeout_seconds"],
                half_open_success_threshold=defaults["recovery_success_threshold"],
            )
            db.add(circuit)
            db.commit()
            db.refresh(circuit)

        return circuit

    def record_success(
        self,
        mcp_instance_id: int,
        tool_name: str,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Record a successful tool call.

        Args:
            mcp_instance_id: MCP server instance ID
            tool_name: Name of the tool
            ecosystem_id: Optional ecosystem scope

        Returns:
            Dict with circuit state info
        """
        db = self._get_db()

        try:
            circuit = self.get_or_create_circuit(mcp_instance_id, tool_name, ecosystem_id)
            state_changed = circuit.record_success()
            db.commit()

            result = {
                "tool_name": tool_name,
                "mcp_instance_id": mcp_instance_id,
                "state": circuit.state,
                "consecutive_successes": circuit.consecutive_successes,
                "state_changed": state_changed,
            }

            if state_changed:
                logger.info(
                    "[TOOL_CIRCUIT] Circuit CLOSED for tool '%s' (instance %d) after %d consecutive successes",
                    tool_name, mcp_instance_id, circuit.consecutive_successes
                )

            return result

        except Exception as e:
            logger.error("[TOOL_CIRCUIT] Error recording success: %s", e)
            db.rollback()
            return {"error": str(e)}
        finally:
            self._close_db()

    def record_failure(
        self,
        mcp_instance_id: int,
        tool_name: str,
        error_type: Optional[str] = None,
        error_message: Optional[str] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Record a failed tool call.

        Args:
            mcp_instance_id: MCP server instance ID
            tool_name: Name of the tool
            error_type: Type of error (validation, connection, timeout, etc.)
            error_message: Error message
            ecosystem_id: Optional ecosystem scope

        Returns:
            Dict with circuit state info
        """
        db = self._get_db()

        try:
            circuit = self.get_or_create_circuit(mcp_instance_id, tool_name, ecosystem_id)
            state_changed = circuit.record_failure(error_type, error_message)
            db.commit()

            result = {
                "tool_name": tool_name,
                "mcp_instance_id": mcp_instance_id,
                "state": circuit.state,
                "consecutive_failures": circuit.consecutive_failures,
                "state_changed": state_changed,
            }

            if state_changed and circuit.state == "open":
                logger.warning(
                    "[TOOL_CIRCUIT] Circuit OPENED for tool '%s' (instance %d) after %d consecutive failures. "
                    "Tool will be filtered from agent discovery. Error: %s",
                    tool_name, mcp_instance_id, circuit.consecutive_failures, error_message[:100] if error_message else "unknown"
                )

            return result

        except Exception as e:
            logger.error("[TOOL_CIRCUIT] Error recording failure: %s", e)
            db.rollback()
            return {"error": str(e)}
        finally:
            self._close_db()

    def is_tool_available(
        self,
        mcp_instance_id: int,
        tool_name: str,
        ecosystem_id: Optional[int] = None,
        attempt_recovery: bool = True
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if a tool is available (circuit not open).

        If the circuit is open but recovery timeout has passed, transitions
        to half-open state to allow a probe.

        Args:
            mcp_instance_id: MCP server instance ID
            tool_name: Name of the tool
            ecosystem_id: Optional ecosystem scope
            attempt_recovery: If True, transition to half-open if recovery timeout passed

        Returns:
            Tuple of (is_available, reason_if_unavailable)
        """
        db = self._get_db()

        try:
            circuit = db.query(ToolCircuitBreaker).filter(
                ToolCircuitBreaker.mcp_instance_id == mcp_instance_id,
                ToolCircuitBreaker.tool_name == tool_name,
                ToolCircuitBreaker.ecosystem_id == ecosystem_id
            ).first()

            if not circuit:
                return True, None  # No circuit = available

            if circuit.is_closed():
                return True, None

            if circuit.is_half_open():
                return True, None  # Allow probe attempts

            # Circuit is open
            if attempt_recovery and circuit.should_attempt_recovery():
                # Transition to half-open for recovery probe
                circuit.attempt_recovery_probe()
                db.commit()
                logger.info(
                    "[TOOL_CIRCUIT] Tool '%s' (instance %d) transitioning to HALF_OPEN for recovery probe",
                    tool_name, mcp_instance_id
                )
                return True, None

            # Still in cooldown
            return False, f"Tool circuit is open. Reason: {circuit.trip_reason}. Will retry after timeout."
        finally:
            self._close_db()

    def is_tool_blocked(
        self,
        tool_name: str,
        ecosystem_id: Optional[int] = None,
    ) -> bool:
        """Fail-fast pre-flight: is `tool_name` currently circuit-blocked?

        Returns True when the tool has an open circuit still within its cooldown
        (so it would be filtered from the agent's tool surface). Open circuits
        whose cooldown has elapsed are transitioned to half-open (offered for a
        probe) and reported NOT blocked — same recovery semantics as
        ``filter_available_tools``.

        Use this BEFORE invoking an LLM that depends on a load-bearing tool
        (e.g. ``create_summary``): if the tool is blocked, skip the run instead
        of burning tokens on a turn that cannot complete. Conservative for
        multi-instance tools (blocked if any matching instance is still cooling
        down); ``create_summary`` and similar are single-instance.
        """
        db = self._get_db()
        try:
            circuits = db.query(ToolCircuitBreaker).filter(
                ToolCircuitBreaker.tool_name == tool_name,
                ToolCircuitBreaker.state == "open",
                (
                    (ToolCircuitBreaker.ecosystem_id == ecosystem_id)
                    | (ToolCircuitBreaker.ecosystem_id.is_(None))
                ),
            ).all()
            if not circuits:
                return False
            blocked = False
            changed = False
            for c in circuits:
                try:
                    if c.should_attempt_recovery():
                        c.attempt_recovery_probe()  # open -> half_open (offered for probe)
                        changed = True
                        continue
                except Exception:
                    pass
                blocked = True
            if changed:
                db.commit()
            return blocked
        finally:
            self._close_db()

    def get_unavailable_tools(
        self,
        mcp_instance_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Get list of tools with open circuits.

        Args:
            mcp_instance_id: Filter by MCP instance (optional)
            ecosystem_id: Filter by ecosystem (optional)

        Returns:
            List of dicts with tool info
        """
        db = self._get_db()

        try:
            query = db.query(ToolCircuitBreaker).filter(
                ToolCircuitBreaker.state == "open"
            )

            if mcp_instance_id is not None:
                query = query.filter(ToolCircuitBreaker.mcp_instance_id == mcp_instance_id)

            if ecosystem_id is not None:
                query = query.filter(
                    (ToolCircuitBreaker.ecosystem_id == ecosystem_id) |
                    (ToolCircuitBreaker.ecosystem_id.is_(None))
                )

            circuits = query.all()

            return [
                {
                    "tool_name": c.tool_name,
                    "mcp_instance_id": c.mcp_instance_id,
                    "state": c.state,
                    "consecutive_failures": c.consecutive_failures,
                    "trip_reason": c.trip_reason,
                    "opened_at": c.opened_at.isoformat() if c.opened_at else None,
                    "last_error": c.last_error_message,
                }
                for c in circuits
            ]
        finally:
            self._close_db()

    def filter_available_tools(
        self,
        tools: List[Dict[str, Any]],
        ecosystem_id: Optional[int] = None
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Filter a list of tool definitions to only include available tools.

        This is used by tool discovery to exclude tools with open circuits.

        Args:
            tools: List of tool definitions (must have 'server_id' and 'name' keys)
            ecosystem_id: Ecosystem context for scoped circuits

        Returns:
            Tuple of (available_tools, filtered_out_tools)
        """
        db = self._get_db()

        try:
            # Get all open circuits
            open_circuits = db.query(ToolCircuitBreaker).filter(
                ToolCircuitBreaker.state == "open"
            ).all()

            # Build the block set. CRITICAL recovery behavior: an open circuit
            # whose cooldown has elapsed is transitioned to HALF-OPEN here and is
            # NOT filtered — it is offered again so the next call probes it (and
            # closes it on success, or re-opens it on continued failure).
            #
            # Without this, the recovery path is unreachable: open tools are
            # filtered from discovery, a filtered tool is never attempted, and the
            # open->half-open transition in is_tool_available() only fires on an
            # attempt — so a transient MCP outage permanently disables the tool
            # until a manual reset. (Observed 2026-06-13: mcp-content crash-looped
            # for ~30 min; create_summary + 4 content tools tripped open and never
            # recovered, silently breaking the Summarizer for good.)
            blocked_tools = set()
            recovered = 0
            for c in open_circuits:
                # Only consider circuits matching this ecosystem or platform-wide.
                if not (c.ecosystem_id is None or c.ecosystem_id == ecosystem_id):
                    continue
                try:
                    cooldown_elapsed = c.should_attempt_recovery()
                except Exception:
                    cooldown_elapsed = False
                if cooldown_elapsed:
                    try:
                        c.attempt_recovery_probe()  # open -> half_open
                        recovered += 1
                    except Exception:
                        # If the transition fails, fail closed (keep it blocked).
                        blocked_tools.add((c.mcp_instance_id, c.tool_name))
                else:
                    blocked_tools.add((c.mcp_instance_id, c.tool_name))

            if recovered:
                db.commit()
                logger.info(
                    "[TOOL_CIRCUIT] %d open circuit(s) past cooldown -> HALF_OPEN (offered for recovery probe)",
                    recovered,
                )

            available = []
            filtered = []

            for tool in tools:
                server_id = tool.get("server_id")
                tool_name = tool.get("name")

                if (server_id, tool_name) in blocked_tools:
                    filtered.append(tool)
                    logger.debug(
                        "[TOOL_CIRCUIT] Filtering tool '%s' (server %d) - circuit open, still in cooldown",
                        tool_name, server_id
                    )
                else:
                    available.append(tool)

            if filtered:
                logger.info(
                    "[TOOL_CIRCUIT] Filtered %d tools with open circuits (in cooldown) from discovery: %s",
                    len(filtered),
                    [f"{t['name']}" for t in filtered[:5]]
                )

            return available, filtered
        finally:
            self._close_db()

    def get_circuit_stats(
        self,
        mcp_instance_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get statistics about tool circuits.

        Args:
            mcp_instance_id: Filter by MCP instance (optional)
            ecosystem_id: Filter by ecosystem (optional)

        Returns:
            Dict with circuit statistics
        """
        db = self._get_db()

        try:
            query = db.query(ToolCircuitBreaker)

            if mcp_instance_id is not None:
                query = query.filter(ToolCircuitBreaker.mcp_instance_id == mcp_instance_id)

            if ecosystem_id is not None:
                query = query.filter(
                    (ToolCircuitBreaker.ecosystem_id == ecosystem_id) |
                    (ToolCircuitBreaker.ecosystem_id.is_(None))
                )

            circuits = query.all()

            stats = {
                "total": len(circuits),
                "closed": sum(1 for c in circuits if c.state == "closed"),
                "open": sum(1 for c in circuits if c.state == "open"),
                "half_open": sum(1 for c in circuits if c.state == "half_open"),
                "total_calls": sum(c.total_calls for c in circuits),
                "total_failures": sum(c.total_failures for c in circuits),
                "open_tools": [
                    {"tool": c.tool_name, "reason": c.trip_reason, "failures": c.consecutive_failures}
                    for c in circuits if c.state == "open"
                ]
            }

            return stats
        finally:
            self._close_db()

    def reset_circuit(
        self,
        mcp_instance_id: int,
        tool_name: str,
        ecosystem_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Manually reset a circuit to closed state.

        Args:
            mcp_instance_id: MCP server instance ID
            tool_name: Name of the tool
            ecosystem_id: Optional ecosystem scope

        Returns:
            Dict with result
        """
        db = self._get_db()

        try:
            circuit = db.query(ToolCircuitBreaker).filter(
                ToolCircuitBreaker.mcp_instance_id == mcp_instance_id,
                ToolCircuitBreaker.tool_name == tool_name,
                ToolCircuitBreaker.ecosystem_id == ecosystem_id
            ).first()

            if not circuit:
                return {"success": False, "error": "Circuit not found"}

            old_state = circuit.state
            circuit.state = "closed"
            circuit.consecutive_failures = 0
            circuit.failure_count = 0
            circuit.half_open_successes = 0
            circuit.trip_reason = None
            db.commit()

            logger.info(
                "[TOOL_CIRCUIT] Manually reset circuit for tool '%s' (instance %d): %s -> closed",
                tool_name, mcp_instance_id, old_state
            )

            return {"success": True, "old_state": old_state, "new_state": "closed"}
        finally:
            self._close_db()


def get_tool_circuit_breaker_service() -> ToolCircuitBreakerService:
    """Return a fresh service instance to avoid reusing sessions across requests."""
    return ToolCircuitBreakerService()
