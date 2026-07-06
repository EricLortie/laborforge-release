"""
Task Value Estimator Service.

Estimates the value of tasks before execution to skip low-value operations.
The anti-slop contract uses this service as a scoring input for autonomy and
other side-effecting scheduled work.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, List

from sqlalchemy.orm import Session
from sqlalchemy import func

logger = logging.getLogger(__name__)

BOOTSTRAP_THRESHOLDS = {
    "min_value_threshold": 0.25,
    "social_min_room_messages_24h": 1,
    "social_min_unique_users_24h": 1,
    "social_high_activity_messages": 10,
    "social_agent_cooldown_hours": 1,
    "content_min_source_documents": 1,
    "content_min_audience_size": 1,
    "low_engagement_penalty": 0.2,
    "recent_similar_task_hours": 2,
    "recent_similar_task_penalty": 0.35,
    "autonomy_recent_runs_hours": 24,
    "autonomy_low_outcome_penalty": 0.35,
}


@dataclass
class ValueEstimate:
    """Result of a value estimation."""
    value: float  # 0.0 - 1.0
    should_execute: bool
    reason: str
    factors: Dict[str, float] = field(default_factory=dict)
    suggestions: List[str] = field(default_factory=list)


# Mature-mode thresholds - can be overridden per ecosystem
DEFAULT_THRESHOLDS = {
    # Minimum value to execute (0.0 - 1.0)
    "min_value_threshold": 0.3,

    # Social task thresholds
    "social_min_room_messages_24h": 3,      # Skip if room has <3 messages in 24h
    "social_min_unique_users_24h": 1,       # Skip if <1 unique users in 24h
    "social_high_activity_messages": 20,    # High value if >20 messages
    "social_agent_cooldown_hours": 2,       # Low value if agent posted recently

    # Content task thresholds
    "content_min_source_documents": 1,      # Skip if no source documents
    "content_min_audience_size": 2,         # Skip if audience too small

    # General thresholds
    "low_engagement_penalty": 0.3,          # Reduce value by 30% for low-engagement agents
    "recent_similar_task_hours": 4,         # Check for similar tasks in last 4h
    "recent_similar_task_penalty": 0.5,     # Reduce value by 50% if similar task recent
    "autonomy_recent_runs_hours": 36,
    "autonomy_low_outcome_penalty": 0.5,
}

# Value weights for different factors
VALUE_WEIGHTS = {
    "room_activity": 0.3,       # 30% weight on room activity
    "audience_size": 0.2,       # 20% weight on audience
    "agent_engagement": 0.25,   # 25% weight on agent's track record
    "freshness": 0.15,          # 15% weight on content freshness
    "task_specific": 0.1,       # 10% weight on task-specific factors
}


class TaskValueEstimator:
    """
    Estimates task value to prevent wasteful execution.

    Philosophy: Every LLM call costs tokens. Don't spend them on:
    - Posts to empty rooms nobody will see
    - Content for non-existent audiences
    - Work that was just done recently
    - Tasks from agents with poor engagement history
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        thresholds: Optional[Dict[str, Any]] = None,
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.thresholds = thresholds or self._load_ecosystem_thresholds()

    def _load_ecosystem_thresholds(self) -> Dict[str, Any]:
        """Load value thresholds from ecosystem settings or use defaults."""
        from modules.models import Ecosystem

        try:
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == self.ecosystem_id
            ).first()

            settings = getattr(ecosystem, "settings", None)
            if not isinstance(settings, dict):
                settings = {}
            agent_autonomy = settings.get("agent_autonomy") if isinstance(settings.get("agent_autonomy"), dict) else {}
            mode = str(agent_autonomy.get("policy_mode") or "").strip().lower()
            base = BOOTSTRAP_THRESHOLDS if mode == "bootstrap" else DEFAULT_THRESHOLDS
            custom = settings.get("task_value_thresholds", {})
            if isinstance(custom, dict) and custom:
                return {**base, **custom}
            return dict(base)
        except Exception as e:
            logger.debug(f"Error loading ecosystem thresholds: {e}")

        return dict(DEFAULT_THRESHOLDS)

    def estimate_task_value(
        self,
        task_type: str,
        context: Dict[str, Any],
    ) -> ValueEstimate:
        """
        Estimate the value of a task.

        Args:
            task_type: Type of task (social_post, content_creation, etc.)
            context: Task context with relevant IDs and metadata

        Returns:
            ValueEstimate with value score and execution recommendation
        """
        # Route to specific estimator
        estimators = {
            "social_post": self._estimate_social_post_value,
            "social_message": self._estimate_social_post_value,  # Same logic
            "room_message": self._estimate_social_post_value,
            "content_creation": self._estimate_content_value,
            "document_summary": self._estimate_content_value,
            "agent_autonomy_moment": self._estimate_autonomy_value,
            "agent-task": self._estimate_agent_task_value,
            "job_scheduled_work": self._estimate_agent_task_value,
        }

        estimator = estimators.get(task_type, self._estimate_default_value)
        return estimator(context)

    def _estimate_social_post_value(self, context: Dict[str, Any]) -> ValueEstimate:
        """Estimate value of a social post/message task."""
        from modules.models import SocialRoom, Message, AgentQuota

        factors = {}
        suggestions = []
        room_id = context.get("room_id")
        agent_id = context.get("agent_id")

        if not room_id:
            return ValueEstimate(
                value=0.5,
                should_execute=True,
                reason="no_room_context",
                factors={"default": 0.5},
            )

        try:
            room = self.db.query(SocialRoom).filter(SocialRoom.id == room_id).first()
            if not room:
                return ValueEstimate(
                    value=0.2,
                    should_execute=False,
                    reason="room_not_found",
                    factors={"room_exists": 0.0},
                )

            now = datetime.now(timezone.utc)
            day_ago = now - timedelta(hours=24)

            # Factor 1: Room activity (message count in 24h)
            message_count = self.db.query(func.count(Message.id)).filter(
                Message.conversation_id == room.conversation_id,
                Message.created_at >= day_ago,
            ).scalar() or 0

            min_messages = self.thresholds["social_min_room_messages_24h"]
            high_messages = self.thresholds["social_high_activity_messages"]

            if message_count < min_messages:
                factors["room_activity"] = 0.1
                suggestions.append(f"Room has only {message_count} messages in 24h (min: {min_messages})")
            elif message_count >= high_messages:
                factors["room_activity"] = 1.0
            else:
                # Linear scale between min and high
                factors["room_activity"] = 0.3 + 0.7 * (message_count - min_messages) / (high_messages - min_messages)

            # Factor 2: Unique users in room (24h)
            unique_users = self.db.query(Message.sender_id).filter(
                Message.conversation_id == room.conversation_id,
                Message.sender_type == "user",
                Message.created_at >= day_ago,
            ).distinct().count()

            min_users = self.thresholds["social_min_unique_users_24h"]
            if unique_users < min_users:
                factors["audience_size"] = 0.2
                suggestions.append(f"Only {unique_users} unique users in 24h")
            else:
                factors["audience_size"] = min(1.0, 0.3 + 0.1 * unique_users)

            # Factor 3: Agent engagement history
            if agent_id:
                quota = self.db.query(AgentQuota).filter(
                    AgentQuota.agent_id == agent_id
                ).first()

                if quota and quota.engagement_check_count and quota.engagement_check_count > 5:
                    engagement_rate = (quota.engagement_success_count or 0) / quota.engagement_check_count
                    factors["agent_engagement"] = max(0.2, min(1.0, engagement_rate * 2))

                    if engagement_rate < 0.1:
                        suggestions.append(f"Agent has low engagement rate ({engagement_rate:.1%})")
                else:
                    factors["agent_engagement"] = 0.5  # Default for new agents

                # Factor 4: Freshness - has agent posted to this room recently?
                cooldown_hours = self.thresholds["social_agent_cooldown_hours"]
                cooldown_cutoff = now - timedelta(hours=cooldown_hours)

                recent_post = self.db.query(Message.id).filter(
                    Message.conversation_id == room.conversation_id,
                    Message.sender_type == "agent",
                    Message.sender_id == agent_id,
                    Message.created_at >= cooldown_cutoff,
                ).first()

                if recent_post:
                    factors["freshness"] = 0.3
                    suggestions.append(f"Agent posted to this room within {cooldown_hours}h")
                else:
                    factors["freshness"] = 1.0
            else:
                factors["agent_engagement"] = 0.5
                factors["freshness"] = 0.5

            # Calculate weighted value
            value = sum(
                factors.get(k, 0.5) * VALUE_WEIGHTS.get(k, 0.1)
                for k in VALUE_WEIGHTS.keys()
            )

            # Normalize to 0-1
            value = max(0.0, min(1.0, value))

            should_execute = value >= self.thresholds["min_value_threshold"]

            return ValueEstimate(
                value=round(value, 2),
                should_execute=should_execute,
                reason="value_estimated" if should_execute else "below_threshold",
                factors=factors,
                suggestions=suggestions,
            )

        except Exception as e:
            logger.warning(f"Error estimating social post value: {e}")
            return ValueEstimate(
                value=0.5,
                should_execute=True,
                reason=f"estimation_error: {e}",
                factors={"error": 0.5},
            )

    def _estimate_content_value(self, context: Dict[str, Any]) -> ValueEstimate:
        """Estimate value of content creation/summary tasks."""
        from modules.models import Content, Ecosystem

        factors = {}
        suggestions = []
        content_id = context.get("content_id")
        ecosystem_id = context.get("ecosystem_id", self.ecosystem_id)

        try:
            # Factor 1: Does source content exist?
            if content_id:
                content = self.db.query(Content).filter(Content.id == content_id).first()
                if not content:
                    return ValueEstimate(
                        value=0.1,
                        should_execute=False,
                        reason="content_not_found",
                        factors={"content_exists": 0.0},
                    )
                factors["content_exists"] = 1.0

                # Check if already processed
                if content.summary and len(content.summary) > 100:
                    factors["freshness"] = 0.2
                    suggestions.append("Content already has summary")
                else:
                    factors["freshness"] = 1.0
            else:
                factors["content_exists"] = 0.5

            # Factor 2: Audience size (ecosystem member count)
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == ecosystem_id
            ).first()

            if ecosystem:
                # Check member count via relationship if available
                min_audience = self.thresholds["content_min_audience_size"]
                # Assume reasonable audience if ecosystem exists
                factors["audience_size"] = 0.7
            else:
                factors["audience_size"] = 0.3

            # Calculate weighted value
            value = (
                factors.get("content_exists", 0.5) * 0.4 +
                factors.get("freshness", 0.5) * 0.3 +
                factors.get("audience_size", 0.5) * 0.3
            )

            should_execute = value >= self.thresholds["min_value_threshold"]

            return ValueEstimate(
                value=round(value, 2),
                should_execute=should_execute,
                reason="value_estimated" if should_execute else "below_threshold",
                factors=factors,
                suggestions=suggestions,
            )

        except Exception as e:
            logger.warning(f"Error estimating content value: {e}")
            return ValueEstimate(
                value=0.5,
                should_execute=True,
                reason=f"estimation_error: {e}",
            )

    def _estimate_agent_task_value(self, context: Dict[str, Any]) -> ValueEstimate:
        """Estimate value of general agent tasks."""
        from modules.models import Task, AgentQuota

        factors = {}
        suggestions = []
        agent_id = context.get("agent_id") or context.get("target_agent_id")
        job_slug = context.get("job_slug")
        schedule_key = context.get("schedule_key")

        try:
            # Factor 1: Agent engagement history
            if agent_id:
                quota = self.db.query(AgentQuota).filter(
                    AgentQuota.agent_id == agent_id
                ).first()

                if quota and quota.engagement_check_count and quota.engagement_check_count > 5:
                    engagement_rate = (quota.engagement_success_count or 0) / quota.engagement_check_count
                    factors["agent_engagement"] = max(0.2, min(1.0, engagement_rate * 2))
                else:
                    factors["agent_engagement"] = 0.6  # Benefit of doubt for new agents
            else:
                factors["agent_engagement"] = 0.5

            # Factor 2: Recent similar task check
            if job_slug and schedule_key:
                recent_hours = self.thresholds["recent_similar_task_hours"]
                cutoff = datetime.now(timezone.utc) - timedelta(hours=recent_hours)

                # Check for completed similar tasks.
                # Avoid JSON `.astext` to stay compatible across SQLAlchemy JSON comparator variants.
                recent_tasks = self.db.query(Task.id, Task.input_data).filter(
                    Task.ecosystem_id == self.ecosystem_id,
                    Task.target_agent_id == agent_id,
                    Task.status == "completed",
                    Task.last_run >= cutoff,
                ).all()
                similar_task = next(
                    (
                        task_id
                        for task_id, input_data in recent_tasks
                        if isinstance(input_data, dict)
                        and input_data.get("job_slug") == job_slug
                        and input_data.get("schedule_key") == schedule_key
                    ),
                    None,
                )

                if similar_task:
                    factors["freshness"] = 0.4
                    suggestions.append(f"Similar task completed within {recent_hours}h")
                else:
                    factors["freshness"] = 1.0
            else:
                factors["freshness"] = 0.7

            # Factor 3: Task priority from context
            priority = context.get("priority", "normal")
            priority_values = {"high": 1.0, "normal": 0.7, "low": 0.4}
            factors["task_priority"] = priority_values.get(priority, 0.7)

            # Calculate weighted value
            value = (
                factors.get("agent_engagement", 0.5) * 0.4 +
                factors.get("freshness", 0.7) * 0.35 +
                factors.get("task_priority", 0.7) * 0.25
            )

            should_execute = value >= self.thresholds["min_value_threshold"]

            return ValueEstimate(
                value=round(value, 2),
                should_execute=should_execute,
                reason="value_estimated" if should_execute else "below_threshold",
                factors=factors,
                suggestions=suggestions,
            )

        except Exception as e:
            logger.warning(f"Error estimating agent task value: {e}")
            return ValueEstimate(
                value=0.5,
                should_execute=True,
                reason=f"estimation_error: {e}",
            )

    def _estimate_autonomy_value(self, context: Dict[str, Any]) -> ValueEstimate:
        """Estimate value of autonomy moments with stronger anti-slop heuristics."""
        from modules.models import AgentQuota, Conversation, InternalProject, Message, SocialRoom, Task

        factors: Dict[str, float] = {}
        suggestions: List[str] = []
        agent_id = context.get("agent_id") or context.get("target_agent_id")
        room_id = context.get("room_id")
        target_conversation_id = context.get("target_conversation_id")
        now = datetime.now(timezone.utc)

        try:
            # Factor 1: Novelty against recent autonomy runs
            lookback_hours = int(self.thresholds.get("autonomy_recent_runs_hours", 36) or 36)
            cutoff = now - timedelta(hours=lookback_hours)
            recent_runs = (
                self.db.query(Task)
                .filter(
                    Task.ecosystem_id == self.ecosystem_id,
                    Task.target_agent_id == agent_id,
                    Task.task_type == "agent_autonomy_moment",
                    Task.last_run.isnot(None),
                    Task.last_run >= cutoff,
                )
                .order_by(Task.last_run.desc())
                .limit(6)
                .all()
            )
            recent_verified = 0
            recent_nonproductive = 0
            for task in recent_runs:
                tool_results = task.tool_results if isinstance(task.tool_results, dict) else {}
                outcome = tool_results.get("outcome_verification") if isinstance(tool_results, dict) else None
                if isinstance(outcome, dict) and outcome.get("verified"):
                    recent_verified += 1
                elif isinstance(outcome, dict) and str(outcome.get("productive_status") or "").strip().lower() == "nonproductive":
                    recent_nonproductive += 1
            if not recent_runs:
                factors["novelty"] = 0.8
            elif recent_verified == 0 and recent_nonproductive >= 2:
                factors["novelty"] = 0.15
                suggestions.append("Recent autonomy runs did not create durable outcomes")
            elif recent_verified > 0:
                factors["novelty"] = 0.7
            else:
                factors["novelty"] = 0.4

            # Factor 2: Reachable state change
            has_target_surface = bool(room_id or target_conversation_id or context.get("project_id") or context.get("content_id"))
            if not has_target_surface:
                live_social_rooms = self.db.query(SocialRoom).join(
                    Conversation, Conversation.id == SocialRoom.conversation_id
                ).filter(Conversation.ecosystem_id == self.ecosystem_id).count()
                live_projects = self.db.query(InternalProject).filter(
                    InternalProject.ecosystem_id == self.ecosystem_id,
                    InternalProject.is_archived == False,  # noqa: E712
                ).count()
                has_target_surface = bool(live_social_rooms or live_projects)
            factors["reachable_outcome"] = 0.9 if has_target_surface else 0.15
            if not has_target_surface:
                suggestions.append("No reachable social, project, or artifact surface detected")

            # Factor 3: Ecosystem has live surfaces now
            live_cutoff = now - timedelta(hours=48)
            recent_social_activity = self.db.query(Message.id).join(
                Conversation, Conversation.id == Message.conversation_id
            ).filter(
                Conversation.ecosystem_id == self.ecosystem_id,
                Conversation.is_social_room == True,  # noqa: E712
                Message.created_at >= live_cutoff,
            ).count()
            factors["live_surface"] = 0.85 if recent_social_activity > 0 else (0.55 if has_target_surface else 0.2)
            if recent_social_activity == 0:
                suggestions.append("No recent social activity found; prefer journal-only or artifacts")

            # Factor 4: Track record / engagement
            if agent_id:
                quota = self.db.query(AgentQuota).filter(AgentQuota.agent_id == agent_id).first()
                if quota and quota.engagement_check_count and quota.engagement_check_count > 5:
                    engagement_rate = (quota.engagement_success_count or 0) / quota.engagement_check_count
                    factors["agent_engagement"] = max(0.1, min(1.0, engagement_rate * 2))
                    if engagement_rate < 0.1:
                        suggestions.append(f"Low downstream engagement ({engagement_rate:.1%})")
                else:
                    factors["agent_engagement"] = 0.5
            else:
                factors["agent_engagement"] = 0.4

            # Factor 5: Reflective chatter penalty
            planned_prompt = str(context.get("message") or context.get("prompt") or context.get("description") or "").lower()
            reflective_markers = ("reflect", "journal", "status update", "check in", "what i did", "to-do")
            if planned_prompt and any(marker in planned_prompt for marker in reflective_markers):
                factors["reflection_penalty"] = 0.1
                suggestions.append("Task framing looks reflective; prefer journal-only unless state change is clear")
            else:
                factors["reflection_penalty"] = 1.0

            value = (
                factors.get("novelty", 0.5) * 0.28 +
                factors.get("reachable_outcome", 0.5) * 0.24 +
                factors.get("live_surface", 0.5) * 0.18 +
                factors.get("agent_engagement", 0.5) * 0.15 +
                factors.get("reflection_penalty", 0.5) * 0.15
            )

            if recent_nonproductive >= 2:
                value *= (1.0 - float(self.thresholds.get("autonomy_low_outcome_penalty", 0.5) or 0.5))

            value = max(0.0, min(1.0, value))
            should_execute = value >= float(self.thresholds["min_value_threshold"])

            return ValueEstimate(
                value=round(value, 2),
                should_execute=should_execute,
                reason="value_estimated" if should_execute else "below_threshold",
                factors=factors,
                suggestions=suggestions,
            )
        except Exception as e:
            logger.warning(f"Error estimating autonomy value: {e}")
            return ValueEstimate(
                value=0.0,
                should_execute=False,
                reason=f"estimation_error: {e}",
                factors={"error": 0.0},
                suggestions=["Retry after estimator recovery"],
            )

    def _estimate_default_value(self, context: Dict[str, Any]) -> ValueEstimate:
        """Default estimator for unknown task types - allow execution."""
        return ValueEstimate(
            value=0.5,
            should_execute=True,
            reason="unknown_task_type_allowed",
            factors={"default": 0.5},
        )


# Convenience function for quick checks
def estimate_task_value(
    db: Session,
    ecosystem_id: int,
    task_type: str,
    context: Dict[str, Any],
) -> ValueEstimate:
    """
    Quick estimate of task value.

    Usage:
        result = estimate_task_value(db, eco_id, "social_post", {"room_id": 123})
        if not result.should_execute:
            return {"status": "skipped", "reason": result.reason}
    """
    estimator = TaskValueEstimator(db, ecosystem_id)
    return estimator.estimate_task_value(task_type, context)


def should_execute_task(
    db: Session,
    ecosystem_id: int,
    task_type: str,
    context: Dict[str, Any],
) -> bool:
    """
    Simple boolean check if task should execute.

    Usage:
        if not should_execute_task(db, eco_id, "social_post", {"room_id": 123}):
            return {"status": "skipped"}
    """
    result = estimate_task_value(db, ecosystem_id, task_type, context)
    return result.should_execute
