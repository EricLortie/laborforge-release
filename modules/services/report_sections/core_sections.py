"""
Core Report Section Renderers

Standard sections available for all ecosystem reports:
- conversations: Conversation activity metrics
- agents: Agent activity and performance
- social: Social posts, reactions, engagement
- content: Document uploads and processing
- workflows: Workflow executions
- costs: LLM cost tracking
- platform_health: Integrity check results
- organization: Delegation and role activity
- highlights: Summary highlights (heuristic-based)
"""

import logging
from datetime import datetime
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func

from modules.services.report_sections.base import (
    SectionRenderer,
    SectionMetadata,
    SectionResult,
)
from modules.services.report_sections.registry import register_section

logger = logging.getLogger(__name__)


@register_section("conversations")
class ConversationsSectionRenderer(SectionRenderer):
    """Render conversation activity metrics."""

    metadata = SectionMetadata(
        name="conversations",
        display_name="Conversations",
        description="Conversation and message activity metrics",
        default_priority=10,
        tags=["engagement", "core"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import Conversation, Message

        # Total conversations
        total_conversations = (
            db.query(func.count(Conversation.id))
            .filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.created_at >= period_start,
                Conversation.created_at <= period_end,
            )
            .scalar() or 0
        )

        # Total messages
        total_messages = (
            db.query(func.count(Message.id))
            .join(Conversation)
            .filter(
                Conversation.ecosystem_id == ecosystem_id,
                Message.created_at >= period_start,
                Message.created_at <= period_end,
            )
            .scalar() or 0
        )

        # Top active conversations
        top_n = config.get("include_top_n", 5)
        top_conversations = (
            db.query(
                Conversation.id,
                Conversation.title,
                func.count(Message.id).label("message_count"),
            )
            .join(Message)
            .filter(
                Conversation.ecosystem_id == ecosystem_id,
                Message.created_at >= period_start,
                Message.created_at <= period_end,
            )
            .group_by(Conversation.id, Conversation.title)
            .order_by(func.count(Message.id).desc())
            .limit(top_n)
            .all()
        )

        data = {
            "total_conversations": total_conversations,
            "total_messages": total_messages,
            "top_conversations": [
                {"id": c.id, "title": c.title or f"Conversation {c.id}", "messages": c.message_count}
                for c in top_conversations
            ],
        }

        markdown = self._render_markdown(data, config)
        metrics = self.extract_metrics(data)

        return SectionResult(name="conversations", data=data, markdown=markdown, metrics=metrics)

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Conversations",
            f"- **Total Conversations:** {data['total_conversations']}",
            f"- **Total Messages:** {data['total_messages']}",
        ]
        if data.get("top_conversations"):
            lines.append("\n**Most Active:**")
            for conv in data["top_conversations"][:5]:
                lines.append(f"- {conv['title']}: {conv['messages']} messages")
        lines.append("")
        return "\n".join(lines)

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "conversations": data["total_conversations"],
            "messages": data["total_messages"],
        }


@register_section("agents")
class AgentsSectionRenderer(SectionRenderer):
    """Render agent activity metrics."""

    metadata = SectionMetadata(
        name="agents",
        display_name="Agents",
        description="Agent activity and conversation participation",
        default_priority=20,
        tags=["core"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import Agent, Conversation

        # Active agents (enabled)
        active_agents = (
            db.query(func.count(Agent.id))
            .filter(Agent.ecosystem_id == ecosystem_id, Agent.enabled == True)
            .scalar() or 0
        )

        # Agents with conversations in period
        agents_with_activity = (
            db.query(func.count(func.distinct(Conversation.agent_id)))
            .filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.created_at >= period_start,
                Conversation.created_at <= period_end,
            )
            .scalar() or 0
        )

        # Agent conversation counts
        agent_activity = (
            db.query(
                Agent.id,
                Agent.name,
                func.count(Conversation.id).label("conversation_count"),
            )
            .outerjoin(
                Conversation,
                (Conversation.agent_id == Agent.id)
                & (Conversation.created_at >= period_start)
                & (Conversation.created_at <= period_end),
            )
            .filter(Agent.ecosystem_id == ecosystem_id, Agent.enabled == True)
            .group_by(Agent.id, Agent.name)
            .order_by(func.count(Conversation.id).desc())
            .limit(10)
            .all()
        )

        data = {
            "active_agents": active_agents,
            "agents_with_activity": agents_with_activity,
            "agent_activity": [
                {"id": a.id, "name": a.name, "conversations": a.conversation_count}
                for a in agent_activity
            ],
        }

        markdown = self._render_markdown(data, config)
        metrics = self.extract_metrics(data)

        return SectionResult(name="agents", data=data, markdown=markdown, metrics=metrics)

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Agents",
            f"- **Active Agents:** {data['active_agents']}",
            f"- **Agents with Activity:** {data['agents_with_activity']}",
        ]
        if data.get("agent_activity"):
            active_rows = [agent for agent in data["agent_activity"][:5] if agent["conversations"] > 0]
            if active_rows:
                lines.append("\n**Top Active Agents:**")
                for agent in active_rows:
                    lines.append(f"- {agent['name']}: {agent['conversations']} conversations")
        lines.append("")
        return "\n".join(lines)

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        return {"active_agents": data["active_agents"]}


