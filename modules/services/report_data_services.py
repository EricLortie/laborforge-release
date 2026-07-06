"""
Report Data Services

Centralized data services for report generation. Each service follows a consistent
pattern with ecosystem_id, agent_id, and period filtering support.

These services are used by report sections to avoid query duplication and ensure
consistent metrics across the platform.

Usage:
    from modules.services.report_data_services import (
        ConversationDataService,
        CostDataService,
        MemoryDataService,
        SkillDataService,
        DegradationDataService,
        ErrorLogDataService,
    )

    # Agent-scoped, time-bounded query
    service = CostDataService(
        db,
        ecosystem_id=5,
        agent_id=10,
        period_start=start,
        period_end=end
    )
    stats = service.get_stats()
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from sqlalchemy import func, desc, case

from modules.log_handlers_utils import get_logger

logger = get_logger("report_data_services")


class BaseReportDataService:
    """
    Base class for report data services.

    Provides common filtering methods for ecosystem, agent, and time range.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None,
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self.period_start = period_start
        self.period_end = period_end

    def _filter_by_ecosystem(self, query, model):
        """Apply ecosystem filter if ecosystem_id is set."""
        if self.ecosystem_id and hasattr(model, "ecosystem_id"):
            return query.filter(model.ecosystem_id == self.ecosystem_id)
        return query

    def _filter_by_agent(self, query, model, agent_field: str = "agent_id"):
        """Apply agent filter if agent_id is set."""
        if self.agent_id and hasattr(model, agent_field):
            return query.filter(getattr(model, agent_field) == self.agent_id)
        return query

    def _filter_by_time(self, query, model, timestamp_field: str = "created_at"):
        """Apply time range filter using period_start/period_end."""
        if not hasattr(model, timestamp_field):
            return query

        timestamp_col = getattr(model, timestamp_field)

        if self.period_start:
            query = query.filter(timestamp_col >= self.period_start)
        if self.period_end:
            query = query.filter(timestamp_col <= self.period_end)

        return query

    def _apply_all_filters(self, query, model, timestamp_field: str = "created_at", agent_field: str = "agent_id"):
        """Apply all standard filters: ecosystem, agent, and time."""
        query = self._filter_by_ecosystem(query, model)
        query = self._filter_by_agent(query, model, agent_field)
        query = self._filter_by_time(query, model, timestamp_field)
        return query


class ConversationDataService(BaseReportDataService):
    """
    Conversation and message statistics for reports.
    """

    def get_stats(self) -> Dict[str, Any]:
        """Get conversation and message statistics."""
        from modules._models_core import Conversation, Message

        # Conversation counts
        conv_query = self.db.query(Conversation)
        conv_query = self._apply_all_filters(conv_query, Conversation, "created_at", "agent_id")
        total_conversations = conv_query.count()

        # Conversations by type
        by_type_query = (
            self.db.query(
                Conversation.conversation_type,
                func.count(Conversation.id).label("count")
            )
        )
        by_type_query = self._apply_all_filters(by_type_query, Conversation, "created_at", "agent_id")
        by_type = by_type_query.group_by(Conversation.conversation_type).all()

        # Message counts - join through conversation for agent filtering
        msg_base = self.db.query(Message).join(Conversation)
        msg_base = self._filter_by_ecosystem(msg_base, Conversation)
        if self.agent_id:
            msg_base = msg_base.filter(Conversation.agent_id == self.agent_id)
        msg_base = self._filter_by_time(msg_base, Message, "created_at")

        total_messages = msg_base.count()
        user_messages = msg_base.filter(Message.role == "user").count()
        agent_messages = msg_base.filter(Message.role == "assistant").count()
        system_messages = msg_base.filter(Message.role == "system").count()

        # Unique users (conversations created by user)
        unique_users = 0
        if self.agent_id:
            user_query = (
                self.db.query(func.count(func.distinct(Conversation.created_by_user_id)))
                .filter(Conversation.created_by_user_id.isnot(None))
            )
            user_query = self._apply_all_filters(user_query, Conversation, "created_at", "agent_id")
            unique_users = user_query.scalar() or 0

        # Average messages per conversation
        avg_messages = round(total_messages / total_conversations, 1) if total_conversations > 0 else 0

        return {
            "total_conversations": total_conversations,
            "total_messages": total_messages,
            "user_messages": user_messages,
            "agent_messages": agent_messages,
            "system_messages": system_messages,
            "unique_users": unique_users,
            "avg_messages_per_conversation": avg_messages,
            "by_type": {t.conversation_type or "unknown": t.count for t in by_type},
        }


