"""
Timeline Activity Section Renderer

Comprehensive report section that aggregates content creation and activity
across ALL platform modules/components over a time period. Provides a unified view of:

Core Activity:
- Content/documents created
- Social posts and engagement
- Agent memories
- Ontology entities
- Conversations and messages
- Workflow executions
- Tool calls (MCP usage)

Users & Agents:
- User activity (registrations, sessions)
- Agent activity (new, enabled/disabled)

Jobs & Tasks:
- Job executions and results
- Tasks created/completed
- Skill executions

Infrastructure:
- RAG/search operations and costs
- MCP server health
- VM provisioning
- Voice sessions

Engagement:
- Comments and reactions
- Notifications sent

Operational:
- Errors and warnings
- Bug reports
- Degradation events
- Cost metrics by provider

Can be scoped to platform-wide or ecosystem-specific reporting.
"""

import logging
from datetime import datetime
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, or_

from modules.services.report_sections.base import (
    SectionRenderer,
    SectionMetadata,
    SectionResult,
)
from modules.services.report_sections.registry import register_section

logger = logging.getLogger(__name__)


@register_section("timeline_activity")
class TimelineActivitySectionRenderer(SectionRenderer):
    """
    Comprehensive timeline activity section.

    Aggregates creation/activity data across all major platform components,
    organized by module and broken down by contributor (agent/user).
    """

    metadata = SectionMetadata(
        name="timeline_activity",
        display_name="Timeline Activity",
        description="Comprehensive activity report across all platform modules",
        default_priority=5,  # High priority - show near top
        tags=["comprehensive", "timeline", "activity", "core"],
        applicable_report_types=["daily", "weekly", "monthly", "custom"],
    )

    def _safe_get_stats(
        self,
        method_name: str,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        is_platform: bool,
        default: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Safely execute a stats method with error isolation and rollback."""
        # First ensure transaction is clean
        try:
            # Use a savepoint for proper isolation
            with db.begin_nested():
                method = getattr(self, method_name)
                result = method(db, ecosystem_id, period_start, period_end, is_platform)
                return result if result else default
        except Exception as e:
            logger.debug(f"Error in {method_name}: {e}")
            # Savepoint automatically rolled back on exception
            return default

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        """Render comprehensive timeline activity for the period."""

        # Check if this is a platform-wide report
        is_platform_report = config.get("platform_scope", False)

        data = {
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "ecosystem_id": ecosystem_id if not is_platform_report else None,
            "modules": {},
        }

        # Define section getters with their default empty values
        sections = [
            ("content", "_get_content_stats", {"total_created": 0, "by_category": {}, "top_agents": []}),
            ("social", "_get_social_stats", {"total_posts": 0, "total_reactions": 0, "top_posters": []}),
            ("memories", "_get_memory_stats", {"total_created": 0, "avg_importance": 0, "top_agents": []}),
            ("conversations", "_get_conversation_stats", {"total_conversations": 0, "total_messages": 0, "user_messages": 0, "agent_messages": 0, "top_agents": []}),
            ("workflows", "_get_workflow_stats", {"total_executions": 0, "completed": 0, "failed": 0, "success_rate": 0, "total_cost_usd": 0, "top_workflows": []}),
            ("tool_calls", "_get_tool_stats", {"total_calls": 0, "successful": 0, "success_rate": 0, "top_tools": [], "top_agents": []}),
            ("ontology", "_get_ontology_stats", {"total_entities": 0, "total_relationships": 0, "by_type": {}}),
            ("events", "_get_event_stats", {"total_events": 0, "by_category": {}}),
            ("users", "_get_user_stats", {"new_users": 0, "total_sessions": 0, "unique_active_users": 0, "new_memberships": 0}),
            ("agents", "_get_agent_stats", {"new_agents": 0, "agents_disabled": 0, "agents_recovered": 0, "total_active": 0}),
            ("jobs", "_get_job_stats", {"tasks_created": 0, "tasks_completed": 0, "tasks_failed": 0, "job_results": 0, "top_jobs": []}),
            ("skills", "_get_skill_stats", {"total_executions": 0, "successful": 0, "success_rate": 0, "top_skills": []}),
            ("rag", "_get_rag_stats", {"total_searches": 0, "search_cost_usd": 0, "documents_indexed": 0, "chunks_created": 0}),
            ("voice", "_get_voice_stats", {"total_sessions": 0, "total_duration_seconds": 0, "total_duration_minutes": 0}),
            ("engagement", "_get_engagement_stats", {"total_comments": 0, "total_reactions": 0, "reactions_by_type": {}}),
            ("errors", "_get_error_stats", {"total_errors": 0, "total_warnings": 0, "top_error_sources": []}),
            ("bugs", "_get_bug_report_stats", {"total_created": 0, "resolved": 0, "critical": 0, "by_status": {}}),
            ("costs", "_get_cost_stats", {"total_cost_usd": 0, "total_input_tokens": 0, "total_output_tokens": 0, "by_provider": []}),
            ("mcp_servers", "_get_mcp_server_stats", {"servers_running": 0, "servers_errored": 0, "servers_disabled": 0, "top_failing_servers": []}),
            ("notifications", "_get_notification_stats", {"total_created": 0, "total_deliveries": 0, "by_channel": {}}),
            ("vms", "_get_vm_stats", {"total_provisioned": 0, "running": 0, "terminated": 0}),
            ("trending_topics", "_get_trending_topics", {"total_entities_extracted": 0, "top_topics": [], "by_entity_type": {}, "type_distribution": {}}),
            ("conversation_insights", "_get_conversation_insights", {"conversations_analyzed": 0, "avg_sentiment": None, "avg_complexity": None, "top_keywords": [], "sentiment_distribution": {}, "key_insights_count": 0}),
        ]

        # Execute each section with error isolation
        for key, method_name, default in sections:
            data["modules"][key] = self._safe_get_stats(
                method_name, db, ecosystem_id, period_start, period_end, is_platform_report, default
            )

        # Calculate totals
        data["totals"] = self._calculate_totals(data["modules"])

        # Get top contributors (with error isolation via savepoint)
        try:
            with db.begin_nested():
                data["top_contributors"] = self._get_top_contributors(
                    db, ecosystem_id, period_start, period_end, is_platform_report, config
                )
        except Exception as e:
            logger.debug(f"Error getting top contributors: {e}")
            data["top_contributors"] = []

        # Generate markdown and metrics
        markdown = self._render_markdown(data, config)
        metrics = self.extract_metrics(data)

        return SectionResult(
            name="timeline_activity",
            data=data,
            markdown=markdown,
            metrics=metrics,
        )

    def _get_content_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get content/document creation stats."""
        from modules._models_core import Content, Agent

        # Content uses 'uploaded_at' not 'created_at'
        query = db.query(Content).filter(
            Content.uploaded_at >= period_start,
            Content.uploaded_at <= period_end,
        )
        if not is_platform:
            query = query.filter(Content.ecosystem_id == ecosystem_id)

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
        by_category = by_category.group_by(Content.category).all()

        # By agent
        by_agent = (
            db.query(
                Agent.name,
                func.count(Content.id).label("count")
            )
            .join(Agent, Content.created_by_agent_id == Agent.id)
            .filter(
                Content.uploaded_at >= period_start,
                Content.uploaded_at <= period_end,
            )
        )
        if not is_platform:
            by_agent = by_agent.filter(Content.ecosystem_id == ecosystem_id)
        by_agent = by_agent.group_by(Agent.name).order_by(func.count(Content.id).desc()).limit(5).all()

        # Distinct documents by FILENAME collapse re-import / re-ingestion
        # duplicates. Re-importing an archive inserts new rows with fresh
        # slugs and paths but the SAME filename, so a document imported 3x
        # shows as 3 rows. distinct(filename) is the honest document count;
        # the raw row count over-reports (observed: one ecosystem held 937
        # rows for 319 documents, ~2.9x). Null-filename rows each count once.
        distinct_named = db.query(func.count(func.distinct(Content.filename))).filter(
            Content.uploaded_at >= period_start,
            Content.uploaded_at <= period_end,
            Content.filename.isnot(None),
        )
        if not is_platform:
            distinct_named = distinct_named.filter(Content.ecosystem_id == ecosystem_id)
        distinct_files = (distinct_named.scalar() or 0) + query.filter(Content.filename.is_(None)).count()
        # Authored in a live agent conversation this period (vs imported,
        # uploaded, or job/seed-written). created_by_agent_id is NOT a reliable
        # "authored here" signal — imported archive rows carry it too — so key
        # on conversation origin instead.
        via_conversation = query.filter(Content.conversation_id.isnot(None)).count()

        return {
            "total_created": total_created,
            "distinct_files": distinct_files,
            "duplicate_rows": max(0, total_created - distinct_files),
            "via_conversation": via_conversation,
            "by_category": {c.category or "uncategorized": c.count for c in by_category},
            "top_agents": [{"name": a.name, "count": a.count} for a in by_agent],
        }

    def _get_social_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get social post and engagement stats."""
        from modules.models.social import SocialPost, SocialReaction
        from modules._models_core import Agent

        # Posts created
        post_query = db.query(SocialPost).filter(
            SocialPost.created_at >= period_start,
            SocialPost.created_at <= period_end,
        )
        if not is_platform:
            post_query = post_query.filter(SocialPost.ecosystem_id == ecosystem_id)

        total_posts = post_query.count()

        # Reactions
        reaction_query = db.query(func.count(SocialReaction.id)).filter(
            SocialReaction.created_at >= period_start,
            SocialReaction.created_at <= period_end,
        )
        # SocialReaction doesn't have ecosystem_id directly, join through post
        if not is_platform:
            reaction_query = reaction_query.join(
                SocialPost, SocialReaction.post_id == SocialPost.id
            ).filter(SocialPost.ecosystem_id == ecosystem_id)

        total_reactions = reaction_query.scalar() or 0

        # Top posters (SocialPost uses author_agent_id, not agent_id)
        top_posters = (
            db.query(
                Agent.name,
                func.count(SocialPost.id).label("count")
            )
            .join(Agent, SocialPost.author_agent_id == Agent.id)
            .filter(
                SocialPost.created_at >= period_start,
                SocialPost.created_at <= period_end,
            )
        )
        if not is_platform:
            top_posters = top_posters.filter(SocialPost.ecosystem_id == ecosystem_id)
        top_posters = top_posters.group_by(Agent.name).order_by(func.count(SocialPost.id).desc()).limit(5).all()

        return {
            "total_posts": total_posts,
            "total_reactions": total_reactions,
            "top_posters": [{"name": p.name, "count": p.count} for p in top_posters],
        }

    def _get_memory_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get agent memory creation stats."""
        from modules._models_core import AgentMemory, Agent

        # AgentMemory is the main memory model with agent association via entity_type/entity_id
        query = db.query(AgentMemory).filter(
            AgentMemory.created_at >= period_start,
            AgentMemory.created_at <= period_end,
        )
        if not is_platform:
            query = query.filter(AgentMemory.ecosystem_id == ecosystem_id)

        total_memories = query.count()

        # By agent (AgentMemory uses entity_type='agent' and entity_id for agent association)
        by_agent = (
            db.query(
                Agent.name,
                func.count(AgentMemory.id).label("count")
            )
            .join(Agent, and_(
                AgentMemory.entity_type == 'agent',
                AgentMemory.entity_id == Agent.id
            ))
            .filter(
                AgentMemory.created_at >= period_start,
                AgentMemory.created_at <= period_end,
            )
        )
        if not is_platform:
            by_agent = by_agent.filter(AgentMemory.ecosystem_id == ecosystem_id)
        by_agent = by_agent.group_by(Agent.name).order_by(func.count(AgentMemory.id).desc()).limit(5).all()

        # Average importance
        avg_importance = (
            db.query(func.avg(AgentMemory.importance_score))
            .filter(
                AgentMemory.created_at >= period_start,
                AgentMemory.created_at <= period_end,
            )
        )
        if not is_platform:
            avg_importance = avg_importance.filter(AgentMemory.ecosystem_id == ecosystem_id)
        avg_importance = avg_importance.scalar() or 0.0

        return {
            "total_created": total_memories,
            "avg_importance": round(float(avg_importance), 2),
            "top_agents": [{"name": a.name, "count": a.count} for a in by_agent],
        }

    def _get_conversation_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get conversation and message stats."""
        from modules._models_core import Conversation, Message, Agent

        # Conversations
        conv_query = db.query(Conversation).filter(
            Conversation.created_at >= period_start,
            Conversation.created_at <= period_end,
        )
        if not is_platform:
            conv_query = conv_query.filter(Conversation.ecosystem_id == ecosystem_id)
        total_conversations = conv_query.count()

        # Messages
        msg_query = db.query(Message).join(Conversation).filter(
            Message.created_at >= period_start,
            Message.created_at <= period_end,
        )
        if not is_platform:
            msg_query = msg_query.filter(Conversation.ecosystem_id == ecosystem_id)
        total_messages = msg_query.count()

        # User vs Agent messages
        user_messages = msg_query.filter(Message.role == "user").count()
        agent_messages = msg_query.filter(Message.role == "assistant").count()

        # Most active agents
        active_agents = (
            db.query(
                Agent.name,
                func.count(Message.id).label("count")
            )
            .join(Conversation, Message.conversation_id == Conversation.id)
            .join(Agent, Conversation.agent_id == Agent.id)
            .filter(
                Message.created_at >= period_start,
                Message.created_at <= period_end,
                Message.role == "assistant",
            )
        )
        if not is_platform:
            active_agents = active_agents.filter(Conversation.ecosystem_id == ecosystem_id)
        active_agents = active_agents.group_by(Agent.name).order_by(func.count(Message.id).desc()).limit(5).all()

        return {
            "total_conversations": total_conversations,
            "total_messages": total_messages,
            "user_messages": user_messages,
            "agent_messages": agent_messages,
            "top_agents": [{"name": a.name, "count": a.count} for a in active_agents],
        }

    def _get_workflow_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get workflow execution stats."""
        from modules._models_core import WorkflowExecution, LangGraphWorkflow

        query = db.query(WorkflowExecution).filter(
            WorkflowExecution.started_at >= period_start,
            WorkflowExecution.started_at <= period_end,
        )
        if not is_platform:
            query = query.filter(WorkflowExecution.ecosystem_id == ecosystem_id)

        total_executions = query.count()

        # By status
        completed = query.filter(WorkflowExecution.status == "completed").count()
        failed = query.filter(WorkflowExecution.status == "failed").count()

        # By workflow
        by_workflow = (
            db.query(
                LangGraphWorkflow.name,
                func.count(WorkflowExecution.id).label("count"),
                func.sum(WorkflowExecution.total_cost_usd).label("total_cost"),
            )
            .join(LangGraphWorkflow, WorkflowExecution.workflow_id == LangGraphWorkflow.id)
            .filter(
                WorkflowExecution.started_at >= period_start,
                WorkflowExecution.started_at <= period_end,
            )
        )
        if not is_platform:
            by_workflow = by_workflow.filter(WorkflowExecution.ecosystem_id == ecosystem_id)
        by_workflow = by_workflow.group_by(LangGraphWorkflow.name).order_by(func.count(WorkflowExecution.id).desc()).limit(5).all()

        # Total cost
        total_cost = (
            db.query(func.sum(WorkflowExecution.total_cost_usd))
            .filter(
                WorkflowExecution.started_at >= period_start,
                WorkflowExecution.started_at <= period_end,
            )
        )
        if not is_platform:
            total_cost = total_cost.filter(WorkflowExecution.ecosystem_id == ecosystem_id)
        total_cost = total_cost.scalar() or 0.0

        # Separate agent/user-triggered work from scheduled platform automation
        # (Incident Degradation Comms, Document Summarization, digests). Counting
        # those as "workflow runs / 100% success" overstates agent productivity.
        scheduled_executions = query.filter(
            WorkflowExecution.trigger_type.in_(["scheduled", "system"])
        ).count()

        return {
            "total_executions": total_executions,
            "agent_executions": max(0, total_executions - scheduled_executions),
            "scheduled_executions": scheduled_executions,
            "completed": completed,
            "failed": failed,
            "success_rate": round((completed / total_executions * 100) if total_executions > 0 else 0, 1),
            "total_cost_usd": round(float(total_cost), 2),
            "top_workflows": [
                {"name": w.name, "count": w.count, "cost": round(float(w.total_cost or 0), 2)}
                for w in by_workflow
            ],
        }

    def _get_tool_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get MCP tool call stats."""
        from modules._models_core import MCPToolCallLog, Agent

        query = db.query(MCPToolCallLog).filter(
            MCPToolCallLog.timestamp >= period_start,
            MCPToolCallLog.timestamp <= period_end,
        )
        if not is_platform:
            query = query.filter(MCPToolCallLog.ecosystem_id == ecosystem_id)

        total_calls = query.count()
        successful = query.filter(MCPToolCallLog.success == True).count()

        # By tool
        by_tool = (
            db.query(
                MCPToolCallLog.tool_name,
                func.count(MCPToolCallLog.id).label("count"),
                func.avg(MCPToolCallLog.duration_ms).label("avg_duration"),
            )
            .filter(
                MCPToolCallLog.timestamp >= period_start,
                MCPToolCallLog.timestamp <= period_end,
            )
        )
        if not is_platform:
            by_tool = by_tool.filter(MCPToolCallLog.ecosystem_id == ecosystem_id)
        by_tool = by_tool.group_by(MCPToolCallLog.tool_name).order_by(func.count(MCPToolCallLog.id).desc()).limit(10).all()

        # By agent
        by_agent = (
            db.query(
                Agent.name,
                func.count(MCPToolCallLog.id).label("count"),
            )
            .join(Agent, MCPToolCallLog.agent_id == Agent.id)
            .filter(
                MCPToolCallLog.timestamp >= period_start,
                MCPToolCallLog.timestamp <= period_end,
            )
        )
        if not is_platform:
            by_agent = by_agent.filter(MCPToolCallLog.ecosystem_id == ecosystem_id)
        by_agent = by_agent.group_by(Agent.name).order_by(func.count(MCPToolCallLog.id).desc()).limit(5).all()

        return {
            "total_calls": total_calls,
            "successful": successful,
            "success_rate": round((successful / total_calls * 100) if total_calls > 0 else 0, 1),
            "top_tools": [
                {"name": t.tool_name, "count": t.count, "avg_duration_ms": round(float(t.avg_duration or 0), 1)}
                for t in by_tool
            ],
            "top_agents": [{"name": a.name, "count": a.count} for a in by_agent],
        }

    def _get_ontology_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Optional[Dict[str, Any]]:
        """Get ontology/knowledge graph stats if available."""
        try:
            from modules.models.ontology import OntologyEntity, OntologyRelationship

            # Entities created
            entity_query = db.query(OntologyEntity).filter(
                OntologyEntity.created_at >= period_start,
                OntologyEntity.created_at <= period_end,
            )
            if not is_platform:
                entity_query = entity_query.filter(OntologyEntity.ecosystem_id == ecosystem_id)
            total_entities = entity_query.count()

            # By type
            by_type = (
                db.query(
                    OntologyEntity.entity_type,
                    func.count(OntologyEntity.id).label("count")
                )
                .filter(
                    OntologyEntity.created_at >= period_start,
                    OntologyEntity.created_at <= period_end,
                )
            )
            if not is_platform:
                by_type = by_type.filter(OntologyEntity.ecosystem_id == ecosystem_id)
            by_type = by_type.group_by(OntologyEntity.entity_type).all()

            # Relationships
            rel_query = db.query(OntologyRelationship).filter(
                OntologyRelationship.created_at >= period_start,
                OntologyRelationship.created_at <= period_end,
            )
            if not is_platform:
                rel_query = rel_query.filter(OntologyRelationship.ecosystem_id == ecosystem_id)
            total_relationships = rel_query.count()

            return {
                "total_entities": total_entities,
                "total_relationships": total_relationships,
                "by_type": {t.entity_type: t.count for t in by_type},
            }
        except Exception as e:
            logger.debug(f"Ontology stats not available: {e}")
            return None

    def _get_event_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get unified event timeline stats."""
        from modules._models_core import AgentEvent

        query = db.query(AgentEvent).filter(
            AgentEvent.timestamp >= period_start,
            AgentEvent.timestamp <= period_end,
        )
        if not is_platform:
            query = query.filter(AgentEvent.ecosystem_id == ecosystem_id)

        total_events = query.count()

        # By category
        by_category = (
            db.query(
                AgentEvent.category,
                func.count(AgentEvent.id).label("count")
            )
            .filter(
                AgentEvent.timestamp >= period_start,
                AgentEvent.timestamp <= period_end,
            )
        )
        if not is_platform:
            by_category = by_category.filter(AgentEvent.ecosystem_id == ecosystem_id)
        by_category = by_category.group_by(AgentEvent.category).all()

        return {
            "total_events": total_events,
            "by_category": {c.category or "uncategorized": c.count for c in by_category},
        }

    def _get_user_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get user activity stats."""
        try:
            from modules._models_core import User, UserSession, UserEcosystemMembership

            # New users registered
            new_users_query = db.query(User).filter(
                User.created_at >= period_start,
                User.created_at <= period_end,
            )
            new_users = new_users_query.count()

            # Active sessions
            session_query = db.query(UserSession).filter(
                UserSession.created_at >= period_start,
                UserSession.created_at <= period_end,
            )
            total_sessions = session_query.count()

            # Unique users with sessions
            unique_users = db.query(func.count(func.distinct(UserSession.user_id))).filter(
                UserSession.created_at >= period_start,
                UserSession.created_at <= period_end,
            ).scalar() or 0

            # New ecosystem memberships
            membership_query = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.created_at >= period_start,
                UserEcosystemMembership.created_at <= period_end,
            )
            if not is_platform:
                membership_query = membership_query.filter(UserEcosystemMembership.ecosystem_id == ecosystem_id)
            new_memberships = membership_query.count()

            return {
                "new_users": new_users,
                "total_sessions": total_sessions,
                "unique_active_users": unique_users,
                "new_memberships": new_memberships,
            }
        except Exception as e:
            logger.debug(f"User stats not available: {e}")
            return {"new_users": 0, "total_sessions": 0, "unique_active_users": 0, "new_memberships": 0}

    def _get_agent_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get agent activity stats."""
        try:
            from modules._models_core import Agent, DegradationEvent

            # New agents created
            agent_query = db.query(Agent).filter(
                Agent.created_at >= period_start,
                Agent.created_at <= period_end,
            )
            if not is_platform:
                agent_query = agent_query.filter(Agent.ecosystem_id == ecosystem_id)
            new_agents = agent_query.count()

            # Agents enabled/disabled (via degradation events)
            # Note: DegradationEvent uses scope, event_type, created_at - no ecosystem_id
            degrade_query = db.query(DegradationEvent).filter(
                DegradationEvent.created_at >= period_start,
                DegradationEvent.created_at <= period_end,
                DegradationEvent.scope == "agent",
            )
            if not is_platform:
                # Join with Agent to filter by ecosystem
                degrade_query = degrade_query.join(
                    Agent, DegradationEvent.entity_id == Agent.id
                ).filter(Agent.ecosystem_id == ecosystem_id)

            disabled_count = degrade_query.filter(DegradationEvent.event_type == "degradation").count()
            recovered_count = degrade_query.filter(DegradationEvent.event_type == "recovery").count()

            # Total active agents at end of period
            total_active = db.query(Agent).filter(Agent.enabled == True)
            if not is_platform:
                total_active = total_active.filter(Agent.ecosystem_id == ecosystem_id)
            total_active = total_active.count()

            return {
                "new_agents": new_agents,
                "agents_disabled": disabled_count,
                "agents_recovered": recovered_count,
                "total_active": total_active,
            }
        except Exception as e:
            logger.debug(f"Agent stats not available: {e}")
            return {"new_agents": 0, "agents_disabled": 0, "agents_recovered": 0, "total_active": 0}

    def _get_job_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get job and task stats."""
        try:
            from modules._models_core import Task, JobResult, JobTemplate

            # Tasks created
            task_query = db.query(Task).filter(
                Task.created_at >= period_start,
                Task.created_at <= period_end,
            )
            if not is_platform:
                task_query = task_query.filter(Task.ecosystem_id == ecosystem_id)
            tasks_created = task_query.count()
            tasks_completed = task_query.filter(Task.status == "completed").count()
            tasks_failed = task_query.filter(Task.status == "failed").count()
            # Paused = deferred by degradation / open circuit (the outage-blocked
            # majority). Surfacing it stops "Tasks Completed: N" from implying the
            # rest succeeded. completion_rate is over terminal tasks only.
            tasks_paused = task_query.filter(Task.status == "paused").count()
            _terminal = tasks_completed + tasks_failed
            completion_rate = round(tasks_completed / _terminal * 100, 1) if _terminal > 0 else 0.0

            # Job results
            job_result_query = db.query(JobResult).filter(
                JobResult.created_at >= period_start,
                JobResult.created_at <= period_end,
            )
            if not is_platform:
                job_result_query = job_result_query.filter(JobResult.ecosystem_id == ecosystem_id)
            total_job_results = job_result_query.count()

            # Top jobs by execution count
            top_jobs = (
                db.query(
                    JobTemplate.name,
                    func.count(JobResult.id).label("count"),
                )
                .join(JobTemplate, JobResult.job_template_id == JobTemplate.id)
                .filter(
                    JobResult.created_at >= period_start,
                    JobResult.created_at <= period_end,
                )
            )
            if not is_platform:
                top_jobs = top_jobs.filter(JobResult.ecosystem_id == ecosystem_id)
            top_jobs = top_jobs.group_by(JobTemplate.name).order_by(func.count(JobResult.id).desc()).limit(5).all()

            return {
                "tasks_created": tasks_created,
                "tasks_completed": tasks_completed,
                "tasks_failed": tasks_failed,
                "tasks_paused": tasks_paused,
                "completion_rate": completion_rate,
                "job_results": total_job_results,
                "top_jobs": [{"name": j.name, "count": j.count} for j in top_jobs],
            }
        except Exception as e:
            logger.debug(f"Job stats not available: {e}")
            return {"tasks_created": 0, "tasks_completed": 0, "tasks_failed": 0, "tasks_paused": 0, "completion_rate": 0.0, "job_results": 0, "top_jobs": []}

    def _get_skill_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get skill execution stats."""
        try:
            from modules._models_core import SkillExecution, Skill

            # Skill executions
            query = db.query(SkillExecution).filter(
                SkillExecution.created_at >= period_start,
                SkillExecution.created_at <= period_end,
            )
            if not is_platform:
                query = query.filter(SkillExecution.ecosystem_id == ecosystem_id)

            total_executions = query.count()
            successful = query.filter(SkillExecution.status == "completed").count()

            # Top skills
            top_skills = (
                db.query(
                    Skill.name,
                    func.count(SkillExecution.id).label("count"),
                )
                .join(Skill, SkillExecution.skill_id == Skill.id)
                .filter(
                    SkillExecution.created_at >= period_start,
                    SkillExecution.created_at <= period_end,
                )
            )
            if not is_platform:
                top_skills = top_skills.filter(SkillExecution.ecosystem_id == ecosystem_id)
            top_skills = top_skills.group_by(Skill.name).order_by(func.count(SkillExecution.id).desc()).limit(5).all()

            return {
                "total_executions": total_executions,
                "successful": successful,
                "success_rate": round((successful / total_executions * 100) if total_executions > 0 else 0, 1),
                "top_skills": [{"name": s.name, "count": s.count} for s in top_skills],
            }
        except Exception as e:
            logger.debug(f"Skill stats not available: {e}")
            return {"total_executions": 0, "successful": 0, "success_rate": 0, "top_skills": []}

    def _get_rag_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get RAG/search stats."""
        try:
            from modules._models_core import SearchCost, EcosystemDocumentChunk, EcosystemDocument

            # Search costs
            search_query = db.query(SearchCost).filter(
                SearchCost.created_at >= period_start,
                SearchCost.created_at <= period_end,
            )
            if not is_platform:
                search_query = search_query.filter(SearchCost.ecosystem_id == ecosystem_id)

            total_searches = search_query.count()
            total_cost = search_query.with_entities(func.sum(SearchCost.cost)).scalar() or 0.0

            # Documents indexed
            doc_query = db.query(EcosystemDocument).filter(
                EcosystemDocument.processed_at >= period_start,
                EcosystemDocument.processed_at <= period_end,
            )
            if not is_platform:
                doc_query = doc_query.filter(EcosystemDocument.ecosystem_id == ecosystem_id)
            docs_indexed = doc_query.count()

            # Chunks created
            chunk_query = db.query(EcosystemDocumentChunk).filter(
                EcosystemDocumentChunk.created_at >= period_start,
                EcosystemDocumentChunk.created_at <= period_end,
            )
            if not is_platform:
                chunk_query = chunk_query.filter(EcosystemDocumentChunk.ecosystem_id == ecosystem_id)
            chunks_created = chunk_query.count()

            return {
                "total_searches": total_searches,
                "search_cost_usd": round(float(total_cost), 4),
                "documents_indexed": docs_indexed,
                "chunks_created": chunks_created,
            }
        except Exception as e:
            logger.debug(f"RAG stats not available: {e}")
            return {"total_searches": 0, "search_cost_usd": 0, "documents_indexed": 0, "chunks_created": 0}

    def _get_voice_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get voice session stats."""
        try:
            from modules._models_core import VoiceSession

            query = db.query(VoiceSession).filter(
                VoiceSession.created_at >= period_start,
                VoiceSession.created_at <= period_end,
            )
            if not is_platform:
                query = query.filter(VoiceSession.ecosystem_id == ecosystem_id)

            total_sessions = query.count()

            # Total duration
            total_duration = db.query(func.sum(VoiceSession.duration_seconds)).filter(
                VoiceSession.created_at >= period_start,
                VoiceSession.created_at <= period_end,
            )
            if not is_platform:
                total_duration = total_duration.filter(VoiceSession.ecosystem_id == ecosystem_id)
            total_duration = total_duration.scalar() or 0

            return {
                "total_sessions": total_sessions,
                "total_duration_seconds": total_duration,
                "total_duration_minutes": round(total_duration / 60, 1) if total_duration else 0,
            }
        except Exception as e:
            logger.debug(f"Voice stats not available: {e}")
            return {"total_sessions": 0, "total_duration_seconds": 0, "total_duration_minutes": 0}

    def _get_engagement_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get comments and reactions stats."""
        try:
            from modules.models.social import Comment, Reaction

            # Comments
            comment_query = db.query(Comment).filter(
                Comment.created_at >= period_start,
                Comment.created_at <= period_end,
            )
            if not is_platform:
                comment_query = comment_query.filter(Comment.ecosystem_id == ecosystem_id)
            total_comments = comment_query.count()

            # Reactions
            reaction_query = db.query(Reaction).filter(
                Reaction.created_at >= period_start,
                Reaction.created_at <= period_end,
            )
            if not is_platform:
                reaction_query = reaction_query.filter(Reaction.ecosystem_id == ecosystem_id)
            total_reactions = reaction_query.count()

            # Reactions by type
            by_type = (
                db.query(Reaction.reaction_type, func.count(Reaction.id).label("count"))
                .filter(
                    Reaction.created_at >= period_start,
                    Reaction.created_at <= period_end,
                )
            )
            if not is_platform:
                by_type = by_type.filter(Reaction.ecosystem_id == ecosystem_id)
            by_type = by_type.group_by(Reaction.reaction_type).all()

            return {
                "total_comments": total_comments,
                "total_reactions": total_reactions,
                "reactions_by_type": {r.reaction_type: r.count for r in by_type},
            }
        except Exception as e:
            logger.debug(f"Engagement stats not available: {e}")
            return {"total_comments": 0, "total_reactions": 0, "reactions_by_type": {}}

    def _get_error_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get error and warning stats from logs."""
        try:
            from modules._models_core import LogEntry

            query = db.query(LogEntry).filter(
                LogEntry.timestamp >= period_start,
                LogEntry.timestamp <= period_end,
            )
            if not is_platform:
                query = query.filter(LogEntry.ecosystem_id == ecosystem_id)

            # By level (Python logging: 40=ERROR, 30=WARNING)
            errors = query.filter(LogEntry.level >= 40).count()
            warnings = query.filter(LogEntry.level == 30).count()

            # Top error sources (by logger name)
            top_sources = (
                db.query(
                    LogEntry.logger,
                    func.count(LogEntry.id).label("count"),
                )
                .filter(
                    LogEntry.timestamp >= period_start,
                    LogEntry.timestamp <= period_end,
                    LogEntry.level >= 40,
                )
            )
            if not is_platform:
                top_sources = top_sources.filter(LogEntry.ecosystem_id == ecosystem_id)
            top_sources = top_sources.group_by(LogEntry.logger).order_by(func.count(LogEntry.id).desc()).limit(5).all()

            return {
                "total_errors": errors,
                "total_warnings": warnings,
                "top_error_sources": [{"source": s.logger, "count": s.count} for s in top_sources],
            }
        except Exception as e:
            logger.debug(f"Error stats not available: {e}")
            return {"total_errors": 0, "total_warnings": 0, "top_error_sources": []}

    def _get_bug_report_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get bug report stats."""
        try:
            from modules._models_core import BugReport

            query = db.query(BugReport).filter(
                BugReport.created_at >= period_start,
                BugReport.created_at <= period_end,
            )
            if not is_platform:
                query = query.filter(BugReport.ecosystem_id == ecosystem_id)

            total_created = query.count()
            resolved = query.filter(BugReport.status == "resolved").count()
            critical = query.filter(BugReport.severity == "critical").count()

            # By status
            by_status = (
                db.query(BugReport.status, func.count(BugReport.id).label("count"))
                .filter(
                    BugReport.created_at >= period_start,
                    BugReport.created_at <= period_end,
                )
            )
            if not is_platform:
                by_status = by_status.filter(BugReport.ecosystem_id == ecosystem_id)
            by_status = by_status.group_by(BugReport.status).all()

            return {
                "total_created": total_created,
                "resolved": resolved,
                "critical": critical,
                "by_status": {s.status: s.count for s in by_status},
            }
        except Exception as e:
            logger.debug(f"Bug report stats not available: {e}")
            return {"total_created": 0, "resolved": 0, "critical": 0, "by_status": {}}

    def _get_cost_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get unified cost stats."""
        try:
            from modules._models_core import UnifiedCostRecord

            query = db.query(UnifiedCostRecord).filter(
                UnifiedCostRecord.created_at >= period_start,
                UnifiedCostRecord.created_at <= period_end,
            )
            if not is_platform:
                query = query.filter(UnifiedCostRecord.ecosystem_id == ecosystem_id)

            # Total cost
            total_cost = db.query(func.sum(UnifiedCostRecord.cost_usd)).filter(
                UnifiedCostRecord.created_at >= period_start,
                UnifiedCostRecord.created_at <= period_end,
            )
            if not is_platform:
                total_cost = total_cost.filter(UnifiedCostRecord.ecosystem_id == ecosystem_id)
            total_cost = total_cost.scalar() or 0.0

            # By provider
            by_provider = (
                db.query(
                    UnifiedCostRecord.provider,
                    func.sum(UnifiedCostRecord.cost_usd).label("cost"),
                    func.sum(UnifiedCostRecord.input_tokens).label("input_tokens"),
                    func.sum(UnifiedCostRecord.output_tokens).label("output_tokens"),
                )
                .filter(
                    UnifiedCostRecord.created_at >= period_start,
                    UnifiedCostRecord.created_at <= period_end,
                )
            )
            if not is_platform:
                by_provider = by_provider.filter(UnifiedCostRecord.ecosystem_id == ecosystem_id)
            by_provider = by_provider.group_by(UnifiedCostRecord.provider).all()

            # Total tokens
            total_input = sum(p.input_tokens or 0 for p in by_provider)
            total_output = sum(p.output_tokens or 0 for p in by_provider)

            return {
                "total_cost_usd": round(float(total_cost), 4),
                "total_input_tokens": total_input,
                "total_output_tokens": total_output,
                "by_provider": [
                    {
                        "provider": p.provider,
                        "cost_usd": round(float(p.cost or 0), 4),
                        "input_tokens": p.input_tokens or 0,
                        "output_tokens": p.output_tokens or 0,
                    }
                    for p in by_provider
                ],
            }
        except Exception as e:
            logger.debug(f"Cost stats not available: {e}")
            return {"total_cost_usd": 0, "total_input_tokens": 0, "total_output_tokens": 0, "by_provider": []}

    def _get_mcp_server_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get MCP server health stats."""
        try:
            from modules._models_core import MCPServerInstance, MCPToolCallLog

            # Server status counts (statuses: healthy, active, error, disabled)
            servers = db.query(MCPServerInstance).all()
            healthy = sum(1 for s in servers if s.status in ("healthy", "active") and s.enabled)
            errored = sum(1 for s in servers if s.status == "error")
            disabled = sum(1 for s in servers if not s.enabled)

            # Failed tool calls by server (join to get instance name)
            failed_by_server = (
                db.query(
                    MCPServerInstance.instance_name,
                    func.count(MCPToolCallLog.id).label("count"),
                )
                .join(MCPServerInstance, MCPToolCallLog.mcp_instance_id == MCPServerInstance.id)
                .filter(
                    MCPToolCallLog.timestamp >= period_start,
                    MCPToolCallLog.timestamp <= period_end,
                    MCPToolCallLog.success == False,
                )
            )
            if not is_platform:
                failed_by_server = failed_by_server.filter(MCPToolCallLog.ecosystem_id == ecosystem_id)
            failed_by_server = failed_by_server.group_by(MCPServerInstance.instance_name).order_by(func.count(MCPToolCallLog.id).desc()).limit(5).all()

            return {
                "servers_healthy": healthy,
                "servers_errored": errored,
                "servers_disabled": disabled,
                "top_failing_servers": [{"server": s.instance_name, "failures": s.count} for s in failed_by_server],
            }
        except Exception as e:
            logger.debug(f"MCP server stats not available: {e}")
            return {"servers_healthy": 0, "servers_errored": 0, "servers_disabled": 0, "top_failing_servers": []}

    def _get_notification_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get notification stats."""
        try:
            from modules._models_core import Notification, NotificationDelivery

            # Notifications created
            notif_query = db.query(Notification).filter(
                Notification.created_at >= period_start,
                Notification.created_at <= period_end,
            )
            if not is_platform:
                notif_query = notif_query.filter(Notification.ecosystem_id == ecosystem_id)
            total_created = notif_query.count()

            # Deliveries
            delivery_query = db.query(NotificationDelivery).filter(
                NotificationDelivery.delivered_at >= period_start,
                NotificationDelivery.delivered_at <= period_end,
            )
            total_deliveries = delivery_query.count()

            # By channel
            by_channel = (
                db.query(
                    NotificationDelivery.channel,
                    func.count(NotificationDelivery.id).label("count"),
                )
                .filter(
                    NotificationDelivery.delivered_at >= period_start,
                    NotificationDelivery.delivered_at <= period_end,
                )
                .group_by(NotificationDelivery.channel).all()
            )

            return {
                "total_created": total_created,
                "total_deliveries": total_deliveries,
                "by_channel": {c.channel: c.count for c in by_channel},
            }
        except Exception as e:
            logger.debug(f"Notification stats not available: {e}")
            return {"total_created": 0, "total_deliveries": 0, "by_channel": {}}

    def _get_vm_stats(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get VM provisioning stats."""
        try:
            from modules.models.vm_provisioning import VMInstance

            query = db.query(VMInstance).filter(
                VMInstance.created_at >= period_start,
                VMInstance.created_at <= period_end,
            )
            if not is_platform:
                query = query.filter(VMInstance.ecosystem_id == ecosystem_id)

            total_provisioned = query.count()
            running = query.filter(VMInstance.status == "running").count()
            terminated = query.filter(VMInstance.status == "terminated").count()

            return {
                "total_provisioned": total_provisioned,
                "running": running,
                "terminated": terminated,
            }
        except Exception as e:
            logger.debug(f"VM stats not available: {e}")
            return {"total_provisioned": 0, "running": 0, "terminated": 0}

    def _get_trending_topics(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get trending topics from ontology entity extraction."""
        try:
            from sqlalchemy import text

            # Get top concepts extracted in the period
            concept_query = text('''
                SELECT entity_type, name, COUNT(*) as count
                FROM ontology_entities
                WHERE created_at >= :start AND created_at <= :end
                AND entity_type IN ('Concept', 'Activity', 'Event', 'Service', 'System', 'Product')
                ''' + ('' if is_platform else 'AND ecosystem_id = :ecosystem_id') + '''
                GROUP BY entity_type, name
                ORDER BY count DESC
                LIMIT 25
            ''')

            params = {'start': period_start, 'end': period_end}
            if not is_platform:
                params['ecosystem_id'] = ecosystem_id

            result = db.execute(concept_query, params)
            top_concepts = [{"type": r[0], "name": r[1], "count": r[2]} for r in result]

            # Group by type for breakdown
            by_type = {}
            for item in top_concepts:
                t = item["type"]
                if t not in by_type:
                    by_type[t] = []
                by_type[t].append({"name": item["name"], "count": item["count"]})

            # Get entity type distribution
            type_query = text('''
                SELECT entity_type, COUNT(*) as count
                FROM ontology_entities
                WHERE created_at >= :start AND created_at <= :end
                ''' + ('' if is_platform else 'AND ecosystem_id = :ecosystem_id') + '''
                GROUP BY entity_type
                ORDER BY count DESC
            ''')

            type_result = db.execute(type_query, params)
            type_distribution = {r[0]: r[1] for r in type_result}

            # Calculate total new entities
            total_entities = sum(type_distribution.values())

            return {
                "total_entities_extracted": total_entities,
                "top_topics": top_concepts[:15],
                "by_entity_type": by_type,
                "type_distribution": type_distribution,
            }
        except Exception as e:
            logger.debug(f"Trending topics not available: {e}")
            return {"total_entities_extracted": 0, "top_topics": [], "by_entity_type": {}, "type_distribution": {}}

    def _get_conversation_insights(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool
    ) -> Dict[str, Any]:
        """Get conversation insights from conversation_analytics."""
        try:
            from sqlalchemy import text

            # Get analytics records for the period
            query = text('''
                SELECT
                    ca.topic_keywords,
                    ca.sentiment_score,
                    ca.complexity_score,
                    ca.key_insights,
                    ca.summary,
                    c.id as conversation_id
                FROM conversation_analytics ca
                JOIN conversations c ON ca.conversation_id = c.id
                WHERE ca.created_at >= :start AND ca.created_at <= :end
                ''' + ('' if is_platform else 'AND c.ecosystem_id = :ecosystem_id') + '''
            ''')

            params = {'start': period_start, 'end': period_end}
            if not is_platform:
                params['ecosystem_id'] = ecosystem_id

            result = db.execute(query, params)
            records = list(result)

            if not records:
                return {
                    "conversations_analyzed": 0,
                    "avg_sentiment": None,
                    "avg_complexity": None,
                    "top_keywords": [],
                    "sentiment_distribution": {},
                    "key_insights_count": 0,
                }

            # Aggregate sentiment
            sentiments = [r[1] for r in records if r[1] is not None]
            avg_sentiment = sum(sentiments) / len(sentiments) if sentiments else None

            # Aggregate complexity
            complexities = [r[2] for r in records if r[2] is not None]
            avg_complexity = sum(complexities) / len(complexities) if complexities else None

            # Aggregate keywords
            keyword_counts = {}
            for r in records:
                if r[0]:  # topic_keywords is JSON
                    keywords = r[0] if isinstance(r[0], list) else []
                    for kw in keywords:
                        if isinstance(kw, str):
                            keyword_counts[kw] = keyword_counts.get(kw, 0) + 1
                        elif isinstance(kw, dict) and 'keyword' in kw:
                            keyword_counts[kw['keyword']] = keyword_counts.get(kw['keyword'], 0) + 1

            top_keywords = sorted(keyword_counts.items(), key=lambda x: x[1], reverse=True)[:20]

            # Sentiment distribution (buckets)
            sentiment_dist = {"positive": 0, "neutral": 0, "negative": 0}
            for s in sentiments:
                if s >= 0.3:
                    sentiment_dist["positive"] += 1
                elif s <= -0.3:
                    sentiment_dist["negative"] += 1
                else:
                    sentiment_dist["neutral"] += 1

            # Count insights
            insights_count = sum(1 for r in records if r[3] and len(r[3]) > 0)

            return {
                "conversations_analyzed": len(records),
                "avg_sentiment": round(avg_sentiment, 3) if avg_sentiment else None,
                "avg_complexity": round(avg_complexity, 3) if avg_complexity else None,
                "top_keywords": [{"keyword": kw, "count": c} for kw, c in top_keywords],
                "sentiment_distribution": sentiment_dist,
                "key_insights_count": insights_count,
            }
        except Exception as e:
            logger.debug(f"Conversation insights not available: {e}")
            return {
                "conversations_analyzed": 0,
                "avg_sentiment": None,
                "avg_complexity": None,
                "top_keywords": [],
                "sentiment_distribution": {},
                "key_insights_count": 0,
            }

    def _calculate_totals(self, modules: Dict[str, Any]) -> Dict[str, Any]:
        """Calculate aggregate totals across all modules."""
        return {
            # Core activity
            "content_created": modules.get("content", {}).get("total_created", 0),
            "content_distinct": modules.get("content", {}).get("distinct_files", modules.get("content", {}).get("total_created", 0)),
            "content_via_conversation": modules.get("content", {}).get("via_conversation", 0),
            "social_posts": modules.get("social", {}).get("total_posts", 0),
            "social_reactions": modules.get("social", {}).get("total_reactions", 0),
            "memories_created": modules.get("memories", {}).get("total_created", 0),
            "conversations": modules.get("conversations", {}).get("total_conversations", 0),
            "messages": modules.get("conversations", {}).get("total_messages", 0),
            "workflow_executions": modules.get("workflows", {}).get("total_executions", 0),
            "workflow_agent_executions": modules.get("workflows", {}).get("agent_executions", 0),
            "workflow_cost_usd": modules.get("workflows", {}).get("total_cost_usd", 0),
            "tool_calls": modules.get("tool_calls", {}).get("total_calls", 0),
            "tool_success_rate": modules.get("tool_calls", {}).get("success_rate", 0),
            "ontology_entities": modules.get("ontology", {}).get("total_entities", 0) if modules.get("ontology") else 0,
            "ontology_relationships": modules.get("ontology", {}).get("total_relationships", 0) if modules.get("ontology") else 0,
            "agent_events": modules.get("events", {}).get("total_events", 0),
            # Users & Agents
            "new_users": modules.get("users", {}).get("new_users", 0),
            "active_users": modules.get("users", {}).get("unique_active_users", 0),
            "user_sessions": modules.get("users", {}).get("total_sessions", 0),
            "new_agents": modules.get("agents", {}).get("new_agents", 0),
            "agents_disabled": modules.get("agents", {}).get("agents_disabled", 0),
            "agents_recovered": modules.get("agents", {}).get("agents_recovered", 0),
            # Jobs & Tasks
            "tasks_created": modules.get("jobs", {}).get("tasks_created", 0),
            "tasks_completed": modules.get("jobs", {}).get("tasks_completed", 0),
            "job_results": modules.get("jobs", {}).get("job_results", 0),
            "skill_executions": modules.get("skills", {}).get("total_executions", 0),
            # RAG & Search
            "rag_searches": modules.get("rag", {}).get("total_searches", 0),
            "rag_cost_usd": modules.get("rag", {}).get("search_cost_usd", 0),
            "documents_indexed": modules.get("rag", {}).get("documents_indexed", 0),
            "chunks_created": modules.get("rag", {}).get("chunks_created", 0),
            # Voice
            "voice_sessions": modules.get("voice", {}).get("total_sessions", 0),
            "voice_minutes": modules.get("voice", {}).get("total_duration_minutes", 0),
            # Engagement
            "comments": modules.get("engagement", {}).get("total_comments", 0),
            "reactions": modules.get("engagement", {}).get("total_reactions", 0),
            # Operational
            "errors": modules.get("errors", {}).get("total_errors", 0),
            "warnings": modules.get("errors", {}).get("total_warnings", 0),
            "bug_reports": modules.get("bugs", {}).get("total_created", 0),
            # Costs
            "total_cost_usd": modules.get("costs", {}).get("total_cost_usd", 0),
            "total_input_tokens": modules.get("costs", {}).get("total_input_tokens", 0),
            "total_output_tokens": modules.get("costs", {}).get("total_output_tokens", 0),
            # Infrastructure
            "mcp_servers_healthy": modules.get("mcp_servers", {}).get("servers_healthy", 0),
            "mcp_servers_errored": modules.get("mcp_servers", {}).get("servers_errored", 0),
            "notifications_sent": modules.get("notifications", {}).get("total_deliveries", 0),
            "vms_provisioned": modules.get("vms", {}).get("total_provisioned", 0),
            # Trends & Insights
            "topics_extracted": modules.get("trending_topics", {}).get("total_entities_extracted", 0),
            "conversations_analyzed": modules.get("conversation_insights", {}).get("conversations_analyzed", 0),
            "avg_sentiment": modules.get("conversation_insights", {}).get("avg_sentiment"),
        }

    def _get_top_contributors(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, config: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """Get top contributing agents across all activities."""
        from modules._models_core import Agent, Message, Content, MemoryEntry, MCPToolCallLog, Conversation
        from modules.models.social import SocialPost

        limit = config.get("top_contributors_limit", 10)

        # This is a complex aggregation - we'll do it simply by counting distinct contributions
        # A proper implementation might use a CTE or subqueries

        agent_activity = {}

        # Messages
        msg_counts = (
            db.query(
                Agent.id,
                Agent.name,
                func.count(Message.id).label("count")
            )
            .join(Conversation, Message.conversation_id == Conversation.id)
            .join(Agent, Conversation.agent_id == Agent.id)
            .filter(
                Message.created_at >= period_start,
                Message.created_at <= period_end,
                Message.role == "assistant",
            )
        )
        if not is_platform:
            msg_counts = msg_counts.filter(Conversation.ecosystem_id == ecosystem_id)
        msg_counts = msg_counts.group_by(Agent.id, Agent.name).all()

        for a in msg_counts:
            if a.id not in agent_activity:
                agent_activity[a.id] = {"name": a.name, "messages": 0, "content": 0, "memories": 0, "posts": 0, "tool_calls": 0}
            agent_activity[a.id]["messages"] = a.count

        # Content
        content_counts = (
            db.query(
                Agent.id,
                Agent.name,
                func.count(Content.id).label("count")
            )
            .join(Agent, Content.created_by_agent_id == Agent.id)
            .filter(
                Content.uploaded_at >= period_start,
                Content.uploaded_at <= period_end,
            )
        )
        if not is_platform:
            content_counts = content_counts.filter(Content.ecosystem_id == ecosystem_id)
        content_counts = content_counts.group_by(Agent.id, Agent.name).all()

        for a in content_counts:
            if a.id not in agent_activity:
                agent_activity[a.id] = {"name": a.name, "messages": 0, "content": 0, "memories": 0, "posts": 0, "tool_calls": 0}
            agent_activity[a.id]["content"] = a.count

        # Calculate total activity score
        contributors = []
        for agent_id, activity in agent_activity.items():
            total_score = (
                activity["messages"] * 1 +
                activity["content"] * 5 +
                activity["memories"] * 2 +
                activity["posts"] * 3 +
                activity["tool_calls"] * 1
            )
            contributors.append({
                "name": activity["name"],
                "total_activity": total_score,
                "breakdown": activity,
            })

        # Sort by total activity
        contributors.sort(key=lambda x: x["total_activity"], reverse=True)
        return contributors[:limit]

    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        """Generate markdown report from data."""
        lines = []

        # Header
        scope = "Platform-wide" if data.get("ecosystem_id") is None else "Ecosystem"
        lines.append("## Timeline Activity Report")
        lines.append(f"**Period:** {data['period_start'][:10]} to {data['period_end'][:10]}")
        lines.append(f"**Scope:** {scope}")
        lines.append("")

        # Executive Summary
        totals = data.get("totals", {})
        lines.append("### Executive Summary")
        lines.append("")
        lines.append("| Category | Metric | Value |")
        lines.append("|----------|--------|-------|")
        _c_total = totals.get('content_created', 0)
        _c_distinct = totals.get('content_distinct', _c_total)
        _c_label = f"{_c_distinct:,}" + (f" ({_c_total:,} rows incl. re-imports)" if _c_total > _c_distinct else "")
        lines.append(f"| **Content** | Documents (distinct) | {_c_label} |")
        lines.append(f"| | Authored in-conversation | {totals.get('content_via_conversation', 0):,} |")
        lines.append(f"| | Social Posts | {totals.get('social_posts', 0):,} |")
        lines.append(f"| **Communication** | Conversations | {totals.get('conversations', 0):,} |")
        lines.append(f"| | Messages | {totals.get('messages', 0):,} |")
        lines.append(f"| **Agents** | Memories Created | {totals.get('memories_created', 0):,} |")
        lines.append(f"| | Tool Calls | {totals.get('tool_calls', 0):,} ({totals.get('tool_success_rate', 0)}% success) |")
        lines.append(f"| **Automation** | Workflow Runs | {totals.get('workflow_executions', 0):,} ({totals.get('workflow_agent_executions', 0):,} agent-triggered) |")
        lines.append(f"| | Tasks Completed | {totals.get('tasks_completed', 0):,} |")
        lines.append(f"| **Users** | Active Users | {totals.get('active_users', 0):,} |")
        lines.append(f"| | New Users | {totals.get('new_users', 0):,} |")
        if totals.get('total_cost_usd', 0) > 0:
            lines.append(f"| **Costs** | Total LLM Cost | ${totals.get('total_cost_usd', 0):,.4f} |")
            lines.append(f"| | Total Tokens | {totals.get('total_input_tokens', 0) + totals.get('total_output_tokens', 0):,} |")
        if totals.get('errors', 0) > 0 or totals.get('warnings', 0) > 0:
            lines.append(f"| **Health** | Errors | {totals.get('errors', 0):,} |")
            lines.append(f"| | Warnings | {totals.get('warnings', 0):,} |")
        lines.append("")

        # ===== CONTENT SECTION =====
        content = data["modules"].get("content", {})
        if content.get("total_created", 0) > 0:
            lines.append("---")
            lines.append("### Content Production")
            _ct = content.get('total_created', 0)
            _cd = content.get('distinct_files', _ct)
            _cdup = content.get('duplicate_rows', 0)
            lines.append(f"**Distinct documents:** {_cd:,}")
            lines.append(f"**Authored in-conversation:** {content.get('via_conversation', 0):,}")
            if _cdup > 0:
                lines.append(f"**Total content rows:** {_ct:,}  _(+{_cdup:,} re-import/duplicate rows)_")
            lines.append("")
            if content.get("by_category"):
                lines.append("| Category | Count |")
                lines.append("|----------|-------|")
                for cat, count in sorted(content["by_category"].items(), key=lambda x: x[1], reverse=True):
                    lines.append(f"| {cat} | {count:,} |")
                lines.append("")
            if content.get("top_agents"):
                lines.append("**Top Content Contributors:**")
                for agent in content["top_agents"][:5]:
                    lines.append(f"- {agent['name']}: {agent['count']} documents")
                lines.append("")

        # ===== SOCIAL SECTION =====
        social = data["modules"].get("social", {})
        if social.get("total_posts", 0) > 0 or social.get("total_reactions", 0) > 0:
            lines.append("---")
            lines.append("### Social Activity")
            lines.append(f"- **Posts:** {social.get('total_posts', 0):,}")
            lines.append(f"- **Reactions:** {social.get('total_reactions', 0):,}")
            if social.get("top_posters"):
                lines.append("\n**Top Posters:**")
                for p in social["top_posters"][:5]:
                    lines.append(f"- {p['name']}: {p['count']} posts")
            lines.append("")

        # ===== CONVERSATIONS SECTION =====
        convos = data["modules"].get("conversations", {})
        if convos.get("total_conversations", 0) > 0:
            lines.append("---")
            lines.append("### Conversation Activity")
            lines.append(f"- **Conversations:** {convos['total_conversations']:,}")
            lines.append(f"- **Total Messages:** {convos['total_messages']:,}")
            lines.append(f"  - User messages: {convos['user_messages']:,}")
            lines.append(f"  - Agent responses: {convos['agent_messages']:,}")
            if convos.get("top_agents"):
                lines.append("\n**Most Active Agents (by messages):**")
                lines.append("| Agent | Messages |")
                lines.append("|-------|----------|")
                for agent in convos["top_agents"][:5]:
                    lines.append(f"| {agent['name']} | {agent['count']:,} |")
            lines.append("")

        # ===== MEMORIES SECTION =====
        memories = data["modules"].get("memories", {})
        if memories.get("total_created", 0) > 0:
            lines.append("---")
            lines.append("### Agent Memories")
            lines.append(f"- **Memories Created:** {memories['total_created']:,}")
            lines.append(f"- **Average Importance:** {memories.get('avg_importance', 0):.2f}")
            if memories.get("top_agents"):
                lines.append("\n**Top Memory Creators:**")
                for a in memories["top_agents"][:5]:
                    lines.append(f"- {a['name']}: {a['count']} memories")
            lines.append("")

        # ===== WORKFLOWS SECTION =====
        workflows = data["modules"].get("workflows", {})
        if workflows.get("total_executions", 0) > 0:
            lines.append("---")
            lines.append("### Workflow Executions")
            lines.append(f"- **Total Runs:** {workflows['total_executions']:,}")
            lines.append(f"- **Agent-triggered:** {workflows.get('agent_executions', 0):,} | **Scheduled/system automation:** {workflows.get('scheduled_executions', 0):,}")
            lines.append(f"- **Success Rate:** {workflows['success_rate']}%")
            lines.append(f"- **Completed:** {workflows['completed']:,} | **Failed:** {workflows['failed']:,}")
            lines.append(f"- **Total Cost:** ${workflows['total_cost_usd']:.4f}")
            if workflows.get("top_workflows"):
                lines.append("\n**Top Workflows:**")
                lines.append("| Workflow | Runs | Cost |")
                lines.append("|----------|------|------|")
                for wf in workflows["top_workflows"][:5]:
                    lines.append(f"| {wf['name']} | {wf['count']:,} | ${wf['cost']:.4f} |")
            lines.append("")

        # ===== TOOL CALLS SECTION =====
        tools = data["modules"].get("tool_calls", {})
        if tools.get("total_calls", 0) > 0:
            lines.append("---")
            lines.append("### Tool Usage (MCP)")
            lines.append(f"- **Total Calls:** {tools['total_calls']:,}")
            lines.append(f"- **Success Rate:** {tools['success_rate']}%")
            lines.append(f"- **Successful:** {tools['successful']:,}")
            if tools.get("top_tools"):
                lines.append("\n**Top 10 Tools by Usage:**")
                lines.append("| Tool | Calls | Avg Duration |")
                lines.append("|------|-------|--------------|")
                for tool in tools["top_tools"][:10]:
                    lines.append(f"| `{tool['name']}` | {tool['count']:,} | {tool['avg_duration_ms']:.0f}ms |")
            if tools.get("top_agents"):
                lines.append("\n**Top Tool Users:**")
                for a in tools["top_agents"][:5]:
                    lines.append(f"- {a['name']}: {a['count']:,} calls")
            lines.append("")

        # ===== JOBS & TASKS SECTION =====
        jobs = data["modules"].get("jobs", {})
        if jobs.get("tasks_created", 0) > 0 or jobs.get("job_results", 0) > 0:
            lines.append("---")
            lines.append("### Jobs & Tasks")
            lines.append(f"- **Tasks Created:** {jobs.get('tasks_created', 0):,}")
            lines.append(f"- **Tasks Completed:** {jobs.get('tasks_completed', 0):,}")
            lines.append(f"- **Tasks Failed:** {jobs.get('tasks_failed', 0):,}")
            lines.append(f"- **Tasks Paused (deferred/blocked):** {jobs.get('tasks_paused', 0):,}")
            lines.append(f"- **Completion Rate (of terminal tasks):** {jobs.get('completion_rate', 0)}%")
            lines.append(f"- **Job Results:** {jobs.get('job_results', 0):,}")
            if jobs.get("top_jobs"):
                lines.append("\n**Top Jobs:**")
                for j in jobs["top_jobs"][:5]:
                    lines.append(f"- {j['name']}: {j['count']} executions")
            lines.append("")

        # ===== SKILLS SECTION =====
        skills = data["modules"].get("skills", {})
        if skills.get("total_executions", 0) > 0:
            lines.append("---")
            lines.append("### Skill Executions")
            lines.append(f"- **Total:** {skills['total_executions']:,}")
            lines.append(f"- **Success Rate:** {skills['success_rate']}%")
            if skills.get("top_skills"):
                lines.append("\n**Top Skills:**")
                for s in skills["top_skills"][:5]:
                    lines.append(f"- {s['name']}: {s['count']} executions")
            lines.append("")

        # ===== RAG/SEARCH SECTION =====
        rag = data["modules"].get("rag", {})
        if rag.get("total_searches", 0) > 0 or rag.get("documents_indexed", 0) > 0:
            lines.append("---")
            lines.append("### RAG & Search")
            lines.append(f"- **Total Searches:** {rag.get('total_searches', 0):,}")
            lines.append(f"- **Search Cost:** ${rag.get('search_cost_usd', 0):.4f}")
            lines.append(f"- **Documents Indexed:** {rag.get('documents_indexed', 0):,}")
            lines.append(f"- **Chunks Created:** {rag.get('chunks_created', 0):,}")
            lines.append("")

        # ===== USERS SECTION =====
        users = data["modules"].get("users", {})
        if users.get("new_users", 0) > 0 or users.get("total_sessions", 0) > 0:
            lines.append("---")
            lines.append("### User Activity")
            lines.append(f"- **New Users:** {users.get('new_users', 0):,}")
            lines.append(f"- **Active Users:** {users.get('unique_active_users', 0):,}")
            lines.append(f"- **Sessions:** {users.get('total_sessions', 0):,}")
            lines.append(f"- **New Memberships:** {users.get('new_memberships', 0):,}")
            lines.append("")

        # ===== AGENT STATUS SECTION =====
        agents = data["modules"].get("agents", {})
        if agents.get("new_agents", 0) > 0 or agents.get("agents_disabled", 0) > 0:
            lines.append("---")
            lines.append("### Agent Status")
            lines.append(f"- **New Agents:** {agents.get('new_agents', 0):,}")
            lines.append(f"- **Agents Disabled:** {agents.get('agents_disabled', 0):,}")
            lines.append(f"- **Agents Recovered:** {agents.get('agents_recovered', 0):,}")
            lines.append(f"- **Total Active:** {agents.get('total_active', 0):,}")
            lines.append("")

        # ===== VOICE SECTION =====
        voice = data["modules"].get("voice", {})
        if voice.get("total_sessions", 0) > 0:
            lines.append("---")
            lines.append("### Voice Sessions")
            lines.append(f"- **Sessions:** {voice['total_sessions']:,}")
            lines.append(f"- **Total Duration:** {voice.get('total_duration_minutes', 0):.1f} minutes")
            lines.append("")

        # ===== ENGAGEMENT SECTION =====
        engagement = data["modules"].get("engagement", {})
        if engagement.get("total_comments", 0) > 0 or engagement.get("total_reactions", 0) > 0:
            lines.append("---")
            lines.append("### Engagement")
            lines.append(f"- **Comments:** {engagement.get('total_comments', 0):,}")
            lines.append(f"- **Reactions:** {engagement.get('total_reactions', 0):,}")
            if engagement.get("reactions_by_type"):
                lines.append("\n**Reactions by Type:**")
                for rtype, count in engagement["reactions_by_type"].items():
                    lines.append(f"- {rtype}: {count:,}")
            lines.append("")

        # ===== COSTS SECTION =====
        costs = data["modules"].get("costs", {})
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

        # ===== ONTOLOGY SECTION =====
        ontology = data["modules"].get("ontology", {})
        if ontology and ontology.get("total_entities", 0) > 0:
            lines.append("---")
            lines.append("### Knowledge Graph (Ontology)")
            lines.append(f"- **Entities Created:** {ontology['total_entities']:,}")
            lines.append(f"- **Relationships Created:** {ontology.get('total_relationships', 0):,}")
            if ontology.get("by_type"):
                lines.append("\n**Entities by Type:**")
                for etype, count in sorted(ontology["by_type"].items(), key=lambda x: x[1], reverse=True)[:10]:
                    lines.append(f"- {etype}: {count:,}")
            lines.append("")

        # ===== MCP SERVER HEALTH SECTION =====
        mcp = data["modules"].get("mcp_servers", {})
        if mcp.get("servers_healthy", 0) > 0 or mcp.get("servers_errored", 0) > 0:
            lines.append("---")
            lines.append("### MCP Server Status")
            lines.append(f"- **Healthy:** {mcp.get('servers_healthy', 0)}")
            lines.append(f"- **Errored:** {mcp.get('servers_errored', 0)}")
            lines.append(f"- **Disabled:** {mcp.get('servers_disabled', 0)}")
            if mcp.get("top_failing_servers"):
                lines.append("\n**Servers with Most Failures:**")
                for s in mcp["top_failing_servers"][:5]:
                    lines.append(f"- {s['server']}: {s['failures']} failures")
            lines.append("")

        # ===== ERRORS SECTION =====
        errors = data["modules"].get("errors", {})
        if errors.get("total_errors", 0) > 0 or errors.get("total_warnings", 0) > 0:
            lines.append("---")
            lines.append("### Errors & Warnings")
            lines.append(f"- **Errors:** {errors.get('total_errors', 0):,}")
            lines.append(f"- **Warnings:** {errors.get('total_warnings', 0):,}")
            if errors.get("top_error_sources"):
                lines.append("\n**Top Error Sources:**")
                for s in errors["top_error_sources"][:5]:
                    lines.append(f"- {s['source']}: {s['count']} errors")
            lines.append("")

        # ===== BUG REPORTS SECTION =====
        bugs = data["modules"].get("bugs", {})
        if bugs.get("total_created", 0) > 0:
            lines.append("---")
            lines.append("### Bug Reports")
            lines.append(f"- **Created:** {bugs['total_created']:,}")
            lines.append(f"- **Resolved:** {bugs.get('resolved', 0):,}")
            lines.append(f"- **Critical:** {bugs.get('critical', 0):,}")
            if bugs.get("by_status"):
                lines.append("\n**By Status:**")
                for status, count in bugs["by_status"].items():
                    lines.append(f"- {status}: {count}")
            lines.append("")

        # ===== NOTIFICATIONS SECTION =====
        notifs = data["modules"].get("notifications", {})
        if notifs.get("total_deliveries", 0) > 0:
            lines.append("---")
            lines.append("### Notifications")
            lines.append(f"- **Created:** {notifs.get('total_created', 0):,}")
            lines.append(f"- **Delivered:** {notifs.get('total_deliveries', 0):,}")
            if notifs.get("by_channel"):
                lines.append("\n**By Channel:**")
                for ch, count in notifs["by_channel"].items():
                    lines.append(f"- {ch}: {count:,}")
            lines.append("")

        # ===== VM SECTION =====
        vms = data["modules"].get("vms", {})
        if vms.get("total_provisioned", 0) > 0:
            lines.append("---")
            lines.append("### VM Provisioning")
            lines.append(f"- **Provisioned:** {vms['total_provisioned']:,}")
            lines.append(f"- **Running:** {vms.get('running', 0):,}")
            lines.append(f"- **Terminated:** {vms.get('terminated', 0):,}")
            lines.append("")

        # ===== TRENDING TOPICS SECTION =====
        topics = data["modules"].get("trending_topics", {})
        if topics.get("total_entities_extracted", 0) > 0:
            lines.append("---")
            lines.append("### Trending Topics & Concepts")
            lines.append(f"**Total Entities Extracted:** {topics['total_entities_extracted']:,}")
            lines.append("")
            if topics.get("top_topics"):
                lines.append("**Top Topics Discussed:**")
                lines.append("| Rank | Topic | Type | Mentions |")
                lines.append("|------|-------|------|----------|")
                for i, t in enumerate(topics["top_topics"][:15], 1):
                    lines.append(f"| {i} | {t['name']} | {t['type']} | {t['count']} |")
                lines.append("")
            if topics.get("type_distribution"):
                lines.append("**Entity Types Distribution:**")
                for etype, count in sorted(topics["type_distribution"].items(), key=lambda x: x[1], reverse=True)[:8]:
                    lines.append(f"- {etype}: {count:,}")
                lines.append("")

        # ===== CONVERSATION INSIGHTS SECTION =====
        insights = data["modules"].get("conversation_insights", {})
        if insights.get("conversations_analyzed", 0) > 0:
            lines.append("---")
            lines.append("### Conversation Insights")
            lines.append(f"**Conversations Analyzed:** {insights['conversations_analyzed']:,}")
            if insights.get("avg_sentiment") is not None:
                sentiment_label = "Positive" if insights["avg_sentiment"] > 0.3 else "Negative" if insights["avg_sentiment"] < -0.3 else "Neutral"
                lines.append(f"**Average Sentiment:** {insights['avg_sentiment']:.3f} ({sentiment_label})")
            if insights.get("avg_complexity") is not None:
                lines.append(f"**Average Complexity:** {insights['avg_complexity']:.3f}")
            lines.append(f"**Conversations with Key Insights:** {insights.get('key_insights_count', 0):,}")
            lines.append("")
            if insights.get("sentiment_distribution"):
                sd = insights["sentiment_distribution"]
                total = sum(sd.values())
                if total > 0:
                    lines.append("**Sentiment Distribution:**")
                    lines.append(f"- Positive: {sd.get('positive', 0)} ({sd.get('positive', 0)/total*100:.1f}%)")
                    lines.append(f"- Neutral: {sd.get('neutral', 0)} ({sd.get('neutral', 0)/total*100:.1f}%)")
                    lines.append(f"- Negative: {sd.get('negative', 0)} ({sd.get('negative', 0)/total*100:.1f}%)")
                    lines.append("")
            if insights.get("top_keywords"):
                lines.append("**Top Keywords:**")
                lines.append("| Keyword | Occurrences |")
                lines.append("|---------|-------------|")
                for kw in insights["top_keywords"][:15]:
                    lines.append(f"| {kw['keyword']} | {kw['count']} |")
                lines.append("")

        # ===== TOP CONTRIBUTORS =====
        contributors = data.get("top_contributors", [])
        if contributors:
            lines.append("---")
            lines.append("### Top Contributors")
            lines.append("| Rank | Agent | Activity Score | Messages | Content | Memories |")
            lines.append("|------|-------|----------------|----------|---------|----------|")
            for i, c in enumerate(contributors[:10], 1):
                bd = c.get('breakdown', {})
                lines.append(f"| {i} | {c['name']} | {c['total_activity']:,} | {bd.get('messages', 0):,} | {bd.get('content', 0):,} | {bd.get('memories', 0):,} |")
            lines.append("")

        # ===== EVENTS SUMMARY =====
        events = data["modules"].get("events", {})
        if events.get("total_events", 0) > 0:
            lines.append("---")
            lines.append("### Event Timeline Summary")
            lines.append(f"**Total Events:** {events['total_events']:,}")
            if events.get("by_category"):
                lines.append("\n**By Category:**")
                for cat, count in sorted(events["by_category"].items(), key=lambda x: x[1], reverse=True)[:10]:
                    lines.append(f"- {cat}: {count:,}")
            lines.append("")

        return "\n".join(lines)

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Extract key metrics for the summary."""
        totals = data.get("totals", {})
        return totals  # Return all calculated totals as metrics