@register_section("social")
class SocialSectionRenderer(SectionRenderer):
    """Render social activity metrics."""

    metadata = SectionMetadata(
        name="social",
        display_name="Social Activity",
        description="Posts, comments, and reactions",
        default_priority=30,
        tags=["engagement", "social"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import SocialPost, SocialReaction

        # Social posts
        total_posts = (
            db.query(func.count(SocialPost.id))
            .filter(
                SocialPost.ecosystem_id == ecosystem_id,
                SocialPost.created_at >= period_start,
                SocialPost.created_at <= period_end,
                SocialPost.parent_post_id.is_(None),
            )
            .scalar() or 0
        )

        # Comments (replies)
        total_comments = (
            db.query(func.count(SocialPost.id))
            .filter(
                SocialPost.ecosystem_id == ecosystem_id,
                SocialPost.created_at >= period_start,
                SocialPost.created_at <= period_end,
                SocialPost.parent_post_id.isnot(None),
            )
            .scalar() or 0
        )

        # Reactions
        total_reactions = (
            db.query(func.count(SocialReaction.id))
            .join(SocialPost)
            .filter(
                SocialPost.ecosystem_id == ecosystem_id,
                SocialReaction.created_at >= period_start,
                SocialReaction.created_at <= period_end,
            )
            .scalar() or 0
        )

        data = {
            "total_posts": total_posts,
            "total_comments": total_comments,
            "total_reactions": total_reactions,
            "engagement_score": total_posts + total_comments + total_reactions,
        }

        markdown = self._render_markdown(data, config)
        metrics = self.extract_metrics(data)

        return SectionResult(name="social", data=data, markdown=markdown, metrics=metrics)

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Social Activity",
            f"- **Posts:** {data['total_posts']}",
            f"- **Comments:** {data['total_comments']}",
            f"- **Reactions:** {data['total_reactions']}",
            "",
        ]
        return "\n".join(lines)

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "social_posts": data["total_posts"],
            "social_engagement": data["engagement_score"],
        }


