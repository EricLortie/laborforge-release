"""
External MCP readiness probe service.

Runs a real external-agent tool execution path check and returns structured
diagnostic payloads suitable for persistence in DiagnosticHistory.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
import time

from sqlalchemy.orm import Session

from modules.models import Agent, ExternalAgentAccess
from modules.providers.external_agents.tool_gateway import ExternalToolGateway
from modules.services.entity_management.base import run_async_safe


PREFERRED_READINESS_TOOLS: Sequence[Tuple[str, Dict[str, Any]]] = (
    ("mcp_get_registry_stats", {}),
    ("mcp_list_ecosystem_servers", {}),
    ("list_ecosystem_agents", {}),
)


@dataclass
class ExternalMCPProbeOutcome:
    status: str
    summary: Dict[str, Any]
    checks: List[Dict[str, Any]]
    metrics: Dict[str, Any]


def _status_rank(status: str) -> int:
    normalized = (status or "").lower()
    if normalized == "pass":
        return 0
    if normalized == "warn":
        return 1
    if normalized == "fail":
        return 2
    return 3


def _select_candidate_tool(available_tools: Sequence[Dict[str, Any]]) -> Optional[Tuple[str, Dict[str, Any]]]:
    names = {str(tool.get("name") or "") for tool in available_tools}
    for tool_name, params in PREFERRED_READINESS_TOOLS:
        if tool_name in names:
            return tool_name, dict(params)
    return None


def run_external_mcp_readiness_probe(
    db: Session,
    *,
    max_candidates: int = 12,
) -> ExternalMCPProbeOutcome:
    """
    Execute a platform-native external MCP readiness probe.

    Probe strategy:
    1. Find enabled external access records in MCP-capable interaction modes.
    2. Enumerate available tools through ExternalToolGateway.
    3. Execute one read-only MCP management/collaboration tool.
    4. Return structured check + metrics payload.
    """
    started = time.monotonic()
    gateway = ExternalToolGateway(db)

    checks: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {
        "candidates_examined": 0,
        "mcp_mode_candidates": 0,
        "candidates_with_tools": 0,
        "probe_attempts": 0,
        "successful_attempts": 0,
        "tested_agent_ids": [],
        "tested_tools": [],
    }

    now_iso = datetime.now(timezone.utc).isoformat()

    candidates = (
        db.query(ExternalAgentAccess)
        .join(Agent, Agent.id == ExternalAgentAccess.agent_id)
        .filter(
            ExternalAgentAccess.enabled == True,  # noqa: E712
            Agent.enabled == True,  # noqa: E712
        )
        .order_by(ExternalAgentAccess.total_requests.desc(), ExternalAgentAccess.id.asc())
        .limit(max_candidates)
        .all()
    )
    metrics["candidates_examined"] = len(candidates)

    if not candidates:
        checks.append(
            {
                "check_key": "external_mcp.probe",
                "status": "fail",
                "message": "No enabled external agent access records found",
                "details": {"timestamp": now_iso},
                "recommendations": [
                    "Provision and enable at least one ExternalAgentAccess record in mcp_direct or hybrid mode",
                    "Verify external agent registration/bootstrapping has completed",
                ],
            }
        )
        return ExternalMCPProbeOutcome(
            status="unhealthy",
            summary={"ready": False, "reason": "no_external_access_candidates"},
            checks=checks,
            metrics={**metrics, "duration_ms": int((time.monotonic() - started) * 1000)},
        )

    probe_error_samples: List[Dict[str, Any]] = []
    successful_probe: Optional[Dict[str, Any]] = None

    for access in candidates:
        mode = (access.interaction_mode or "").strip().lower()
        if mode not in {"mcp_direct", "hybrid"}:
            continue

        metrics["mcp_mode_candidates"] += 1
        tools = gateway.get_available_tools(access)
        if not tools:
            continue

        metrics["candidates_with_tools"] += 1
        chosen = _select_candidate_tool(tools)
        if not chosen:
            continue

        tool_name, tool_params = chosen
        metrics["probe_attempts"] += 1
        metrics["tested_agent_ids"].append(access.agent_id)
        metrics["tested_tools"].append(tool_name)

        result = run_async_safe(
            gateway.execute_tool(
                access=access,
                tool_name=tool_name,
                params=tool_params,
                context={"reason": "scheduled_external_mcp_readiness_probe"},
            )
        )

        if isinstance(result, dict) and result.get("success"):
            metrics["successful_attempts"] += 1
            successful_probe = {
                "agent_id": access.agent_id,
                "agent_slug": access.agent.slug if access.agent else None,
                "interaction_mode": access.interaction_mode,
                "tool_name": tool_name,
                "execution_time_ms": result.get("execution_time_ms"),
            }
            break

        probe_error_samples.append(
            {
                "agent_id": access.agent_id,
                "agent_slug": access.agent.slug if access.agent else None,
                "tool_name": tool_name,
                "result": result if isinstance(result, dict) else {"raw_result": str(result)},
            }
        )

    if successful_probe:
        checks.append(
            {
                "check_key": "external_mcp.probe",
                "status": "pass",
                "message": "External MCP readiness probe succeeded via real tool execution",
                "details": {"timestamp": now_iso, "probe": successful_probe},
                "recommendations": [],
            }
        )
        summary = {
            "ready": True,
            "reason": "probe_succeeded",
            "probe": successful_probe,
        }
        status = "healthy"
    else:
        checks.append(
            {
                "check_key": "external_mcp.probe",
                "status": "fail",
                "message": "External MCP readiness probe could not complete a successful tool execution",
                "details": {
                    "timestamp": now_iso,
                    "error_samples": probe_error_samples[:5],
                },
                "recommendations": [
                    "Verify external agent access records expose mcp_direct/hybrid mode and MCP_TOOLS capability",
                    "Check allowed_mcp_servers and MCP instance health for the external-access agents",
                    "Inspect ExternalAgentAuditLog and MCPToolCallLog for failing tool executions",
                ],
            }
        )
        summary = {
            "ready": False,
            "reason": "probe_failed",
            "error_samples": probe_error_samples[:3],
        }
        status = "degraded"

    metrics["duration_ms"] = int((time.monotonic() - started) * 1000)
    checks.sort(key=lambda item: _status_rank(str(item.get("status"))))
    return ExternalMCPProbeOutcome(
        status=status,
        summary=summary,
        checks=checks,
        metrics=metrics,
    )
