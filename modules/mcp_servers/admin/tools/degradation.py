"""
Degradation Monitoring and Control Tools Mixin

Provides MCP tools for monitoring and controlling system degradation:
- Degradation status monitoring
- Manual recovery controls
- Health tracking
- Circuit breaker management

Extracted from AdminServer for maintainability.
"""

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime, timezone

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class DegradationToolsMixin:
    """
    Mixin providing degradation monitoring and control tools.
    
    Tools:
        - get_degradation_status
        - trigger_manual_recovery
        - get_circuit_breaker_status
        - reset_circuit_breaker
        - acknowledge_degradation
        - get_degradation_history
    """

    # ========================================================================
    # DEGRADATION MONITORING AND CONTROL TOOLS
    # ========================================================================

    @mcp_tool()
    async def get_degradation_status(
        self,
        scope: Optional[str] = None,
        entity_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get current degradation status for platform, ecosystem, or agent.

        Args:
            scope: Optional scope filter ("platform", "ecosystem", "agent")
            entity_id: Optional entity ID (required for ecosystem/agent scope)

        Returns:
            Current degradation state(s) with details
        """
        try:
            from modules.database import SessionLocal
            from modules.models import DegradationState

            db = SessionLocal()
            try:
                query = db.query(DegradationState)

                if scope:
                    query = query.filter(DegradationState.scope == scope)
                if entity_id is not None:
                    query = query.filter(DegradationState.entity_id == entity_id)

                states = query.all()

                from modules.services.degradation_causality import degradation_mcp_status_row

                results = [degradation_mcp_status_row(db, state) for state in states]

                # Summary stats
                status_counts = {}
                for r in results:
                    s = r["status"]
                    status_counts[s] = status_counts.get(s, 0) + 1

                return {
                    "success": True,
                    "states": results,
                    "count": len(results),
                    "status_summary": status_counts,
                    "scope_filter": scope,
                    "entity_filter": entity_id,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get degradation status: {e}")
            return {
                "success": False,
                "error": str(e),
                "states": [],
            }

    @mcp_tool()
    async def list_degraded_entities(
        self,
        include_healthy: bool = False,
    ) -> Dict[str, Any]:
        """
        List all entities currently in degraded or disabled state.

        Args:
            include_healthy: If True, also include recovered entities

        Returns:
            Lists of degraded/disabled entities by scope
        """
        try:
            from modules.database import SessionLocal
            from modules.models import DegradationState
            from modules.services.degradation_thresholds import DegradationScope, DegradationStatus

            db = SessionLocal()
            try:
                statuses = [
                    DegradationStatus.DEGRADED.value,
                    DegradationStatus.DISABLED.value,
                    DegradationStatus.MAINTENANCE.value,
                ]
                if include_healthy:
                    statuses.append(DegradationStatus.HEALTHY.value)

                states = db.query(DegradationState).filter(
                    DegradationState.status.in_(statuses)
                ).all()

                from modules.services.degradation_causality import degradation_mcp_list_entry

                # Group by scope
                platform_states = []
                ecosystem_states = []
                agent_states = []

                for state in states:
                    entry = degradation_mcp_list_entry(db, state, timeline_limit=3)

                    if state.scope == DegradationScope.PLATFORM.value:
                        platform_states.append(entry)
                    elif state.scope == DegradationScope.ECOSYSTEM.value:
                        ecosystem_states.append(entry)
                    elif state.scope == DegradationScope.AGENT.value:
                        agent_states.append(entry)

                return {
                    "success": True,
                    "platform": platform_states,
                    "ecosystems": ecosystem_states,
                    "agents": agent_states,
                    "total_degraded": len([s for s in states if s.status in (
                        DegradationStatus.DEGRADED.value,
                        DegradationStatus.DISABLED.value,
                        DegradationStatus.MAINTENANCE.value,
                    )]),
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to list degraded entities: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def run_threshold_evaluation(
        self,
        scope: Optional[str] = None,
        dry_run: bool = True,
    ) -> Dict[str, Any]:
        """
        Run threshold evaluation to check if any entities should be degraded/recovered.

        Args:
            scope: Optional scope to evaluate ("platform", "ecosystem", "agent", or None for all)
            dry_run: If True, only report what would happen without taking action

        Returns:
            Evaluation results including any actions taken (or that would be taken)
        """
        try:
            from modules.database import SessionLocal
            from modules.services.threshold_monitor_service import ThresholdMonitorService

            db = SessionLocal()
            try:
                monitor = ThresholdMonitorService(db)
                result = await monitor.run_evaluation(dry_run=dry_run)

                # Combine all action results into a single list
                all_actions = []
                if result.platform_result:
                    all_actions.append(result.platform_result)
                all_actions.extend(result.ecosystem_results or [])
                all_actions.extend(result.agent_results or [])

                return {
                    "success": True,
                    "dry_run": dry_run,
                    "platform_status": result.platform_result.status if result.platform_result else None,
                    "ecosystem_count": len(result.ecosystem_results) if result.ecosystem_results else 0,
                    "agent_count": len(result.agent_results) if result.agent_results else 0,
                    "actions_taken": result.actions_taken,
                    "actions": [
                        {
                            "scope": a.scope.value if hasattr(a.scope, "value") else a.scope,
                            "entity_id": a.entity_id,
                            "action": a.action,
                            "reason": a.reason,
                        }
                        for a in all_actions
                    ][:20],  # Limit to 20
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to run threshold evaluation: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def manual_recover_entity(
        self,
        scope: str,
        entity_id: Optional[int] = None,
        actor_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Manually recover an entity from degraded/disabled state.

        Args:
            scope: Scope ("platform", "ecosystem", "agent")
            entity_id: Entity ID (required for ecosystem/agent, None for platform)
            actor_id: User ID performing the recovery (for audit)

        Returns:
            Recovery result
        """
        try:
            from modules.database import SessionLocal
            from modules.services.degradation_action_service import DegradationActionService
            from modules.services.degradation_thresholds import DegradationScope

            db = SessionLocal()
            try:
                scope_enum = DegradationScope(scope)
                service = DegradationActionService(db)

                result = await service.manual_recover(
                    scope=scope_enum,
                    entity_id=entity_id,
                    actor_id=actor_id,
                )

                return {
                    "success": result.success,
                    "scope": scope,
                    "entity_id": entity_id,
                    "error": result.error,
                    "notification_sent": result.notification_sent,
                    "new_status": result.state.status if result.state else None,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to manually recover entity: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def manual_disable_entity(
        self,
        scope: str,
        entity_id: Optional[int] = None,
        reason: str = "Manual disable by Admin Agent",
        actor_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Manually disable an entity (agent or ecosystem).

        Use with caution - this will prevent the entity from operating.

        Args:
            scope: Scope ("ecosystem", "agent")
            entity_id: Entity ID to disable
            reason: Reason for disabling
            actor_id: User ID performing the action (for audit)

        Returns:
            Disable result
        """
        try:
            from modules.database import SessionLocal
            from modules.services.degradation_action_service import DegradationActionService
            from modules.services.degradation_thresholds import DegradationScope

            db = SessionLocal()
            try:
                # Don't allow platform disable via this tool
                if scope == "platform":
                    return {
                        "success": False,
                        "error": "Platform cannot be disabled via this tool. Use maintenance mode.",
                    }

                scope_enum = DegradationScope(scope)
                service = DegradationActionService(db)

                result = await service.manual_disable(
                    scope=scope_enum,
                    entity_id=entity_id,
                    reason=reason,
                    actor_id=actor_id,
                )

                return {
                    "success": result.success,
                    "scope": scope,
                    "entity_id": entity_id,
                    "error": result.error,
                    "notification_sent": result.notification_sent,
                    "new_status": result.state.status if result.state else None,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to manually disable entity: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def get_degradation_status(
        self,
        scope: Optional[str] = None,
        include_healthy: bool = False,
    ) -> Dict[str, Any]:
        """
        Get current degradation status across all entities.

        Use this to understand what entities are degraded, disabled, or need attention.
        This is the primary tool for self-healing oversight.

        Args:
            scope: Filter by scope ("agent", "ecosystem", "platform", or None for all)
            include_healthy: Include healthy entities in results (default: False)

        Returns:
            Summary of degradation states with details for each affected entity
        """
        try:
            from modules.database import SessionLocal
            from modules.models import DegradationState, DegradationEvent, Agent, Ecosystem

            db = SessionLocal()
            try:
                query = db.query(DegradationState)

                if scope:
                    query = query.filter(DegradationState.scope == scope)

                if not include_healthy:
                    query = query.filter(DegradationState.status != "healthy")

                states = query.all()

                # Build detailed results
                results = {
                    "summary": {
                        "total": len(states),
                        "by_status": {},
                        "by_scope": {},
                    },
                    "entities": [],
                    "recommendations": [],
                }

                # Group counts
                for state in states:
                    results["summary"]["by_status"][state.status] = \
                        results["summary"]["by_status"].get(state.status, 0) + 1
                    results["summary"]["by_scope"][state.scope] = \
                        results["summary"]["by_scope"].get(state.scope, 0) + 1

                # Get entity details
                for state in states:
                    entity_info = {
                        "scope": state.scope,
                        "entity_id": state.entity_id,
                        "status": state.status,
                        "reason": state.reason,
                        "threshold_key": state.threshold_key,
                        "threshold_value": state.threshold_value,
                        "actual_value": state.actual_value,
                        "recovery_mode": state.recovery_mode,
                        "triggered_by": state.triggered_by,
                        "degraded_at": state.degraded_at.isoformat() if state.degraded_at else None,
                        "disabled_at": state.disabled_at.isoformat() if state.disabled_at else None,
                        "recovery_attempts": state.recovery_attempts or 0,
                    }

                    # Add entity name
                    if state.scope == "agent" and state.entity_id:
                        agent = db.query(Agent).filter(Agent.id == state.entity_id).first()
                        if agent:
                            entity_info["entity_name"] = agent.name
                            entity_info["ecosystem_id"] = agent.ecosystem_id
                            entity_info["provider"] = agent.provider
                            entity_info["model"] = agent.model
                    elif state.scope == "ecosystem" and state.entity_id:
                        eco = db.query(Ecosystem).filter(Ecosystem.id == state.entity_id).first()
                        if eco:
                            entity_info["entity_name"] = eco.name

                    results["entities"].append(entity_info)

                # Generate recommendations
                disabled_count = results["summary"]["by_status"].get("disabled", 0)
                degraded_count = results["summary"]["by_status"].get("degraded", 0)

                if disabled_count > 0:
                    results["recommendations"].append(
                        f"{disabled_count} entities are DISABLED. Use diagnose_degradation to investigate "
                        f"root causes before attempting recovery."
                    )
                if degraded_count > 0:
                    results["recommendations"].append(
                        f"{degraded_count} entities are DEGRADED. Monitor for improvement or investigate "
                        f"if the degradation persists."
                    )

                # Check for admin ecosystem
                admin_disabled = any(
                    e["scope"] == "ecosystem" and e["entity_id"] == 1 and e["status"] == "disabled"
                    for e in results["entities"]
                )
                if admin_disabled:
                    results["recommendations"].insert(0,
                        "CRITICAL: Admin ecosystem is disabled! Priority recovery needed. "
                        "Use manual_recover_entity(scope='ecosystem', entity_id=1) immediately."
                    )

                return {
                    "success": True,
                    **results,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get degradation status: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def diagnose_degradation(
        self,
        scope: str,
        entity_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Diagnose why an entity is degraded or disabled.

        Performs root cause analysis by examining:
        - Recent error patterns
        - Provider configuration validity
        - Related events and logs
        - Potential remediation steps

        Args:
            scope: Scope ("agent", "ecosystem", "platform")
            entity_id: Entity ID (required for agent/ecosystem)

        Returns:
            Detailed diagnosis with root causes and recommended actions
        """
        try:
            from modules.database import SessionLocal
            from modules.models import (
                DegradationState, DegradationEvent, Agent, Ecosystem,
                LogEntry, Message, Conversation, Task
            )
            from datetime import timedelta

            db = SessionLocal()
            try:
                # Get degradation state
                query = db.query(DegradationState).filter(
                    DegradationState.scope == scope
                )
                if entity_id:
                    query = query.filter(DegradationState.entity_id == entity_id)
                else:
                    query = query.filter(DegradationState.entity_id.is_(None))

                state = query.first()

                if not state:
                    return {
                        "success": False,
                        "error": f"No degradation state found for {scope}:{entity_id}",
                    }

                diagnosis = {
                    "scope": scope,
                    "entity_id": entity_id,
                    "current_status": state.status,
                    "trigger_threshold": state.threshold_key,
                    "trigger_value": state.actual_value,
                    "threshold_limit": state.threshold_value,
                    "triggered_by": state.triggered_by,
                    "root_causes": [],
                    "recent_events": [],
                    "related_errors": [],
                    "provider_diagnosis": None,
                    "recommended_actions": [],
                }

                # Get recent degradation events
                cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
                events = db.query(DegradationEvent).filter(
                    DegradationEvent.scope == scope,
                    DegradationEvent.entity_id == entity_id if entity_id else DegradationEvent.entity_id.is_(None),
                    DegradationEvent.created_at >= cutoff,
                ).order_by(DegradationEvent.created_at.desc()).limit(10).all()

                for event in events:
                    diagnosis["recent_events"].append({
                        "type": event.event_type,
                        "previous_status": event.previous_status,
                        "new_status": event.new_status,
                        "reason": event.reason,
                        "threshold_key": event.threshold_key,
                        "actual_value": event.actual_value,
                        "created_at": event.created_at.isoformat(),
                    })

                # Scope-specific diagnosis
                if scope == "agent" and entity_id:
                    agent = db.query(Agent).filter(Agent.id == entity_id).first()
                    if agent:
                        diagnosis["entity_name"] = agent.name
                        diagnosis["provider_diagnosis"] = {
                            "provider": agent.provider,
                            "model": agent.model,
                            "ecosystem_id": agent.ecosystem_id,
                        }

                        # Check for recent error messages
                        error_messages = db.query(Message).join(Conversation).filter(
                            Conversation.agent_id == entity_id,
                            Message.created_at >= cutoff,
                            Message.role == "assistant",
                        ).order_by(Message.created_at.desc()).limit(20).all()

                        error_patterns = {}
                        for msg in error_messages:
                            if msg.error_type:
                                error_patterns[msg.error_type] = error_patterns.get(msg.error_type, 0) + 1

                        if error_patterns:
                            diagnosis["related_errors"].append({
                                "type": "message_errors",
                                "patterns": error_patterns,
                            })

                            # Analyze patterns for root cause
                            if error_patterns.get("auth", 0) > 0:
                                diagnosis["root_causes"].append(
                                    "Authentication failures detected - API key may be invalid or expired"
                                )
                            if error_patterns.get("rate_limit", 0) > 2:
                                diagnosis["root_causes"].append(
                                    "Rate limiting detected - provider quota may be exceeded"
                                )
                            if error_patterns.get("transient", 0) > 5:
                                diagnosis["root_causes"].append(
                                    "High transient error rate - provider may be experiencing issues"
                                )

                elif scope == "ecosystem" and entity_id:
                    eco = db.query(Ecosystem).filter(Ecosystem.id == entity_id).first()
                    if eco:
                        diagnosis["entity_name"] = eco.name

                        # Check for failed tasks
                        failed_tasks = db.query(Task).filter(
                            Task.ecosystem_id == entity_id,
                            Task.status == "failed",
                            Task.updated_at >= cutoff,
                        ).count()

                        if failed_tasks > 0:
                            diagnosis["related_errors"].append({
                                "type": "failed_tasks",
                                "count": failed_tasks,
                            })
                            diagnosis["root_causes"].append(
                                f"{failed_tasks} task failures in the last 24 hours"
                            )

                        # Check for disabled agents
                        disabled_agents = db.query(Agent).filter(
                            Agent.ecosystem_id == entity_id,
                            Agent.enabled == False,
                        ).count()

                        if disabled_agents > 0:
                            diagnosis["related_errors"].append({
                                "type": "disabled_agents",
                                "count": disabled_agents,
                            })

                # Get relevant log entries
                log_query = db.query(LogEntry).filter(
                    LogEntry.category == "degradation",
                    LogEntry.timestamp >= cutoff,
                )
                if entity_id and scope == "agent":
                    # For agents, look up ecosystem_id
                    agent = db.query(Agent).filter(Agent.id == entity_id).first()
                    if agent:
                        log_query = log_query.filter(LogEntry.ecosystem_id == agent.ecosystem_id)
                elif entity_id and scope == "ecosystem":
                    log_query = log_query.filter(LogEntry.ecosystem_id == entity_id)

                logs = log_query.order_by(LogEntry.timestamp.desc()).limit(5).all()

                for log in logs:
                    diagnosis["related_errors"].append({
                        "type": "log_entry",
                        "message": log.message[:200],
                        "created_at": log.timestamp.isoformat() if log.timestamp else None,
                    })

                # Generate recommendations
                if not diagnosis["root_causes"]:
                    diagnosis["root_causes"].append(
                        "No specific root cause identified - metrics exceeded thresholds"
                    )

                if state.recovery_mode == "auto":
                    diagnosis["recommended_actions"].append(
                        "This entity has AUTO recovery mode - it will recover automatically when metrics improve"
                    )
                elif state.recovery_mode == "agent":
                    diagnosis["recommended_actions"].append(
                        "This entity requires AGENT review for recovery"
                    )
                else:
                    diagnosis["recommended_actions"].append(
                        "This entity requires MANUAL recovery after investigation"
                    )

                if "auth" in str(diagnosis["root_causes"]):
                    diagnosis["recommended_actions"].append(
                        "Verify API key validity using validate_provider_config tool"
                    )

                if state.status == "disabled" and state.recovery_attempts and state.recovery_attempts > 2:
                    diagnosis["recommended_actions"].append(
                        f"Entity has failed {state.recovery_attempts} recovery attempts - consider manual review"
                    )

                return {
                    "success": True,
                    **diagnosis,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to diagnose degradation: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool()
    async def bulk_recover_entities(
        self,
        scope: Optional[str] = None,
        entity_ids: Optional[List[int]] = None,
        skip_failed_recovery: bool = True,
        actor_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Recover multiple entities from degraded/disabled state.

        Use this for batch recovery after investigating root causes.
        Skips entities that have failed recovery multiple times unless forced.

        Args:
            scope: Scope filter ("agent", "ecosystem", or None for all)
            entity_ids: Specific entity IDs to recover (None = all in scope)
            skip_failed_recovery: Skip entities with >2 failed recovery attempts
            actor_id: User ID performing the recovery (for audit)

        Returns:
            Summary of recovery results
        """
        try:
            from modules.database import SessionLocal
            from modules.models import DegradationState, Agent, Ecosystem
            from modules.services.degradation_action_service import DegradationActionService
            from modules.services.degradation_thresholds import DegradationScope

            db = SessionLocal()
            try:
                # Get entities to recover
                query = db.query(DegradationState).filter(
                    DegradationState.status.in_(["degraded", "disabled"])
                )

                if scope:
                    query = query.filter(DegradationState.scope == scope)

                if entity_ids:
                    query = query.filter(DegradationState.entity_id.in_(entity_ids))

                states = query.all()

                results = {
                    "total_candidates": len(states),
                    "recovered": [],
                    "skipped": [],
                    "failed": [],
                }

                service = DegradationActionService(db)

                for state in states:
                    # Skip if too many failed attempts
                    if skip_failed_recovery and state.recovery_attempts and state.recovery_attempts > 2:
                        entity_name = self._get_entity_name_sync(db, state.scope, state.entity_id)
                        results["skipped"].append({
                            "scope": state.scope,
                            "entity_id": state.entity_id,
                            "entity_name": entity_name,
                            "reason": f"Failed {state.recovery_attempts} previous recovery attempts",
                        })
                        continue

                    try:
                        scope_enum = DegradationScope(state.scope)
                        result = await service.manual_recover(
                            scope=scope_enum,
                            entity_id=state.entity_id,
                            actor_id=actor_id,
                        )

                        entity_name = self._get_entity_name_sync(db, state.scope, state.entity_id)

                        if result.success:
                            results["recovered"].append({
                                "scope": state.scope,
                                "entity_id": state.entity_id,
                                "entity_name": entity_name,
                            })
                        else:
                            results["failed"].append({
                                "scope": state.scope,
                                "entity_id": state.entity_id,
                                "entity_name": entity_name,
                                "error": result.error,
                            })

                    except Exception as e:
                        results["failed"].append({
                            "scope": state.scope,
                            "entity_id": state.entity_id,
                            "error": str(e),
                        })

                return {
                    "success": True,
                    "summary": {
                        "recovered_count": len(results["recovered"]),
                        "skipped_count": len(results["skipped"]),
                        "failed_count": len(results["failed"]),
                    },
                    **results,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to bulk recover entities: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    def _get_entity_name_sync(self, db, scope: str, entity_id: Optional[int]) -> str:
        """Helper to get entity name synchronously."""
        from modules.models import Agent, Ecosystem

        if scope == "agent" and entity_id:
            agent = db.query(Agent).filter(Agent.id == entity_id).first()
            return agent.name if agent else f"Agent {entity_id}"
        elif scope == "ecosystem" and entity_id:
            eco = db.query(Ecosystem).filter(Ecosystem.id == entity_id).first()
            return eco.name if eco else f"Ecosystem {entity_id}"
        return "Platform"

