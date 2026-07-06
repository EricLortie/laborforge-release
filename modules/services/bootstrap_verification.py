"""Bootstrap verification — post-seed sanity checks with cascade-aware degradation.

Background
----------
Every step in `PlatformBootstrapService._run_core_seeding` is wrapped in a
`try/except` that logs failures as "non-fatal" warnings. When a step
*partially* succeeds — runs, raises mid-way, gets swallowed — the platform
comes up looking healthy on the surface while critical state is missing.

Observed live in May 2026: `seed_all_agents_mcp_permissions_via_capabilities`
raised inside the bootstrap try/except, was logged as warning, and the
platform came up with only the admin agent having any MCP permission rows.
The other 62 of 63 agents could not call any MCP tool. Brave/Tavily/every
search and ontology and memory tool got zero use across a full reset cycle.

Approach
--------
Post-seed verifiers detect missing state at the table level (not by
re-running the seed) and write `DegradationState` rows at the *right
cascade scope* so:

  * The integrity check `degradation.active_states` surfaces them
    automatically — no new integrity check required.
  * The autonomous-recovery path (Admin Agent, ThresholdMonitorService,
    self-healing tasks) sees a queryable signal it can act on.
  * Operators see the actual missing state on `/status`, not a swallowed
    warning buried in container logs.

Cascade math reuses existing thresholds (DRY):

  * `agent.missing_tool_access` — per-agent flag (1=warn/critical).
  * `ecosystem.agent_degradation_rate` — >=25% warn, >=50% critical.
  * `platform.ecosystem_degradation_rate` — same shape, one level up.
  * Admin promotion via the existing
    `DegradationActionService._promote_admin_stopper_to_platform`
    helper — its threshold-key allowlist already includes
    `ecosystem.agent_degradation_rate`, so writing the admin-ecosystem
    row triggers the platform escalation for free.

All writes go through `_upsert_degradation_state` (the sync helper that
`reconcile_pause_only_ecosystem_degradations` already uses in bootstrap
step 4b) — never raw `db.add(DegradationState(...))`. That preserves
incident_id continuity, audit hooks, and recovery contracts.

Extension
---------
Add a `verify_<domain>` function. Each verifier:

  1. Detects missing state at the table level.
  2. Classifies severity by cascade (per-entity, ecosystem-rate,
     platform-rate, admin promotion).
  3. Writes `DegradationState` rows via the action service's sync helpers.
  4. Returns a structured dict for logging.

Wire it into `verify_all` so the bootstrap step calls one function.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import (
    Agent,
    AgentMCPPermission,
    DegradationState,
    Ecosystem,
    ExternalAgentAccess,
)
from modules.services.degradation_action_service import DegradationActionService
from modules.services.degradation_thresholds import (
    DegradationScope,
    DegradationStatus,
    get_threshold,
)
from modules.services.threshold_monitor_service import DegradationAction

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Verifier: agent MCP permissions coverage
# ---------------------------------------------------------------------------


def _agent_needs_perms(agent: Agent) -> bool:
    """Determine whether an agent SHOULD have MCP permissions after bootstrap.

    Filtering rules (positive = "expected to have perms"):

      * Must be enabled. Disabled agents are out of scope.
      * Must have at least one capability string in `Agent.capabilities`.
        Capability-based seeding matches agent capabilities against MCP
        instance `default_capability_tags`. An agent with no capabilities
        can't legitimately be granted anything by that path; flagging
        them would create false positives.
      * The admin agent is a special case — it gets a direct grant from
        `seed_admin_agent_mcp_permissions`, not the capability path. We
        still expect it to have perms.

    System-agent flag is NOT a filter here. Some seeded system agents
    (admin, curator, bot) explicitly need MCP perms; others
    (robopsychologist, ethicist) may legitimately have none. The
    capability check is the better filter — agents that don't need
    tools won't have capabilities to match.

    External-access exclusion is applied separately at call time —
    agents that have an active `ExternalAgentAccess` row use the
    ExternalAgentAccess MCP-allowlist contract (`allowed_mcp_servers`,
    `mode_config`), not `AgentMCPPermission`. Local-coding-agent is
    the canonical example: it's registered via
    `LocalCodingAgentRegistrationService` with `allowed_mcp_servers=["*"]`
    and has zero `AgentMCPPermission` rows by design.
    """
    if not bool(agent.enabled):
        return False
    caps = agent.capabilities if isinstance(agent.capabilities, list) else None
    if not caps:
        return False
    return True


def _agent_ids_managed_by_external_access(db: Session) -> set:
    """Return the set of agent ids whose MCP access is governed by
    ExternalAgentAccess rather than AgentMCPPermission.

    These agents must be skipped by the perm-coverage verifier — they
    legitimately have zero `AgentMCPPermission` rows because their MCP
    surface is gated by `ExternalAgentAccess.allowed_mcp_servers` and
    `ExternalAgentAccess.mode_config` instead. Flagging them as
    "missing tool access" creates noise on `/status` and triggers
    spurious DegradationState writes.
    """
    rows = db.query(ExternalAgentAccess.agent_id).all()
    return {row[0] for row in rows if row[0] is not None}


def verify_agent_mcp_permissions(db: Session) -> Dict[str, Any]:
    """Verify post-bootstrap that capability-eligible agents have MCP perms.

    Writes DegradationState rows at the cascade scope:

      * Per-agent: any eligible agent with zero permission rows.
      * Per-ecosystem: any ecosystem where the broken-agent rate
        crosses the warning threshold (25%, from
        `ecosystem.agent_degradation_rate`).
      * Per-platform: cross-ecosystem cascade via existing thresholds
        + automatic admin-ecosystem-to-platform promotion.

    Returns a structured result dict for the bootstrap logger.
    """
    action_service = DegradationActionService(db)

    # 1. Per-agent perm counts — single bulk query keyed by agent_id.
    agents = db.query(Agent).filter(Agent.enabled == True).all()  # noqa: E712
    if not agents:
        return {
            "verifier": "agent_mcp_permissions",
            "agents_checked": 0,
            "skipped": "no enabled agents",
        }

    # Agents managed by ExternalAgentAccess use a different MCP access
    # contract (allowed_mcp_servers / mode_config) and never write
    # AgentMCPPermission rows. Skipping them avoids false-positive
    # DegradationState writes for the local-coding-agent and any other
    # registered external runtime.
    external_managed_agent_ids = _agent_ids_managed_by_external_access(db)

    eligible_agents: List[Agent] = [
        a for a in agents
        if _agent_needs_perms(a) and a.id not in external_managed_agent_ids
    ]
    perm_counts: Dict[int, int] = {}
    for a in eligible_agents:
        perm_counts[a.id] = (
            db.query(AgentMCPPermission)
            .filter(AgentMCPPermission.agent_id == a.id)
            .filter(AgentMCPPermission.is_active == True)  # noqa: E712
            .count()
        )

    broken_agents: List[Agent] = [a for a in eligible_agents if perm_counts.get(a.id, 0) == 0]

    # 2. Per-agent DegradationState writes.
    agent_threshold = get_threshold("agent.missing_tool_access")
    for a in broken_agents:
        action_service._upsert_degradation_state(
            scope=DegradationScope.AGENT,
            entity_id=a.id,
            status=DegradationStatus.DEGRADED,
            reason=(
                f"Agent '{a.slug}' has zero MCP permission rows after bootstrap. "
                "Capability-based seeding likely failed silently in the "
                "bootstrap step 4 try/except; re-run "
                "modules.seed_complete_database.seed_all_agents_mcp_permissions_via_capabilities."
            ),
            triggered_by="bootstrap_verification",
            threshold=agent_threshold,
            actual_value=0.0,
            trigger_metrics={
                "bootstrap_verification": True,
                "verifier": "agent_mcp_permissions",
                "perm_rows_count": 0,
                "agent_slug": a.slug,
                "ecosystem_id": a.ecosystem_id,
            },
        )

    # 3. Per-ecosystem rate analysis. Uses the existing
    # ecosystem.agent_degradation_rate threshold (warn=25%, critical=50%).
    eligible_by_eco: Dict[int, List[Agent]] = {}
    for a in eligible_agents:
        eco_id = a.ecosystem_id if a.ecosystem_id is not None else ADMIN_ECOSYSTEM_ID
        eligible_by_eco.setdefault(eco_id, []).append(a)
    broken_by_eco: Dict[int, List[Agent]] = {}
    for a in broken_agents:
        eco_id = a.ecosystem_id if a.ecosystem_id is not None else ADMIN_ECOSYSTEM_ID
        broken_by_eco.setdefault(eco_id, []).append(a)

    eco_threshold = get_threshold("ecosystem.agent_degradation_rate")
    ecosystems_flagged: List[int] = []
    admin_eco_flagged = False

    for eco_id, eligible in eligible_by_eco.items():
        broken = broken_by_eco.get(eco_id, [])
        if not eligible:
            continue
        rate_pct = (len(broken) / len(eligible)) * 100.0
        if rate_pct < (eco_threshold.warning_threshold if eco_threshold else 25.0):
            continue
        ecosystems_flagged.append(eco_id)
        eco = db.query(Ecosystem).get(eco_id)
        if eco is None:
            continue
        if eco_id == ADMIN_ECOSYSTEM_ID:
            admin_eco_flagged = True
        reason = (
            f"{len(broken)}/{len(eligible)} agents ({rate_pct:.0f}%) in ecosystem "
            f"'{eco.slug}' have zero MCP permissions after bootstrap. Tool surface is "
            f"largely unavailable; autonomous work blocked."
        )
        evidence = {
            "bootstrap_verification": True,
            "verifier": "agent_mcp_permissions",
            "broken_agent_count": len(broken),
            "total_eligible_agents": len(eligible),
            "broken_rate_pct": rate_pct,
            "broken_agent_slugs": [a.slug for a in broken][:25],
        }
        action_service._upsert_degradation_state(
            scope=DegradationScope.ECOSYSTEM,
            entity_id=eco_id,
            status=DegradationStatus.DEGRADED,
            reason=reason,
            triggered_by="bootstrap_verification",
            threshold=eco_threshold,
            actual_value=rate_pct,
            trigger_metrics=evidence,
        )

        # Admin promotion: reuse the existing helper. It pattern-matches
        # on (scope=ECOSYSTEM, entity_id=1, threshold.key in
        # _ADMIN_PLATFORM_STOPPER_THRESHOLD_KEYS). ecosystem.agent_degradation_rate
        # is in that set, so the admin-ecosystem row we just wrote
        # promotes to platform automatically.
        if eco_id == ADMIN_ECOSYSTEM_ID:
            action_service._promote_admin_stopper_to_platform(
                DegradationAction(
                    scope=DegradationScope.ECOSYSTEM,
                    entity_id=ADMIN_ECOSYSTEM_ID,
                    entity_name=eco.slug,
                    action="degrade",
                    threshold=eco_threshold,
                    actual_value=rate_pct,
                    reason=reason,
                    evidence=evidence,
                )
            )

    # 4. Cross-ecosystem cascade — only emit a separate platform row if the
    # admin promotion didn't already write one. The admin path is the
    # primary mechanism; this is a backup for the (rarer) case where
    # multiple tenant ecosystems are broken but admin is fine.
    platform_threshold = get_threshold("platform.ecosystem_degradation_rate")
    platform_written = False
    if (
        platform_threshold
        and not admin_eco_flagged
        and len(eligible_by_eco) > 0
    ):
        platform_rate_pct = (len(ecosystems_flagged) / len(eligible_by_eco)) * 100.0
        if platform_rate_pct >= platform_threshold.warning_threshold:
            existing_platform = action_service._get_degradation_state(
                DegradationScope.PLATFORM, None
            )
            if (
                not existing_platform
                or existing_platform.status == DegradationStatus.HEALTHY.value
            ):
                action_service._upsert_degradation_state(
                    scope=DegradationScope.PLATFORM,
                    entity_id=None,
                    status=DegradationStatus.DEGRADED,
                    reason=(
                        f"{len(ecosystems_flagged)}/{len(eligible_by_eco)} ecosystems "
                        f"({platform_rate_pct:.0f}%) have agent-permission gaps after "
                        f"bootstrap. Tenant-side autonomous work is blocked across the platform."
                    ),
                    triggered_by="bootstrap_verification",
                    threshold=platform_threshold,
                    actual_value=platform_rate_pct,
                    trigger_metrics={
                        "bootstrap_verification": True,
                        "verifier": "agent_mcp_permissions",
                        "ecosystems_flagged": ecosystems_flagged,
                        "total_ecosystems": len(eligible_by_eco),
                        "rate_pct": platform_rate_pct,
                    },
                )
                platform_written = True

    return {
        "verifier": "agent_mcp_permissions",
        "agents_checked": len(eligible_agents),
        "agents_with_zero_perms": len(broken_agents),
        "ecosystems_flagged": len(ecosystems_flagged),
        "admin_eco_flagged": admin_eco_flagged,
        "platform_promoted_via_admin": admin_eco_flagged,  # via _promote_admin_stopper_to_platform
        "platform_written_directly": platform_written,
        "external_access_managed_agents_skipped": len(external_managed_agent_ids),
        "broken_by_ecosystem": {
            eid: [a.slug for a in agents][:25]
            for eid, agents in broken_by_eco.items()
        },
    }


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------


def verify_all(db: Session) -> Dict[str, Any]:
    """Run all bootstrap verifiers.

    Each verifier owns its own writes. This dispatcher returns a
    combined result dict for the bootstrap logger; failures in one
    verifier do not block the others (each is wrapped to log and
    continue — bootstrap is best-effort but the verifier writes are
    what matters; downstream recovery picks up from DegradationState).
    """
    results: Dict[str, Any] = {}
    verifiers = (
        ("agent_mcp_permissions", verify_agent_mcp_permissions),
    )
    for name, fn in verifiers:
        try:
            results[name] = fn(db)
        except Exception as exc:  # pragma: no cover — never block bootstrap
            logger.exception(
                "Bootstrap verifier '%s' raised; continuing with remaining verifiers",
                name,
            )
            results[name] = {"error": str(exc), "verifier": name}
    return results