class CostDataService(BaseReportDataService):
    """
    Cost and token usage statistics for reports.

    Uses UnifiedCostRecord for accurate cost tracking.
    """

    def get_stats(self) -> Dict[str, Any]:
        """Get cost statistics."""
        from modules._models_core import UnifiedCostRecord

        base_query = self.db.query(UnifiedCostRecord)
        base_query = self._apply_all_filters(base_query, UnifiedCostRecord, "created_at", "agent_id")

        # Total cost
        total_cost = (
            self.db.query(func.sum(UnifiedCostRecord.cost_usd))
        )
        total_cost = self._apply_all_filters(total_cost, UnifiedCostRecord, "created_at", "agent_id")
        total_cost_value = total_cost.scalar() or 0.0

        # Total tokens
        token_query = self.db.query(
            func.sum(UnifiedCostRecord.input_tokens).label("input"),
            func.sum(UnifiedCostRecord.output_tokens).label("output"),
        )
        token_query = self._apply_all_filters(token_query, UnifiedCostRecord, "created_at", "agent_id")
        tokens = token_query.first()
        total_input = tokens.input or 0 if tokens else 0
        total_output = tokens.output or 0 if tokens else 0

        # By provider
        by_provider_query = (
            self.db.query(
                UnifiedCostRecord.provider,
                func.sum(UnifiedCostRecord.cost_usd).label("cost"),
                func.sum(UnifiedCostRecord.input_tokens).label("input_tokens"),
                func.sum(UnifiedCostRecord.output_tokens).label("output_tokens"),
                func.count(UnifiedCostRecord.id).label("requests"),
            )
        )
        by_provider_query = self._apply_all_filters(by_provider_query, UnifiedCostRecord, "created_at", "agent_id")
        by_provider = by_provider_query.group_by(UnifiedCostRecord.provider).all()

        # By model
        by_model_query = (
            self.db.query(
                UnifiedCostRecord.model_name,
                func.sum(UnifiedCostRecord.cost_usd).label("cost"),
                func.count(UnifiedCostRecord.id).label("requests"),
            )
        )
        by_model_query = self._apply_all_filters(by_model_query, UnifiedCostRecord, "created_at", "agent_id")
        by_model = by_model_query.group_by(UnifiedCostRecord.model_name).order_by(desc("cost")).limit(10).all()

        return {
            "total_cost_usd": round(float(total_cost_value), 6),
            "total_input_tokens": total_input,
            "total_output_tokens": total_output,
            "total_tokens": total_input + total_output,
            "total_requests": base_query.count(),
            "by_provider": [
                {
                    "provider": p.provider or "unknown",
                    "cost_usd": round(float(p.cost or 0), 6),
                    "input_tokens": p.input_tokens or 0,
                    "output_tokens": p.output_tokens or 0,
                    "requests": p.requests,
                }
                for p in by_provider
            ],
            "by_model": [
                {
                    "model": m.model_name or "unknown",
                    "cost_usd": round(float(m.cost or 0), 6),
                    "requests": m.requests,
                }
                for m in by_model
            ],
        }


