"""
Shared MCP fleet health metrics for platform degradation, public status, and deploy gates.

Canonical definition of MCP instance health used by ThresholdMonitorService,
public /health, and post-deploy verification.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List, Optional, Set, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.models import DegradationState, MCPDiscoveredTool, MCPServerInstance
from modules.services.degradation_thresholds import DegradationStatus

# Match dashboard snapshot healthy set (dashboard_snapshot_service.py).
HEALTHY_INSTANCE_STATUSES: frozenset[str] = frozenset(
    {"active", "running", "healthy", "external"}
)

# Instance row statuses that indicate the server is not serving tools.
UNHEALTHY_INSTANCE_STATUSES: frozenset[str] = frozenset(
    {"error", "stopped", "degraded", "disabled"}
)

MIN_FLEET_SAMPLE_SIZE = 5

# Public status surfaces has_issues when this share of the fleet is unhealthy.
PUBLIC_FLEET_ISSUES_RATE_THRESHOLD = 25.0


@dataclass
class MCPFleetHealthSnapshot:
    enabled_instances: int = 0
    healthy_instances: int = 0
    unhealthy_instances: int = 0
    unhealthy_rate: float = 0.0
    tools_discovered: int = 0
    mcp_tools_absent: float = 0.0
    evaluation_suppressed: bool = False
    suppression_reason: Optional[str] = None
    degraded_mcp_instance_ids: List[int] = field(default_factory=list)

    @property
    def fleet_status(self) -> str:
        """Compact status for public /health services.mcp."""
        if self.evaluation_suppressed:
            return "ok"
        if self.enabled_instances == 0:
            return "unknown"
        if self.mcp_tools_absent >= 1.0:
            return "critical"
        if self.unhealthy_rate >= 50.0:
            return "critical"
        if self.unhealthy_rate >= PUBLIC_FLEET_ISSUES_RATE_THRESHOLD:
            return "degraded"
        return "ok"

    @property
    def passes_deploy_gate(self) -> bool:
        if self.evaluation_suppressed:
            return True
        if self.enabled_instances < MIN_FLEET_SAMPLE_SIZE:
            return True
        if self.mcp_tools_absent >= 1.0:
            return False
        if self.unhealthy_rate >= 50.0:
            return False
        return True

    def deploy_gate_failure_reason(self) -> Optional[str]:
        if self.passes_deploy_gate:
            return None
        if self.mcp_tools_absent >= 1.0:
            return (
                f"MCP tools absent: 0 tools discovered with "
                f"{self.enabled_instances} enabled instances"
            )
        if self.unhealthy_rate >= 50.0:
            return (
                f"MCP fleet unhealthy rate {self.unhealthy_rate:.1f}% "
                f"({self.unhealthy_instances}/{self.enabled_instances} instances)"
            )
        return "MCP fleet deploy gate failed"


def is_fleet_evaluation_suppressed() -> Tuple[bool, Optional[str]]:
    if os.environ.get("MCP_FLEET_EVAL_SUPPRESSED", "").strip().lower() in (
        "1",
        "true",
        "yes",
    ):
        return True, "MCP_FLEET_EVAL_SUPPRESSED"

    try:
        from modules.seeding_gate import is_in_warmup_period, is_seeding_in_progress

        if is_seeding_in_progress():
            return True, "seeding_in_progress"
        if is_in_warmup_period():
            return True, "warmup_period"
    except Exception:
        pass

    return False, None


def _active_mcp_degradation_ids(db: Session) -> Set[int]:
    rows = (
        db.query(DegradationState.entity_id)
        .filter(
            DegradationState.scope == "mcp_instance",
            DegradationState.status.in_(
                (
                    DegradationStatus.DEGRADED.value,
                    DegradationStatus.DISABLED.value,
                )
            ),
            DegradationState.recovered_at.is_(None),
            DegradationState.entity_id.isnot(None),
        )
        .all()
    )
    return {int(row[0]) for row in rows if row[0] is not None}


def _is_instance_unhealthy(
    instance: MCPServerInstance,
    degraded_ids: Set[int],
) -> bool:
    if instance.id in degraded_ids:
        return True
    status = (instance.status or "").strip().lower()
    if status in UNHEALTHY_INSTANCE_STATUSES:
        return True
    if status and status not in HEALTHY_INSTANCE_STATUSES:
        return True
    return False


def count_tools_discovered(db: Session) -> int:
    return int(
        db.query(func.count(func.distinct(MCPDiscoveredTool.tool_name))).scalar() or 0
    )


def collect_mcp_fleet_health(db: Session) -> MCPFleetHealthSnapshot:
    """Collect fleet-wide MCP health for threshold monitor and status surfaces."""
    suppressed, reason = is_fleet_evaluation_suppressed()
    snapshot = MCPFleetHealthSnapshot(
        evaluation_suppressed=suppressed,
        suppression_reason=reason,
    )

    enabled = (
        db.query(MCPServerInstance)
        .filter(MCPServerInstance.is_active == True)  # noqa: E712
        .all()
    )
    snapshot.enabled_instances = len(enabled)
    snapshot.tools_discovered = count_tools_discovered(db)

    if suppressed:
        return snapshot

    if snapshot.enabled_instances == 0:
        return snapshot

    degraded_ids = _active_mcp_degradation_ids(db)
    unhealthy_ids: List[int] = []

    for instance in enabled:
        if _is_instance_unhealthy(instance, degraded_ids):
            snapshot.unhealthy_instances += 1
            unhealthy_ids.append(instance.id)
        else:
            snapshot.healthy_instances += 1

    snapshot.degraded_mcp_instance_ids = unhealthy_ids[:50]

    if snapshot.enabled_instances > 0:
        snapshot.unhealthy_rate = (
            snapshot.unhealthy_instances / snapshot.enabled_instances
        ) * 100.0

    if (
        snapshot.tools_discovered == 0
        and snapshot.enabled_instances >= MIN_FLEET_SAMPLE_SIZE
    ):
        snapshot.mcp_tools_absent = 1.0
    else:
        snapshot.mcp_tools_absent = 0.0

    return snapshot


def apply_fleet_metrics_to_snapshot(
    metrics: dict,
    sample_sizes: dict,
    fleet: MCPFleetHealthSnapshot,
) -> None:
    """Write fleet metrics into a ThresholdMonitor MetricsSnapshot dict."""
    if fleet.evaluation_suppressed:
        return

    if fleet.enabled_instances >= MIN_FLEET_SAMPLE_SIZE:
        metrics["mcp_fleet_unhealthy_rate"] = fleet.unhealthy_rate
        sample_sizes["mcp_fleet_unhealthy_rate"] = fleet.enabled_instances

        metrics["mcp_tools_absent"] = fleet.mcp_tools_absent
        sample_sizes["mcp_tools_absent"] = fleet.enabled_instances
