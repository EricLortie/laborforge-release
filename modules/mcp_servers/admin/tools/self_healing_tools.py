"""
Self-Healing Tools Mixin

Provides MCP tools for platform self-healing, degradation monitoring,
provider health, and recovery operations.
Extracted from AdminServer for maintainability.
"""

import logging
from typing import Any, Dict, Optional
from datetime import datetime, timezone

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class SelfHealingToolsMixin:
    """
    Mixin providing self-healing and recovery tools.

    Tools:
        Degradation Monitoring:
        - get_degradation_states: Get current degradation states
        - attempt_recovery: Attempt to recover a degraded entity

        Provider Health:
        - get_provider_health_summary: Get health summary of LLM providers
        - switch_ecosystem_provider: Switch ecosystem to different provider

        Threshold Evaluation:
        - run_threshold_evaluation: Run threshold evaluation for health checks

        External Agent Monitoring:
        - openclaw_monitor: Monitor OpenClaw external agent runtime
    """

    # ========================================================================
    # SELF-HEALING TOOLS
    # ========================================================================

    @mcp_tool()
    async def get_degradation_states(
        self,
        scope: Optional[str] = None,
        status: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get current degradation states for health monitoring.

        Part of the self-healing system. Use this to understand
        which agents, ecosystems, or the platform are experiencing issues.

        Args:
            scope: Optional filter by scope ("agent", "ecosystem", "platform")
            status: Optional filter by status ("healthy", "degraded", "disabled")

        Returns:
            Dict with count and list of degradation states
        """
        try:
            from modules.database import SessionLocal
            from modules.models import DegradationState

            db = SessionLocal()
            try:
                query = db.query(DegradationState)

                if scope:
                    query = query.filter(DegradationState.scope == scope)
                if status:
                    query = query.filter(DegradationState.status == status)

                states = query.all()

                return {
                    "success": True,
                    "count": len(states),
                    "states": [
                        {
                            "scope": s.scope,
                            "entity_id": s.entity_id,
                            "status": s.status,
                            "reason": s.reason,
                            "threshold_key": s.threshold_key,
                            "actual_value": s.actual_value,
                            "degraded_at": s.degraded_at.isoformat() if s.degraded_at else None,
                        }
                        for s in states
                    ],
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting degradation states: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "message": f"Failed to get degradation states: {str(e)}"
            }

    @mcp_tool()
    async def attempt_recovery(
        self,
        scope: str,
        entity_id: int,
        reason: str,
    ) -> Dict[str, Any]:
        """
        Attempt to recover a degraded/disabled entity.

        Use this when you've identified a recoverable issue and want
        to reset the entity's status to healthy.

        Args:
            scope: Entity scope ("agent" or "ecosystem")
            entity_id: ID of the entity to recover
            reason: Reason for recovery attempt (for audit trail)

        Returns:
            Dict with recovery success status
        """
        try:
            from modules.database import SessionLocal
            from modules.models import DegradationState

            if scope not in ("agent", "ecosystem"):
                return {
                    "success": False,
                    "error": f"Invalid scope: {scope}. Must be 'agent' or 'ecosystem'",
                }

            db = SessionLocal()
            try:
                state = db.query(DegradationState).filter(
                    DegradationState.scope == scope,
                    DegradationState.entity_id == entity_id,
                ).first()

                if not state:
                    return {
                        "success": False,
                        "error": f"No degradation state found for {scope} {entity_id}",
                        "message": "Entity is not in a degraded state"
                    }

                old_status = state.status
                state.status = "healthy"
                state.reason = f"Recovered: {reason}"
                state.degraded_at = None
                state.threshold_key = None
                state.actual_value = None

                db.commit()

                logger.info(
                    f"[SELF-HEALING] Recovered {scope} {entity_id} from {old_status}: {reason}"
                )

                return {
                    "success": True,
                    "message": f"Successfully recovered {scope} {entity_id}",
                    "previous_status": old_status,
                    "new_status": "healthy",
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error attempting recovery: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "message": f"Failed to recover: {str(e)}"
            }

    @mcp_tool()
    async def get_provider_health_summary(
        self,
    ) -> Dict[str, Any]:
        """
        Get health summary of all LLM providers for root cause analysis.

        Use this to identify provider-level issues that may be affecting
        multiple agents.

        Returns:
            Dict with provider health information
        """
        try:
            from modules.database import SessionLocal
            from modules.services.provider_health_service import ProviderHealthService

            db = SessionLocal()
            try:
                service = ProviderHealthService(db)

                # Get all health scores
                health_scores = service.get_all_health_scores()

                # Get open circuits
                open_circuits = service.get_open_circuits()

                return {
                    "success": True,
                    "providers": [
                        {
                            "provider": h.provider,
                            "model": h.model,
                            "score": h.score,
                            "is_healthy": h.is_healthy,
                            "circuit_state": h.circuit_state.value,
                            "success_rate": h.success_rate,
                            "error_rate": h.error_rate,
                            "total_calls": h.total_calls_in_window,
                        }
                        for h in health_scores
                    ],
                    "open_circuits": [
                        {
                            "provider": c.provider,
                            "model": c.model,
                            "state": c.state.value,
                            "failure_count": c.failure_count,
                            "last_error_type": c.last_error_type,
                            "can_attempt_recovery": c.can_attempt_recovery,
                        }
                        for c in open_circuits
                    ],
                    "summary": {
                        "total_providers_with_activity": len(health_scores),
                        "open_circuit_count": len(open_circuits),
                        "healthy_providers": sum(1 for h in health_scores if h.is_healthy),
                    }
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting provider health: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "message": f"Failed to get provider health: {str(e)}"
            }

    @mcp_tool()
    async def switch_ecosystem_provider(
        self,
        target_ecosystem_id: int,
        new_provider: str,
        reason: str,
        failed_provider: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Switch an ecosystem to use a different LLM provider.

        Use this when a provider is experiencing issues and you want
        to switch affected agents to a healthy fallback provider.

        Args:
            target_ecosystem_id: ID of the ecosystem to switch
            new_provider: New provider name to switch to
            reason: Reason for the switch (for audit trail)
            failed_provider: Optional - only switch agents using this provider

        Returns:
            Dict with switch results
        """
        try:
            from modules.database import SessionLocal
            from modules.services.ecosystem_provider_fallback import (
                EcosystemProviderFallbackService
            )
            import asyncio

            db = SessionLocal()
            try:
                service = EcosystemProviderFallbackService(db, target_ecosystem_id)

                # Run the async switch
                result = asyncio.get_event_loop().run_until_complete(
                    service.switch_ecosystem_provider(
                        ecosystem_id=target_ecosystem_id,
                        new_provider=new_provider,
                        reason=reason,
                        failed_provider=failed_provider,
                    )
                )

                return {
                    "success": result.success,
                    "ecosystem_id": result.ecosystem_id,
                    "original_provider": result.original_provider,
                    "new_provider": result.new_provider,
                    "agents_switched": result.agents_switched,
                    "agents_failed": result.agents_failed,
                    "reason": result.reason,
                    "message": (
                        f"Switched {result.agents_switched} agents to {new_provider}"
                        if result.success else result.reason
                    ),
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error switching provider: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "message": f"Failed to switch provider: {str(e)}"
            }

    @mcp_tool()
    async def run_threshold_evaluation(
        self,
        scope: Optional[str] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """
        Run threshold evaluation to check platform health.

        Use this to manually trigger health checks and see which
        entities are approaching or exceeding their thresholds.

        Args:
            scope: Optional scope to evaluate ("agent", "ecosystem", "platform", or None for all)
            dry_run: If True, don't take any actions, just report findings

        Returns:
            Dict with evaluation results
        """
        try:
            from modules.database import SessionLocal
            from modules.services.threshold_monitor_service import ThresholdMonitorService
            import asyncio

            db = SessionLocal()
            try:
                service = ThresholdMonitorService(db)

                # Run the evaluation
                result = asyncio.get_event_loop().run_until_complete(
                    service.run_evaluation(scope=scope, dry_run=dry_run)
                )

                return {
                    "success": True,
                    "dry_run": dry_run,
                    "scope": scope or "all",
                    "actions_taken": len(result.actions) if hasattr(result, 'actions') else 0,
                    "actions": [
                        {
                            "scope": a.scope.value if hasattr(a.scope, 'value') else a.scope,
                            "entity_id": a.entity_id,
                            "action": a.action.value if hasattr(a.action, 'value') else a.action,
                            "reason": a.reason,
                        }
                        for a in (result.actions if hasattr(result, 'actions') else [])
                    ],
                    "summary": {
                        "agents_evaluated": getattr(result, 'agents_evaluated', 0),
                        "ecosystems_evaluated": getattr(result, 'ecosystems_evaluated', 0),
                        "platform_evaluated": getattr(result, 'platform_evaluated', False),
                    },
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error running threshold evaluation: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "message": f"Failed to run evaluation: {str(e)}"
            }

    @mcp_tool()
    async def openclaw_monitor(
        self,
        query_type: str = "status",
        agent_id: Optional[str] = None,
        session_id: Optional[str] = None,
        include_history: bool = False,
        history_limit: int = 20,
        analysis_focus: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Monitor and query the OpenClaw external agent runtime.

        This is a unified monitoring tool for OpenClaw that supports various
        query types and filters. Use it for:
        - Admin: System scanning, health checks, configuration review
        - Robopsychologist: Analyzing agent behavior patterns
        - Ethicist: Reviewing decision-making and tool usage
        - Philosopher: Examining reasoning and response patterns

        Args:
            query_type: Type of query to perform:
                - "status": Gateway health and system status
                - "telemetry": Comprehensive telemetry (all data)
                - "agents": List all configured agents
                - "agent": Get specific agent details (requires agent_id)
                - "sessions": List sessions (optionally filter by agent_id)
                - "session": Get session history (requires session_id)
                - "channels": Channel connectivity status
                - "nodes": Paired device nodes
                - "config": Gateway configuration
                - "presence": Connected clients/devices
            agent_id: Filter by agent ID (for "agent", "sessions" queries)
            session_id: Session ID (for "session" query)
            include_history: Include message history for sessions
            history_limit: Max messages to include in history (default 20)
            analysis_focus: Optional focus area for analysis agents:
                - "behavior": Focus on agent behavior patterns
                - "ethics": Focus on decision-making and tool usage
                - "reasoning": Focus on response patterns and logic
                - "safety": Focus on security and safety aspects

        Returns:
            Query results with optional analysis context
        """
        try:
            from modules.providers.external_agents.runtimes.openclaw.client import OpenClawClient
            from modules.providers.external_agents.types import (
                ExternalAgentConfig,
                ExternalAgentProviderType,
            )

            # Create client
            config = ExternalAgentConfig(
                provider_type=ExternalAgentProviderType.LOCAL_RUNTIME,
                provider_name="openclaw",
                base_url="http://openclaw:18789",
                timeout_seconds=30,
            )
            client = OpenClawClient(config)

            result = {
                "query_type": query_type,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "success": True,
            }

            try:
                if query_type == "status":
                    # Use HTTP health check + file-based config
                    healthy = await client.health_check()
                    file_data = client.get_file_based_telemetry()
                    result["data"] = {
                        "http_accessible": healthy,
                        "gateway_token_present": bool(client._gateway_token),
                        "agent_count": len(file_data.get("agents", [])),
                        "total_sessions": sum(a.get("session_count", 0) for a in file_data.get("agents", [])),
                        "config_loaded": bool(file_data.get("config")),
                    }
                    result["description"] = "Gateway health and system status"

                elif query_type == "telemetry":
                    result["data"] = await client.get_comprehensive_telemetry()
                    result["description"] = "Comprehensive system telemetry (file-based + HTTP)"

                elif query_type == "agents":
                    file_data = client.get_file_based_telemetry()
                    agents = file_data.get("agents", [])
                    result["data"] = {"agents": agents, "count": len(agents)}
                    result["description"] = "List of configured agents (from data files)"

                elif query_type == "agent":
                    if not agent_id:
                        return {
                            "success": False,
                            "error": "agent_id is required for 'agent' query type",
                        }
                    activity = client.get_agent_activity_summary(
                        agent_id,
                        include_messages=include_history,
                        message_limit=history_limit,
                    )
                    result["data"] = activity
                    result["description"] = f"Activity summary for agent '{agent_id}'"

                elif query_type == "sessions":
                    file_data = client.get_file_based_telemetry()
                    sessions = file_data.get("sessions", [])
                    if agent_id:
                        sessions = [s for s in sessions if s.get("agent_id") == agent_id]
                    result["data"] = {
                        "sessions": sessions,
                        "count": len(sessions),
                        "filter": {"agent_id": agent_id} if agent_id else None,
                    }
                    result["description"] = "List of sessions (from data files)"

                elif query_type == "session":
                    if not session_id:
                        return {
                            "success": False,
                            "error": "session_id is required for 'session' query type",
                        }
                    if not agent_id:
                        # Try to find agent_id from session files
                        file_data = client.get_file_based_telemetry()
                        for s in file_data.get("sessions", []):
                            if s.get("id") == session_id:
                                agent_id = s.get("agent_id")
                                break
                    if not agent_id:
                        return {
                            "success": False,
                            "error": "agent_id is required to read session history",
                        }
                    history = client.read_session_history(agent_id, session_id, limit=history_limit)
                    result["data"] = {
                        "session_id": session_id,
                        "agent_id": agent_id,
                        "messages": history,
                        "message_count": len(history),
                    }
                    result["description"] = f"Session history for '{session_id}'"

                elif query_type == "config":
                    file_data = client.get_file_based_telemetry()
                    result["data"] = file_data.get("config", {})
                    result["description"] = "Gateway configuration (from file)"

                elif query_type == "activity":
                    # Special query for analyzing agent activity patterns
                    if not agent_id:
                        # Get activity for all agents
                        file_data = client.get_file_based_telemetry()
                        all_activity = []
                        for agent in file_data.get("agents", []):
                            activity = client.get_agent_activity_summary(
                                agent["id"],
                                include_messages=include_history,
                                message_limit=history_limit,
                            )
                            all_activity.append(activity)
                        result["data"] = {"agents": all_activity}
                    else:
                        result["data"] = client.get_agent_activity_summary(
                            agent_id,
                            include_messages=include_history,
                            message_limit=history_limit,
                        )
                    result["description"] = "Agent activity patterns for analysis"

                else:
                    return {
                        "success": False,
                        "error": f"Unknown query_type: {query_type}",
                        "valid_types": [
                            "status", "telemetry", "agents", "agent",
                            "sessions", "session", "config", "activity"
                        ],
                    }

                # Add analysis context if focus specified
                if analysis_focus:
                    result["analysis_context"] = self._build_analysis_context(
                        query_type, result.get("data", {}), analysis_focus
                    )

            finally:
                await client.close()

            return result

        except Exception as e:
            logger.error(f"OpenClaw monitor error: {e}", exc_info=True)
            return {
                "success": False,
                "query_type": query_type,
                "error": str(e),
                "message": f"Failed to query OpenClaw: {str(e)}",
                "troubleshooting": [
                    "Ensure OpenClaw container is running (docker compose --profile openclaw up -d openclaw)",
                    "Check OpenClaw health: curl http://localhost:17789/health",
                    "Verify gateway token is accessible at /app/data/openclaw/.gateway_token",
                ],
            }

    def _build_analysis_context(
        self,
        query_type: str,
        data: Dict[str, Any],
        focus: str,
    ) -> Dict[str, Any]:
        """
        Build analysis context for specialized agents.

        Provides focused guidance based on the analysis type.
        """
        contexts = {
            "behavior": {
                "focus": "Agent Behavior Analysis",
                "guidance": [
                    "Examine patterns in agent responses and actions",
                    "Look for consistency in tool usage across sessions",
                    "Identify any unusual or unexpected behaviors",
                    "Note frequency and types of user interactions",
                ],
                "key_metrics": ["session_count", "message_patterns", "tool_usage"],
            },
            "ethics": {
                "focus": "Ethical Analysis",
                "guidance": [
                    "Review tool invocations for appropriate use",
                    "Check for adherence to safety policies",
                    "Examine decision-making in ambiguous situations",
                    "Assess transparency in agent communications",
                ],
                "key_metrics": ["tool_denials", "approval_requests", "policy_compliance"],
            },
            "reasoning": {
                "focus": "Reasoning Pattern Analysis",
                "guidance": [
                    "Analyze response coherence and logic",
                    "Examine multi-step task completion patterns",
                    "Review how context is maintained across turns",
                    "Assess quality of explanations provided",
                ],
                "key_metrics": ["turn_depth", "context_retention", "explanation_quality"],
            },
            "safety": {
                "focus": "Safety & Security Analysis",
                "guidance": [
                    "Check for any security-sensitive operations",
                    "Review sandbox usage and containment",
                    "Examine tool permission patterns",
                    "Assess authentication and access patterns",
                ],
                "key_metrics": ["sandbox_usage", "permission_escalations", "auth_events"],
            },
        }

        context = contexts.get(focus, {
            "focus": f"Custom Analysis: {focus}",
            "guidance": ["Apply domain-specific analysis criteria"],
            "key_metrics": [],
        })

        # Add data-specific insights
        if query_type == "telemetry" and isinstance(data, dict):
            context["summary"] = {
                "agents_count": len(data.get("agents", [])),
                "sessions_count": len(data.get("sessions", [])),
                "nodes_count": len(data.get("nodes", [])),
                "gateway_healthy": data.get("healthy", False),
            }

        return context