class MemoryDataService(BaseReportDataService):
    """
    Agent memory statistics for reports.
    """

    def get_stats(self) -> Dict[str, Any]:
        """Get memory statistics."""
        from modules._models_core import AgentMemory

        # For agent memories, filter by entity_type='agent' and entity_id=agent_id
        base_query = self.db.query(AgentMemory)
        base_query = self._filter_by_ecosystem(base_query, AgentMemory)
        base_query = self._filter_by_time(base_query, AgentMemory, "created_at")

        if self.agent_id:
            base_query = base_query.filter(
                AgentMemory.entity_type == 'agent',
                AgentMemory.entity_id == self.agent_id
            )

        total_memories = base_query.count()

        # Average importance
        avg_importance_query = self.db.query(func.avg(AgentMemory.importance_score))
        avg_importance_query = self._filter_by_ecosystem(avg_importance_query, AgentMemory)
        avg_importance_query = self._filter_by_time(avg_importance_query, AgentMemory, "created_at")
        if self.agent_id:
            avg_importance_query = avg_importance_query.filter(
                AgentMemory.entity_type == 'agent',
                AgentMemory.entity_id == self.agent_id
            )
        avg_importance = avg_importance_query.scalar() or 0.0

        # By memory type
        by_type_query = (
            self.db.query(
                AgentMemory.memory_type,
                func.count(AgentMemory.id).label("count"),
            )
        )
        by_type_query = self._filter_by_ecosystem(by_type_query, AgentMemory)
        by_type_query = self._filter_by_time(by_type_query, AgentMemory, "created_at")
        if self.agent_id:
            by_type_query = by_type_query.filter(
                AgentMemory.entity_type == 'agent',
                AgentMemory.entity_id == self.agent_id
            )
        by_type = by_type_query.group_by(AgentMemory.memory_type).all()

        # By category
        by_category_query = (
            self.db.query(
                AgentMemory.memory_category,
                func.count(AgentMemory.id).label("count"),
            )
        )
        by_category_query = self._filter_by_ecosystem(by_category_query, AgentMemory)
        by_category_query = self._filter_by_time(by_category_query, AgentMemory, "created_at")
        if self.agent_id:
            by_category_query = by_category_query.filter(
                AgentMemory.entity_type == 'agent',
                AgentMemory.entity_id == self.agent_id
            )
        by_category = by_category_query.group_by(AgentMemory.memory_category).all()

        # Access stats
        never_accessed = base_query.filter(AgentMemory.accessed_count == 0).count()
        with_embeddings = base_query.filter(AgentMemory.embedding.isnot(None)).count()

        return {
            "total_created": total_memories,
            "avg_importance": round(float(avg_importance), 2),
            "never_accessed": never_accessed,
            "with_embeddings": with_embeddings,
            "by_type": {m.memory_type or "untyped": m.count for m in by_type},
            "by_category": {c.memory_category or "uncategorized": c.count for c in by_category},
        }


class SkillDataService(BaseReportDataService):
    """
    Skill execution statistics for reports.
    """

    def get_stats(self) -> Dict[str, Any]:
        """Get skill execution statistics."""
        try:
            from modules._models_core import SkillExecution, Skill

            base_query = self.db.query(SkillExecution)
            base_query = self._apply_all_filters(base_query, SkillExecution, "created_at", "agent_id")

            total_executions = base_query.count()
            successful = base_query.filter(SkillExecution.status == "completed").count()
            failed = base_query.filter(SkillExecution.status == "failed").count()

            # Top skills
            top_skills_query = (
                self.db.query(
                    Skill.name,
                    Skill.slug,
                    func.count(SkillExecution.id).label("count"),
                    func.sum(case((SkillExecution.status == "completed", 1), else_=0)).label("successful"),
                )
                .join(Skill, SkillExecution.skill_id == Skill.id)
            )
            top_skills_query = self._apply_all_filters(top_skills_query, SkillExecution, "created_at", "agent_id")
            top_skills = (
                top_skills_query
                .group_by(Skill.name, Skill.slug)
                .order_by(desc("count"))
                .limit(10)
                .all()
            )

            return {
                "total_executions": total_executions,
                "successful": successful,
                "failed": failed,
                "success_rate": round((successful / total_executions * 100) if total_executions > 0 else 0, 1),
                "top_skills": [
                    {
                        "name": s.name,
                        "slug": s.slug,
                        "count": s.count,
                        "success_rate": round((s.successful / s.count * 100) if s.count > 0 else 0, 1),
                    }
                    for s in top_skills
                ],
            }
        except Exception as e:
            logger.debug(f"Skill stats not available: {e}")
            return {
                "total_executions": 0,
                "successful": 0,
                "failed": 0,
                "success_rate": 0,
                "top_skills": [],
            }


