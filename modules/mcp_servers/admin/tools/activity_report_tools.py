"""
Activity Report Tools Mixin

Provides MCP tools for generating comprehensive timeline activity reports.
Reports aggregate data across all platform modules (content, social, memories,
conversations, workflows, tool calls, etc.) over configurable time periods.

Reports can be:
- Generated ad-hoc for any time range
- Scoped to ecosystem or platform-wide
- Saved as Content documents for RAG discoverability
"""

import logging
from typing import Any, Dict, Optional
from datetime import datetime, timezone, timedelta

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class ActivityReportToolsMixin:
    """
    Mixin providing activity report generation tools.

    Tools:
        - generate_activity_report: Generate comprehensive timeline activity report
        - get_activity_summary: Quick activity summary for a period
        - list_available_reports: List previously generated reports
    """

    @mcp_tool()
    async def generate_activity_report(
        self,
        ecosystem_id: Optional[int] = None,
        report_type: str = "daily",
        period_start: Optional[str] = None,
        period_end: Optional[str] = None,
        platform_scope: bool = False,
        save_as_content: bool = True,
        include_llm_highlights: bool = False,
    ) -> Dict[str, Any]:
        """
        Generate a comprehensive timeline activity report.

        Aggregates activity data across all platform modules:
        - Content/documents created
        - Social posts and engagement
        - Agent memories
        - Conversations and messages
        - Workflow executions
        - Tool calls (MCP usage)
        - Ontology/knowledge graph updates
        - Cost metrics

        Args:
            ecosystem_id: Target ecosystem (required unless platform_scope=True)
            report_type: Type of report - daily, weekly, monthly, or custom
            period_start: Start of report period (ISO format). Defaults based on report_type.
            period_end: End of report period (ISO format). Defaults to now.
            platform_scope: If True, generate platform-wide report (admin only)
            save_as_content: Save report as Content document for RAG discoverability
            include_llm_highlights: Use LLM to generate narrative highlights

        Returns:
            Report data including totals, section data, and content_id if saved
        """
        try:
            from modules.database import SessionLocal
            from modules.services.report_sections import render_section
            from modules.constants import ADMIN_ECOSYSTEM_ID

            # Validate inputs
            if not platform_scope and not ecosystem_id:
                return {
                    "success": False,
                    "error": "Either ecosystem_id or platform_scope=True is required"
                }

            # Calculate period
            now = datetime.now(timezone.utc)
            if period_end:
                end = datetime.fromisoformat(period_end.replace('Z', '+00:00'))
            else:
                end = now

            if period_start:
                start = datetime.fromisoformat(period_start.replace('Z', '+00:00'))
            else:
                # Default periods
                if report_type == "daily":
                    start = end - timedelta(days=1)
                elif report_type == "weekly":
                    start = end - timedelta(weeks=1)
                elif report_type == "monthly":
                    start = end - timedelta(days=30)
                else:
                    start = end - timedelta(days=1)

            db = SessionLocal()
            try:
                target_ecosystem_id = ecosystem_id if not platform_scope else ADMIN_ECOSYSTEM_ID

                # Build config for the section
                section_config = {
                    "platform_scope": platform_scope,
                    "top_contributors_limit": 10,
                }

                # Render the timeline activity section
                result = await render_section(
                    "timeline_activity",
                    db=db,
                    ecosystem_id=target_ecosystem_id,
                    period_start=start,
                    period_end=end,
                    config=section_config,
                )

                response = {
                    "success": result.error is None,
                    "ecosystem_id": ecosystem_id,
                    "platform_scope": platform_scope,
                    "report_type": report_type,
                    "period_start": start.isoformat(),
                    "period_end": end.isoformat(),
                    "render_time_ms": result.render_time_ms,
                    "totals": result.data.get("totals", {}),
                    "top_contributors": result.data.get("top_contributors", [])[:5],
                    "modules": {
                        k: {
                            "total": v.get("total_created") or v.get("total_posts") or v.get("total_conversations") or v.get("total_executions") or v.get("total_calls") or v.get("total_events") or 0
                        }
                        for k, v in result.data.get("modules", {}).items()
                    },
                }

                # Save as content if requested - use ReportGenerationService
                if save_as_content and result.error is None:
                    from modules.services.report_generation_service import ReportGenerationService

                    service = ReportGenerationService(
                        db=db,
                        ecosystem_id=target_ecosystem_id,
                    )
                    # Generate report using the proper service
                    save_result = await service.generate_report(
                        report_type=report_type,
                        trigger="mcp_tool",
                    )
                    if save_result.get("status") == "success":
                        response["content_id"] = save_result.get("content_id")
                        response["report_id"] = save_result.get("report_id")
                        response["saved_as_content"] = True
                    elif save_result.get("status") == "exists":
                        response["content_id"] = save_result.get("content_id")
                        response["report_id"] = save_result.get("report_id")
                        response["saved_as_content"] = True
                        response["note"] = "Report already existed for this period"

                if result.error:
                    response["error"] = result.error

                # Include full markdown in response
                response["markdown"] = result.markdown

                return response

            finally:
                db.close()

        except Exception as e:
            logger.exception(f"Error generating activity report: {e}")
            return {
                "success": False,
                "error": str(e)
            }

    @mcp_tool()
    async def get_activity_summary(
        self,
        ecosystem_id: Optional[int] = None,
        hours: int = 24,
        platform_scope: bool = False,
    ) -> Dict[str, Any]:
        """
        Get a quick activity summary for the specified time period.

        This is a lighter-weight alternative to `generate_activity_report`
        that returns just the key totals without full markdown generation.

        Returns totals for content, memories, conversations, messages,
        social_posts, workflows, tool_calls.

        Compared to `analytics.collect_platform_analytics` and
        `analytics.collect_ecosystem_analytics`: those use fixed window
        presets (1d / 7d / 30d / 90d) and are leaner if you only want
        the analytics-typical fields. Use THIS tool when you need:
          - an arbitrary `hours` window (1, 6, 72, …)
          - totals for content / memories / social_posts (not in the
            analytics tools' response)

        For 7d-window analytics queries with the snapshot fast-path,
        prefer `analytics.read_platform_snapshot` or
        `analytics.read_ecosystem_snapshot`.

        Args:
            ecosystem_id: Target ecosystem (required unless platform_scope=True)
            hours: Number of hours to look back (default: 24)
            platform_scope: If True, get platform-wide summary

        Returns:
            Summary with totals for each module
        """
        try:
            from modules.database import SessionLocal
            from modules._models_core import (
                Content, AgentMemory, Conversation, Message,
                WorkflowExecution, MCPToolCallLog, AgentEvent
            )
            from modules.models.social import SocialPost
            from sqlalchemy import func

            if not platform_scope and not ecosystem_id:
                return {
                    "success": False,
                    "error": "Either ecosystem_id or platform_scope=True is required"
                }

            now = datetime.now(timezone.utc)
            start = now - timedelta(hours=hours)

            db = SessionLocal()
            try:
                def build_query(model, time_field="created_at"):
                    q = db.query(func.count(model.id)).filter(
                        getattr(model, time_field) >= start
                    )
                    if not platform_scope and hasattr(model, "ecosystem_id"):
                        q = q.filter(model.ecosystem_id == ecosystem_id)
                    return q.scalar() or 0

                # Quick counts (note different timestamp fields per model)
                content_count = build_query(Content, "uploaded_at")
                memory_count = build_query(AgentMemory)  # uses created_at
                conversation_count = build_query(Conversation)
                post_count = build_query(SocialPost)
                workflow_count = build_query(WorkflowExecution, "started_at")
                tool_call_count = build_query(MCPToolCallLog, "timestamp")

                # Messages (join through conversation)
                msg_query = db.query(func.count(Message.id)).join(Conversation).filter(
                    Message.created_at >= start
                )
                if not platform_scope:
                    msg_query = msg_query.filter(Conversation.ecosystem_id == ecosystem_id)
                message_count = msg_query.scalar() or 0

                return {
                    "success": True,
                    "ecosystem_id": ecosystem_id,
                    "platform_scope": platform_scope,
                    "period_hours": hours,
                    "period_start": start.isoformat(),
                    "period_end": now.isoformat(),
                    "totals": {
                        "content": content_count,
                        "memories": memory_count,
                        "conversations": conversation_count,
                        "messages": message_count,
                        "social_posts": post_count,
                        "workflows": workflow_count,
                        "tool_calls": tool_call_count,
                    }
                }

            finally:
                db.close()

        except Exception as e:
            logger.exception(f"Error getting activity summary: {e}")
            return {
                "success": False,
                "error": str(e)
            }

    @mcp_tool()
    async def list_activity_reports(
        self,
        ecosystem_id: Optional[int] = None,
        limit: int = 10,
    ) -> Dict[str, Any]:
        """
        List previously generated activity reports.

        Args:
            ecosystem_id: Filter by ecosystem (optional)
            limit: Maximum number of reports to return

        Returns:
            List of report metadata
        """
        try:
            from modules.database import SessionLocal
            from modules._models_core import ReportGeneration
            from sqlalchemy import desc

            db = SessionLocal()
            try:
                query = db.query(ReportGeneration)
                if ecosystem_id:
                    query = query.filter(ReportGeneration.ecosystem_id == ecosystem_id)

                reports = query.order_by(desc(ReportGeneration.generated_at)).limit(limit).all()

                return {
                    "success": True,
                    "count": len(reports),
                    "reports": [
                        {
                            "report_id": r.id,
                            "content_id": r.content_id,
                            "report_slug": r.report_slug,
                            "report_type": r.report_type,
                            "ecosystem_id": r.ecosystem_id,
                            "period_start": r.period_start.isoformat() if r.period_start else None,
                            "period_end": r.period_end.isoformat() if r.period_end else None,
                            "generated_at": r.generated_at.isoformat() if r.generated_at else None,
                            "status": r.status,
                            "metrics_summary": r.metrics_summary or {},
                        }
                        for r in reports
                    ]
                }

            finally:
                db.close()

        except Exception as e:
            logger.exception(f"Error listing activity reports: {e}")
            return {
                "success": False,
                "error": str(e)
            }

    @mcp_tool()
    async def generate_agent_activity_report(
        self,
        target_agent_id: Optional[int] = None,
        target_ecosystem_id: Optional[int] = None,
        report_type: str = "daily",
        period_start: Optional[str] = None,
        period_end: Optional[str] = None,
        platform_scope: bool = False,
        save_as_content: bool = False,
    ) -> Dict[str, Any]:
        """
        Generate a comprehensive activity report for agent(s).

        Provides detailed insights into agent performance and behavior:
        - Agent profile and configuration
        - Conversation and message metrics
        - Tool usage patterns
        - Memory creation stats
        - Cost breakdown by provider
        - Error and health metrics
        - Skill execution stats
        - Workflow trigger stats
        - Degradation history

        Args:
            target_agent_id: Specific agent to report on (None for all agents in scope)
            target_ecosystem_id: Target ecosystem (required unless platform_scope=True)
            report_type: Type of report - daily, weekly, monthly, or custom
            period_start: Start of report period (ISO format). Defaults based on report_type.
            period_end: End of report period (ISO format). Defaults to now.
            platform_scope: If True, include all agents across all ecosystems
            save_as_content: Save report as Content document for RAG discoverability

        Returns:
            Report data including totals, agent info, and detailed metrics
        """
        try:
            from modules.services.agent_activity_service import (
                generate_agent_activity_report,
                save_agent_report_as_content,
            )
            from modules.constants import ADMIN_ECOSYSTEM_ID

            # Validate inputs
            if not platform_scope and not target_ecosystem_id and not target_agent_id:
                return {
                    "success": False,
                    "error": "Provide target_agent_id, target_ecosystem_id, or platform_scope=True"
                }

            # Calculate period
            now = datetime.now(timezone.utc)
            if period_end:
                end = datetime.fromisoformat(period_end.replace('Z', '+00:00'))
            else:
                end = now

            if period_start:
                start = datetime.fromisoformat(period_start.replace('Z', '+00:00'))
            else:
                if report_type == "daily":
                    start = end - timedelta(days=1)
                elif report_type == "weekly":
                    start = end - timedelta(weeks=1)
                elif report_type == "monthly":
                    start = end - timedelta(days=30)
                else:
                    start = end - timedelta(days=1)

            # Get agent's ecosystem if not provided
            ecosystem_id = target_ecosystem_id
            if target_agent_id and not ecosystem_id:
                from modules.database import SessionLocal
                from modules._models_core import Agent
                db = SessionLocal()
                try:
                    agent = db.query(Agent).filter(Agent.id == target_agent_id).first()
                    if agent:
                        ecosystem_id = agent.ecosystem_id
                    else:
                        return {
                            "success": False,
                            "error": f"Agent {target_agent_id} not found"
                        }
                finally:
                    db.close()

            if not ecosystem_id:
                ecosystem_id = ADMIN_ECOSYSTEM_ID

            # Generate the report
            result = await generate_agent_activity_report(
                agent_id=target_agent_id,
                ecosystem_id=ecosystem_id,
                period_start=start,
                period_end=end,
                platform_scope=platform_scope,
            )

            response = {
                "success": result.get("success", False),
                "agent_id": target_agent_id,
                "ecosystem_id": ecosystem_id,
                "platform_scope": platform_scope,
                "report_type": report_type,
                "period_start": start.isoformat(),
                "period_end": end.isoformat(),
                "render_time_ms": result.get("render_time_ms", 0),
                "totals": result.get("metrics", {}) or result.get("data", {}).get("totals", {}),
                "profile": result.get("data", {}).get("modules", {}).get("profile", {}),
            }

            # Save as content if requested
            if save_as_content and result.get("success"):
                save_result = await save_agent_report_as_content(
                    agent_id=target_agent_id,
                    ecosystem_id=ecosystem_id,
                    report_data=result,
                    report_type=report_type,
                    period_start=start,
                    period_end=end,
                )
                if save_result.get("status") in ("created", "updated"):
                    response["content_id"] = save_result.get("content_id")
                    response["saved_as_content"] = True

            if result.get("error"):
                response["error"] = result.get("error")

            # Include full markdown in response
            response["markdown"] = result.get("markdown", "")

            return response

        except Exception as e:
            logger.exception(f"Error generating agent activity report: {e}")
            return {
                "success": False,
                "error": str(e)
            }

    @mcp_tool()
    async def get_agent_activity_summary(
        self,
        target_agent_id: int,
        hours: int = 24,
    ) -> Dict[str, Any]:
        """
        Get a quick activity summary for a specific agent.

        Returns conversations, messages_sent, tool_calls + tool_success_rate,
        memories_created, cost_usd, workflows_triggered, plus agent metadata
        (name, slug, enabled).

        Compared to `analytics.collect_agent_analytics`: that tool uses
        fixed window presets (1d / 7d / 30d / 90d) and is leaner if you
        only want plain analytics fields. Use THIS tool when you need:
          - an arbitrary `hours` window
          - tool_success_rate, memories_created, or agent metadata in
            the response (not in `analytics.collect_agent_analytics`)

        Args:
            target_agent_id: Agent to get summary for
            hours: Number of hours to look back (default: 24)

        Returns:
            Summary with totals for conversations, messages, tool calls, etc.
        """
        try:
            from modules.database import SessionLocal
            from modules._models_core import (
                Agent, Conversation, Message, MCPToolCallLog,
                AgentMemory, UnifiedCostRecord, WorkflowExecution
            )
            from sqlalchemy import func, and_

            now = datetime.now(timezone.utc)
            start = now - timedelta(hours=hours)

            db = SessionLocal()
            try:
                # Verify agent exists
                agent = db.query(Agent).filter(Agent.id == target_agent_id).first()
                if not agent:
                    return {
                        "success": False,
                        "error": f"Agent {target_agent_id} not found"
                    }

                # Conversations
                conv_count = db.query(func.count(Conversation.id)).filter(
                    Conversation.agent_id == target_agent_id,
                    Conversation.created_at >= start,
                ).scalar() or 0

                # Messages
                msg_count = (
                    db.query(func.count(Message.id))
                    .join(Conversation)
                    .filter(
                        Conversation.agent_id == target_agent_id,
                        Message.created_at >= start,
                        Message.role == "assistant",
                    )
                    .scalar() or 0
                )

                # Tool calls
                tool_count = db.query(func.count(MCPToolCallLog.id)).filter(
                    MCPToolCallLog.agent_id == target_agent_id,
                    MCPToolCallLog.timestamp >= start,
                ).scalar() or 0

                tool_success = db.query(func.count(MCPToolCallLog.id)).filter(
                    MCPToolCallLog.agent_id == target_agent_id,
                    MCPToolCallLog.timestamp >= start,
                    MCPToolCallLog.success == True,
                ).scalar() or 0

                # Memories
                memory_count = db.query(func.count(AgentMemory.id)).filter(
                    AgentMemory.entity_type == 'agent',
                    AgentMemory.entity_id == target_agent_id,
                    AgentMemory.created_at >= start,
                ).scalar() or 0

                # Cost
                total_cost = db.query(func.sum(UnifiedCostRecord.cost_usd)).filter(
                    UnifiedCostRecord.agent_id == target_agent_id,
                    UnifiedCostRecord.created_at >= start,
                ).scalar() or 0.0

                # Workflows don't have agent_id tracking - would need to parse input_state
                workflow_count = 0

                return {
                    "success": True,
                    "agent_id": target_agent_id,
                    "agent_name": agent.name,
                    "agent_slug": agent.slug,
                    "enabled": agent.enabled,
                    "period_hours": hours,
                    "period_start": start.isoformat(),
                    "period_end": now.isoformat(),
                    "totals": {
                        "conversations": conv_count,
                        "messages_sent": msg_count,
                        "tool_calls": tool_count,
                        "tool_success_rate": round(tool_success / tool_count * 100, 1) if tool_count > 0 else 100.0,
                        "memories_created": memory_count,
                        "cost_usd": round(float(total_cost), 4),
                        "workflows_triggered": workflow_count,
                    }
                }

            finally:
                db.close()

        except Exception as e:
            logger.exception(f"Error getting agent activity summary: {e}")
            return {
                "success": False,
                "error": str(e)
            }

    @mcp_tool()
    async def compare_agent_activity(
        self,
        target_agent_ids: list,
        hours: int = 24,
    ) -> Dict[str, Any]:
        """
        Compare activity metrics across multiple agents.

        Useful for understanding relative performance and workload distribution.

        Args:
            target_agent_ids: List of agent IDs to compare (max 10)
            hours: Number of hours to look back (default: 24)

        Returns:
            Comparison data with per-agent metrics
        """
        try:
            if len(target_agent_ids) > 10:
                return {
                    "success": False,
                    "error": "Maximum 10 agents can be compared at once"
                }

            if not target_agent_ids:
                return {
                    "success": False,
                    "error": "At least one agent_id is required"
                }

            results = []
            for agent_id in target_agent_ids:
                summary = await self.get_agent_activity_summary(target_agent_id=agent_id, hours=hours)
                if summary.get("success"):
                    results.append({
                        "agent_id": agent_id,
                        "agent_name": summary.get("agent_name"),
                        "enabled": summary.get("enabled"),
                        "totals": summary.get("totals", {}),
                    })
                else:
                    results.append({
                        "agent_id": agent_id,
                        "error": summary.get("error", "Failed to get summary"),
                    })

            # Calculate aggregates
            total_conversations = sum(r.get("totals", {}).get("conversations", 0) for r in results if "totals" in r)
            total_messages = sum(r.get("totals", {}).get("messages_sent", 0) for r in results if "totals" in r)
            total_cost = sum(r.get("totals", {}).get("cost_usd", 0) for r in results if "totals" in r)

            return {
                "success": True,
                "period_hours": hours,
                "agents_compared": len(target_agent_ids),
                "agents": results,
                "aggregates": {
                    "total_conversations": total_conversations,
                    "total_messages": total_messages,
                    "total_cost_usd": round(total_cost, 4),
                },
            }

        except Exception as e:
            logger.exception(f"Error comparing agent activity: {e}")
            return {
                "success": False,
                "error": str(e)
            }

    # =========================================================================
    # Agent Interaction Audit (the relational/graph view)
    #
    # The activity tools above answer "what did agent X do?". The trio
    # below answers "how did agents work together?" — the graph, pair
    # dives, and ecosystem-wide reports tying agents into workflows,
    # social activity, memories, jobs, and costs.
    #
    # Service-layer logic lives in
    # modules.services.agent_interaction_audit_service so the same
    # primitives can power HTTP endpoints or future report renderers
    # without going through MCP.
    # =========================================================================

    @mcp_tool()
    async def get_agent_interaction_graph(
        self,
        ecosystem_id: Optional[int] = None,
        hours: int = 24,
        min_edge_weight: int = 1,
    ) -> Dict[str, Any]:
        """Return the agent-interaction adjacency graph for a time window.

        Edges come from three independent signals: shared conversations
        (both agents joined the same conversation), direct messages
        (send_agent_message / send_message_to_agent / create_agent_task
        with the other as target), and shared workflow executions.

        Use this to answer "which agents collaborated?" Hubs and isolates
        are flagged so the caller can see the social topology at a
        glance.

        Args:
            ecosystem_id: Scope to one ecosystem; omit for platform-wide.
            hours: Look-back window (default 24).
            min_edge_weight: Drop edges below this total weight (default
                1 = keep everything). Useful for visualisation.

        Returns:
            {nodes, edges, hubs, isolates, stats} — see service-layer
            docstring for the full shape.
        """
        try:
            from modules.services.agent_interaction_audit_service import (
                get_agent_interaction_graph,
            )
            return get_agent_interaction_graph(
                ecosystem_id=ecosystem_id,
                hours=hours,
                min_edge_weight=min_edge_weight,
            )
        except Exception as e:
            logger.exception(f"Error building interaction graph: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_agent_pair_audit(
        self,
        agent_a_id: int,
        agent_b_id: int,
        hours: int = 24,
    ) -> Dict[str, Any]:
        """Deep dive on what two specific agents did together in the window.

        Returns shared conversations, A→B and B→A direct messages, joint
        workflow executions, shared social rooms, shared jobs, and
        memories one wrote about the other. Use this to investigate
        edges surfaced by ``get_agent_interaction_graph``.

        Args:
            agent_a_id: First agent's integer ID.
            agent_b_id: Second agent's integer ID.
            hours: Look-back window (default 24).
        """
        try:
            from modules.services.agent_interaction_audit_service import (
                get_agent_pair_audit,
            )
            return get_agent_pair_audit(
                agent_a_id=agent_a_id, agent_b_id=agent_b_id, hours=hours,
            )
        except Exception as e:
            logger.exception(f"Error building pair audit: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def generate_ecosystem_interaction_report(
        self,
        ecosystem_id: int,
        hours: int = 24,
    ) -> Dict[str, Any]:
        """Full-ecosystem interaction report.

        Combines the interaction graph with workflow activity, social
        rooms, memory writes, cost attribution, and active job context.
        Designed as the canonical "what happened in this ecosystem"
        payload — structured so downstream renderers can produce
        markdown / HTML / saved Content documents.

        Args:
            ecosystem_id: The ecosystem to report on.
            hours: Look-back window (default 24).
        """
        try:
            from modules.services.agent_interaction_audit_service import (
                generate_ecosystem_interaction_report,
            )
            return generate_ecosystem_interaction_report(
                ecosystem_id=ecosystem_id, hours=hours,
            )
        except Exception as e:
            logger.exception(f"Error generating ecosystem interaction report: {e}")
            return {"success": False, "error": str(e)}
