"""
Analytics MCP Server - Core Implementation

Cost tracking, performance metrics, and analytics for agents,
conversations, and ecosystems.

Migrated to standardized MCP framework.

Implements MCP 2025-11-25 specification with:
- Tool titles for human-readable display
- Annotations for behavior hints
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.context import resolve_ecosystem_id
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class AnalyticsServer(BaseMCPServer):
    """
    Analytics MCP Server implementation.

    Provides tools for collecting platform, ecosystem, and agent analytics
    including cost tracking and performance metrics.
    """

    SERVER_NAME = "analytics-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Cost tracking and performance analytics for agents"

    def _get_time_range(self, time_period: Optional[str] = None) -> timedelta:
        """Convert time period string to timedelta."""
        periods = {
            "1d": timedelta(days=1),
            "7d": timedelta(days=7),
            "30d": timedelta(days=30),
            "90d": timedelta(days=90),
        }
        return periods.get(time_period or "7d", timedelta(days=7))

    @mcp_tool(
        name="collect_platform_analytics",
        title="Platform Analytics",
        description=(
            "Live platform-wide analytics: counts and LLM cost in a chosen time "
            "window (1d / 7d / 30d / 90d). Runs ~7 COUNT queries against raw "
            "tables. For the common 7d-window case, prefer `read_platform_snapshot` "
            "— it returns the same shape from the pre-computed snapshot as a "
            "single JSON read. "
            "For arbitrary `hours` windows or extra fields (content / memories "
            "/ social posts), use `admin.get_activity_summary` instead."
        ),
        ui_resource="ui://analytics/dashboard",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _collect_platform_analytics(
        self,
        target_date: Optional[str] = None,
        time_period: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Collect platform-wide analytics data including all ecosystems."""
        from modules.models import (
            Ecosystem,
            Agent,
            Conversation,
            Message,
            Task,
            UnifiedCostRecord,
            MCPToolCallLog,
        )

        db = self._get_db_session()
        try:
            delta = self._get_time_range(time_period)
            cutoff = datetime.now(timezone.utc) - delta

            # Platform counts
            ecosystem_count = (
                db.query(func.count(Ecosystem.id))
                .filter(Ecosystem.is_active == True)
                .scalar()
                or 0
            )

            agent_count = (
                db.query(func.count(Agent.id)).filter(Agent.enabled == True).scalar()
                or 0
            )

            conversation_count = (
                db.query(func.count(Conversation.id))
                .filter(Conversation.created_at >= cutoff)
                .scalar()
                or 0
            )

            message_count = (
                db.query(func.count(Message.id))
                .filter(Message.created_at >= cutoff)
                .scalar()
                or 0
            )

            task_count = (
                db.query(func.count(Task.id))
                .filter(Task.created_at >= cutoff)
                .scalar()
                or 0
            )

            # Cost tracking
            total_cost = (
                db.query(func.sum(UnifiedCostRecord.cost_usd))
                .filter(
                    UnifiedCostRecord.created_at >= cutoff,
                    UnifiedCostRecord.modality == "llm",
                )
                .scalar()
                or 0.0
            )

            tool_calls = (
                db.query(func.count(MCPToolCallLog.id))
                .filter(MCPToolCallLog.timestamp >= cutoff)
                .scalar()
                or 0
            )

            return {
                "status": "success",
                "scope": "platform",
                "time_period": time_period or "7d",
                "analytics": {
                    "ecosystems": ecosystem_count,
                    "agents": agent_count,
                    "conversations": conversation_count,
                    "messages": message_count,
                    "tasks": task_count,
                    "total_llm_cost": round(float(total_cost), 4),
                    "tool_calls": tool_calls,
                },
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error collecting platform analytics: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="collect_ecosystem_analytics",
        title="Ecosystem Analytics",
        description=(
            "Live ecosystem analytics: counts and LLM cost in a chosen time "
            "window (1d / 7d / 30d / 90d). Runs ~5 COUNT queries against raw "
            "tables. For the common 7d-window case, prefer `read_ecosystem_snapshot` "
            "— it returns the same shape from the pre-computed snapshot as a "
            "single JSON read. "
            "For arbitrary `hours` windows or extra fields (content / memories "
            "/ social posts), use `admin.get_activity_summary(ecosystem_id=...)`."
        ),
        ui_resource="ui://analytics/metrics-card",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _collect_ecosystem_analytics(
        self,
        target_ecosystem_id: Optional[int] = None,
        target_date: Optional[str] = None,
        time_period: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Collect analytics for a specific ecosystem."""
        from modules.models import (
            Ecosystem,
            Agent,
            Conversation,
            Message,
            Task,
            UnifiedCostRecord,
        )

        # Resolve target_ecosystem_id (may be int, slug, or name)
        resolved_target = resolve_ecosystem_id(target_ecosystem_id) if target_ecosystem_id else None
        eco_id = resolved_target or ecosystem_id
        if not eco_id:
            return {"status": "error", "error": "ecosystem_id is required (provide ID, slug, or name)"}

        db = self._get_db_session()
        try:
            delta = self._get_time_range(time_period)
            cutoff = datetime.now(timezone.utc) - delta

            eco = db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()
            if not eco:
                return {"status": "error", "error": "Ecosystem not found"}

            agent_count = (
                db.query(func.count(Agent.id))
                .filter(Agent.ecosystem_id == eco_id, Agent.enabled == True)
                .scalar()
                or 0
            )

            conversation_count = (
                db.query(func.count(Conversation.id))
                .filter(
                    Conversation.ecosystem_id == eco_id,
                    Conversation.created_at >= cutoff,
                )
                .scalar()
                or 0
            )

            message_count = (
                db.query(func.count(Message.id))
                .join(Conversation, Message.conversation_id == Conversation.id)
                .filter(
                    Conversation.ecosystem_id == eco_id,
                    Message.created_at >= cutoff,
                )
                .scalar()
                or 0
            )

            task_count = (
                db.query(func.count(Task.id))
                .filter(Task.ecosystem_id == eco_id, Task.created_at >= cutoff)
                .scalar()
                or 0
            )

            # Cost tracking for ecosystem
            total_cost = (
                db.query(func.sum(UnifiedCostRecord.cost_usd))
                .filter(
                    UnifiedCostRecord.ecosystem_id == eco_id,
                    UnifiedCostRecord.created_at >= cutoff,
                    UnifiedCostRecord.modality == "llm",
                )
                .scalar()
                or 0.0
            )

            return {
                "status": "success",
                "scope": "ecosystem",
                "ecosystem_id": eco_id,
                "ecosystem_name": eco.name,
                "time_period": time_period or "7d",
                "analytics": {
                    "agents": agent_count,
                    "conversations": conversation_count,
                    "messages": message_count,
                    "tasks": task_count,
                    "total_llm_cost": round(float(total_cost), 4),
                },
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error collecting ecosystem analytics: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="collect_agent_analytics",
        title="Agent Analytics",
        description=(
            "Per-agent analytics in a fixed time window (1d / 7d / 30d / 90d). "
            "Counts of conversations, messages, tool calls, and LLM cost. "
            "Compared to `admin.get_agent_activity_summary`: this tool uses "
            "fixed window presets and is the leaner choice for plain analytics. "
            "Use `admin.get_agent_activity_summary` instead when you need an "
            "arbitrary `hours` window or extra fields (tool_success_rate, "
            "memories_created, agent metadata)."
        ),
        ui_resource="ui://analytics/metrics-card",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _collect_agent_analytics(
        self,
        target_agent_id: Optional[int] = None,
        target_date: Optional[str] = None,
        time_period: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Collect analytics for a specific agent."""
        from modules.models import Agent, Conversation, Message, UnifiedCostRecord, MCPToolCallLog

        target_id = target_agent_id or agent_id
        if not target_id:
            return {"status": "error", "error": "agent_id is required"}

        db = self._get_db_session()
        try:
            delta = self._get_time_range(time_period)
            cutoff = datetime.now(timezone.utc) - delta

            agent = db.query(Agent).filter(Agent.id == target_id).first()
            if not agent:
                return {"status": "error", "error": "Agent not found"}

            conversation_count = (
                db.query(func.count(Conversation.id))
                .filter(
                    Conversation.agent_id == target_id,
                    Conversation.created_at >= cutoff,
                )
                .scalar()
                or 0
            )

            message_count = (
                db.query(func.count(Message.id))
                .join(Conversation, Message.conversation_id == Conversation.id)
                .filter(
                    Conversation.agent_id == target_id,
                    Message.created_at >= cutoff,
                )
                .scalar()
                or 0
            )

            # Cost tracking for agent (UnifiedCostRecord has agent_id directly)
            total_cost = (
                db.query(func.sum(UnifiedCostRecord.cost_usd))
                .filter(
                    UnifiedCostRecord.agent_id == target_id,
                    UnifiedCostRecord.created_at >= cutoff,
                    UnifiedCostRecord.modality == "llm",
                )
                .scalar()
                or 0.0
            )

            tool_calls = (
                db.query(func.count(MCPToolCallLog.id))
                .filter(
                    MCPToolCallLog.agent_id == target_id,
                    MCPToolCallLog.timestamp >= cutoff,
                )
                .scalar()
                or 0
            )

            return {
                "status": "success",
                "scope": "agent",
                "agent_id": target_id,
                "agent_name": agent.name,
                "time_period": time_period or "7d",
                "analytics": {
                    "conversations": conversation_count,
                    "messages": message_count,
                    "total_llm_cost": round(float(total_cost), 4),
                    "tool_calls": tool_calls,
                },
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error collecting agent analytics: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="collect_all_ecosystem_analytics",
        description="Collect analytics for all ecosystems in the platform",
    )
    async def _collect_all_ecosystem_analytics(
        self,
        target_date: Optional[str] = None,
        time_period: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Collect analytics for all ecosystems in the platform."""
        from modules.models import Ecosystem, Agent, Conversation, UnifiedCostRecord

        db = self._get_db_session()
        try:
            delta = self._get_time_range(time_period)
            cutoff = datetime.now(timezone.utc) - delta

            ecosystems = (
                db.query(Ecosystem)
                .filter(Ecosystem.is_active == True)
                .order_by(Ecosystem.name)
                .all()
            )

            results = []
            for eco in ecosystems:
                agent_count = (
                    db.query(func.count(Agent.id))
                    .filter(Agent.ecosystem_id == eco.id, Agent.enabled == True)
                    .scalar()
                    or 0
                )

                conversation_count = (
                    db.query(func.count(Conversation.id))
                    .filter(
                        Conversation.ecosystem_id == eco.id,
                        Conversation.created_at >= cutoff,
                    )
                    .scalar()
                    or 0
                )

                total_cost = (
                    db.query(func.sum(UnifiedCostRecord.cost_usd))
                    .filter(
                        UnifiedCostRecord.ecosystem_id == eco.id,
                        UnifiedCostRecord.created_at >= cutoff,
                        UnifiedCostRecord.modality == "llm",
                    )
                    .scalar()
                    or 0.0
                )

                results.append(
                    {
                        "ecosystem_id": eco.id,
                        "ecosystem_name": eco.name,
                        "ecosystem_slug": eco.slug,
                        "agents": agent_count,
                        "conversations": conversation_count,
                        "total_llm_cost": round(float(total_cost), 4),
                    }
                )

            return {
                "status": "success",
                "scope": "all_ecosystems",
                "time_period": time_period or "7d",
                "ecosystems": results,
                "count": len(results),
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error collecting all ecosystem analytics: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="collect_all_agent_analytics",
        description="Collect analytics for all agents (optionally filtered by ecosystem)",
    )
    async def _collect_all_agent_analytics(
        self,
        target_date: Optional[str] = None,
        time_period: Optional[str] = None,
        target_ecosystem_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Collect analytics for all agents (optionally filtered by ecosystem)."""
        from modules.models import Agent, Conversation, UnifiedCostRecord

        # Resolve target_ecosystem_id (may be int, slug, or name)
        resolved_target = resolve_ecosystem_id(target_ecosystem_id) if target_ecosystem_id else None
        filter_eco_id = resolved_target or ecosystem_id

        db = self._get_db_session()
        try:
            delta = self._get_time_range(time_period)
            cutoff = datetime.now(timezone.utc) - delta

            query = db.query(Agent).filter(Agent.enabled == True)
            if filter_eco_id:
                query = query.filter(Agent.ecosystem_id == filter_eco_id)

            agents = query.order_by(Agent.name).limit(100).all()

            results = []
            for agent in agents:
                conversation_count = (
                    db.query(func.count(Conversation.id))
                    .filter(
                        Conversation.agent_id == agent.id,
                        Conversation.created_at >= cutoff,
                    )
                    .scalar()
                    or 0
                )

                # UnifiedCostRecord has agent_id directly - no join needed
                total_cost = (
                    db.query(func.sum(UnifiedCostRecord.cost_usd))
                    .filter(
                        UnifiedCostRecord.agent_id == agent.id,
                        UnifiedCostRecord.created_at >= cutoff,
                        UnifiedCostRecord.modality == "llm",
                    )
                    .scalar()
                    or 0.0
                )

                results.append(
                    {
                        "agent_id": agent.id,
                        "agent_name": agent.name,
                        "agent_slug": agent.slug,
                        "ecosystem_id": agent.ecosystem_id,
                        "conversations": conversation_count,
                        "total_llm_cost": round(float(total_cost), 4),
                    }
                )

            return {
                "status": "success",
                "scope": "all_agents",
                "time_period": time_period or "7d",
                "filter_ecosystem_id": filter_eco_id,
                "agents": results,
                "count": len(results),
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error collecting all agent analytics: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_cost_summary",
        description="Get cost tracking summary for LLM usage",
        ui_resource="ui://analytics/metrics-card"
    )
    async def _get_cost_summary(
        self,
        target_ecosystem_id: Optional[int] = None,
        target_agent_id: Optional[int] = None,
        time_period: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get cost tracking summary for LLM usage."""
        from modules.models import UnifiedCostRecord

        db = self._get_db_session()
        try:
            delta = self._get_time_range(time_period)
            cutoff = datetime.now(timezone.utc) - delta

            query = db.query(
                func.sum(UnifiedCostRecord.cost_usd).label("total_cost"),
                func.sum(UnifiedCostRecord.input_tokens).label("input_tokens"),
                func.sum(UnifiedCostRecord.output_tokens).label("output_tokens"),
                func.count(UnifiedCostRecord.id).label("request_count"),
            ).filter(
                UnifiedCostRecord.created_at >= cutoff,
                UnifiedCostRecord.modality == "llm",
            )

            # Apply filters - resolve target_ecosystem_id (may be int, slug, or name)
            resolved_target = resolve_ecosystem_id(target_ecosystem_id) if target_ecosystem_id else None
            eco_id = resolved_target or ecosystem_id
            if eco_id:
                query = query.filter(UnifiedCostRecord.ecosystem_id == eco_id)

            a_id = target_agent_id or agent_id
            if a_id:
                # UnifiedCostRecord has agent_id directly
                query = query.filter(UnifiedCostRecord.agent_id == a_id)

            result = query.first()

            # Get by model breakdown
            model_query = db.query(
                UnifiedCostRecord.model_name,
                func.sum(UnifiedCostRecord.cost_usd).label("cost"),
                func.count(UnifiedCostRecord.id).label("count"),
            ).filter(
                UnifiedCostRecord.created_at >= cutoff,
                UnifiedCostRecord.modality == "llm",
            )

            if eco_id:
                model_query = model_query.filter(UnifiedCostRecord.ecosystem_id == eco_id)
            if a_id:
                model_query = model_query.filter(UnifiedCostRecord.agent_id == a_id)

            model_breakdown = (
                model_query.group_by(UnifiedCostRecord.model_name)
                .order_by(func.sum(UnifiedCostRecord.cost_usd).desc())
                .limit(10)
                .all()
            )

            return {
                "status": "success",
                "time_period": time_period or "7d",
                "filter_ecosystem_id": eco_id,
                "filter_agent_id": a_id,
                "summary": {
                    "total_cost": round(float(result.total_cost or 0), 4),
                    "input_tokens": int(result.input_tokens or 0),
                    "output_tokens": int(result.output_tokens or 0),
                    "total_tokens": int(
                        (result.input_tokens or 0) + (result.output_tokens or 0)
                    ),
                    "request_count": int(result.request_count or 0),
                },
                "by_model": [
                    {
                        "model": m.model_name,
                        "cost": round(float(m.cost or 0), 4),
                        "requests": m.count,
                    }
                    for m in model_breakdown
                ],
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error getting cost summary: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_public_activity",
        description="Get recent public activity for an agent or ecosystem. Returns activity summary, recent events, and engagement metrics.",
    )
    async def _get_public_activity(
        self,
        entity_type: str,  # "agent" or "ecosystem"
        entity_slug: str,
        limit: int = 50,
        event_types: Optional[str] = None,  # Comma-separated list
        categories: Optional[str] = None,  # Comma-separated list
        days: int = 30,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get recent public activity for an agent or ecosystem.

        Args:
            entity_type: Type of entity - "agent" or "ecosystem"
            entity_slug: Slug of the agent or ecosystem
            limit: Maximum number of recent events to return (default 50)
            event_types: Comma-separated list of event types to filter
            categories: Comma-separated list of categories to filter
            days: Number of days to look back (default 30)

        Returns:
            Activity summary, recent items, and engagement metrics.
        """
        from modules.models import Agent, Ecosystem, AgentEvent
        from modules.schemas.activity import (
            ActivityTableItem,
            ActivitySummary,
            get_event_label,
        )

        # Define public activity types and categories
        PUBLIC_ACTIVITY_TYPES = {
            "social_post_created",
            "social_comment_added",
            "social_reaction",
            "content_uploaded",
            "content_processed",
            "document_uploaded",
            "document_processed",
            "summary_generated",
            "avatar_generated",
            "avatar_activated",
            "focus_changed",
        }

        PUBLIC_ACTIVITY_CATEGORIES = {
            "social",
            "content",
            "document",
            "summary",
            "avatar",
            "state",
        }

        db = self._get_db_session()
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(days=days)

            # Parse filter lists
            type_filter = None
            if event_types:
                type_filter = set(event_types.split(",")) & PUBLIC_ACTIVITY_TYPES
            else:
                type_filter = PUBLIC_ACTIVITY_TYPES

            category_filter = None
            if categories:
                category_filter = set(categories.split(",")) & PUBLIC_ACTIVITY_CATEGORIES

            # Get entity and build query based on type
            if entity_type == "agent":
                agent = db.query(Agent).filter(Agent.slug == entity_slug).first()
                if not agent:
                    return {"status": "error", "error": f"Agent '{entity_slug}' not found"}
                if not agent.listed:
                    return {"status": "error", "error": f"Agent '{entity_slug}' is not publicly listed"}

                query = db.query(AgentEvent).filter(
                    AgentEvent.agent_id == agent.id,
                    AgentEvent.event_type.in_(type_filter),
                    AgentEvent.timestamp >= cutoff,
                )
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
                agents_map = {agent.id: {"name": agent.name, "slug": agent.slug, "avatar_url": agent.avatar_url}}

            elif entity_type == "ecosystem":
                ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == entity_slug).first()
                if not ecosystem:
                    return {"status": "error", "error": f"Ecosystem '{entity_slug}' not found"}

                # Get listed agents
                listed_agents = db.query(Agent).filter(
                    Agent.ecosystem_id == ecosystem.id,
                    Agent.listed == True,
                ).all()
                listed_agent_ids = [a.id for a in listed_agents]

                if not listed_agent_ids:
                    return {
                        "status": "success",
                        "entity_type": entity_type,
                        "entity_slug": entity_slug,
                        "summary": {
                            "total_events": 0,
                            "events_by_category": {},
                            "events_by_type": {},
                            "most_recent_event": None,
                            "most_active_agent": None,
                        },
                        "recent_items": [],
                        "engagement_metrics": {},
                    }

                query = db.query(AgentEvent).filter(
                    AgentEvent.ecosystem_id == ecosystem.id,
                    AgentEvent.agent_id.in_(listed_agent_ids),
                    AgentEvent.event_type.in_(type_filter),
                    AgentEvent.timestamp >= cutoff,
                )
                agents_map = {
                    a.id: {"name": a.name, "slug": a.slug, "avatar_url": a.avatar_url}
                    for a in listed_agents
                }
            else:
                return {"status": "error", "error": f"Invalid entity_type: {entity_type}. Must be 'agent' or 'ecosystem'"}

            # Apply category filter
            if category_filter:
                query = query.filter(AgentEvent.category.in_(category_filter))

            # Get summary stats
            total_events = query.count()

            # Events by category
            category_counts = (
                db.query(AgentEvent.category, func.count(AgentEvent.id))
                .filter(
                    AgentEvent.id.in_(query.with_entities(AgentEvent.id).subquery().select())
                )
                .group_by(AgentEvent.category)
                .all()
            )
            events_by_category = {cat: count for cat, count in category_counts if cat}

            # Events by type
            type_counts = (
                db.query(AgentEvent.event_type, func.count(AgentEvent.id))
                .filter(
                    AgentEvent.id.in_(query.with_entities(AgentEvent.id).subquery().select())
                )
                .group_by(AgentEvent.event_type)
                .all()
            )
            events_by_type = {etype: count for etype, count in type_counts}

            # Most recent event
            most_recent = query.order_by(AgentEvent.timestamp.desc()).first()

            # Most active agent (for ecosystem view)
            most_active_agent = None
            if entity_type == "ecosystem":
                agent_counts = (
                    db.query(AgentEvent.agent_id, func.count(AgentEvent.id))
                    .filter(
                        AgentEvent.id.in_(query.with_entities(AgentEvent.id).subquery().select())
                    )
                    .group_by(AgentEvent.agent_id)
                    .order_by(func.count(AgentEvent.id).desc())
                    .first()
                )
                if agent_counts and agent_counts[0]:
                    agent_info = agents_map.get(agent_counts[0])
                    if agent_info:
                        most_active_agent = agent_info.get("slug")

            # Get recent events
            recent_events = (
                query.order_by(AgentEvent.timestamp.desc())
                .limit(limit)
                .all()
            )

            # Convert to items
            recent_items = []
            for event in recent_events:
                agent_info = agents_map.get(event.agent_id, {})
                safe_metadata = {}
                if event.event_metadata:
                    for key in ["title", "summary", "focus_text", "post_title", "content_title", "document_title"]:
                        if key in event.event_metadata:
                            safe_metadata[key] = event.event_metadata[key]

                description = event.title or event.summary
                if not description and safe_metadata:
                    description = (
                        safe_metadata.get("title")
                        or safe_metadata.get("post_title")
                        or safe_metadata.get("content_title")
                    )

                recent_items.append({
                    "id": event.id,
                    "timestamp": event.timestamp.isoformat() if event.timestamp else None,
                    "event_type": event.event_type,
                    "event_label": get_event_label(event.event_type),
                    "category": event.category or "other",
                    "description": description,
                    "agent_slug": agent_info.get("slug"),
                    "agent_name": agent_info.get("name"),
                    "agent_avatar_url": agent_info.get("avatar_url"),
                    "ecosystem_slug": ecosystem.slug if ecosystem else None,
                    "ecosystem_name": ecosystem.name if ecosystem else None,
                    "metadata": safe_metadata if safe_metadata else None,
                    "status": event.status,
                })

            # Engagement metrics
            engagement_metrics = {
                "social_posts": events_by_type.get("social_post_created", 0),
                "social_comments": events_by_type.get("social_comment_added", 0),
                "social_reactions": events_by_type.get("social_reaction", 0),
                "content_uploads": events_by_type.get("content_uploaded", 0) + events_by_type.get("document_uploaded", 0),
                "summaries_generated": events_by_type.get("summary_generated", 0),
                "avatar_events": events_by_type.get("avatar_generated", 0) + events_by_type.get("avatar_activated", 0),
            }

            return {
                "status": "success",
                "entity_type": entity_type,
                "entity_slug": entity_slug,
                "summary": {
                    "total_events": total_events,
                    "events_by_category": events_by_category,
                    "events_by_type": events_by_type,
                    "most_recent_event": most_recent.timestamp.isoformat() if most_recent and most_recent.timestamp else None,
                    "most_active_agent": most_active_agent,
                },
                "recent_items": recent_items,
                "engagement_metrics": engagement_metrics,
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error getting public activity: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="collect_federation_analytics",
        description="Collect ActivityPub federation analytics including inbox/outbox activity, followers, and instance health",
    )
    async def _collect_federation_analytics(
        self,
        time_period: Optional[str] = None,
        target_ecosystem_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Collect ActivityPub federation analytics.

        Returns metrics on:
        - Inbox activity (received activities by type)
        - Outbox activity (sent activities by type)
        - Follower counts
        - Remote instance interaction stats
        - Delivery success rates
        """
        from modules.models import (
            ActivityPubActor,
            ActivityPubInbox,
            ActivityPubOutbox,
            ActivityPubFollower,
            ActivityPubDelivery,
            FederationConfig,
        )

        resolved_target = resolve_ecosystem_id(target_ecosystem_id) if target_ecosystem_id else None
        filter_eco_id = resolved_target or ecosystem_id

        db = self._get_db_session()
        try:
            delta = self._get_time_range(time_period)
            cutoff = datetime.now(timezone.utc) - delta

            # Build actor filter if ecosystem specified
            actor_ids = None
            if filter_eco_id:
                actors = db.query(ActivityPubActor.id).filter(
                    ActivityPubActor.ecosystem_id == filter_eco_id
                ).all()
                actor_ids = [a.id for a in actors]

            # Inbox stats by activity type
            inbox_query = db.query(
                ActivityPubInbox.activity_type,
                func.count(ActivityPubInbox.id).label("count"),
            ).filter(ActivityPubInbox.created_at >= cutoff)

            if actor_ids:
                inbox_query = inbox_query.filter(
                    ActivityPubInbox.recipient_actor_id.in_(actor_ids)
                )

            inbox_by_type = dict(inbox_query.group_by(ActivityPubInbox.activity_type).all())

            # Inbox status breakdown
            inbox_status = dict(
                db.query(
                    ActivityPubInbox.status,
                    func.count(ActivityPubInbox.id),
                ).filter(ActivityPubInbox.created_at >= cutoff)
                .group_by(ActivityPubInbox.status)
                .all()
            )

            # Outbox stats by activity type
            outbox_query = db.query(
                ActivityPubOutbox.activity_type,
                func.count(ActivityPubOutbox.id).label("count"),
            ).filter(ActivityPubOutbox.created_at >= cutoff)

            if actor_ids:
                outbox_query = outbox_query.filter(
                    ActivityPubOutbox.sender_actor_id.in_(actor_ids)
                )

            outbox_by_type = dict(outbox_query.group_by(ActivityPubOutbox.activity_type).all())

            # Follower counts
            follower_query = db.query(func.count(ActivityPubFollower.id)).filter(
                ActivityPubFollower.status == 'accepted'
            )
            if actor_ids:
                follower_query = follower_query.filter(
                    ActivityPubFollower.followed_actor_id.in_(actor_ids)
                )
            total_followers = follower_query.scalar() or 0

            # Pending follow requests
            pending_follows = (
                db.query(func.count(ActivityPubFollower.id))
                .filter(
                    ActivityPubFollower.status == 'pending',
                )
                .scalar()
                or 0
            )

            # Delivery stats
            delivery_query = db.query(
                ActivityPubDelivery.status,
                func.count(ActivityPubDelivery.id),
            ).filter(ActivityPubDelivery.created_at >= cutoff)

            delivery_by_status = dict(delivery_query.group_by(ActivityPubDelivery.status).all())
            total_deliveries = sum(delivery_by_status.values())
            successful_deliveries = delivery_by_status.get("delivered", 0)
            delivery_rate = (
                round(successful_deliveries / total_deliveries * 100, 1)
                if total_deliveries > 0
                else 0.0
            )

            # Unique remote instances interacted with
            # Extract instance domain from sender_actor_uri (format: https://instance.com/...)
            remote_instances = (
                db.query(func.count(func.distinct(
                    func.split_part(ActivityPubInbox.sender_actor_uri, '/', 3)
                )))
                .filter(ActivityPubInbox.created_at >= cutoff)
                .scalar()
                or 0
            )

            # Blocked instances count
            from modules.models import FederationInstanceConfig
            blocked_count = (
                db.query(func.count(FederationInstanceConfig.id))
                .filter(FederationInstanceConfig.is_blocked == True)
                .scalar()
                or 0
            )

            # Active actors count
            active_actors = (
                db.query(func.count(ActivityPubActor.id))
                .filter(ActivityPubActor.private_key_pem.isnot(None))  # Has key = active
                .scalar()
                or 0
            )

            return {
                "status": "success",
                "scope": "federation",
                "time_period": time_period or "7d",
                "filter_ecosystem_id": filter_eco_id,
                "analytics": {
                    "active_actors": active_actors,
                    "total_followers": total_followers,
                    "pending_follow_requests": pending_follows,
                    "inbox": {
                        "total": sum(inbox_by_type.values()),
                        "by_type": inbox_by_type,
                        "by_status": inbox_status,
                    },
                    "outbox": {
                        "total": sum(outbox_by_type.values()),
                        "by_type": outbox_by_type,
                    },
                    "delivery": {
                        "total": total_deliveries,
                        "by_status": delivery_by_status,
                        "success_rate_percent": delivery_rate,
                    },
                    "remote_instances_contacted": remote_instances,
                    "blocked_instances": blocked_count,
                },
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error collecting federation analytics: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_actor_federation_stats",
        description="Get ActivityPub federation stats for a specific agent's actor",
    )
    async def _get_actor_federation_stats(
        self,
        target_agent_id: Optional[int] = None,
        time_period: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get federation stats for a specific agent's ActivityPub actor.

        Returns:
        - Actor profile information
        - Follower/following counts
        - Recent inbox/outbox activity
        - Delivery success metrics
        """
        from modules.models import (
            Agent,
            ActivityPubActor,
            ActivityPubInbox,
            ActivityPubOutbox,
            ActivityPubFollower,
            ActivityPubDelivery,
        )

        target_id = target_agent_id or agent_id
        if not target_id:
            return {"status": "error", "error": "agent_id is required"}

        db = self._get_db_session()
        try:
            delta = self._get_time_range(time_period)
            cutoff = datetime.now(timezone.utc) - delta

            # Get agent and actor
            agent = db.query(Agent).filter(Agent.id == target_id).first()
            if not agent:
                return {"status": "error", "error": "Agent not found"}

            actor = (
                db.query(ActivityPubActor)
                .filter(ActivityPubActor.agent_id == target_id)
                .first()
            )
            if not actor:
                return {
                    "status": "success",
                    "agent_id": target_id,
                    "agent_name": agent.name,
                    "federation_enabled": False,
                    "message": "Agent does not have an ActivityPub actor",
                }

            # Follower stats
            followers = (
                db.query(func.count(ActivityPubFollower.id))
                .filter(
                    ActivityPubFollower.followed_actor_id == actor.id,
                    ActivityPubFollower.status == 'accepted',
                )
                .scalar()
                or 0
            )

            following = (
                db.query(func.count(ActivityPubFollower.id))
                .filter(
                    ActivityPubFollower.follower_actor_id == actor.id,
                    ActivityPubFollower.status == 'accepted',
                )
                .scalar()
                or 0
            )

            # Recent inbox activity
            inbox_count = (
                db.query(func.count(ActivityPubInbox.id))
                .filter(
                    ActivityPubInbox.recipient_actor_id == actor.id,
                    ActivityPubInbox.created_at >= cutoff,
                )
                .scalar()
                or 0
            )

            inbox_by_type = dict(
                db.query(
                    ActivityPubInbox.activity_type,
                    func.count(ActivityPubInbox.id),
                )
                .filter(
                    ActivityPubInbox.recipient_actor_id == actor.id,
                    ActivityPubInbox.created_at >= cutoff,
                )
                .group_by(ActivityPubInbox.activity_type)
                .all()
            )

            # Recent outbox activity
            outbox_count = (
                db.query(func.count(ActivityPubOutbox.id))
                .filter(
                    ActivityPubOutbox.sender_actor_id == actor.id,
                    ActivityPubOutbox.created_at >= cutoff,
                )
                .scalar()
                or 0
            )

            outbox_by_type = dict(
                db.query(
                    ActivityPubOutbox.activity_type,
                    func.count(ActivityPubOutbox.id),
                )
                .filter(
                    ActivityPubOutbox.sender_actor_id == actor.id,
                    ActivityPubOutbox.created_at >= cutoff,
                )
                .group_by(ActivityPubOutbox.activity_type)
                .all()
            )

            # Delivery stats for this actor
            deliveries = (
                db.query(
                    ActivityPubDelivery.status,
                    func.count(ActivityPubDelivery.id),
                )
                .filter(
                    ActivityPubDelivery.outbox_entry_id.in_(
                        db.query(ActivityPubOutbox.id).filter(
                            ActivityPubOutbox.sender_actor_id == actor.id
                        )
                    ),
                    ActivityPubDelivery.created_at >= cutoff,
                )
                .group_by(ActivityPubDelivery.status)
                .all()
            )
            delivery_by_status = dict(deliveries)
            total_deliveries = sum(delivery_by_status.values())
            successful = delivery_by_status.get("delivered", 0)

            return {
                "status": "success",
                "agent_id": target_id,
                "agent_name": agent.name,
                "time_period": time_period or "7d",
                "federation_enabled": True,
                "actor": {
                    "ap_id": actor.ap_id,
                    "username": actor.username,
                    "created_at": actor.created_at.isoformat() if actor.created_at else None,
                },
                "social": {
                    "followers": followers,
                    "following": following,
                },
                "inbox": {
                    "total": inbox_count,
                    "by_type": inbox_by_type,
                },
                "outbox": {
                    "total": outbox_count,
                    "by_type": outbox_by_type,
                },
                "delivery": {
                    "total": total_deliveries,
                    "by_status": delivery_by_status,
                    "success_rate_percent": (
                        round(successful / total_deliveries * 100, 1)
                        if total_deliveries > 0
                        else 0.0
                    ),
                },
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error getting actor federation stats: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="read_platform_snapshot",
        title="Read Platform Snapshot",
        description=(
            "Fast read of the latest pre-computed platform dashboard snapshot "
            "(generated every 30 minutes by Celery beat). Returns the same metric "
            "shape as `collect_platform_analytics` for a 7-day window — but as a "
            "single JSON read instead of 7+ COUNT queries. Use this when you want "
            "current platform state and don't need a custom time window. "
            "For non-7d windows or up-to-the-second freshness, use "
            "`collect_platform_analytics` (live-computed)."
        ),
        ui_resource="ui://analytics/dashboard",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _read_platform_snapshot(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Read the latest platform dashboard snapshot."""
        from modules.services.dashboard_snapshot_service import DashboardSnapshotService

        db = self._get_db_session()
        try:
            service = DashboardSnapshotService(db)
            snapshot = service.get_latest_snapshot(scope="platform")
            if not snapshot:
                return {
                    "status": "error",
                    "error": (
                        "No platform snapshot exists yet. The Celery beat task "
                        "`dashboard-snapshot-every-30-minutes` may not have run, "
                        "or all runs failed. Fall back to "
                        "`collect_platform_analytics` for a live read."
                    ),
                }

            analytics, meta = self._extract_platform_analytics_from_snapshot(snapshot)
            return {
                "status": "success",
                "scope": "platform",
                "source": "snapshot",
                "time_period": "7d",
                "analytics": analytics,
                "snapshot": meta,
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error reading platform snapshot: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="read_ecosystem_snapshot",
        title="Read Ecosystem Snapshot",
        description=(
            "Fast read of the latest pre-computed ecosystem dashboard snapshot "
            "(generated every 30 minutes by Celery beat). Returns the same metric "
            "shape as `collect_ecosystem_analytics` for a 7-day window — but as a "
            "single JSON read instead of 5+ COUNT queries. Use this when you want "
            "current ecosystem state and don't need a custom time window. "
            "For non-7d windows or up-to-the-second freshness, use "
            "`collect_ecosystem_analytics` (live-computed)."
        ),
        ui_resource="ui://analytics/metrics-card",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.INSTANT,
    )
    async def _read_ecosystem_snapshot(
        self,
        target_ecosystem_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Read the latest ecosystem dashboard snapshot."""
        from modules.models import Ecosystem
        from modules.services.dashboard_snapshot_service import DashboardSnapshotService

        resolved_target = resolve_ecosystem_id(target_ecosystem_id) if target_ecosystem_id else None
        eco_id = resolved_target or ecosystem_id
        if not eco_id:
            return {"status": "error", "error": "ecosystem_id is required (provide ID, slug, or name)"}

        db = self._get_db_session()
        try:
            eco = db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()
            if not eco:
                return {"status": "error", "error": "Ecosystem not found"}

            service = DashboardSnapshotService(db)
            snapshot = service.get_latest_snapshot(scope="ecosystem", ecosystem_id=eco_id)
            if not snapshot:
                return {
                    "status": "error",
                    "error": (
                        f"No snapshot exists yet for ecosystem {eco_id}. The Celery "
                        "beat task fans out to per-ecosystem snapshots after the "
                        "platform snapshot completes; this ecosystem may have failed "
                        "or never been included. Fall back to "
                        "`collect_ecosystem_analytics` for a live read."
                    ),
                }

            analytics, meta = self._extract_ecosystem_analytics_from_snapshot(snapshot)
            return {
                "status": "success",
                "scope": "ecosystem",
                "source": "snapshot",
                "ecosystem_id": eco_id,
                "ecosystem_name": eco.name,
                "time_period": "7d",
                "analytics": analytics,
                "snapshot": meta,
                "collected_at": datetime.now(timezone.utc).isoformat(),
            }

        except Exception as e:
            logger.exception(f"Error reading ecosystem snapshot: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =====================================================================
    # Snapshot extraction helpers
    # =====================================================================

    def _extract_platform_analytics_from_snapshot(self, snapshot) -> tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Extract the analytics-tool-shaped fields from a platform snapshot.

        Maps the snapshot's heterogeneous JSON structure into the same flat shape
        that `collect_platform_analytics` returns, so callers can switch between
        the live and snapshot paths without restructuring code.

        Fields with all-time semantics (ecosystems, agents) come from `overview`.
        Fields with 7d-windowed semantics (conversations, messages, tool_calls,
        total_llm_cost) come from the snapshot's 7d windowed slices. `tasks`
        isn't stored in the snapshot — reported as None so the caller knows.

        Returns (analytics_dict, snapshot_metadata_dict).
        """
        data = snapshot.dashboard_data or {}
        overview = data.get("overview") or data.get("stats") or {}
        growth = data.get("growth") or {}
        costs_by_window = data.get("costsByWindow") or {}
        tool_stats_by_window = data.get("toolStatsByWindow") or {}

        costs_7d = costs_by_window.get("7d") or {}
        tool_stats_7d = tool_stats_by_window.get("7d") or {}
        tool_overview = (tool_stats_7d.get("overview") or {}) if isinstance(tool_stats_7d, dict) else {}
        tool_usage = (tool_stats_7d.get("usage_summary") or {}) if isinstance(tool_stats_7d, dict) else {}

        analytics = {
            # All-time counts
            "ecosystems": overview.get("total_ecosystems") or overview.get("ecosystems") or 0,
            "agents": overview.get("total_agents") or overview.get("enabled_agents") or 0,
            # 7d-windowed counts (from growth trends)
            "conversations": growth.get("conversations_new", 0),
            "messages": growth.get("messages_new", 0),
            # tasks isn't currently in the snapshot — surface as None so callers don't confuse 0 with "not measured"
            "tasks": None,
            # 7d cost + tool calls
            "total_llm_cost": round(float(costs_7d.get("llm") or costs_7d.get("total") or 0), 4),
            "tool_calls": int(
                tool_usage.get("total_calls")
                or tool_overview.get("total_calls")
                or 0
            ),
        }

        snapshot_at = snapshot.snapshot_at
        age_seconds = (datetime.now(timezone.utc) - snapshot_at).total_seconds() if snapshot_at else None

        meta = {
            "snapshot_id": snapshot.id,
            "snapshot_at": snapshot_at.isoformat() if snapshot_at else None,
            "age_seconds": int(age_seconds) if age_seconds is not None else None,
            "generation_time_ms": snapshot.generation_time_ms,
            # Surface a stale flag so callers can refuse to use old data
            "stale": (age_seconds is not None and age_seconds > 60 * 60),
        }
        return analytics, meta

    def _extract_ecosystem_analytics_from_snapshot(self, snapshot) -> tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Extract the analytics-tool-shaped fields from an ecosystem snapshot.

        Same approach as _extract_platform_analytics_from_snapshot.
        """
        data = snapshot.dashboard_data or {}
        overview = data.get("overview") or data.get("stats") or {}
        growth = data.get("growth") or {}
        costs_by_window = data.get("costsByWindow") or {}

        costs_7d = costs_by_window.get("7d") or {}

        analytics = {
            "agents": overview.get("total_agents") or overview.get("enabled_agents") or 0,
            "conversations": growth.get("conversations_new", 0),
            "messages": growth.get("messages_new", 0),
            "tasks": None,
            "total_llm_cost": round(float(costs_7d.get("llm") or costs_7d.get("total") or 0), 4),
        }

        snapshot_at = snapshot.snapshot_at
        age_seconds = (datetime.now(timezone.utc) - snapshot_at).total_seconds() if snapshot_at else None

        meta = {
            "snapshot_id": snapshot.id,
            "snapshot_at": snapshot_at.isoformat() if snapshot_at else None,
            "age_seconds": int(age_seconds) if age_seconds is not None else None,
            "generation_time_ms": snapshot.generation_time_ms,
            "stale": (age_seconds is not None and age_seconds > 60 * 60),
        }
        return analytics, meta

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Analytics MCP Server."""
        db = self._get_db_session()
        try:
            from sqlalchemy import text

            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": self.SERVER_NAME,
                "version": self.SERVER_VERSION,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "tools_count": len(self._tool_definitions),
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": self.SERVER_NAME,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        finally:
            db.close()