class DegradationDataService(BaseReportDataService):
    """
    Health and degradation statistics for reports.
    """

    def get_stats(self, scope: str = "agent") -> Dict[str, Any]:
        """
        Get degradation statistics.

        Args:
            scope: "agent" or "ecosystem" for the entity type
        """
        try:
            from modules._models_core import DegradationEvent, DegradationState

            # Current state (for specific entity)
            current_state = None
            entity_id = self.agent_id if scope == "agent" else self.ecosystem_id

            if entity_id:
                state = (
                    self.db.query(DegradationState)
                    .filter(
                        DegradationState.scope == scope,
                        DegradationState.entity_id == entity_id,
                    )
                    .first()
                )
                if state:
                    current_state = {
                        "status": state.status,
                        "reason": state.reason,
                        "consecutive_failures": state.consecutive_failures,
                        "last_failure_at": state.last_failure_at.isoformat() if state.last_failure_at else None,
                        "last_recovery_at": state.last_recovery_at.isoformat() if state.last_recovery_at else None,
                        "recovery_eligible": state.recovery_eligible,
                    }

            # Events in period
            events_query = self.db.query(DegradationEvent).filter(
                DegradationEvent.scope == scope,
            )
            events_query = self._filter_by_time(events_query, DegradationEvent, "created_at")

            if entity_id:
                events_query = events_query.filter(DegradationEvent.entity_id == entity_id)

            total_events = events_query.count()
            degradations = events_query.filter(DegradationEvent.event_type == "degradation").count()
            recoveries = events_query.filter(DegradationEvent.event_type == "recovery").count()
            disabled_events = events_query.filter(DegradationEvent.event_type == "disabled").count()

            # Recent events
            recent_events = (
                events_query
                .order_by(DegradationEvent.created_at.desc())
                .limit(5)
                .all()
            )

            return {
                "current_state": current_state,
                "total_events": total_events,
                "degradations": degradations,
                "recoveries": recoveries,
                "disabled_events": disabled_events,
                "recent_events": [
                    {
                        "event_type": e.event_type,
                        "reason": e.reason,
                        "created_at": e.created_at.isoformat() if e.created_at else None,
                    }
                    for e in recent_events
                ],
            }
        except Exception as e:
            logger.debug(f"Degradation stats not available: {e}")
            return {
                "current_state": None,
                "total_events": 0,
                "degradations": 0,
                "recoveries": 0,
                "disabled_events": 0,
                "recent_events": [],
            }


