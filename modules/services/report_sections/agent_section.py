"""
Agent-Specific Report Sections

Provides detailed agent performance, memory, and activity metrics
for agent-focused reports.
"""

import logging
from datetime import datetime
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func

from modules.services.report_sections.base import (
    SectionRenderer,
    SectionMetadata,
    SectionResult,
)
from modules.services.report_sections.registry import register_section

logger = logging.getLogger(__name__)


@register_section("agent_performance")
class AgentPerformanceSectionRenderer(SectionRenderer):
    """Render detailed agent performance metrics."""

    metadata = SectionMetadata(
        name="agent_performance",
        display_name="Agent Performance",
        description="Detailed agent activity, response times, and success rates",
        default_priority=15,
        default_enabled=False,  # Enable for agent-specific reports
        tags=["agents", "performance"],
        applicable_report_types=["daily", "weekly", "monthly", "agent"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import Agent, Conversation, Message, UnifiedCostRecord

        # Filter to specific agent if provided
        agent_id: Optional[int] = config.get("agent_id")

        # Build base query filters
        agent_filter = Agent.ecosystem_id == ecosystem_id
        if agent_id:
            agent_filter = agent_filter & (Agent.id == agent_id)

        # Get agents with conversation stats
        agent_stats = (
            db.query(
                Agent.id,
                Agent.name,
                Agent.slug,
                func.count(func.distinct(Conversation.id)).label("conversation_count"),
                func.count(Message.id).label("message_count"),
            )
            .outerjoin(
                Conversation,
                (Conversation.agent_id == Agent.id)
                & (Conversation.created_at >= period_start)
                & (Conversation.created_at <= period_end),
            )
            .outerjoin(
                Message,
                (Message.conversation_id == Conversation.id)
                & (Message.created_at >= period_start)
                & (Message.created_at <= period_end),
            )
            .filter(agent_filter, Agent.enabled == True)
            .group_by(Agent.id, Agent.name, Agent.slug)
            .order_by(func.count(Message.id).desc())
            .all()
        )

        # Get cost per agent (UnifiedCostRecord has agent_id directly)
        agent_costs = dict(
            db.query(UnifiedCostRecord.agent_id, func.sum(UnifiedCostRecord.cost_usd))
            .filter(
                UnifiedCostRecord.ecosystem_id == ecosystem_id,
                UnifiedCostRecord.created_at >= period_start,
                UnifiedCostRecord.created_at <= period_end,
                UnifiedCostRecord.modality == "llm",
            )
            .group_by(UnifiedCostRecord.agent_id)
            .all()
        )

        # Build agent details
        agents_data = []
        for agent in agent_stats:
            cost = float(agent_costs.get(agent.id, 0) or 0)
            agents_data.append({
                "id": agent.id,
                "name": agent.name,
                "slug": agent.slug,
                "conversations": agent.conversation_count,
                "messages": agent.message_count,
                "cost_usd": round(cost, 4),
                "avg_messages_per_conversation": (
                    round(agent.message_count / agent.conversation_count, 1)
                    if agent.conversation_count > 0 else 0
                ),
            })

        data = {
            "agent_count": len(agents_data),
            "total_conversations": sum(a["conversations"] for a in agents_data),
            "total_messages": sum(a["messages"] for a in agents_data),
            "total_cost": round(sum(a["cost_usd"] for a in agents_data), 4),
            "agents": agents_data,
        }

        markdown = self._render_markdown(data, config)
        metrics = self.extract_metrics(data)

        return SectionResult(name="agent_performance", data=data, markdown=markdown, metrics=metrics)

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Agent Performance",
            f"- **Agents Analyzed:** {data['agent_count']}",
            f"- **Total Conversations:** {data['total_conversations']}",
            f"- **Total Messages:** {data['total_messages']}",
            f"- **Total Cost:** ${data['total_cost']:.4f}",
        ]

        if data.get("agents"):
            lines.append("\n**Agent Breakdown:**")
            for agent in data["agents"][:10]:
                if agent["conversations"] > 0:
                    lines.append(
                        f"- **{agent['name']}**: {agent['conversations']} convs, "
                        f"{agent['messages']} msgs, ${agent['cost_usd']:.4f}"
                    )

        lines.append("")
        return "\n".join(lines)

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "agent_conversations": data["total_conversations"],
            "agent_messages": data["total_messages"],
            "agent_cost_usd": data["total_cost"],
        }