@register_section("content")
class ContentSectionRenderer(SectionRenderer):
    """Render content/document metrics."""

    metadata = SectionMetadata(
        name="content",
        display_name="Content",
        description="Document uploads and processing status",
        default_priority=40,
        tags=["core"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import Content

        # New documents
        new_documents = (
            db.query(func.count(Content.id))
            .filter(
                Content.ecosystem_id == ecosystem_id,
                Content.uploaded_at >= period_start,
                Content.uploaded_at <= period_end,
            )
            .scalar() or 0
        )

        # Documents by processing status
        by_status = dict(
            db.query(Content.vector_processing_status, func.count(Content.id))
            .filter(
                Content.ecosystem_id == ecosystem_id,
                Content.uploaded_at >= period_start,
                Content.uploaded_at <= period_end,
            )
            .group_by(Content.vector_processing_status)
            .all()
        )

        data = {
            "new_documents": new_documents,
            "by_status": by_status,
            "completed": by_status.get("completed", 0),
            "processing": by_status.get("processing", 0),
            "failed": by_status.get("failed", 0),
        }

        markdown = self._render_markdown(data, config)
        metrics = self.extract_metrics(data)

        return SectionResult(name="content", data=data, markdown=markdown, metrics=metrics)

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Content",
            f"- **New Documents:** {data['new_documents']}",
            f"- **Processed:** {data['completed']}",
            f"- **Failed:** {data['failed']}",
            "",
        ]
        return "\n".join(lines)

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        return {"new_documents": data["new_documents"]}


@register_section("workflows")
class WorkflowsSectionRenderer(SectionRenderer):
    """Render workflow execution metrics."""

    metadata = SectionMetadata(
        name="workflows",
        display_name="Workflows",
        description="Workflow execution statistics",
        default_priority=50,
        tags=["automation"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import WorkflowExecution

        executions = (
            db.query(WorkflowExecution.status, func.count(WorkflowExecution.id))
            .filter(
                WorkflowExecution.ecosystem_id == ecosystem_id,
                WorkflowExecution.started_at >= period_start,
                WorkflowExecution.started_at <= period_end,
            )
            .group_by(WorkflowExecution.status)
            .all()
        )

        by_status = dict(executions)
        total = sum(by_status.values())

        data = {
            "total_executions": total,
            "completed": by_status.get("completed", 0),
            "failed": by_status.get("failed", 0),
            "running": by_status.get("running", 0),
            "success_rate": round(by_status.get("completed", 0) / total * 100, 1) if total > 0 else 0.0,
        }

        markdown = self._render_markdown(data, config)
        metrics = self.extract_metrics(data)

        return SectionResult(name="workflows", data=data, markdown=markdown, metrics=metrics)

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Workflows",
            f"- **Total Executions:** {data['total_executions']}",
            f"- **Completed:** {data['completed']}",
            f"- **Failed:** {data['failed']}",
            f"- **Success Rate:** {data['success_rate']}%",
            "",
        ]
        return "\n".join(lines)

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        return {"workflow_executions": data["total_executions"]}


@register_section("costs")
class CostsSectionRenderer(SectionRenderer):
    """Render LLM cost tracking metrics."""

    metadata = SectionMetadata(
        name="costs",
        display_name="Costs",
        description="LLM usage and cost tracking",
        default_priority=60,
        tags=["financial"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import UnifiedCostRecord

        # Total LLM costs
        total_cost = (
            db.query(func.sum(UnifiedCostRecord.cost_usd))
            .filter(
                UnifiedCostRecord.ecosystem_id == ecosystem_id,
                UnifiedCostRecord.created_at >= period_start,
                UnifiedCostRecord.created_at <= period_end,
                UnifiedCostRecord.modality == "llm",
            )
            .scalar() or 0.0
        )

        # Costs by model
        by_model = (
            db.query(
                UnifiedCostRecord.model_name,
                func.sum(UnifiedCostRecord.cost_usd).label("cost"),
                func.count(UnifiedCostRecord.id).label("requests"),
            )
            .filter(
                UnifiedCostRecord.ecosystem_id == ecosystem_id,
                UnifiedCostRecord.created_at >= period_start,
                UnifiedCostRecord.created_at <= period_end,
                UnifiedCostRecord.modality == "llm",
            )
            .group_by(UnifiedCostRecord.model_name)
            .order_by(func.sum(UnifiedCostRecord.cost_usd).desc())
            .limit(5)
            .all()
        )

        # Token counts
        token_stats = (
            db.query(
                func.sum(UnifiedCostRecord.input_tokens).label("input_tokens"),
                func.sum(UnifiedCostRecord.output_tokens).label("output_tokens"),
            )
            .filter(
                UnifiedCostRecord.ecosystem_id == ecosystem_id,
                UnifiedCostRecord.created_at >= period_start,
                UnifiedCostRecord.created_at <= period_end,
                UnifiedCostRecord.modality == "llm",
            )
            .first()
        )

        data = {
            "total_cost_usd": round(float(total_cost), 4),
            "by_model": [
                {"model": m.model_name, "cost": round(float(m.cost or 0), 4), "requests": m.requests}
                for m in by_model
            ],
            "input_tokens": int(token_stats.input_tokens or 0) if token_stats else 0,
            "output_tokens": int(token_stats.output_tokens or 0) if token_stats else 0,
        }

        markdown = self._render_markdown(data, config)
        metrics = self.extract_metrics(data)

        return SectionResult(name="costs", data=data, markdown=markdown, metrics=metrics)

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Costs",
            f"- **Total LLM Cost:** ${data['total_cost_usd']:.4f}",
            f"- **Input Tokens:** {data['input_tokens']:,}",
            f"- **Output Tokens:** {data['output_tokens']:,}",
        ]
        if data.get("by_model"):
            lines.append("\n**By Model:**")
            for model in data["by_model"][:5]:
                lines.append(f"- {model['model']}: ${model['cost']:.4f} ({model['requests']} requests)")
        lines.append("")
        return "\n".join(lines)

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        return {"total_cost_usd": data["total_cost_usd"]}


@register_section("organization")
class OrganizationSectionRenderer(SectionRenderer):
    """Render organizational structure activity."""

    metadata = SectionMetadata(
        name="organization",
        display_name="Organization",
        description="Role delegations and organizational activity",
        default_priority=70,
        tags=["governance"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import OrgRoleAssignment

        # Active delegations
        active_delegations = (
            db.query(func.count(OrgRoleAssignment.id))
            .filter(OrgRoleAssignment.ecosystem_id == ecosystem_id, OrgRoleAssignment.is_active == True)
            .scalar() or 0
        )

        # Delegations created in period
        new_delegations = (
            db.query(func.count(OrgRoleAssignment.id))
            .filter(
                OrgRoleAssignment.ecosystem_id == ecosystem_id,
                OrgRoleAssignment.created_at >= period_start,
                OrgRoleAssignment.created_at <= period_end,
            )
            .scalar() or 0
        )

        data = {
            "active_delegations": active_delegations,
            "new_delegations": new_delegations,
        }

        markdown = self._render_markdown(data, config)

        return SectionResult(name="organization", data=data, markdown=markdown, metrics={})

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        lines = [
            "## Organization",
            f"- **Active Delegations:** {data['active_delegations']}",
            f"- **New Delegations:** {data['new_delegations']}",
            "",
        ]
        return "\n".join(lines)


@register_section("platform_health")
class PlatformHealthSectionRenderer(SectionRenderer):
    """Render platform health from integrity checks."""

    metadata = SectionMetadata(
        name="platform_health",
        display_name="Platform Health",
        description="System integrity check results",
        default_priority=5,
        tags=["health", "operations"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        from modules.models import PlatformIntegrityReport

        # Get latest integrity report
        latest_report = (
            db.query(PlatformIntegrityReport)
            .filter(
                PlatformIntegrityReport.ecosystem_id == ecosystem_id,
                PlatformIntegrityReport.created_at >= period_start,
                PlatformIntegrityReport.created_at <= period_end,
            )
            .order_by(PlatformIntegrityReport.created_at.desc())
            .first()
        )

        if not latest_report:
            data = {"status": "no_data", "message": "No integrity reports in period"}
        else:
            data = {
                "status": latest_report.status,
                "summary": latest_report.summary,
                "check_count": len(latest_report.checks) if latest_report.checks else 0,
                "last_check_at": latest_report.created_at.isoformat(),
            }

        markdown = self._render_markdown(data, config)

        return SectionResult(name="platform_health", data=data, markdown=markdown, metrics={})

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        if data.get("status") == "no_data":
            return "## Platform Health\n\n*No integrity reports available*\n"

        lines = [
            "## Platform Health",
            f"- **Status:** {data.get('status', 'unknown')}",
            f"- **Checks Run:** {data.get('check_count', 0)}",
            "",
        ]
        return "\n".join(lines)


# Cap on LLM-rewritten highlights prose so a runaway response can't
# expand a few bullet points into a multi-page essay on the daily-
# report page. Matches the cap on welcome_narrative for the same reason.
_HIGHLIGHTS_MAX_PROSE_CHARS = 2000


@register_section("highlights")
class HighlightsSectionRenderer(SectionRenderer):
    """Generate key highlights for the report.

    Two rendering modes, switched per-report via `config["use_llm"]`:

    - `use_llm=False` (legacy): the deterministic heuristic path. Renders
      the bullet list verbatim. Cheap, predictable, zero LLM cost.
    - `use_llm=True`: same heuristic bullets are computed, then handed
      to a one-shot LLM call as input context with a tight system
      prompt asking for a 100-200 word natural-prose summary. The LLM
      result becomes the section body. On any LLM failure (no credits,
      provider down, empty response) the renderer falls back to the
      heuristic bullets — same fail-soft contract as `welcome_narrative`.

    The LLM path uses the report's `executor_agent_id` (threaded in by
    `_generate_sections`) to resolve which agent's model + credentials
    drive the rewrite. If no executor agent is pinned (the common
    scheduled case for tenant ecosystems whose `primary_agent_id` is
    unset), the renderer skips the LLM path and uses heuristics — we
    don't want to fabricate "the admin agent wrote these highlights"
    just because nobody specific was assigned.
    """

    metadata = SectionMetadata(
        name="highlights",
        display_name="Highlights",
        description="Key findings and summary (heuristic bullets, optionally rewritten as LLM prose)",
        default_priority=1,
        tags=["summary"],
    )

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        highlights = self._collect_heuristic_highlights(
            db=db,
            ecosystem_id=ecosystem_id,
            period_start=period_start,
            period_end=period_end,
        )

        max_items = config.get("max_items", 5)
        capped_highlights = highlights[:max_items]

        use_llm = bool(config.get("use_llm", False))
        # Executor priority:
        #   1. `executor_agent_id` from the section config (set by the
        #      welcome-snapshot path when it pre-resolves the primary agent)
        #   2. Lazy resolution of the ecosystem's primary agent (most
        #      tenant-ecosystem daily reports land here)
        #   3. Fall back to heuristics — the highlights LLM path is an
        #      enhancement, not a requirement
        executor_agent_id = config.get("executor_agent_id") or self._resolve_executor_agent_id(
            db=db, ecosystem_id=ecosystem_id
        )

        prose: Optional[str] = None
        prose_source = "heuristics"
        prose_error: Optional[str] = None
        if use_llm and capped_highlights and executor_agent_id:
            prose, prose_error = await self._maybe_rewrite_with_llm(
                db=db,
                ecosystem_id=ecosystem_id,
                agent_id=executor_agent_id,
                highlights=capped_highlights,
                max_tokens=int(config.get("max_tokens", 400) or 400),
            )
            if prose is not None:
                prose_source = "agent"

        data = {
            "highlights": capped_highlights,
            "prose": prose,
            "prose_source": prose_source,
            "prose_error": prose_error,
            "generated_by": prose_source,
        }

        markdown = self._render_markdown(data, config)
        return SectionResult(
            name="highlights",
            data=data,
            markdown=markdown,
            metrics={"agent_authored": prose_source == "agent"},
        )

    def _resolve_executor_agent_id(
        self,
        db: Session,
        ecosystem_id: int,
    ) -> Optional[int]:
        """Resolve which agent's credentials should fund the LLM rewrite.

        Reads `Ecosystem.primary_agent_id` (the canonical "voice" of the
        ecosystem). Returns None when no primary is configured — in that
        case the renderer falls back to the heuristic bullets rather
        than picking a random agent. This keeps cost attribution
        predictable: highlights LLM spend lands under the ecosystem's
        own primary agent, never under admin-fallback.
        """
        from modules.models import Agent, Ecosystem

        ecosystem = (
            db.query(Ecosystem)
            .filter(Ecosystem.id == ecosystem_id)
            .first()
        )
        if ecosystem is None or not ecosystem.primary_agent_id:
            return None
        primary = (
            db.query(Agent)
            .filter(
                Agent.id == ecosystem.primary_agent_id,
                Agent.is_active == True,  # noqa: E712
            )
            .first()
        )
        return primary.id if primary is not None else None

    def _collect_heuristic_highlights(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
    ) -> List[str]:
        """The deterministic bullet list — feeds both the legacy heuristic
        render and the LLM-rewrite path's input prompt."""
        from modules.models import Conversation, Message, UnifiedCostRecord

        highlights = []

        conv_count = (
            db.query(func.count(Conversation.id))
            .filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.created_at >= period_start,
                Conversation.created_at <= period_end,
            )
            .scalar() or 0
        )

        msg_count = (
            db.query(func.count(Message.id))
            .join(Conversation)
            .filter(
                Conversation.ecosystem_id == ecosystem_id,
                Message.created_at >= period_start,
                Message.created_at <= period_end,
            )
            .scalar() or 0
        )

        if conv_count > 0:
            highlights.append(f"{conv_count} conversations with {msg_count} total messages")

        total_cost = (
            db.query(func.sum(UnifiedCostRecord.cost_usd))
            .filter(
                UnifiedCostRecord.ecosystem_id == ecosystem_id,
                UnifiedCostRecord.created_at >= period_start,
                UnifiedCostRecord.created_at <= period_end,
                UnifiedCostRecord.modality == "llm",
            )
            .scalar() or 0.0
        )

        if total_cost > 0:
            highlights.append(f"${float(total_cost):.2f} in LLM costs")

        return highlights

    async def _maybe_rewrite_with_llm(
        self,
        db: Session,
        ecosystem_id: int,
        agent_id: int,
        highlights: List[str],
        max_tokens: int,
    ) -> tuple[Optional[str], Optional[str]]:
        """Try to rewrite the heuristic bullets as natural prose.

        Mirrors `welcome_narrative_section._maybe_render_with_llm`'s
        failure-mode discipline: every error path returns
        `(None, reason)` so the caller can either fall back silently
        or surface the reason in the rendered markdown.
        """
        try:
            from modules.providers.unified_model_resolver import (
                ModelResolutionScope,
                UnifiedModelResolver,
            )
            from modules.models import Agent
        except Exception as exc:
            return None, f"resolver import failed: {exc}"

        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if agent is None:
            return None, f"executor agent {agent_id} not found"

        try:
            resolver = UnifiedModelResolver()
            scope = ModelResolutionScope(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                capability="text_generation",
            )
            spec = resolver.resolve_model(scope)
        except Exception as exc:
            return None, f"model resolution failed: {exc}"

        system_prompt = (
            "You are summarising a report's highlights into a short paragraph "
            "of natural prose. You will be given a bullet list of numeric "
            "highlights computed from the report period; rewrite them as a "
            "single 100-200 word paragraph that reads naturally. Do not invent "
            "numbers or events that aren't in the bullets. Do not add a heading "
            "(the report template adds '## Highlights' above your text). Do "
            "not include AI disclaimers."
        )
        user_prompt = "Highlights to rewrite:\n" + "\n".join(f"- {h}" for h in highlights)

        try:
            from litellm import acompletion
            from modules.providers.litellm_cost_callback import call_context

            # Tag the call so the global litellm cost callback writes a
            # primary-attributed UnifiedCostRecord. Without this wrap, the
            # row lands with NULL agent/conversation and the
            # cost.attribution_quality integrity check flags it as orphan
            # even though we know exactly which agent/ecosystem produced
            # it. ``operation`` is bridged to ``task_id`` in
            # request_metadata by the callback so the predicate accepts it.
            with call_context(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                operation="report.highlights",
            ):
                response = await acompletion(
                    model=getattr(spec, "litellm_model", None) or getattr(spec, "model", ""),
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    api_key=(spec.overrides or {}).get("api_key"),
                    api_base=(spec.overrides or {}).get("api_base"),
                    extra_headers=(spec.overrides or {}).get("extra_headers"),
                    max_tokens=max_tokens,
                    temperature=0.4,
                    timeout=30,
                )
        except Exception as exc:
            return None, f"LLM call failed: {type(exc).__name__}: {exc}"

        try:
            text = response.choices[0].message.content or ""
        except (AttributeError, IndexError) as exc:
            return None, f"unexpected LLM response shape: {exc}"

        text = text.strip()
        if not text:
            return None, "empty LLM response"
        return text[:_HIGHLIGHTS_MAX_PROSE_CHARS], None

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        prose = data.get("prose")
        highlights = data.get("highlights") or []

        if not highlights and not prose:
            return ""

        lines = ["## Highlights"]
        if prose:
            # LLM-rewrite path: section body is the agent prose. The
            # heuristic bullets stay in `data["highlights"]` for the
            # metrics_summary + downstream consumers, but the markdown
            # is the more readable narrative.
            lines.append("")
            lines.append(prose)
        else:
            for highlight in highlights:
                lines.append(f"- {highlight}")
        lines.append("")
        return "\n".join(lines)