class ErrorLogDataService(BaseReportDataService):
    """
    Error and warning log statistics for reports.
    """

    def get_stats(self) -> Dict[str, Any]:
        """Get error log statistics."""
        try:
            from modules._models_core import LogEntry

            base_query = self.db.query(LogEntry)
            base_query = self._apply_all_filters(base_query, LogEntry, "timestamp", "agent_id")

            # Error level: 40 = ERROR, 50 = CRITICAL
            errors = base_query.filter(LogEntry.level >= 40).count()
            warnings = base_query.filter(LogEntry.level == 30).count()  # 30 = WARNING

            # Top error messages
            top_errors_query = (
                self.db.query(
                    LogEntry.message,
                    func.count(LogEntry.id).label("count"),
                )
                .filter(LogEntry.level >= 40)
            )
            top_errors_query = self._apply_all_filters(top_errors_query, LogEntry, "timestamp", "agent_id")
            top_errors = (
                top_errors_query
                .group_by(LogEntry.message)
                .order_by(desc("count"))
                .limit(10)
                .all()
            )

            # Error trend (group by day)
            day_trunc = func.date_trunc("day", LogEntry.timestamp)
            trend_query = (
                self.db.query(
                    day_trunc.label("day"),
                    func.count(LogEntry.id).label("count"),
                )
                .filter(LogEntry.level >= 40)
            )
            trend_query = self._apply_all_filters(trend_query, LogEntry, "timestamp", "agent_id")
            trend = (
                trend_query.group_by(day_trunc).order_by(day_trunc).all()
            )

            return {
                "total_errors": errors,
                "total_warnings": warnings,
                "top_errors": [
                    {
                        "message": (e.message[:100] if e.message else "Unknown"),
                        "count": e.count,
                    }
                    for e in top_errors
                ],
                "error_trend": [
                    {
                        "date": t.day.isoformat() if t.day else None,
                        "count": t.count,
                    }
                    for t in trend
                ],
            }
        except Exception as e:
            logger.debug(f"Error log stats not available: {e}")
            return {
                "total_errors": 0,
                "total_warnings": 0,
                "top_errors": [],
                "error_trend": [],
            }


class WorkflowDataServiceExtended(BaseReportDataService):
    """
    Extended workflow statistics for reports.

    Note: WorkflowExecution may not have agent_id, so agent filtering
    is limited. This service provides what's available.
    """

    def get_stats(self) -> Dict[str, Any]:
        """Get workflow execution statistics."""
        from modules._models_core import WorkflowExecution, LangGraphWorkflow

        base_query = self.db.query(WorkflowExecution)
        base_query = self._filter_by_ecosystem(base_query, WorkflowExecution)
        base_query = self._filter_by_time(base_query, WorkflowExecution, "started_at")
        # Note: WorkflowExecution doesn't have agent_id - skip agent filtering

        total_executions = base_query.count()
        completed = base_query.filter(WorkflowExecution.status == "completed").count()
        failed = base_query.filter(WorkflowExecution.status == "failed").count()
        running = base_query.filter(WorkflowExecution.status == "running").count()

        # Total cost
        total_cost_query = self.db.query(func.sum(WorkflowExecution.total_cost_usd))
        total_cost_query = self._filter_by_ecosystem(total_cost_query, WorkflowExecution)
        total_cost_query = self._filter_by_time(total_cost_query, WorkflowExecution, "started_at")
        total_cost = total_cost_query.scalar() or 0.0

        # Average duration
        avg_duration_query = self.db.query(func.avg(WorkflowExecution.duration_ms))
        avg_duration_query = self._filter_by_ecosystem(avg_duration_query, WorkflowExecution)
        avg_duration_query = self._filter_by_time(avg_duration_query, WorkflowExecution, "started_at")
        avg_duration = avg_duration_query.scalar() or 0

        # Top workflows
        top_workflows_query = (
            self.db.query(
                LangGraphWorkflow.name,
                LangGraphWorkflow.slug,
                func.count(WorkflowExecution.id).label("count"),
                func.sum(WorkflowExecution.total_cost_usd).label("total_cost"),
                func.avg(WorkflowExecution.duration_ms).label("avg_duration"),
            )
            .join(LangGraphWorkflow, WorkflowExecution.workflow_id == LangGraphWorkflow.id)
        )
        top_workflows_query = self._filter_by_ecosystem(top_workflows_query, WorkflowExecution)
        top_workflows_query = self._filter_by_time(top_workflows_query, WorkflowExecution, "started_at")
        top_workflows = (
            top_workflows_query
            .group_by(LangGraphWorkflow.name, LangGraphWorkflow.slug)
            .order_by(desc("count"))
            .limit(10)
            .all()
        )

        return {
            "total_executions": total_executions,
            "completed": completed,
            "failed": failed,
            "running": running,
            "success_rate": round((completed / total_executions * 100) if total_executions > 0 else 0, 1),
            "total_cost_usd": round(float(total_cost), 4),
            "avg_duration_ms": round(float(avg_duration), 1),
            "top_workflows": [
                {
                    "name": w.name,
                    "slug": w.slug,
                    "count": w.count,
                    "total_cost": round(float(w.total_cost or 0), 4),
                    "avg_duration_ms": round(float(w.avg_duration or 0), 1),
                }
                for w in top_workflows
            ],
        }