@register_section("agent_memory")
class AgentMemorySectionRenderer(SectionRenderer):
    """Render agent memory statistics."""

    metadata = SectionMetadata(
        name="agent_memory",
        display_name="Agent Memory",
        description="Memory entries, consolidation, and knowledge growth",
        default_priority=25,
        default_enabled=False,  # Enable for agent-specific reports
        tags=["agents", "memory"],
        applicable_report_types=["weekly", "monthly", "agent"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import MemoryEntry, Agent

        agent_id: Optional[int] = config.get("agent_id")

        # Memory entries created in period
        query = db.query(func.count(MemoryEntry.id)).filter(
            MemoryEntry.created_at >= period_start,
            MemoryEntry.created_at <= period_end,
        )
        if agent_id:
            query = query.filter(MemoryEntry.entity_id == str(agent_id), MemoryEntry.entity_type == "agent")

        new_memories = query.scalar() or 0

        # Memory by category
        category_query = (
            db.query(MemoryEntry.category, func.count(MemoryEntry.id))
            .filter(
                MemoryEntry.created_at >= period_start,
                MemoryEntry.created_at <= period_end,
            )
            .group_by(MemoryEntry.category)
        )
        if agent_id:
            category_query = category_query.filter(
                MemoryEntry.entity_id == str(agent_id),
                MemoryEntry.entity_type == "agent",
            )

        by_category = dict(category_query.all())

        # Total memories (running total)
        total_query = db.query(func.count(MemoryEntry.id))
        if agent_id:
            total_query = total_query.filter(
                MemoryEntry.entity_id == str(agent_id),
                MemoryEntry.entity_type == "agent",
            )
        total_memories = total_query.scalar() or 0

        data = {
            "new_memories": new_memories,
            "total_memories": total_memories,
            "by_category": by_category,
            "top_categories": sorted(by_category.items(), key=lambda x: x[1], reverse=True)[:5],
        }

        markdown = self._render_markdown(data, config)

        return SectionResult(name="agent_memory", data=data, markdown=markdown, metrics={})

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Agent Memory",
            f"- **New Memories:** {data['new_memories']}",
            f"- **Total Memories:** {data['total_memories']}",
        ]

        if data.get("top_categories"):
            lines.append("\n**By Category:**")
            for category, count in data["top_categories"]:
                lines.append(f"- {category}: {count}")

        lines.append("")
        return "\n".join(lines)


@register_section("agent_tools")
class AgentToolsSectionRenderer(SectionRenderer):
    """Render agent tool usage statistics."""

    metadata = SectionMetadata(
        name="agent_tools",
        display_name="Agent Tool Usage",
        description="MCP tool calls, success rates, and patterns",
        default_priority=35,
        default_enabled=False,
        tags=["agents", "tools", "mcp"],
        applicable_report_types=["weekly", "monthly", "agent"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import MCPToolCallLog

        agent_id: Optional[int] = config.get("agent_id")

        # Build base filter
        base_filter = [
            MCPToolCallLog.timestamp >= period_start,
            MCPToolCallLog.timestamp <= period_end,
        ]
        if agent_id:
            base_filter.append(MCPToolCallLog.agent_id == agent_id)

        # Total tool calls
        total_calls = (
            db.query(func.count(MCPToolCallLog.id))
            .filter(*base_filter)
            .scalar() or 0
        )

        # Successful calls
        successful_calls = (
            db.query(func.count(MCPToolCallLog.id))
            .filter(*base_filter, MCPToolCallLog.success == True)
            .scalar() or 0
        )

        # Top tools by usage
        top_tools = (
            db.query(
                MCPToolCallLog.tool_name,
                func.count(MCPToolCallLog.id).label("call_count"),
                func.sum(func.cast(MCPToolCallLog.success, db.bind.dialect.type_compiler.process(type(True)))).label("success_count"),
            )
            .filter(*base_filter)
            .group_by(MCPToolCallLog.tool_name)
            .order_by(func.count(MCPToolCallLog.id).desc())
            .limit(10)
            .all()
        )

        # Average duration
        avg_duration = (
            db.query(func.avg(MCPToolCallLog.duration_ms))
            .filter(*base_filter)
            .scalar()
        )

        data = {
            "total_calls": total_calls,
            "successful_calls": successful_calls,
            "failed_calls": total_calls - successful_calls,
            "success_rate": round(successful_calls / total_calls * 100, 1) if total_calls > 0 else 0.0,
            "avg_duration_ms": round(float(avg_duration or 0), 1),
            "top_tools": [
                {
                    "tool": t.tool_name,
                    "calls": t.call_count,
                    "success_rate": round((t.success_count or 0) / t.call_count * 100, 1) if t.call_count > 0 else 0,
                }
                for t in top_tools
            ],
        }

        markdown = self._render_markdown(data, config)
        metrics = self.extract_metrics(data)

        return SectionResult(name="agent_tools", data=data, markdown=markdown, metrics=metrics)

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Agent Tool Usage",
            f"- **Total Tool Calls:** {data['total_calls']}",
            f"- **Success Rate:** {data['success_rate']}%",
            f"- **Average Duration:** {data['avg_duration_ms']:.1f}ms",
        ]

        if data.get("top_tools"):
            lines.append("\n**Most Used Tools:**")
            for tool in data["top_tools"][:5]:
                lines.append(f"- {tool['tool']}: {tool['calls']} calls ({tool['success_rate']}% success)")

        lines.append("")
        return "\n".join(lines)

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "tool_calls": data["total_calls"],
            "tool_success_rate": data["success_rate"],
        }
