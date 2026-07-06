"""
Degradation Thresholds Configuration

Defines thresholds for triggering graceful degradation at agent, ecosystem, and platform levels.
Thresholds are constants for now but designed to be configurable per-ecosystem later.

All thresholds use a rolling window (default 1 hour) for evaluation.
"""

from dataclasses import dataclass, field
from typing import Dict, Optional
from enum import Enum


class DegradationScope(str, Enum):
    """Scope levels for degradation."""
    AGENT = "agent"
    ECOSYSTEM = "ecosystem"
    PLATFORM = "platform"
    MCP_INSTANCE = "mcp_instance"  # MCP server instances with circuit breaker


class DegradationStatus(str, Enum):
    """Possible degradation states."""
    HEALTHY = "healthy"
    DEGRADED = "degraded"  # Warning state - still functional but issues detected
    DISABLED = "disabled"  # Critical state - entity is disabled
    MAINTENANCE = "maintenance"  # Manual maintenance mode


class RecoveryMode(str, Enum):
    """How recovery should be handled."""
    MANUAL = "manual"  # Requires human intervention
    AUTO = "auto"  # Automatic recovery when metrics improve
    AGENT = "agent"  # Admin Agent attempts recovery


@dataclass
class ThresholdConfig:
    """Configuration for a single threshold."""
    key: str  # Unique identifier like "agent.error_rate"
    description: str  # Human-readable explanation
    warning_threshold: float  # Triggers "degraded" state
    critical_threshold: float  # Triggers "disabled" state
    window_minutes: int = 60  # Rolling window for evaluation
    min_sample_size: int = 10  # Need at least N events to evaluate
    recovery_threshold: Optional[float] = None  # Must drop below this to auto-recover
    inverted: bool = False  # If True, lower values are worse (e.g., health scores)
    recovery_mode: RecoveryMode = RecoveryMode.MANUAL

    def __post_init__(self):
        # Default recovery threshold to 50% of warning threshold if not set
        if self.recovery_threshold is None:
            if self.inverted:
                # For inverted metrics (higher is better), recovery should be above warning
                self.recovery_threshold = self.warning_threshold * 1.1
            else:
                # For normal metrics (lower is better), recovery should be below warning
                self.recovery_threshold = self.warning_threshold * 0.5


# =============================================================================
# AGENT-LEVEL THRESHOLDS
# =============================================================================
# These thresholds apply to individual agents and trigger agent-specific degradation

AGENT_THRESHOLDS: Dict[str, ThresholdConfig] = {
    "error_rate": ThresholdConfig(
        key="agent.error_rate",
        description="Percentage of agent responses that result in errors",
        warning_threshold=10.0,  # 10% error rate = degraded
        critical_threshold=25.0,  # 25% error rate = disabled
        recovery_threshold=5.0,  # Must drop to 5% to recover
        min_sample_size=10,
        recovery_mode=RecoveryMode.AUTO,
    ),
    "tool_failure_rate": ThresholdConfig(
        key="agent.tool_failure_rate",
        description="Percentage of tool calls that fail",
        # NOTE: Thresholds increased because tool-level circuit breakers now handle
        # individual broken tools (see ToolCircuitBreaker). Agent-level degradation
        # only triggers when the overall tool surface is severely impacted.
        warning_threshold=40.0,  # 40% tool failure = degraded (was 20%)
        critical_threshold=80.0,  # 80% tool failure = disabled (was 50%)
        recovery_threshold=20.0,  # Must drop to 20% to recover (was 10%)
        min_sample_size=10,  # Require more samples before judging (was 5)
        recovery_mode=RecoveryMode.AUTO,
    ),
    "llm_failure_rate": ThresholdConfig(
        key="agent.llm_failure_rate",
        description="Percentage of LLM calls that fail (after retries/fallbacks)",
        warning_threshold=15.0,
        critical_threshold=40.0,
        recovery_threshold=5.0,
        min_sample_size=5,
        recovery_mode=RecoveryMode.AUTO,
    ),
    "consecutive_failures": ThresholdConfig(
        key="agent.consecutive_failures",
        description="Number of consecutive conversation failures",
        warning_threshold=3,  # 3 consecutive failures = degraded
        critical_threshold=5,  # 5 consecutive failures = disabled
        recovery_threshold=0,  # Any success resets
        min_sample_size=1,
        window_minutes=30,  # Shorter window for consecutive tracking
        recovery_mode=RecoveryMode.AUTO,
    ),
    "response_timeout_rate": ThresholdConfig(
        key="agent.response_timeout_rate",
        description="Percentage of responses that time out",
        warning_threshold=10.0,
        critical_threshold=30.0,
        recovery_threshold=5.0,
        min_sample_size=5,
        recovery_mode=RecoveryMode.AUTO,
    ),
    "missing_tool_access": ThresholdConfig(
        key="agent.missing_tool_access",
        description=(
            "Agent has no MCPPermission rows after bootstrap — cannot call any "
            "MCP tool. Structural defect detected at post-seed verification, "
            "distinct from runtime agent.tool_failure_rate."
        ),
        # Boolean-style threshold: any agent that is non-system + non-admin and
        # has zero permission rows is degraded. We deliberately don't try to
        # tier "missing 50% of expected perms" vs "missing all" — capability
        # matching is best-effort and the only signal we can trust at bootstrap
        # is "has at least one perm row" vs "has none."
        warning_threshold=1.0,
        critical_threshold=1.0,
        recovery_threshold=0.0,  # Any single perm row clears it
        min_sample_size=1,
        window_minutes=1440,  # daily, but the bootstrap verifier writes synchronously
        recovery_mode=RecoveryMode.AUTO,
    ),
    "tool_loop_incidents": ThresholdConfig(
        key="agent.tool_loop_incidents",
        description=(
            "Conversations in the window where the same tool was called 3+ times "
            "without a final answer — the graph_factory tool-loop circuit breaker "
            "(TOOL_LOOP_CIRCUIT_BREAKER) firing. Each incident means the agent "
            "burned iterations re-calling one tool instead of responding."
        ),
        # Raw incident count, not a percentage (mirrors consecutive_failures) —
        # even a single incident per hour is worth surfacing since it indicates
        # wasted inference and a degraded turn-around time for the user.
        warning_threshold=1,
        critical_threshold=5,
        recovery_threshold=0,
        min_sample_size=1,
        window_minutes=60,
        recovery_mode=RecoveryMode.AUTO,
    ),
}


