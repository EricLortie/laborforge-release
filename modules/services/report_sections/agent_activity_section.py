"""
Agent Activity Section Renderer

Comprehensive activity report for a specific agent or all agents platform-wide.
Provides detailed insights into:

- Agent profile and configuration
- Conversations handled
- Messages sent/received
- Tool usage patterns
- Memory creation
- Cost breakdown
- Error rates and health
- Skill executions
- Workflow executions
- Degradation events

Can be scoped to:
- Single agent (agent_id in config)
- Ecosystem (all agents in ecosystem)
- Platform (all agents across all ecosystems)
"""

import logging
from datetime import datetime
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func

from modules.services.report_sections.base import SectionMetadata, SectionResult
from modules.services.report_sections.registry import register_section
from modules.services.report_sections.entity_report_base import EntityReportBase

logger = logging.getLogger(__name__)


@register_section("agent_activity")
class AgentActivitySectionRenderer(EntityReportBase):
    """
    Agent-focused activity report renderer.

    Generates comprehensive activity reports for agents, including:
    - Agent profile info (name, model, provider, capabilities)
    - Conversation and message metrics
    - Tool usage patterns
    - Memory creation stats
    - Cost breakdown by provider
    - Error and health metrics
    - Skill execution stats
    - Workflow trigger stats
    - Degradation history
    """

    entity_type = "agent"

    metadata = SectionMetadata(
        name="agent_activity",
        display_name="Agent Activity Report",
        description="Comprehensive activity report for agents",
        default_priority=5,
        tags=["agent", "activity", "comprehensive", "audit"],
        applicable_report_types=["daily", "weekly", "monthly", "agent", "custom"],
    )

    def get_entity_id(self, config: Dict[str, Any]) -> Optional[int]:
        """Get agent_id from config."""
        return config.get("agent_id")

    def get_entity_name(self, db: Session, entity_id: int) -> str:
        """Get agent name."""
        from modules._models_core import Agent
        agent = db.query(Agent).filter(Agent.id == entity_id).first()
        return agent.name if agent else f"Agent {entity_id}"

    def get_sections(self) -> List[tuple]:
        """Define sections to gather for agent reports."""
        return [
            ("profile", "_get_agent_profile", {"exists": False}),
            ("conversations", "_get_conversations", {"total_conversations": 0, "total_messages": 0}),
            ("tool_calls", "_get_tool_calls", {"total_calls": 0, "success_rate": 0}),
            ("memories", "_get_memories", {"total_created": 0, "avg_importance": 0}),
            ("costs", "_get_costs", {"total_cost_usd": 0}),
            ("errors", "_get_errors", {"total_errors": 0, "total_warnings": 0}),
            ("skills", "_get_skills", {"total_executions": 0}),
            ("workflows", "_get_workflows", {"total_executions": 0}),
            ("degradation", "_get_degradation", {"current_state": None}),
            ("content", "_get_content_created", {"total_created": 0}),
            ("social", "_get_social_activity", {"total_posts": 0}),
        ]

    # ========================================================================
    # AGENT-SPECIFIC STAT METHODS
    # ========================================================================

    def _get_agent_profile(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get agent profile information."""
        if not agent_id:
            # Aggregated view - count agents
            from modules._models_core import Agent

            query = db.query(Agent)
            if not is_platform:
                query = query.filter(Agent.ecosystem_id == ecosystem_id)

            total = query.count()
            enabled = query.filter(Agent.enabled == True).count()
            system = query.filter(Agent.is_platform_agent == True).count()

            # Top agents by chat count
            top_by_chats = (
                query.order_by(Agent.chat_count.desc().nullslast())
                .limit(10)
                .all()
            )

            return {
                "exists": True,
                "mode": "aggregated",
                "total_agents": total,
                "enabled_agents": enabled,
                "system_agents": system,
                "top_agents_by_usage": [
                    {
                        "name": a.name,
                        "slug": a.slug,
                        "chat_count": a.chat_count or 0,
                        "model": a.model,
                        "provider": a.provider,
                    }
                    for a in top_by_chats if a.chat_count
                ],
            }

        # Single agent view
        from modules._models_core import Agent

        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            return {"exists": False, "error": "Agent not found"}

        return {
            "exists": True,
            "mode": "single",
            "id": agent.id,
            "name": agent.name,
            "slug": agent.slug,
            "persona": agent.persona,
            "model": agent.model,
            "provider": agent.provider,
            "capabilities": agent.capabilities or [],
            "tools": agent.tools or [],
            "enabled": agent.enabled,
            "is_platform_agent": agent.is_platform_agent,
            "ecosystem_id": agent.ecosystem_id,
            "created_at": agent.created_at.isoformat() if agent.created_at else None,
            "chat_count": agent.chat_count or 0,
            "view_count": agent.view_count or 0,
            "fork_count": agent.fork_count or 0,
            "listed": agent.listed,
            "access_level": agent.access_level,
            "chat_policy": agent.chat_policy,
        }

    def _get_conversations(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get conversation stats for agent(s)."""
        base = self._get_conversation_stats_for_agent(
            db, ecosystem_id, period_start, period_end, is_platform, agent_id
        )

        # Add unique users if single agent
        if agent_id:
            from modules._models_core import Conversation
            unique_users = (
                db.query(func.count(func.distinct(Conversation.created_by_user_id)))
                .filter(
                    Conversation.created_at >= period_start,
                    Conversation.created_at <= period_end,
                    Conversation.agent_id == agent_id,
                    Conversation.created_by_user_id.isnot(None),
                )
                .scalar() or 0
            )
            base["unique_users"] = unique_users

        return base

    def _get_tool_calls(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get tool call stats for agent(s)."""
        return self._get_tool_stats_for_agent(
            db, ecosystem_id, period_start, period_end, is_platform, agent_id
        )

    def _get_memories(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get memory stats for agent(s)."""
        return self._get_memory_stats_for_agent(
            db, ecosystem_id, period_start, period_end, is_platform, agent_id
        )

    def _get_costs(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get cost stats for agent(s)."""
        return self._get_cost_stats_for_agent(
            db, ecosystem_id, period_start, period_end, is_platform, agent_id
        )

    def _get_errors(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get error stats for agent(s)."""
        return self._get_error_stats_for_agent(
            db, ecosystem_id, period_start, period_end, is_platform, agent_id
        )

    def _get_skills(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get skill execution stats for agent(s)."""
        return self._get_skill_stats_for_agent(
            db, ecosystem_id, period_start, period_end, is_platform, agent_id
        )

    def _get_workflows(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get workflow stats for agent(s)."""
        return self._get_workflow_stats_for_agent(
            db, ecosystem_id, period_start, period_end, is_platform, agent_id
        )

    def _get_degradation(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get degradation stats for agent(s)."""
        return self._get_degradation_stats_for_agent(
            db, ecosystem_id, period_start, period_end, is_platform, agent_id
        )

    def _get_content_created(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get content created by agent(s)."""
        from modules._models_core import Content

        query = db.query(Content).filter(
            Content.uploaded_at >= period_start,
            Content.uploaded_at <= period_end,
        )
        if not is_platform:
            query = query.filter(Content.ecosystem_id == ecosystem_id)
        if agent_id:
            query = query.filter(Content.created_by_agent_id == agent_id)

        total_created = query.count()

        # By category
        by_category = (
            db.query(
                Content.category,
                func.count(Content.id).label("count")
            )
            .filter(
                Content.uploaded_at >= period_start,
                Content.uploaded_at <= period_end,
            )
        )
        if not is_platform:
            by_category = by_category.filter(Content.ecosystem_id == ecosystem_id)
        if agent_id:
            by_category = by_category.filter(Content.created_by_agent_id == agent_id)
        by_category = by_category.group_by(Content.category).all()

        return {
            "total_created": total_created,
            "by_category": {c.category or "uncategorized": c.count for c in by_category},
        }

    def _get_social_activity(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get social posts by agent(s)."""
        try:
            from modules.models.social import SocialPost, SocialReaction

            query = db.query(SocialPost).filter(
                SocialPost.created_at >= period_start,
                SocialPost.created_at <= period_end,
            )
            if not is_platform:
                query = query.filter(SocialPost.ecosystem_id == ecosystem_id)
            if agent_id:
                query = query.filter(SocialPost.author_agent_id == agent_id)

            total_posts = query.count()

            # Reactions received (on agent's posts)
            if agent_id:
                post_ids = [p.id for p in query.limit(1000).all()]
                reactions_received = 0
                if post_ids:
                    reactions_received = (
                        db.query(func.count(SocialReaction.id))
                        .filter(SocialReaction.post_id.in_(post_ids))
                        .scalar() or 0
                    )
            else:
                reactions_received = 0

            return {
                "total_posts": total_posts,
                "reactions_received": reactions_received,
            }
        except Exception as e:
            logger.debug(f"Social activity not available: {e}")
            return {"total_posts": 0, "reactions_received": 0}

    # ========================================================================
    # TOTALS & MARKDOWN
    # ========================================================================

    def _calculate_totals(self, modules: Dict[str, Any]) -> Dict[str, Any]:
        """Calculate aggregate totals."""
        return {
            "conversations": modules.get("conversations", {}).get("total_conversations", 0),
            "messages": modules.get("conversations", {}).get("total_messages", 0),
            "user_messages": modules.get("conversations", {}).get("user_messages", 0),
            "agent_messages": modules.get("conversations", {}).get("agent_messages", 0),
            "unique_users": modules.get("conversations", {}).get("unique_users", 0),
            "tool_calls": modules.get("tool_calls", {}).get("total_calls", 0),
            "tool_success_rate": modules.get("tool_calls", {}).get("success_rate", 0),
            "memories_created": modules.get("memories", {}).get("total_created", 0),
            "total_cost_usd": modules.get("costs", {}).get("total_cost_usd", 0),
            "total_input_tokens": modules.get("costs", {}).get("total_input_tokens", 0),
            "total_output_tokens": modules.get("costs", {}).get("total_output_tokens", 0),
            "errors": modules.get("errors", {}).get("total_errors", 0),
            "warnings": modules.get("errors", {}).get("total_warnings", 0),
            "skill_executions": modules.get("skills", {}).get("total_executions", 0),
            "workflow_executions": modules.get("workflows", {}).get("total_executions", 0),
            "content_created": modules.get("content", {}).get("total_created", 0),
            "social_posts": modules.get("social", {}).get("total_posts", 0),
        }

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        """Generate markdown report from data."""
        lines = []
        modules = data.get("modules", {})
        totals = data.get("totals", {})
        profile = modules.get("profile", {})

        # Header
        if profile.get("mode") == "single":
            lines.append(f"## Agent Activity Report: {profile.get('name', 'Unknown')}")
            lines.append(f"**Agent:** {profile.get('name')} (`{profile.get('slug')}`)")
            lines.append(f"**Model:** {profile.get('model') or 'Not configured'}")
            lines.append(f"**Provider:** {profile.get('provider') or 'Not configured'}")
            lines.append(f"**Status:** {'Enabled' if profile.get('enabled') else 'Disabled'}")
        else:
            scope = "Platform-wide" if data.get("ecosystem_id") is None else "Ecosystem"
            lines.append("## Agent Activity Report")
            lines.append(f"**Scope:** {scope}")
            if profile.get("total_agents"):
                lines.append(f"**Total Agents:** {profile.get('total_agents'):,} ({profile.get('enabled_agents', 0)} enabled)")

        lines.append(f"**Period:** {data['period_start'][:10]} to {data['period_end'][:10]}")
        lines.append("")

        # ===== EXECUTIVE SUMMARY =====
        lines.append("### Executive Summary")
        lines.append("")
        lines.append("| Metric | Value |")
        lines.append("|--------|-------|")
        lines.append(f"| Conversations | {totals.get('conversations', 0):,} |")
        lines.append(f"| Messages | {totals.get('messages', 0):,} |")
        if totals.get("unique_users"):
            lines.append(f"| Unique Users | {totals.get('unique_users', 0):,} |")
        lines.append(f"| Tool Calls | {totals.get('tool_calls', 0):,} ({totals.get('tool_success_rate', 0)}% success) |")
        lines.append(f"| Memories Created | {totals.get('memories_created', 0):,} |")
        lines.append(f"| Content Created | {totals.get('content_created', 0):,} |")
        if totals.get('total_cost_usd', 0) > 0:
            lines.append(f"| Total Cost | ${totals.get('total_cost_usd', 0):,.4f} |")
            lines.append(f"| Total Tokens | {totals.get('total_input_tokens', 0) + totals.get('total_output_tokens', 0):,} |")
        if totals.get('errors', 0) > 0:
            lines.append(f"| Errors | {totals.get('errors', 0):,} |")
        lines.append("")

        # ===== AGENT PROFILE (single agent mode) =====
        if profile.get("mode") == "single":
            lines.append("---")
            lines.append("### Agent Configuration")
            if profile.get("persona"):
                lines.append(f"**Persona:** {profile.get('persona')[:200]}...")
            if profile.get("capabilities"):
                caps = profile.get("capabilities", [])
                if caps:
                    lines.append(f"**Capabilities:** {', '.join(caps[:10])}")
            if profile.get("tools"):
                tools = profile.get("tools", [])
                if tools:
                    lines.append(f"**Tools:** {len(tools)} configured")
            lines.append(f"**Listed:** {'Yes' if profile.get('listed') else 'No'}")
            lines.append(f"**Access Level:** {profile.get('access_level', 'inherit')}")
            lines.append(f"**Chat Policy:** {profile.get('chat_policy', 'disabled')}")
            lines.append(f"**Created:** {profile.get('created_at', 'Unknown')[:10] if profile.get('created_at') else 'Unknown'}")
            lines.append("")
            lines.append("**Lifetime Stats:**")
            lines.append(f"- Chats: {profile.get('chat_count', 0):,}")
            lines.append(f"- Views: {profile.get('view_count', 0):,}")
            lines.append(f"- Forks: {profile.get('fork_count', 0):,}")
            lines.append("")

        # ===== TOP AGENTS (aggregated mode) =====
        if profile.get("mode") == "aggregated" and profile.get("top_agents_by_usage"):
            lines.append("---")
            lines.append("### Top Agents by Usage")
            lines.append("| Agent | Model | Provider | Chats |")
            lines.append("|-------|-------|----------|-------|")
            for a in profile.get("top_agents_by_usage", [])[:10]:
                lines.append(f"| {a['name']} | {a.get('model', 'N/A')} | {a.get('provider', 'N/A')} | {a['chat_count']:,} |")
            lines.append("")

        # ===== CONVERSATIONS =====
        convos = modules.get("conversations", {})
        if convos.get("total_conversations", 0) > 0:
            lines.append("---")
            lines.append("### Conversation Activity")
            lines.append(f"- **Conversations:** {convos['total_conversations']:,}")
            lines.append(f"- **Messages:** {convos['total_messages']:,}")
            lines.append(f"  - User: {convos.get('user_messages', 0):,}")
            lines.append(f"  - Agent: {convos.get('agent_messages', 0):,}")
            if convos.get("unique_users"):
                lines.append(f"- **Unique Users:** {convos['unique_users']:,}")
            lines.append("")

        # ===== TOOL USAGE =====
        tools = modules.get("tool_calls", {})
        if tools.get("total_calls", 0) > 0:
            lines.append("---")
            lines.append("### Tool Usage")
            lines.append(f"- **Total Calls:** {tools['total_calls']:,}")
            lines.append(f"- **Successful:** {tools.get('successful', 0):,}")
            lines.append(f"- **Failed:** {tools.get('failed', 0):,}")
            lines.append(f"- **Success Rate:** {tools['success_rate']}%")
            if tools.get("top_tools"):
                lines.append("\n**Most Used Tools:**")
                lines.append("| Tool | Calls | Avg Duration |")
                lines.append("|------|-------|--------------|")
                for t in tools["top_tools"][:10]:
                    lines.append(f"| `{t['name']}` | {t['count']:,} | {t.get('avg_duration_ms', 0):.0f}ms |")
            lines.append("")

        # ===== MEMORIES =====
        memories = modules.get("memories", {})
        if memories.get("total_created", 0) > 0:
            lines.append("---")
            lines.append("### Memory Creation")
            lines.append(f"- **Memories Created:** {memories['total_created']:,}")
            lines.append(f"- **Average Importance:** {memories.get('avg_importance', 0):.2f}")
            if memories.get("by_type"):
                lines.append("\n**By Type:**")
                for mtype, count in memories["by_type"].items():
                    lines.append(f"- {mtype}: {count:,}")
            lines.append("")

        # ===== CONTENT =====
        content = modules.get("content", {})
        if content.get("total_created", 0) > 0:
            lines.append("---")
            lines.append("### Content Created")
            lines.append(f"**Total:** {content['total_created']:,}")
            if content.get("by_category"):
                lines.append("\n| Category | Count |")
                lines.append("|----------|-------|")
                for cat, count in sorted(content["by_category"].items(), key=lambda x: x[1], reverse=True):
                    lines.append(f"| {cat} | {count:,} |")
            lines.append("")

        # ===== SOCIAL =====
        social = modules.get("social", {})
        if social.get("total_posts", 0) > 0:
            lines.append("---")
            lines.append("### Social Activity")
            lines.append(f"- **Posts:** {social['total_posts']:,}")
            if social.get("reactions_received"):
                lines.append(f"- **Reactions Received:** {social['reactions_received']:,}")
            lines.append("")

        # ===== SKILLS =====
        skills = modules.get("skills", {})
        if skills.get("total_executions", 0) > 0:
            lines.append("---")
            lines.append("### Skill Executions")
            lines.append(f"- **Total:** {skills['total_executions']:,}")
            lines.append(f"- **Success Rate:** {skills.get('success_rate', 0)}%")
            if skills.get("top_skills"):
                lines.append("\n**Top Skills:**")
                for s in skills["top_skills"][:5]:
                    lines.append(f"- {s['name']}: {s['count']} executions")
            lines.append("")

        # ===== WORKFLOWS =====
        workflows = modules.get("workflows", {})
        if workflows.get("total_executions", 0) > 0:
            lines.append("---")
            lines.append("### Workflow Executions")
            lines.append(f"- **Total:** {workflows['total_executions']:,}")
            lines.append(f"- **Success Rate:** {workflows.get('success_rate', 0)}%")
            lines.append(f"- **Completed:** {workflows.get('completed', 0):,} | **Failed:** {workflows.get('failed', 0):,}")
            if workflows.get('total_cost_usd', 0) > 0:
                lines.append(f"- **Workflow Cost:** ${workflows['total_cost_usd']:.4f}")
            if workflows.get("top_workflows"):
                lines.append("\n**Top Workflows:**")
                lines.append("| Workflow | Runs | Cost |")
                lines.append("|----------|------|------|")
                for w in workflows["top_workflows"][:5]:
                    lines.append(f"| {w['name']} | {w['count']:,} | ${w.get('cost', 0):.4f} |")
            lines.append("")

        # ===== COSTS =====
        costs = modules.get("costs", {})
        if costs.get("total_cost_usd", 0) > 0:
            lines.append("---")
            lines.append("### Cost Breakdown")
            lines.append(f"- **Total Cost:** ${costs['total_cost_usd']:.4f}")
            lines.append(f"- **Input Tokens:** {costs.get('total_input_tokens', 0):,}")
            lines.append(f"- **Output Tokens:** {costs.get('total_output_tokens', 0):,}")
            if costs.get("by_provider"):
                lines.append("\n**By Provider:**")
                lines.append("| Provider | Cost | Input Tokens | Output Tokens |")
                lines.append("|----------|------|--------------|---------------|")
                for p in sorted(costs["by_provider"], key=lambda x: x["cost_usd"], reverse=True):
                    lines.append(f"| {p['provider']} | ${p['cost_usd']:.4f} | {p['input_tokens']:,} | {p['output_tokens']:,} |")
            lines.append("")

        # ===== ERRORS =====
        errors = modules.get("errors", {})
        if errors.get("total_errors", 0) > 0 or errors.get("total_warnings", 0) > 0:
            lines.append("---")
            lines.append("### Errors & Warnings")
            lines.append(f"- **Errors:** {errors.get('total_errors', 0):,}")
            lines.append(f"- **Warnings:** {errors.get('total_warnings', 0):,}")
            if errors.get("top_errors"):
                lines.append("\n**Top Errors:**")
                for e in errors["top_errors"][:5]:
                    lines.append(f"- {e['message']}: {e['count']} occurrences")
            lines.append("")

        # ===== DEGRADATION =====
        degradation = modules.get("degradation", {})
        if degradation.get("current_state") or degradation.get("total_events", 0) > 0:
            lines.append("---")
            lines.append("### Health & Degradation")
            if degradation.get("current_state"):
                state = degradation["current_state"]
                lines.append(f"**Current Status:** {state.get('status', 'Unknown')}")
                if state.get("reason"):
                    lines.append(f"**Reason:** {state['reason']}")
                if state.get("consecutive_failures"):
                    lines.append(f"**Consecutive Failures:** {state['consecutive_failures']}")
            lines.append(f"\n**Events in Period:**")
            lines.append(f"- Degradations: {degradation.get('degradations', 0)}")
            lines.append(f"- Recoveries: {degradation.get('recoveries', 0)}")
            lines.append("")

        return "\n".join(lines)