class ContentDataService(BaseReportDataService):
    """
    Content creation statistics for reports.
    """

    def get_stats(self) -> Dict[str, Any]:
        """Get content creation statistics."""
        from modules._models_core import Content

        base_query = self.db.query(Content)
        base_query = self._filter_by_ecosystem(base_query, Content)
        base_query = self._filter_by_time(base_query, Content, "uploaded_at")

        if self.agent_id:
            base_query = base_query.filter(Content.created_by_agent_id == self.agent_id)

        total_created = base_query.count()

        # By category
        by_category_query = (
            self.db.query(
                Content.category,
                func.count(Content.id).label("count"),
            )
        )
        by_category_query = self._filter_by_ecosystem(by_category_query, Content)
        by_category_query = self._filter_by_time(by_category_query, Content, "uploaded_at")
        if self.agent_id:
            by_category_query = by_category_query.filter(Content.created_by_agent_id == self.agent_id)
        by_category = by_category_query.group_by(Content.category).all()

        # By processing status
        by_status_query = (
            self.db.query(
                Content.vector_processing_status,
                func.count(Content.id).label("count"),
            )
        )
        by_status_query = self._filter_by_ecosystem(by_status_query, Content)
        by_status_query = self._filter_by_time(by_status_query, Content, "uploaded_at")
        if self.agent_id:
            by_status_query = by_status_query.filter(Content.created_by_agent_id == self.agent_id)
        by_status = by_status_query.group_by(Content.vector_processing_status).all()

        return {
            "total_created": total_created,
            "by_category": {c.memory_category or "uncategorized": c.count for c in by_category},
            "by_processing_status": {s.vector_processing_status or "unknown": s.count for s in by_status},
        }


class SocialDataService(BaseReportDataService):
    """
    Social activity statistics for reports.
    """

    def get_stats(self) -> Dict[str, Any]:
        """Get social activity statistics."""
        try:
            from modules.models.social import SocialPost, SocialReaction, SocialComment

            # Posts by agent
            posts_query = self.db.query(SocialPost)
            posts_query = self._filter_by_ecosystem(posts_query, SocialPost)
            posts_query = self._filter_by_time(posts_query, SocialPost, "created_at")

            if self.agent_id:
                posts_query = posts_query.filter(SocialPost.author_agent_id == self.agent_id)

            total_posts = posts_query.count()

            # Reactions received (on agent's posts)
            reactions_received = 0
            if self.agent_id and total_posts > 0:
                post_ids = [p.id for p in posts_query.limit(1000).all()]
                if post_ids:
                    reactions_received = (
                        self.db.query(func.count(SocialReaction.id))
                        .filter(SocialReaction.post_id.in_(post_ids))
                        .scalar() or 0
                    )

            # Comments received
            comments_received = 0
            if self.agent_id and total_posts > 0:
                post_ids = [p.id for p in posts_query.limit(1000).all()]
                if post_ids:
                    comments_received = (
                        self.db.query(func.count(SocialComment.id))
                        .filter(SocialComment.post_id.in_(post_ids))
                        .scalar() or 0
                    )

            return {
                "total_posts": total_posts,
                "reactions_received": reactions_received,
                "comments_received": comments_received,
            }
        except Exception as e:
            logger.debug(f"Social stats not available: {e}")
            return {
                "total_posts": 0,
                "reactions_received": 0,
                "comments_received": 0,
            }