# =============================================================================
# ECOSYSTEM-LEVEL THRESHOLDS
# =============================================================================
# These thresholds apply to entire ecosystems and trigger ecosystem-wide degradation

ECOSYSTEM_THRESHOLDS: Dict[str, ThresholdConfig] = {
    "agent_degradation_rate": ThresholdConfig(
        key="ecosystem.agent_degradation_rate",
        description="Percentage of agents in degraded or disabled state",
        warning_threshold=25.0,  # 25% of agents degraded = ecosystem degraded
        critical_threshold=50.0,  # 50% of agents degraded = ecosystem disabled
        recovery_threshold=10.0,
        min_sample_size=2,  # Need at least 2 agents
        recovery_mode=RecoveryMode.AGENT,
    ),
    "overall_error_rate": ThresholdConfig(
        key="ecosystem.overall_error_rate",
        description="Aggregate error rate across all agents in ecosystem",
        warning_threshold=15.0,
        critical_threshold=30.0,
        recovery_threshold=5.0,
        min_sample_size=20,
        recovery_mode=RecoveryMode.AUTO,
    ),
    "workflow_failure_rate": ThresholdConfig(
        key="ecosystem.workflow_failure_rate",
        description="Percentage of workflows that fail",
        warning_threshold=20.0,
        critical_threshold=40.0,
        recovery_threshold=10.0,
        min_sample_size=5,
        recovery_mode=RecoveryMode.AUTO,
    ),
    "llm_provider_health": ThresholdConfig(
        key="ecosystem.llm_provider_health",
        description="Average health score of configured LLM providers (0-1)",
        warning_threshold=0.7,  # Below 0.7 = degraded
        critical_threshold=0.5,  # Below 0.5 = disabled
        recovery_threshold=0.85,
        min_sample_size=1,
        inverted=True,  # Higher is better
        recovery_mode=RecoveryMode.AUTO,
    ),
    "task_failure_rate": ThresholdConfig(
        key="ecosystem.task_failure_rate",
        description="Percentage of scheduled tasks that fail",
        warning_threshold=15.0,
        critical_threshold=35.0,
        recovery_threshold=5.0,
        min_sample_size=5,
        recovery_mode=RecoveryMode.AUTO,
    ),
    # Cost thresholds (2026-03)
    "cost_velocity_anomaly": ThresholdConfig(
        key="ecosystem.cost_velocity_anomaly",
        description="Cost spending rate compared to baseline (e.g., 2.0 = 2x normal)",
        warning_threshold=2.0,   # 2x normal velocity = warning
        critical_threshold=5.0,  # 5x normal velocity = critical (pause autonomous tasks)
        recovery_threshold=1.5,  # Must drop to 1.5x to recover
        # Sample size is min(recent_records, baseline_records) once both windows pass gates.
        min_sample_size=20,
        window_minutes=60,       # 1-hour rolling window
        recovery_mode=RecoveryMode.AUTO,
    ),
    "budget_utilization": ThresholdConfig(
        key="ecosystem.budget_utilization",
        description="Daily budget consumption percentage (0-1)",
        warning_threshold=0.80,   # 80% of daily budget = warning
        critical_threshold=0.95,  # 95% of daily budget = critical
        recovery_threshold=0.50,  # Must drop to 50% to recover (next day reset)
        min_sample_size=1,
        window_minutes=1440,      # 24-hour window (daily)
        recovery_mode=RecoveryMode.MANUAL,
    ),
}


