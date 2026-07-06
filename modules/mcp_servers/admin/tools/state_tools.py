"""
Platform State Tools Mixin

Provides unified platform state diagnostics that tie together:
- Degradation states (ecosystems, agents, MCP instances)
- Provider circuit breakers
- Agent/ecosystem enable status
- Recovery eligibility

This enables the admin agent to answer "What is the platform state?" in one call,
with full context on WHY things are in their current state.
"""

import logging
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timezone, timedelta

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class StateToolsMixin:
    """
    Mixin providing unified platform state diagnostics.

    Tools:
        - get_platform_state: Unified view of platform health with all issues
        - search_entity_states: Filter entities by status, scope, reason, etc.
    """

    # Recovery hysteresis period (must match threshold_monitor_service.py)
    RECOVERY_HYSTERESIS_MINUTES = 5

    @mcp_tool()
    async def get_platform_state(
        self,
        ecosystem_id: Optional[int] = None,
        include_healthy: bool = False,
        include_details: bool = True,
    ) -> Dict[str, Any]:
        """
        Get unified platform health state with all issues and their root causes.

        This is THE tool for understanding "what is the platform state?" - it
        ties together degradation states, provider health, and recovery eligibility
        into a single actionable view.

        Args:
            ecosystem_id: Filter to specific ecosystem (None = all ecosystems)
            include_healthy: Include healthy/active entities (default: only problems)
            include_details: Include detailed root cause analysis (default: True)

        Returns:
            Complete platform state including:
            - Overall health status and score
            - Summary counts by entity type
            - List of all issues with WHY they're broken
            - Provider circuit breaker status
            - Actionable recommendations
        """
        try:
            from modules.database import SessionLocal
            from modules.models import (
                Ecosystem, Agent, DegradationState, DegradationEvent,
                MCPServerInstance, ProviderCircuitBreaker,
            )
            from modules.services.degradation_thresholds import (
                DegradationScope, DegradationStatus, RecoveryMode,
            )
            from modules.services.provider_health_service import (
                ProviderHealthService, CircuitState,
            )

            db = SessionLocal()
            try:
                result = {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "overall_health": "healthy",
                    "health_score": 100,
                    "summary": {
                        "ecosystems": {"active": 0, "disabled": 0, "degraded": 0},
                        "agents": {"enabled": 0, "disabled": 0},
                        "mcp_instances": {"healthy": 0, "disabled": 0},
                        "providers": {"healthy": 0, "circuit_open": 0, "half_open": 0},
                    },
                    "issues": [],
                    "provider_health": {},
                    "recommendations": [],
                }

                # === Get Ecosystem States ===
                eco_query = db.query(Ecosystem)
                if ecosystem_id:
                    eco_query = eco_query.filter(Ecosystem.id == ecosystem_id)
                ecosystems = eco_query.all()

                for eco in ecosystems:
                    if eco.is_active:
                        result["summary"]["ecosystems"]["active"] += 1
                    else:
                        result["summary"]["ecosystems"]["disabled"] += 1

                    # Get degradation state if exists
                    deg_state = db.query(DegradationState).filter(
                        DegradationState.scope == DegradationScope.ECOSYSTEM.value,
                        DegradationState.entity_id == eco.id,
                    ).first()

                    if deg_state and deg_state.status == DegradationStatus.DEGRADED.value:
                        result["summary"]["ecosystems"]["degraded"] += 1

                    # Check for degradation events even if ecosystem is active
                    # (important for understanding history)
                    has_degradation_history = db.query(DegradationEvent).filter(
                        DegradationEvent.scope == "ecosystem",
                        DegradationEvent.entity_id == eco.id,
                    ).first() is not None

                    # Add to issues if:
                    # - Not active, OR
                    # - Has degradation state that's not healthy, OR
                    # - Has degradation history (even if currently active)
                    has_issue = (
                        not eco.is_active or
                        (deg_state and deg_state.status != DegradationStatus.HEALTHY.value) or
                        has_degradation_history
                    )

                    if has_issue:
                        if include_details or not include_healthy:
                            issue = await self._build_ecosystem_issue(
                                db, eco, deg_state, include_details
                            )
                            # Mark as recovered if currently active but has history
                            if eco.is_active and has_degradation_history and (not deg_state or deg_state.status == DegradationStatus.HEALTHY.value):
                                issue["status"] = "recovered"
                                issue["note"] = "Was disabled, now recovered"
                            result["issues"].append(issue)
                    elif include_healthy:
                        result["issues"].append({
                            "scope": "ecosystem",
                            "entity_id": eco.id,
                            "entity_name": eco.name,
                            "status": "active",
                            "disabled_by": None,
                        })

                # === Get Agent States ===
                agent_query = db.query(Agent).filter(Agent.is_platform_agent == False)
                if ecosystem_id:
                    agent_query = agent_query.filter(Agent.ecosystem_id == ecosystem_id)
                agents = agent_query.all()

                for agent in agents:
                    if agent.enabled:
                        result["summary"]["agents"]["enabled"] += 1
                    else:
                        result["summary"]["agents"]["disabled"] += 1

                        # Get agent degradation state
                        agent_deg = db.query(DegradationState).filter(
                            DegradationState.scope == DegradationScope.AGENT.value,
                            DegradationState.entity_id == agent.id,
                        ).first()

                        if include_details:
                            issue = self._build_agent_issue(db, agent, agent_deg)
                            result["issues"].append(issue)

                # === Get MCP Instance States ===
                mcp_query = db.query(MCPServerInstance)
                if ecosystem_id:
                    mcp_query = mcp_query.filter(MCPServerInstance.ecosystem_id == ecosystem_id)
                mcp_instances = mcp_query.all()

                for mcp in mcp_instances:
                    # Check if MCP instance has degradation state
                    mcp_deg = db.query(DegradationState).filter(
                        DegradationState.scope == "mcp_instance",
                        DegradationState.entity_id == mcp.id,
                    ).first()

                    if mcp_deg and mcp_deg.status == DegradationStatus.DISABLED.value:
                        result["summary"]["mcp_instances"]["disabled"] += 1
                        if include_details:
                            result["issues"].append({
                                "scope": "mcp_instance",
                                "entity_id": mcp.id,
                                "entity_name": mcp.instance_name,
                                "status": "disabled",
                                "reason": mcp_deg.reason,
                                "disabled_by": mcp_deg.triggered_by or "degradation",
                                "recovery_mode": mcp_deg.recovery_mode,
                            })
                    else:
                        result["summary"]["mcp_instances"]["healthy"] += 1

                # === Get Provider Health ===
                provider_service = ProviderHealthService(db)
                circuits = db.query(ProviderCircuitBreaker).all()

                seen_providers = set()
                for circuit in circuits:
                    if circuit.provider not in seen_providers:
                        seen_providers.add(circuit.provider)

                        if circuit.state == "open":
                            result["summary"]["providers"]["circuit_open"] += 1
                            result["provider_health"][circuit.provider] = {
                                "state": "open",
                                "health_score": 0.0,
                                "last_error": circuit.last_error_type,
                                "opened_at": circuit.opened_at.isoformat() if circuit.opened_at else None,
                            }
                        elif circuit.state == "half_open":
                            result["summary"]["providers"]["half_open"] += 1
                            result["provider_health"][circuit.provider] = {
                                "state": "half_open",
                                "health_score": 0.5,
                            }
                        else:
                            result["summary"]["providers"]["healthy"] += 1
                            try:
                                health = provider_service.get_health_score(circuit.provider)
                                result["provider_health"][circuit.provider] = {
                                    "state": "closed",
                                    "health_score": health.score,
                                }
                            except Exception:
                                result["provider_health"][circuit.provider] = {
                                    "state": "closed",
                                    "health_score": 1.0,
                                }

                # === Calculate Overall Health ===
                total_issues = (
                    result["summary"]["ecosystems"]["disabled"] +
                    result["summary"]["ecosystems"]["degraded"] +
                    result["summary"]["mcp_instances"]["disabled"] +
                    result["summary"]["providers"]["circuit_open"]
                )

                if total_issues == 0:
                    result["overall_health"] = "healthy"
                    result["health_score"] = 100
                elif result["summary"]["providers"]["circuit_open"] > 0:
                    result["overall_health"] = "critical"
                    result["health_score"] = max(0, 100 - (total_issues * 10))
                elif result["summary"]["ecosystems"]["disabled"] > 2:
                    result["overall_health"] = "critical"
                    result["health_score"] = max(0, 100 - (total_issues * 8))
                else:
                    result["overall_health"] = "degraded"
                    result["health_score"] = max(0, 100 - (total_issues * 5))

                # === Generate Recommendations ===
                result["recommendations"] = self._generate_recommendations(result)

                return result

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get platform state: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

    async def _build_ecosystem_issue(
        self,
        db,
        ecosystem,
        deg_state: Optional["DegradationState"],
        include_details: bool,
    ) -> Dict[str, Any]:
        """Build detailed issue entry for an ecosystem."""
        from modules.services.provider_health_service import ProviderHealthService
        from modules.models import Agent, DegradationEvent

        issue = {
            "scope": "ecosystem",
            "entity_id": ecosystem.id,
            "entity_name": ecosystem.name,
            "status": "disabled" if not ecosystem.is_active else "degraded",
        }

        # Determine disabled_by source
        if deg_state:
            issue["reason"] = deg_state.reason
            issue["threshold_key"] = deg_state.threshold_key
            issue["disabled_at"] = deg_state.disabled_at.isoformat() if deg_state.disabled_at else None
            issue["recovery_mode"] = deg_state.recovery_mode

            if deg_state.triggered_by == "threshold_monitor":
                issue["disabled_by"] = "degradation"
            elif deg_state.triggered_by == "manual":
                issue["disabled_by"] = "manual"
            else:
                issue["disabled_by"] = deg_state.triggered_by or "degradation"
        else:
            # No degradation state - likely disabled from seed
            issue["disabled_by"] = "seed"
            issue["reason"] = "Disabled in configuration (no degradation event)"
            issue["recovery_mode"] = "manual"

        # ALWAYS include event history - this is critical for understanding WHY
        # Get degradation event history (most recent first)
        events = db.query(DegradationEvent).filter(
            DegradationEvent.scope == "ecosystem",
            DegradationEvent.entity_id == ecosystem.id,
        ).order_by(DegradationEvent.created_at.desc()).limit(5).all()

        if events:
            issue["event_history"] = []
            for event in events:
                issue["event_history"].append({
                    "timestamp": event.created_at.isoformat(),
                    "type": event.event_type,
                    "transition": f"{event.previous_status} -> {event.new_status}",
                    "reason": event.reason,
                    "threshold_key": event.threshold_key,
                    "actual_value": event.actual_value,
                })
            # The most recent event tells us the real reason
            if not deg_state and events:
                # No current DegradationState but we have events - use event data
                latest = events[0]
                issue["disabled_by"] = "degradation"
                issue["reason"] = latest.reason
                issue["last_event_at"] = latest.created_at.isoformat()

        if include_details:
            # Get provider health for this ecosystem
            providers = db.query(Agent.provider).filter(
                Agent.ecosystem_id == ecosystem.id,
                Agent.provider.isnot(None),
            ).distinct().all()
            provider_names = [p[0] for p in providers if p[0]]

            if provider_names:
                provider_service = ProviderHealthService(db)
                health_scores = []
                for provider in provider_names:
                    try:
                        circuit = provider_service.get_circuit_state(
                            provider=provider, model=None, ecosystem_id=None
                        )
                        if circuit.state.value == "open":
                            health_scores.append(0.0)
                        elif circuit.state.value == "half_open":
                            health_scores.append(0.5)
                        else:
                            health = provider_service.get_health_score(provider)
                            health_scores.append(health.score)
                    except Exception:
                        health_scores.append(0.5)

                issue["provider_health"] = sum(health_scores) / len(health_scores) if health_scores else None
                issue["providers"] = provider_names

                # Check recovery eligibility
                if deg_state and deg_state.recovery_mode in ("auto", "agent"):
                    is_eligible, blocking_reason = self._check_recovery_eligible(
                        deg_state, issue.get("provider_health", 0)
                    )
                    issue["recovery_eligible"] = is_eligible
                    issue["blocking_reason"] = blocking_reason

                    if is_eligible:
                        issue["recommended_action"] = "Recovery should happen automatically within 5 minutes"
                    elif issue.get("provider_health", 0) >= 0.85:
                        issue["recommended_action"] = f"Waiting for hysteresis. Or use manual_recover_entity(scope='ecosystem', entity_id={ecosystem.id})"
                    else:
                        issue["recommended_action"] = "Fix provider issues first"
                else:
                    issue["recovery_eligible"] = False
                    issue["blocking_reason"] = "Manual recovery required"
                    issue["recommended_action"] = f"Use manual_recover_entity(scope='ecosystem', entity_id={ecosystem.id})"

            # Get most recent degradation event
            recent_event = db.query(DegradationEvent).filter(
                DegradationEvent.scope == "ecosystem",
                DegradationEvent.entity_id == ecosystem.id,
            ).order_by(DegradationEvent.created_at.desc()).first()

            if recent_event:
                issue["last_event"] = {
                    "type": recent_event.event_type,
                    "at": recent_event.created_at.isoformat(),
                    "reason": recent_event.reason,
                }

        return issue

    def _build_agent_issue(
        self,
        db,
        agent,
        deg_state: Optional["DegradationState"],
    ) -> Dict[str, Any]:
        """Build issue entry for a disabled agent."""
        issue = {
            "scope": "agent",
            "entity_id": agent.id,
            "entity_name": agent.name,
            "ecosystem_id": agent.ecosystem_id,
            "status": "disabled",
            "provider": agent.provider,
            "model": agent.model,
        }

        # Determine disabled_by from agent settings or degradation state
        settings = agent.settings or {}
        if settings.get("disabled_by") == "seed":
            issue["disabled_by"] = "seed"
            issue["reason"] = "Disabled in configuration"
        elif settings.get("disabled_by") == "degradation":
            issue["disabled_by"] = "degradation"
            issue["reason"] = settings.get("disabled_reason", "Degradation threshold exceeded")
        elif deg_state:
            issue["disabled_by"] = deg_state.triggered_by or "degradation"
            issue["reason"] = deg_state.reason
            issue["recovery_mode"] = deg_state.recovery_mode
        else:
            # Check if parent ecosystem is disabled
            from modules.models import Ecosystem
            eco = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
            if eco and not eco.is_active:
                issue["disabled_by"] = "ecosystem_disabled"
                issue["reason"] = f"Parent ecosystem '{eco.name}' is disabled"
            else:
                issue["disabled_by"] = "unknown"
                issue["reason"] = "Disabled without tracking (investigate)"

        return issue

    def _check_recovery_eligible(
        self,
        state: "DegradationState",
        provider_health: float,
    ) -> Tuple[bool, str]:
        """
        Check if entity is eligible for recovery and why/why not.

        Returns:
            (is_eligible, blocking_reason)
        """
        if state.status != "disabled":
            return False, "Not disabled"

        if state.recovery_mode not in ("auto", "agent"):
            return False, "Requires manual recovery"

        if provider_health < 0.85:
            return False, f"Provider health {provider_health:.0%} < 85%"

        # Check hysteresis
        trigger_metrics = state.trigger_metrics or {}
        stable_since_str = trigger_metrics.get("provider_recovery_stable_since")

        if stable_since_str:
            try:
                stable_since = datetime.fromisoformat(stable_since_str)
                elapsed = (datetime.now(timezone.utc) - stable_since).total_seconds() / 60

                if elapsed >= self.RECOVERY_HYSTERESIS_MINUTES:
                    return True, "Ready for recovery"
                else:
                    return False, f"Hysteresis: {elapsed:.1f}/{self.RECOVERY_HYSTERESIS_MINUTES} minutes"
            except (ValueError, TypeError):
                pass

        return False, "Recovery tracking not started yet"

    def _generate_recommendations(self, result: Dict[str, Any]) -> List[str]:
        """Generate actionable recommendations based on platform state."""
        recommendations = []

        # Provider issues take priority
        if result["summary"]["providers"]["circuit_open"] > 0:
            recommendations.append(
                "CRITICAL: Provider circuit breakers are OPEN. Check API keys, credits, and provider status."
            )

        # Disabled ecosystems with healthy providers
        ecosystems_recovery_eligible = sum(
            1 for issue in result["issues"]
            if issue.get("scope") == "ecosystem"
            and issue.get("recovery_eligible") is True
        )
        if ecosystems_recovery_eligible > 0:
            recommendations.append(
                f"{ecosystems_recovery_eligible} ecosystem(s) are eligible for recovery. "
                "They will auto-recover shortly or use bulk_recover_entities."
            )

        # Ecosystems disabled by seed (intentional)
        seed_disabled = sum(
            1 for issue in result["issues"]
            if issue.get("scope") == "ecosystem"
            and issue.get("disabled_by") == "seed"
        )
        if seed_disabled > 0:
            recommendations.append(
                f"{seed_disabled} ecosystem(s) are disabled by configuration. "
                "Re-enable in YAML if intentional, or investigate why no degradation state exists."
            )

        # MCP instances
        if result["summary"]["mcp_instances"]["disabled"] > 0:
            recommendations.append(
                f"{result['summary']['mcp_instances']['disabled']} MCP instance(s) are disabled. "
                "Use get_degradation_status(scope='mcp_instance') for details."
            )

        # Unknown disabled_by
        unknown_disabled = sum(
            1 for issue in result["issues"]
            if issue.get("disabled_by") == "unknown"
        )
        if unknown_disabled > 0:
            recommendations.append(
                f"WARNING: {unknown_disabled} entity(ies) have unknown disabled_by source. "
                "This indicates a tracking gap - investigate and fix."
            )

        if not recommendations:
            recommendations.append("Platform is healthy. No action required.")

        return recommendations

    @mcp_tool()
    async def search_entity_states(
        self,
        status: Optional[str] = None,
        scope: Optional[str] = None,
        disabled_by: Optional[str] = None,
        reason_contains: Optional[str] = None,
        provider: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        recovery_eligible: Optional[bool] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        Search for entities by their state with flexible filtering.

        Use this to find specific categories of issues, e.g.:
        - All disabled ecosystems
        - All agents disabled by degradation
        - All entities with "task_failure" in reason
        - All recovery-eligible entities

        Args:
            status: Filter by status ("disabled", "degraded", "healthy", "active")
            scope: Filter by scope ("ecosystem", "agent", "mcp_instance")
            disabled_by: Filter by what disabled ("degradation", "seed", "manual", "unknown")
            reason_contains: Search text in reason field
            provider: Filter agents by LLM provider
            ecosystem_id: Filter to specific ecosystem
            recovery_eligible: Filter by recovery eligibility (True/False)
            limit: Maximum results (default 50)

        Returns:
            Filtered list of entities matching criteria
        """
        try:
            # Get full platform state first
            full_state = await self.get_platform_state(
                ecosystem_id=ecosystem_id,
                include_healthy=(status == "healthy" or status == "active"),
                include_details=True,
            )

            if "error" in full_state:
                return full_state

            # Apply filters
            filtered = []
            filters_applied = {}

            for issue in full_state.get("issues", []):
                # Status filter
                if status:
                    filters_applied["status"] = status
                    if issue.get("status") != status:
                        continue

                # Scope filter
                if scope:
                    filters_applied["scope"] = scope
                    if issue.get("scope") != scope:
                        continue

                # Disabled_by filter
                if disabled_by:
                    filters_applied["disabled_by"] = disabled_by
                    if issue.get("disabled_by") != disabled_by:
                        continue

                # Reason search
                if reason_contains:
                    filters_applied["reason_contains"] = reason_contains
                    reason = issue.get("reason", "")
                    if reason_contains.lower() not in reason.lower():
                        continue

                # Provider filter (agents only)
                if provider:
                    filters_applied["provider"] = provider
                    if issue.get("scope") != "agent":
                        continue
                    if issue.get("provider") != provider:
                        continue

                # Recovery eligible filter
                if recovery_eligible is not None:
                    filters_applied["recovery_eligible"] = recovery_eligible
                    if issue.get("recovery_eligible") != recovery_eligible:
                        continue

                filtered.append(issue)

                if len(filtered) >= limit:
                    break

            return {
                "success": True,
                "count": len(filtered),
                "filters_applied": filters_applied,
                "entities": filtered,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.error(f"Failed to search entity states: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def get_entity_timeline(
        self,
        scope: str,
        entity_id: int,
        hours: int = 24,
        include_logs: bool = True,
        include_tasks: bool = True,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        Get a chronological timeline of all events that affected an entity.

        This tool aggregates events from multiple sources to show the complete
        history of what happened to an ecosystem, agent, or MCP instance. Use this
        to understand the sequence of events that led to the current state.

        Args:
            scope: Entity type ("ecosystem", "agent", "mcp_instance")
            entity_id: The entity's ID
            hours: How many hours of history to include (default: 24)
            include_logs: Include relevant log entries (default: True)
            include_tasks: Include task failures for ecosystems (default: True)
            limit: Maximum events to return (default: 50)

        Returns:
            Timeline with chronological events and root cause analysis
        """
        try:
            from modules.database import SessionLocal
            from modules.models import (
                Ecosystem, Agent, DegradationState, DegradationEvent,
                MCPServerInstance, RecoveryEvaluation, LogEntry, Task,
                ProviderCircuitBreaker,
            )

            db = SessionLocal()
            try:
                cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
                events = []

                # Get entity info
                entity_name = None
                if scope == "ecosystem":
                    entity = db.query(Ecosystem).filter(Ecosystem.id == entity_id).first()
                    if entity:
                        entity_name = entity.name
                elif scope == "agent":
                    entity = db.query(Agent).filter(Agent.id == entity_id).first()
                    if entity:
                        entity_name = entity.name
                elif scope == "mcp_instance":
                    entity = db.query(MCPServerInstance).filter(MCPServerInstance.id == entity_id).first()
                    if entity:
                        entity_name = entity.instance_name

                if not entity_name:
                    return {
                        "success": False,
                        "error": f"Entity not found: {scope}:{entity_id}",
                    }

                # 1. Get degradation events
                deg_events = db.query(DegradationEvent).filter(
                    DegradationEvent.scope == scope,
                    DegradationEvent.entity_id == entity_id,
                    DegradationEvent.created_at >= cutoff,
                ).order_by(DegradationEvent.created_at.desc()).limit(20).all()

                for ev in deg_events:
                    events.append({
                        "timestamp": ev.created_at.isoformat(),
                        "type": "degradation_event",
                        "subtype": ev.event_type,
                        "summary": f"{ev.previous_status or 'initial'} → {ev.new_status}",
                        "details": {
                            "reason": ev.reason,
                            "threshold_key": ev.threshold_key,
                            "actual_value": ev.actual_value,
                            "triggered_by": ev.triggered_by,
                        },
                    })

                # 2. Get recovery evaluations
                recovery_evals = db.query(RecoveryEvaluation).filter(
                    RecoveryEvaluation.scope == scope,
                    RecoveryEvaluation.entity_id == entity_id,
                    RecoveryEvaluation.evaluated_at >= cutoff,
                ).order_by(RecoveryEvaluation.evaluated_at.desc()).limit(20).all()

                for ev in recovery_evals:
                    events.append({
                        "timestamp": ev.evaluated_at.isoformat(),
                        "type": "recovery_evaluation",
                        "subtype": "eligible" if ev.eligible else "blocked",
                        "summary": "Recovery eligible" if ev.eligible else f"Recovery blocked: {ev.blocking_reason}",
                        "details": {
                            "eligible": ev.eligible,
                            "blocking_reason": ev.blocking_reason,
                            "provider_health": ev.provider_health,
                            "hysteresis_elapsed": ev.hysteresis_elapsed_minutes,
                            "hysteresis_required": ev.hysteresis_required_minutes,
                        },
                    })

                # 3. Get provider circuit events (for ecosystems)
                if scope == "ecosystem":
                    # Get providers used by this ecosystem's agents
                    providers = db.query(Agent.provider).filter(
                        Agent.ecosystem_id == entity_id,
                        Agent.provider.isnot(None),
                    ).distinct().all()
                    provider_names = [p[0] for p in providers if p[0]]

                    for provider in provider_names:
                        circuits = db.query(ProviderCircuitBreaker).filter(
                            ProviderCircuitBreaker.provider == provider,
                        ).all()

                        for circuit in circuits:
                            if circuit.opened_at and circuit.opened_at >= cutoff:
                                events.append({
                                    "timestamp": circuit.opened_at.isoformat(),
                                    "type": "provider_circuit",
                                    "subtype": "opened",
                                    "summary": f"Provider {provider} circuit OPENED",
                                    "details": {
                                        "provider": provider,
                                        "state": circuit.state,
                                        "error_type": circuit.last_error_type,
                                        "error_message": circuit.last_error_message,
                                    },
                                })

                # 4. Get log entries (optional)
                if include_logs and scope == "ecosystem":
                    logs = db.query(LogEntry).filter(
                        LogEntry.ecosystem_id == entity_id,
                        LogEntry.timestamp >= cutoff,
                        LogEntry.level >= 40,  # ERROR and above
                    ).order_by(LogEntry.timestamp.desc()).limit(15).all()

                    for log in logs:
                        events.append({
                            "timestamp": log.timestamp.isoformat(),
                            "type": "log_entry",
                            "subtype": "error" if log.level >= 40 else "warning",
                            "summary": log.message[:100] + "..." if len(log.message) > 100 else log.message,
                            "details": {
                                "level": log.level,
                                "category": log.category,
                                "error_type": log.error_type,
                            },
                        })

                # 5. Get task failures (optional, for ecosystems)
                if include_tasks and scope == "ecosystem":
                    failed_tasks = db.query(Task).filter(
                        Task.ecosystem_id == entity_id,
                        Task.status == "failed",
                        Task.updated_at >= cutoff,
                    ).order_by(Task.updated_at.desc()).limit(10).all()

                    for task in failed_tasks:
                        events.append({
                            "timestamp": task.updated_at.isoformat(),
                            "type": "task_failure",
                            "subtype": task.task_type,
                            "summary": f"Task failed: {task.title or task.task_type}",
                            "details": {
                                "task_id": task.id,
                                "task_type": task.task_type,
                                "error": task.result.get("error") if task.result else None,
                            },
                        })

                # Sort all events chronologically (most recent first)
                events.sort(key=lambda x: x["timestamp"], reverse=True)
                events = events[:limit]

                # Analyze for root cause candidates
                root_cause_candidates = []

                # Check for provider issues preceding degradation
                provider_events = [e for e in events if e["type"] == "provider_circuit"]
                degradation_events = [e for e in events if e["type"] == "degradation_event" and e["subtype"] in ("escalation", "degradation")]

                if provider_events and degradation_events:
                    root_cause_candidates.append({
                        "confidence": 0.8,
                        "type": "provider_issue",
                        "evidence": f"{len(provider_events)} provider circuit event(s) found",
                    })

                # Check for task failures
                task_failures = [e for e in events if e["type"] == "task_failure"]
                if len(task_failures) >= 3:
                    root_cause_candidates.append({
                        "confidence": 0.7,
                        "type": "task_failures",
                        "evidence": f"{len(task_failures)} task failures found",
                    })

                return {
                    "success": True,
                    "entity": {
                        "scope": scope,
                        "id": entity_id,
                        "name": entity_name,
                    },
                    "time_range": {
                        "hours": hours,
                        "from": cutoff.isoformat(),
                        "to": datetime.now(timezone.utc).isoformat(),
                    },
                    "event_count": len(events),
                    "timeline": events,
                    "root_cause_candidates": root_cause_candidates,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get entity timeline: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def get_internal_process_snapshot(
        self,
        ecosystem_id: Optional[int] = None,
        hours: int = 24,
        include_social: bool = True,
        include_content: bool = True,
        include_jobs: bool = True,
        include_activity: bool = True,
    ) -> Dict[str, Any]:
        """
        Get a comprehensive snapshot of all internal platform processes.

        This is THE pre-launch diagnostic tool - it provides complete visibility into:
        - Technical health (degradation states, providers, MCP instances)
        - Social activity (rooms, posts, engagement, presence)
        - Content status (documents, processing, RAG health, trending)
        - Background jobs (Celery tasks, scheduled work, failures)
        - Recent activity (conversations, tool calls, errors, throughput)

        Use this to answer "what is actually happening on the platform right now?"

        Args:
            ecosystem_id: Filter to specific ecosystem (None = platform-wide)
            hours: Hours of activity to analyze (default: 24)
            include_social: Include social activity metrics
            include_content: Include content/RAG status
            include_jobs: Include background job status
            include_activity: Include recent activity metrics

        Returns:
            Comprehensive snapshot with all internal process visibility
        """
        try:
            from modules.database import SessionLocal
            from modules.models import (
                Ecosystem, Agent, DegradationState, MCPServerInstance,
                Conversation, Message, MCPToolCallLog, Task,
                SocialRoom, SocialPost, SocialReaction, SocialRoomSubscription,
                Content, Summary,
                LogEntry, ProviderCircuitBreaker, RecoveryEvaluation,
            )
            from modules.models.vector_db import EcosystemDocumentChunk
            from sqlalchemy import func, and_
            from modules.services.degradation_thresholds import DegradationScope, DegradationStatus

            db = SessionLocal()
            try:
                now = datetime.now(timezone.utc)
                cutoff = now - timedelta(hours=hours)

                result = {
                    "timestamp": now.isoformat(),
                    "scope": f"ecosystem:{ecosystem_id}" if ecosystem_id else "platform",
                    "time_range_hours": hours,
                    "sections": {},
                }

                # ============================================================
                # SECTION 1: TECHNICAL HEALTH
                # ============================================================
                tech_health = {
                    "overall_status": "healthy",
                    "degradation_summary": {"healthy": 0, "degraded": 0, "disabled": 0},
                    "entities": {},
                    "providers": {},
                    "recovery_pending": 0,
                }

                # Count degradation states by status
                deg_counts = db.query(
                    DegradationState.status,
                    func.count(DegradationState.id)
                ).group_by(DegradationState.status).all()

                for status, count in deg_counts:
                    tech_health["degradation_summary"][status] = count

                # Get disabled entities
                disabled_query = db.query(DegradationState).filter(
                    DegradationState.status == DegradationStatus.DISABLED.value
                )
                if ecosystem_id:
                    disabled_query = disabled_query.filter(
                        DegradationState.scope.in_(["ecosystem", "agent"]),
                    )
                disabled_states = disabled_query.all()

                tech_health["entities"]["disabled"] = [
                    {
                        "scope": d.scope,
                        "entity_id": d.entity_id,
                        "reason": d.reason[:100] if d.reason else None,
                        "recovery_mode": d.recovery_mode,
                        "disabled_at": d.disabled_at.isoformat() if d.disabled_at else None,
                    }
                    for d in disabled_states[:10]  # Limit for snapshot
                ]

                # Provider circuit breakers
                circuits = db.query(ProviderCircuitBreaker).all()
                open_circuits = [c for c in circuits if c.state == "open"]
                tech_health["providers"]["total"] = len(set(c.provider for c in circuits))
                tech_health["providers"]["open_circuits"] = len(open_circuits)
                tech_health["providers"]["issues"] = [
                    {"provider": c.provider, "state": c.state, "error": c.last_error_type}
                    for c in open_circuits
                ]

                # Recovery evaluations pending
                blocked_evals = db.query(func.count(RecoveryEvaluation.id)).filter(
                    RecoveryEvaluation.eligible == False,
                    RecoveryEvaluation.evaluated_at >= cutoff,
                ).scalar()
                tech_health["recovery_pending"] = blocked_evals

                # Determine overall status
                if tech_health["degradation_summary"]["disabled"] > 3 or open_circuits:
                    tech_health["overall_status"] = "critical"
                elif tech_health["degradation_summary"]["degraded"] > 0 or tech_health["degradation_summary"]["disabled"] > 0:
                    tech_health["overall_status"] = "degraded"

                result["sections"]["technical_health"] = tech_health

                # ============================================================
                # SECTION 2: SOCIAL ACTIVITY
                # ============================================================
                if include_social:
                    social = {
                        "rooms": {"total": 0, "active": 0, "dormant": 0},
                        "posts": {"total": 0, "recent": 0, "by_type": {}},
                        "engagement": {"reactions": 0, "comments": 0},
                        "subscriptions": {"total": 0, "active_agents": 0},
                    }

                    # Room stats
                    room_query = db.query(SocialRoom)
                    if ecosystem_id:
                        room_query = room_query.filter(SocialRoom.ecosystem_id == ecosystem_id)
                    rooms = room_query.all()
                    social["rooms"]["total"] = len(rooms)

                    # Check room activity
                    for room in rooms:
                        recent_messages = db.query(func.count(Message.id)).filter(
                            Message.conversation_id == room.conversation_id,
                            Message.created_at >= cutoff,
                        ).scalar()
                        if recent_messages > 0:
                            social["rooms"]["active"] += 1
                        else:
                            social["rooms"]["dormant"] += 1

                    # Post stats
                    post_query = db.query(SocialPost)
                    if ecosystem_id:
                        post_query = post_query.filter(SocialPost.ecosystem_id == ecosystem_id)

                    social["posts"]["total"] = post_query.count()
                    social["posts"]["recent"] = post_query.filter(
                        SocialPost.created_at >= cutoff
                    ).count()

                    # Posts by type
                    post_types = db.query(
                        SocialPost.post_type,
                        func.count(SocialPost.id)
                    ).filter(SocialPost.created_at >= cutoff)
                    if ecosystem_id:
                        post_types = post_types.filter(SocialPost.ecosystem_id == ecosystem_id)
                    post_types = post_types.group_by(SocialPost.post_type).all()
                    social["posts"]["by_type"] = {pt: c for pt, c in post_types}

                    # Engagement (reactions)
                    social["engagement"]["reactions"] = db.query(func.count(SocialReaction.id)).filter(
                        SocialReaction.created_at >= cutoff
                    ).scalar()

                    # Subscriptions
                    sub_query = db.query(SocialRoomSubscription)
                    if ecosystem_id:
                        sub_query = sub_query.join(SocialRoom).filter(
                            SocialRoom.ecosystem_id == ecosystem_id
                        )
                    social["subscriptions"]["total"] = sub_query.count()
                    social["subscriptions"]["active_agents"] = sub_query.filter(
                        SocialRoomSubscription.is_active == True
                    ).distinct(SocialRoomSubscription.agent_id).count()

                    result["sections"]["social_activity"] = social

                # ============================================================
                # SECTION 3: CONTENT STATUS
                # ============================================================
                if include_content:
                    content = {
                        "documents": {"total": 0, "by_status": {}, "recent": 0},
                        "rag_health": {"chunks": 0, "summaries": 0, "pending": 0},
                        "processing": {"queued": 0, "failed": 0},
                    }

                    # Document counts by status
                    doc_query = db.query(Content)
                    if ecosystem_id:
                        doc_query = doc_query.filter(Content.ecosystem_id == ecosystem_id)

                    content["documents"]["total"] = doc_query.count()
                    content["documents"]["recent"] = doc_query.filter(
                        Content.uploaded_at >= cutoff
                    ).count()

                    status_counts = db.query(
                        Content.vector_processing_status,
                        func.count(Content.id)
                    )
                    if ecosystem_id:
                        status_counts = status_counts.filter(Content.ecosystem_id == ecosystem_id)
                    status_counts = status_counts.group_by(Content.vector_processing_status).all()
                    content["documents"]["by_status"] = {s: c for s, c in status_counts}

                    # RAG health
                    chunk_query = db.query(func.count(EcosystemDocumentChunk.id))
                    summary_query = db.query(func.count(Summary.id))
                    if ecosystem_id:
                        chunk_query = chunk_query.filter(EcosystemDocumentChunk.ecosystem_id == ecosystem_id)
                        summary_query = summary_query.join(Content).filter(Content.ecosystem_id == ecosystem_id)

                    content["rag_health"]["chunks"] = chunk_query.scalar()
                    content["rag_health"]["summaries"] = summary_query.scalar()

                    # Processing queue
                    content["processing"]["queued"] = content["documents"]["by_status"].get("pending", 0)
                    content["processing"]["failed"] = content["documents"]["by_status"].get("failed", 0)

                    result["sections"]["content_status"] = content

                # ============================================================
                # SECTION 4: BACKGROUND JOBS
                # ============================================================
                if include_jobs:
                    jobs = {
                        "tasks": {"total": 0, "pending": 0, "running": 0, "failed": 0, "completed": 0},
                        "recent_failures": [],
                        "stuck_tasks": 0,
                    }

                    # Task counts by status
                    task_query = db.query(Task)
                    if ecosystem_id:
                        task_query = task_query.filter(Task.ecosystem_id == ecosystem_id)

                    task_counts = db.query(
                        Task.status,
                        func.count(Task.id)
                    )
                    if ecosystem_id:
                        task_counts = task_counts.filter(Task.ecosystem_id == ecosystem_id)
                    task_counts = task_counts.group_by(Task.status).all()

                    for status, count in task_counts:
                        jobs["tasks"]["total"] += count
                        if status in jobs["tasks"]:
                            jobs["tasks"][status] = count

                    # Recent failures
                    failed_tasks = task_query.filter(
                        Task.status == "failed",
                        Task.updated_at >= cutoff,
                    ).order_by(Task.updated_at.desc()).limit(5).all()

                    jobs["recent_failures"] = [
                        {
                            "id": t.id,
                            "type": t.task_type,
                            "description": t.description[:50] if t.description else None,
                            "failed_at": t.updated_at.isoformat() if t.updated_at else None,
                        }
                        for t in failed_tasks
                    ]

                    # Stuck tasks (running for > 30 min)
                    stuck_cutoff = now - timedelta(minutes=30)
                    jobs["stuck_tasks"] = task_query.filter(
                        Task.status == "running",
                        Task.updated_at < stuck_cutoff,
                    ).count()

                    result["sections"]["background_jobs"] = jobs

                # ============================================================
                # SECTION 5: RECENT ACTIVITY
                # ============================================================
                if include_activity:
                    activity = {
                        "conversations": {"total": 0, "recent": 0, "active": 0},
                        "messages": {"total": 0, "recent": 0, "by_role": {}},
                        "tool_calls": {"total": 0, "success_rate": 0, "failures": 0},
                        "errors": {"count": 0, "by_type": {}},
                    }

                    # Conversations
                    conv_query = db.query(Conversation)
                    if ecosystem_id:
                        conv_query = conv_query.filter(Conversation.ecosystem_id == ecosystem_id)

                    activity["conversations"]["total"] = conv_query.count()
                    activity["conversations"]["recent"] = conv_query.filter(
                        Conversation.created_at >= cutoff
                    ).count()
                    activity["conversations"]["active"] = conv_query.filter(
                        Conversation.updated_at >= cutoff,
                        Conversation.status != "archived",
                    ).count()

                    # Messages
                    msg_query = db.query(Message)
                    if ecosystem_id:
                        msg_query = msg_query.join(Conversation).filter(
                            Conversation.ecosystem_id == ecosystem_id
                        )

                    activity["messages"]["total"] = msg_query.count()
                    activity["messages"]["recent"] = msg_query.filter(
                        Message.created_at >= cutoff
                    ).count()

                    # Tool calls
                    tool_query = db.query(MCPToolCallLog).filter(
                        MCPToolCallLog.timestamp >= cutoff
                    )
                    if ecosystem_id:
                        tool_query = tool_query.filter(MCPToolCallLog.ecosystem_id == ecosystem_id)

                    total_calls = tool_query.count()
                    successful_calls = tool_query.filter(MCPToolCallLog.success == True).count()

                    activity["tool_calls"]["total"] = total_calls
                    activity["tool_calls"]["failures"] = total_calls - successful_calls
                    activity["tool_calls"]["success_rate"] = round(
                        (successful_calls / total_calls * 100) if total_calls > 0 else 100, 1
                    )

                    # Errors
                    error_query = db.query(LogEntry).filter(
                        LogEntry.level >= 40,  # ERROR and above
                        LogEntry.timestamp >= cutoff,
                    )
                    if ecosystem_id:
                        error_query = error_query.filter(LogEntry.ecosystem_id == ecosystem_id)

                    activity["errors"]["count"] = error_query.count()

                    # Error types
                    error_types = db.query(
                        LogEntry.error_type,
                        func.count(LogEntry.id)
                    ).filter(
                        LogEntry.level >= 40,
                        LogEntry.timestamp >= cutoff,
                        LogEntry.error_type.isnot(None),
                    )
                    if ecosystem_id:
                        error_types = error_types.filter(LogEntry.ecosystem_id == ecosystem_id)
                    error_types = error_types.group_by(LogEntry.error_type).limit(10).all()
                    activity["errors"]["by_type"] = {et: c for et, c in error_types}

                    result["sections"]["recent_activity"] = activity

                # ============================================================
                # EXECUTIVE SUMMARY
                # ============================================================
                summary = {
                    "health_score": 100,
                    "status": "healthy",
                    "critical_issues": [],
                    "warnings": [],
                }

                # Calculate health score
                deductions = 0

                # Technical health issues
                if tech_health["overall_status"] == "critical":
                    deductions += 30
                    summary["critical_issues"].append("Platform has critical technical issues")
                elif tech_health["overall_status"] == "degraded":
                    deductions += 15
                    summary["warnings"].append("Platform has degraded components")

                if tech_health["providers"]["open_circuits"]:
                    deductions += 20
                    summary["critical_issues"].append(
                        f"{len(tech_health['providers']['issues'])} provider circuit(s) OPEN"
                    )

                # Social health
                if include_social:
                    social = result["sections"]["social_activity"]
                    if social["rooms"]["active"] == 0 and social["rooms"]["total"] > 0:
                        summary["warnings"].append("No active social rooms in time range")
                        deductions += 5

                # Content health
                if include_content:
                    content = result["sections"]["content_status"]
                    if content["processing"]["failed"] > 0:
                        summary["warnings"].append(f"{content['processing']['failed']} content items failed processing")
                        deductions += 5

                # Job health
                if include_jobs:
                    jobs = result["sections"]["background_jobs"]
                    if jobs["stuck_tasks"] > 0:
                        summary["critical_issues"].append(f"{jobs['stuck_tasks']} stuck background tasks")
                        deductions += 15
                    if jobs["tasks"]["failed"] > 5:
                        summary["warnings"].append(f"High task failure count: {jobs['tasks']['failed']}")
                        deductions += 10

                # Activity health
                if include_activity:
                    activity = result["sections"]["recent_activity"]
                    if activity["tool_calls"]["success_rate"] < 80:
                        summary["warnings"].append(
                            f"Tool call success rate low: {activity['tool_calls']['success_rate']}%"
                        )
                        deductions += 10
                    if activity["errors"]["count"] > 50:
                        summary["warnings"].append(f"High error count: {activity['errors']['count']}")
                        deductions += 10

                summary["health_score"] = max(0, 100 - deductions)

                if summary["health_score"] >= 80:
                    summary["status"] = "healthy"
                elif summary["health_score"] >= 50:
                    summary["status"] = "degraded"
                else:
                    summary["status"] = "critical"

                result["summary"] = summary

                return result

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get internal process snapshot: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

    @mcp_tool()
    async def get_recovery_evaluations(
        self,
        scope: Optional[str] = None,
        entity_id: Optional[int] = None,
        eligible_only: bool = False,
        blocked_only: bool = False,
        hours: int = 24,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        Get recovery evaluation history to understand why recovery isn't happening.

        Every time the threshold monitor evaluates whether a disabled entity can
        recover, the result is logged. This tool queries that history to show:
        - Why recovery keeps getting blocked
        - How provider health is trending
        - When hysteresis periods started/completed

        Args:
            scope: Filter by scope ("ecosystem", "agent", etc.)
            entity_id: Filter to specific entity
            eligible_only: Only show evaluations that allowed recovery
            blocked_only: Only show evaluations that blocked recovery
            hours: How many hours of history (default: 24)
            limit: Maximum results (default: 50)

        Returns:
            List of recovery evaluations with blocking reasons and trends
        """
        try:
            from modules.database import SessionLocal
            from modules.models import RecoveryEvaluation

            db = SessionLocal()
            try:
                cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

                query = db.query(RecoveryEvaluation).filter(
                    RecoveryEvaluation.evaluated_at >= cutoff,
                )

                if scope:
                    query = query.filter(RecoveryEvaluation.scope == scope)
                if entity_id is not None:
                    query = query.filter(RecoveryEvaluation.entity_id == entity_id)
                if eligible_only:
                    query = query.filter(RecoveryEvaluation.eligible == True)
                if blocked_only:
                    query = query.filter(RecoveryEvaluation.eligible == False)

                evaluations = query.order_by(
                    RecoveryEvaluation.evaluated_at.desc()
                ).limit(limit).all()

                results = []
                for ev in evaluations:
                    results.append({
                        "id": ev.id,
                        "scope": ev.scope,
                        "entity_id": ev.entity_id,
                        "entity_name": ev.entity_name,
                        "evaluated_at": ev.evaluated_at.isoformat(),
                        "eligible": ev.eligible,
                        "blocking_reason": ev.blocking_reason,
                        "recovery_mode": ev.recovery_mode,
                        "current_status": ev.current_status,
                        "provider_health": ev.provider_health,
                        "hysteresis": {
                            "required_minutes": ev.hysteresis_required_minutes,
                            "elapsed_minutes": ev.hysteresis_elapsed_minutes,
                            "stable_since": ev.hysteresis_stable_since.isoformat() if ev.hysteresis_stable_since else None,
                        },
                        "threshold": {
                            "key": ev.threshold_key,
                            "current_value": ev.threshold_current_value,
                            "recovery_value": ev.threshold_recovery_value,
                        },
                        "evaluated_by": ev.evaluated_by,
                    })

                # Calculate summary statistics
                total = len(results)
                eligible_count = sum(1 for r in results if r["eligible"])
                blocked_count = total - eligible_count

                # Group blocking reasons
                blocking_reasons = {}
                for r in results:
                    if r["blocking_reason"]:
                        reason = r["blocking_reason"].split(":")[0].strip()  # Simplify reason
                        blocking_reasons[reason] = blocking_reasons.get(reason, 0) + 1

                return {
                    "success": True,
                    "count": total,
                    "summary": {
                        "eligible": eligible_count,
                        "blocked": blocked_count,
                        "blocking_reasons": blocking_reasons,
                    },
                    "evaluations": results,
                    "time_range": {
                        "hours": hours,
                        "from": cutoff.isoformat(),
                        "to": datetime.now(timezone.utc).isoformat(),
                    },
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get recovery evaluations: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
            }
