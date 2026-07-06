"""Public impact classification for platform integrity checks.

Integrity check status is intentionally strict for CI, reset gates, and admin
review. Public status needs one more layer: whether a failing check means the
runtime is down, a tenant is degraded, or an operator/auditor needs to follow
up without treating the whole platform as unavailable.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


CHECK_CLASSIFICATIONS: Dict[str, Dict[str, str]] = {
    # Platform availability and core infrastructure.
    "db.health": {
        "scope_kind": "platform",
        "impact": "availability",
        "status_effect": "unhealthy",
        "recovery_mode": "implementation_required",
    },
    "llm.provider_reachable": {
        "scope_kind": "platform",
        "impact": "availability",
        "status_effect": "unhealthy",
        "recovery_mode": "autonomous",
    },
    "mcp.instances.present": {
        "scope_kind": "platform",
        "impact": "availability",
        "status_effect": "unhealthy",
        "recovery_mode": "implementation_required",
    },
    "mcp.tools.discovered_nonempty": {
        "scope_kind": "platform",
        "impact": "availability",
        "status_effect": "degraded",
        "recovery_mode": "autonomous",
    },
    # Sub-bucket of the historical mcp.tools.discovered_nonempty check —
    # discovery has never produced a last_tool_sync timestamp on the
    # instance. Distinct failure mode from "discovery hard-failed" or
    # "server returned 0 tools".
    "mcp.discovery.never_ran": {
        "scope_kind": "platform",
        "impact": "availability",
        "status_effect": "degraded",
        "recovery_mode": "autonomous",
    },
    # Sub-bucket — instance.status='error'. Promoted from the prior WARN
    # under mcp.instances.status to its own FAIL signal so operators see
    # discovery hard-failures on the /status badge.
    "mcp.discovery.failed": {
        "scope_kind": "platform",
        "impact": "availability",
        "status_effect": "degraded",
        "recovery_mode": "autonomous",
    },
    "mcp.instances.status": {
        "scope_kind": "platform",
        "impact": "degradation",
        "status_effect": "degraded",
        "recovery_mode": "autonomous",
    },
    "provider.circuit_breakers": {
        "scope_kind": "provider",
        "impact": "degradation",
        "status_effect": "degraded",
        "recovery_mode": "autonomous",
    },
    "provider.health_status": {
        "scope_kind": "provider",
        "impact": "degradation",
        "status_effect": "degraded",
        "recovery_mode": "autonomous",
    },
    # Deterministic launch, seed, and agents-as-code readiness.
    "launch.contract_drift": {
        "scope_kind": "seed_contract",
        "impact": "readiness",
        "status_effect": "attention",
        "recovery_mode": "implementation_required",
    },
    "launch.proof_matrix": {
        "scope_kind": "seed_contract",
        "impact": "readiness",
        "status_effect": "attention",
        "recovery_mode": "evidence_required",
    },
    "seed.agent_onboarding": {
        "scope_kind": "seed_contract",
        "impact": "readiness",
        "status_effect": "attention",
        "recovery_mode": "evidence_required",
    },
    # Sub-buckets of the seed.agent_onboarding rollup. Operators reading
    # /status can pivot on the specific failure mode (each has a distinct
    # remediation path); legacy tooling reading seed.agent_onboarding
    # continues to see the rolled-up status.
    "seed.agent_onboarding.synthetic": {
        "scope_kind": "seed_contract",
        "impact": "readiness",
        "status_effect": "attention",
        "recovery_mode": "implementation_required",
    },
    "seed.agent_onboarding.missing_conversation": {
        "scope_kind": "seed_contract",
        "impact": "readiness",
        "status_effect": "attention",
        "recovery_mode": "autonomous",
    },
    "seed.agent_onboarding.empty_conversation": {
        "scope_kind": "seed_contract",
        "impact": "readiness",
        "status_effect": "attention",
        "recovery_mode": "autonomous",
    },
    "seed.agent_onboarding.stalled": {
        "scope_kind": "seed_contract",
        "impact": "readiness",
        "status_effect": "attention",
        "recovery_mode": "autonomous",
    },
    "jobs.social_launch_readiness": {
        "scope_kind": "seed_contract",
        "impact": "readiness",
        "status_effect": "attention",
        "recovery_mode": "evidence_required",
    },
    "jobs.critical_activity_readiness": {
        "scope_kind": "seed_contract",
        "impact": "readiness",
        "status_effect": "attention",
        "recovery_mode": "evidence_required",
    },
    # Cost and audit quality. These can block launch policy but should not imply
    # the live stack is unavailable.
    "cost.attribution_quality": {
        "scope_kind": "historical",
        "impact": "cost_governance",
        "status_effect": "attention",
        "recovery_mode": "wait_for_window",
    },
    "cost.coverage": {
        "scope_kind": "historical",
        "impact": "cost_governance",
        "status_effect": "attention",
        "recovery_mode": "wait_for_window",
    },
    "cost.provider_attempt_coverage": {
        "scope_kind": "historical",
        "impact": "cost_governance",
        "status_effect": "attention",
        "recovery_mode": "wait_for_window",
    },
    "cost.context_reservoirs": {
        "scope_kind": "platform",
        "impact": "cost_governance",
        "status_effect": "attention",
        "recovery_mode": "implementation_required",
    },
    # Active degradation state is handled primarily by DegradationState, but the
    # integrity check should keep the same semantics when it appears in reports.
    "degradation.active_states": {
        "scope_kind": "platform",
        "impact": "degradation",
        "status_effect": "degraded",
        "recovery_mode": "manual_recovery",
    },
    "tasks.deferred_hygiene": {
        "scope_kind": "historical",
        "impact": "task_hygiene",
        "status_effect": "attention",
        "recovery_mode": "autonomous",
    },
}


PREFIX_CLASSIFICATIONS: Dict[str, Dict[str, str]] = {
    "jobs.": {
        "scope_kind": "ecosystem",
        "impact": "readiness",
        "status_effect": "attention",
        "recovery_mode": "implementation_required",
    },
    "tasks.": {
        "scope_kind": "ecosystem",
        "impact": "degradation",
        "status_effect": "degraded",
        "recovery_mode": "autonomous",
    },
    "autonomy.": {
        "scope_kind": "ecosystem",
        "impact": "readiness",
        "status_effect": "attention",
        "recovery_mode": "evidence_required",
    },
    "social.": {
        "scope_kind": "ecosystem",
        "impact": "readiness",
        "status_effect": "attention",
        "recovery_mode": "evidence_required",
    },
    "conversation.": {
        "scope_kind": "ecosystem",
        "impact": "audit",
        "status_effect": "attention",
        "recovery_mode": "implementation_required",
    },
    "ontology.": {
        "scope_kind": "ecosystem",
        "impact": "audit",
        "status_effect": "attention",
        "recovery_mode": "evidence_required",
    },
    "simulation_": {
        "scope_kind": "platform",
        "impact": "audit",
        "status_effect": "attention",
        "recovery_mode": "implementation_required",
    },
}


DEFAULT_CLASSIFICATION = {
    "scope_kind": "platform",
    "impact": "audit",
    "status_effect": "attention",
    "recovery_mode": "implementation_required",
}


def classify_integrity_check(
    *,
    check_key: Optional[str],
    status: Optional[str],
    scope: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Classify a check's public operational impact."""

    normalized_status = str(status or "unknown").lower()
    if normalized_status == "pass":
        return {
            "scope_kind": (scope or "platform"),
            "impact": "none",
            "status_effect": "none",
            "recovery_mode": "none",
        }

    key = str(check_key or "unknown")
    base = dict(CHECK_CLASSIFICATIONS.get(key) or {})
    if not base:
        for prefix, prefix_base in PREFIX_CLASSIFICATIONS.items():
            if key.startswith(prefix):
                base = dict(prefix_base)
                break
    if not base:
        base = dict(DEFAULT_CLASSIFICATION)

    metadata = metadata if isinstance(metadata, dict) else {}
    details = details if isinstance(details, dict) else {}
    if metadata.get("seed_blocking") and base.get("impact") == "audit":
        base.update(
            {
                "scope_kind": "seed_contract",
                "impact": "readiness",
                "status_effect": "attention",
                "recovery_mode": "evidence_required",
            }
        )

    if key == "provider.circuit_breakers":
        circuits = details.get("open_circuits") if isinstance(details, dict) else []
        if isinstance(circuits, list) and circuits:
            has_global_or_admin = any(
                not isinstance(circuit, dict)
                or circuit.get("ecosystem_id") in (None, 1)
                for circuit in circuits
            )
            if not has_global_or_admin:
                base["scope_kind"] = "ecosystem"
                base["status_effect"] = "attention"

    if normalized_status in {"warn", "error"} and base.get("status_effect") == "unhealthy":
        base["status_effect"] = "degraded"

    return base