# =============================================================================
# PLATFORM-LEVEL THRESHOLDS
# =============================================================================
# These thresholds apply to the entire platform and trigger platform-wide degradation

PLATFORM_THRESHOLDS: Dict[str, ThresholdConfig] = {
    "db_health": ThresholdConfig(
        key="platform.db_health",
        description="Database connectivity and migration status",
        warning_threshold=1,  # Any single failure = warning
        critical_threshold=3,  # 3 consecutive failures = critical
        recovery_threshold=0,
        min_sample_size=1,
        window_minutes=5,  # Short window for infrastructure
        recovery_mode=RecoveryMode.MANUAL,
    ),
    "redis_health": ThresholdConfig(
        key="platform.redis_health",
        description="Redis connectivity status",
        warning_threshold=1,
        critical_threshold=3,
        recovery_threshold=0,
        min_sample_size=1,
        window_minutes=5,
        recovery_mode=RecoveryMode.MANUAL,
    ),
    "celery_health": ThresholdConfig(
        key="platform.celery_health",
        description="Celery worker availability",
        warning_threshold=1,  # Missing workers = warning
        critical_threshold=3,  # Persistent unavailability = critical
        recovery_threshold=0,
        min_sample_size=1,
        window_minutes=5,
        recovery_mode=RecoveryMode.MANUAL,
    ),
    "ecosystem_degradation_rate": ThresholdConfig(
        key="platform.ecosystem_degradation_rate",
        description="Percentage of ecosystems in degraded state",
        warning_threshold=25.0,
        critical_threshold=50.0,
        recovery_threshold=10.0,
        min_sample_size=2,
        recovery_mode=RecoveryMode.AGENT,
    ),
    "admin_ecosystem_stopper": ThresholdConfig(
        key="platform.admin_ecosystem_stopper",
        description="Admin ecosystem/platform-agent stopper condition is active",
        warning_threshold=1.0,
        critical_threshold=999.0,
        recovery_threshold=0.0,
        min_sample_size=1,
        recovery_mode=RecoveryMode.AUTO,
    ),
    "mcp_fleet_unhealthy_rate": ThresholdConfig(
        key="platform.mcp_fleet_unhealthy_rate",
        description="Percentage of enabled MCP instances unhealthy or degraded",
        warning_threshold=25.0,
        critical_threshold=50.0,
        recovery_threshold=10.0,
        min_sample_size=5,
        recovery_mode=RecoveryMode.AUTO,
    ),
    "mcp_tools_absent": ThresholdConfig(
        key="platform.mcp_tools_absent",
        description="No discovered MCP tools while enabled instance fleet is present",
        warning_threshold=1.0,
        critical_threshold=1.0,
        recovery_threshold=0.0,
        min_sample_size=5,
        recovery_mode=RecoveryMode.AUTO,
    ),
    "api_error_rate": ThresholdConfig(
        key="platform.api_error_rate",
        description="Platform-wide API error rate",
        warning_threshold=5.0,
        critical_threshold=15.0,
        recovery_threshold=2.0,
        min_sample_size=100,
        recovery_mode=RecoveryMode.AUTO,
    ),
}


# =============================================================================
# MCP INSTANCE-LEVEL THRESHOLDS (Circuit Breaker)
# =============================================================================
# These thresholds apply to individual MCP server instances and trigger
# automatic disabling via circuit breaker pattern

MCP_INSTANCE_THRESHOLDS: Dict[str, ThresholdConfig] = {
    "consecutive_failures": ThresholdConfig(
        key="mcp_instance.consecutive_failures",
        description="Number of consecutive health check failures before circuit opens",
        warning_threshold=3,   # 3 consecutive failures = degraded (warning state)
        critical_threshold=5,  # 5 consecutive failures = disabled (circuit open)
        recovery_threshold=0,  # Any success resets counter
        min_sample_size=1,
        window_minutes=15,     # Short window for real-time health
        recovery_mode=RecoveryMode.AUTO,  # Auto-recover when server responds
    ),
    "error_rate": ThresholdConfig(
        key="mcp_instance.error_rate",
        description="Percentage of tool calls to this MCP server that fail",
        warning_threshold=20.0,   # 20% error rate = degraded
        critical_threshold=50.0,  # 50% error rate = disabled
        recovery_threshold=10.0,  # Must drop to 10% to auto-recover
        min_sample_size=10,
        window_minutes=30,
        recovery_mode=RecoveryMode.AUTO,
    ),
    "latency_critical": ThresholdConfig(
        key="mcp_instance.latency_critical",
        description="Average latency exceeds critical threshold (ms)",
        warning_threshold=1000,   # 1 second = degraded
        critical_threshold=5000,  # 5 seconds = disabled
        recovery_threshold=500,   # Must drop to 500ms to recover
        min_sample_size=5,
        window_minutes=15,
        recovery_mode=RecoveryMode.AUTO,
    ),
    "tool_discovery_failures": ThresholdConfig(
        key="mcp_instance.tool_discovery_failures",
        description="Consecutive tool discovery failures",
        warning_threshold=2,   # 2 failures = degraded
        critical_threshold=4,  # 4 failures = disabled
        recovery_threshold=0,
        min_sample_size=1,
        window_minutes=60,
        recovery_mode=RecoveryMode.AUTO,
    ),
}


# =============================================================================
# UTILITY FUNCTIONS
# =============================================================================

def get_thresholds_for_scope(scope: DegradationScope) -> Dict[str, ThresholdConfig]:
    """Get all thresholds for a given scope."""
    return {
        DegradationScope.AGENT: AGENT_THRESHOLDS,
        DegradationScope.ECOSYSTEM: ECOSYSTEM_THRESHOLDS,
        DegradationScope.PLATFORM: PLATFORM_THRESHOLDS,
        DegradationScope.MCP_INSTANCE: MCP_INSTANCE_THRESHOLDS,
    }.get(scope, {})


def get_threshold(key: str) -> Optional[ThresholdConfig]:
    """Get a specific threshold by its full key (e.g., 'agent.error_rate')."""
    all_thresholds = {
        **{f"agent.{k}": v for k, v in AGENT_THRESHOLDS.items()},
        **{f"ecosystem.{k}": v for k, v in ECOSYSTEM_THRESHOLDS.items()},
        **{f"platform.{k}": v for k, v in PLATFORM_THRESHOLDS.items()},
        **{f"mcp_instance.{k}": v for k, v in MCP_INSTANCE_THRESHOLDS.items()},
    }
    # Also try without scope prefix
    for scope_thresholds in [AGENT_THRESHOLDS, ECOSYSTEM_THRESHOLDS, PLATFORM_THRESHOLDS, MCP_INSTANCE_THRESHOLDS]:
        if key in scope_thresholds:
            return scope_thresholds[key]
    return all_thresholds.get(key)


def get_all_thresholds() -> Dict[str, Dict[str, ThresholdConfig]]:
    """Return all thresholds organized by scope."""
    return {
        "agent": AGENT_THRESHOLDS,
        "ecosystem": ECOSYSTEM_THRESHOLDS,
        "platform": PLATFORM_THRESHOLDS,
        "mcp_instance": MCP_INSTANCE_THRESHOLDS,
    }


def evaluate_threshold(
    threshold: ThresholdConfig,
    value: float,
    sample_size: int
) -> Optional[DegradationStatus]:
    """
    Evaluate a metric value against a threshold.

    Returns:
        - DegradationStatus.DISABLED if critical threshold crossed
        - DegradationStatus.DEGRADED if warning threshold crossed
        - DegradationStatus.HEALTHY if value is acceptable
        - None if sample size is insufficient
    """
    if sample_size < threshold.min_sample_size:
        return None

    if threshold.inverted:
        # For inverted metrics (higher is better, like health scores)
        if value <= threshold.critical_threshold:
            return DegradationStatus.DISABLED
        elif value <= threshold.warning_threshold:
            return DegradationStatus.DEGRADED
    else:
        # For normal metrics (lower is better, like error rates)
        if value >= threshold.critical_threshold:
            return DegradationStatus.DISABLED
        elif value >= threshold.warning_threshold:
            return DegradationStatus.DEGRADED

    return DegradationStatus.HEALTHY


def check_recovery_eligible(
    threshold: ThresholdConfig,
    value: float,
    sample_size: int
) -> bool:
    """
    Check if a metric value indicates recovery is possible.

    Returns True if the value has improved enough to warrant recovery.
    """
    if sample_size < threshold.min_sample_size:
        return False

    recovery_threshold = threshold.recovery_threshold
    if recovery_threshold is None:
        return False

    if threshold.inverted:
        # For inverted metrics, value must be above recovery threshold
        return value >= recovery_threshold
    else:
        # For normal metrics, value must be below recovery threshold
        return value <= recovery_threshold
