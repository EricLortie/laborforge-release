"""
Autonomy quality gate helpers.

Centralizes preflight scoring for autonomous work so scheduled autonomy,
governed social responses, and other side-effecting runs can share the same
novelty/evidence/outcome contract.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID


DEFAULT_AUTONOMY_POLICY: Dict[str, Any] = {
    "policy_mode": "mature",
    "recent_action_lookback_hours": 24,
    "live_surface_window_hours": 48,
    "min_value_threshold": 0.55,
    "artifact_min_value_threshold": 0.45,
    "project_min_value_threshold": 0.55,
    "public_post_min_value_threshold": 0.6,
}

BOOTSTRAP_AUTONOMY_POLICY: Dict[str, Any] = {
    "policy_mode": "bootstrap",
    "recent_action_lookback_hours": 12,
    "live_surface_window_hours": 168,
    "min_value_threshold": 0.3,
    "artifact_min_value_threshold": 0.25,
    "project_min_value_threshold": 0.3,
    "public_post_min_value_threshold": 0.3,
}


@dataclass
class QualityGateResult:
    """Structured preflight result for autonomous work."""

    gate_status: str
    task_type: str
    policy_mode: str
    value_estimate: float
    value_reason: str
    value_factors: Dict[str, float] = field(default_factory=dict)
    suggestions: list[str] = field(default_factory=list)
    allow_public_post: bool = False
    allow_artifact_creation: bool = False
    allow_project_action: bool = False
    requires_outcome_verification: bool = True
    journal_only_reason: Optional[str] = None
    defer_reason: Optional[str] = None
    live_surface_summary: Dict[str, Any] = field(default_factory=dict)
    recent_runs_summary: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "gate_status": self.gate_status,
            "task_type": self.task_type,
            "policy_mode": self.policy_mode,
            "value_estimate": self.value_estimate,
            "value_reason": self.value_reason,
            "value_factors": self.value_factors,
            "suggestions": list(self.suggestions),
            "allow_public_post": self.allow_public_post,
            "allow_artifact_creation": self.allow_artifact_creation,
            "allow_project_action": self.allow_project_action,
            "requires_outcome_verification": self.requires_outcome_verification,
            "journal_only_reason": self.journal_only_reason,
            "defer_reason": self.defer_reason,
            "live_surface_summary": self.live_surface_summary,
            "recent_runs_summary": self.recent_runs_summary,
        }


@dataclass
class OutcomeBaseline:
    """Before-execution durable state snapshot."""

    captured_at: datetime
    social_posts: int = 0
    social_room_messages: int = 0
    content_records: int = 0
    document_drafts: int = 0
    issues_created: int = 0
    issue_comments_created: int = 0
    notifications_created: int = 0


@dataclass
class OutcomeVerificationResult:
    """Post-execution durable outcome verdict."""

    verified: bool
    productive_status: str
    outcome_type: Optional[str] = None
    deltas: Dict[str, int] = field(default_factory=dict)
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verified": self.verified,
            "productive_status": self.productive_status,
            "outcome_type": self.outcome_type,
            "deltas": self.deltas,
            "details": self.details,
        }


def load_autonomy_policy(db: Session, ecosystem_id: Optional[int]) -> Dict[str, Any]:
    """Load autonomy policy settings for an ecosystem with admin fallback."""
    from modules.models import Ecosystem

    def _extract_policy(eco: Any) -> Dict[str, Any]:
        settings = getattr(eco, "settings", None)
        if not isinstance(settings, dict):
            return {}
        agent_autonomy = settings.get("agent_autonomy")
        if not isinstance(agent_autonomy, dict):
            return {}
        quality_gate = agent_autonomy.get("quality_gate")
        if isinstance(quality_gate, dict):
            merged = dict(agent_autonomy)
            merged.update(quality_gate)
            return merged
        return dict(agent_autonomy)

    admin_policy = {}
    admin_eco = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if admin_eco is not None:
        admin_policy = _extract_policy(admin_eco)

    eco_policy = {}
    if ecosystem_id is not None:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem is not None:
            eco_policy = _extract_policy(ecosystem)

    mode = str(eco_policy.get("policy_mode") or admin_policy.get("policy_mode") or "").strip().lower()
    base = BOOTSTRAP_AUTONOMY_POLICY if mode == "bootstrap" else DEFAULT_AUTONOMY_POLICY
    merged = dict(base)
    merged.update(admin_policy)
    merged.update(eco_policy)
    merged["policy_mode"] = "bootstrap" if str(merged.get("policy_mode", "")).strip().lower() == "bootstrap" else "mature"
    return merged


def evaluate_quality_gate(
    db: Session,
    *,
    ecosystem_id: Optional[int],
    task_type: str,
    context: Dict[str, Any],
) -> QualityGateResult:
    """
    Evaluate whether autonomous work should produce public side effects.

    This is intentionally conservative:
    - evaluation errors should defer execution
    - low-value work becomes journal-only
    - public posting requires both value and a live surface
    """
    from modules.services.activity_threshold_service import ActivityThresholdService
    from modules.services.task_value_estimator import TaskValueEstimator

    policy = load_autonomy_policy(db, ecosystem_id)
    normalized_type = (task_type or "unknown").strip().lower()
    try:
        estimator = TaskValueEstimator(db, ecosystem_id or ADMIN_ECOSYSTEM_ID)
        value_result = estimator.estimate_task_value(normalized_type, context)

        live_surface_summary = _build_live_surface_summary(
            db,
            ecosystem_id=ecosystem_id,
            room_id=context.get("room_id"),
            target_conversation_id=context.get("target_conversation_id"),
            lookback_hours=int(policy.get("live_surface_window_hours", 48) or 48),
        )
        recent_runs_summary = _build_recent_run_summary(
            db,
            ecosystem_id=ecosystem_id,
            agent_id=context.get("agent_id") or context.get("target_agent_id"),
            lookback_hours=int(policy.get("recent_action_lookback_hours", 24) or 24),
        )

        has_live_surface = bool(
            live_surface_summary.get("recent_social_messages")
            or live_surface_summary.get("social_rooms")
            or live_surface_summary.get("projects")
            or live_surface_summary.get("pending_tasks")
        )
        low_outcome_history = (
            recent_runs_summary.get("recent_runs", 0) >= 2
            and recent_runs_summary.get("verified_runs", 0) == 0
        )
        poor_outcome_rate = (
            recent_runs_summary.get("recent_runs", 0) >= 4
            and (
                recent_runs_summary.get("verified_runs", 0)
                / max(1, recent_runs_summary.get("recent_runs", 0))
            )
            < 0.25
        )

        allow_public_post = bool(
            value_result.value >= float(policy.get("public_post_min_value_threshold", 0.6) or 0.6)
            and has_live_surface
        )
        allow_artifact_creation = bool(
            value_result.value >= float(policy.get("artifact_min_value_threshold", 0.45) or 0.45)
        )
        allow_project_action = bool(
            value_result.value >= float(policy.get("project_min_value_threshold", 0.55) or 0.55)
            and bool(live_surface_summary.get("projects"))
        )

        if normalized_type in {"social_message", "social_post", "room_message"} and ecosystem_id is not None:
            activity_service = ActivityThresholdService(db, ecosystem_id)
            agent_id = context.get("agent_id") or context.get("target_agent_id")
            if agent_id:
                activity_result = activity_service.should_create_post(int(agent_id))
                allow_public_post = allow_public_post and activity_result.should_post
                if not activity_result.should_post and not value_result.suggestions:
                    value_result.suggestions.append(activity_result.reason or "social_posting_not_allowed")

        if low_outcome_history and policy["policy_mode"] == "mature":
            allow_public_post = False
            if value_result.reason == "value_estimated":
                value_result.reason = "recent_runs_not_producing_outcomes"
            value_result.suggestions.append("Recent autonomy runs did not produce verified outcomes")
        if poor_outcome_rate and policy["policy_mode"] == "mature":
            allow_public_post = False
            allow_artifact_creation = False
            allow_project_action = False
            if value_result.reason == "value_estimated":
                value_result.reason = "recent_verified_outcome_rate_too_low"
            value_result.suggestions.append(
                "Recent autonomy verified-outcome rate is below the paid-action threshold"
            )

        min_value = float(policy.get("min_value_threshold", 0.55) or 0.55)
        if value_result.value < min_value:
            return QualityGateResult(
                gate_status="journal_only",
                task_type=normalized_type,
                policy_mode=policy["policy_mode"],
                value_estimate=round(value_result.value, 2),
                value_reason=value_result.reason,
                value_factors=value_result.factors,
                suggestions=value_result.suggestions,
                allow_public_post=False,
                allow_artifact_creation=False,
                allow_project_action=False,
                journal_only_reason=f"Low expected value ({value_result.value:.2f})",
                live_surface_summary=live_surface_summary,
                recent_runs_summary=recent_runs_summary,
            )

        if not allow_public_post and not allow_artifact_creation and not allow_project_action:
            return QualityGateResult(
                gate_status="journal_only",
                task_type=normalized_type,
                policy_mode=policy["policy_mode"],
                value_estimate=round(value_result.value, 2),
                value_reason=value_result.reason,
                value_factors=value_result.factors,
                suggestions=value_result.suggestions,
                journal_only_reason="No defensible external action target was found",
                live_surface_summary=live_surface_summary,
                recent_runs_summary=recent_runs_summary,
            )

        return QualityGateResult(
            gate_status="allow",
            task_type=normalized_type,
            policy_mode=policy["policy_mode"],
            value_estimate=round(value_result.value, 2),
            value_reason=value_result.reason,
            value_factors=value_result.factors,
            suggestions=value_result.suggestions,
            allow_public_post=allow_public_post,
            allow_artifact_creation=allow_artifact_creation,
            allow_project_action=allow_project_action,
            live_surface_summary=live_surface_summary,
            recent_runs_summary=recent_runs_summary,
        )
    except Exception as exc:
        return QualityGateResult(
            gate_status="defer",
            task_type=normalized_type,
            policy_mode=policy["policy_mode"],
            value_estimate=0.0,
            value_reason="quality_gate_error",
            suggestions=["Retry after gate dependencies recover"],
            defer_reason=f"quality_gate_error: {exc}",
        )


def capture_outcome_baseline(
    db: Session,
    *,
    ecosystem_id: Optional[int],
    agent_id: Optional[int],
    target_conversation_id: Optional[int] = None,
) -> OutcomeBaseline:
    """Capture durable state counts before a run."""
    from modules.models import Content, DocumentDraft, InternalIssue, InternalIssueComment, Message, Notification
    from modules.models.social import SocialPost

    baseline = OutcomeBaseline(captured_at=datetime.now(timezone.utc))
    if not agent_id:
        return baseline

    baseline.social_posts = db.query(SocialPost).filter(SocialPost.author_agent_id == agent_id).count()
    baseline.content_records = db.query(Content).filter(Content.created_by_agent_id == agent_id).count()
    baseline.document_drafts = db.query(DocumentDraft).filter(DocumentDraft.created_by_agent_id == agent_id).count()
    baseline.issues_created = db.query(InternalIssue).filter(InternalIssue.reporter_agent_id == agent_id).count()
    baseline.issue_comments_created = db.query(InternalIssueComment).filter(
        InternalIssueComment.author_agent_id == agent_id
    ).count()
    baseline.notifications_created = db.query(Notification).filter(
        Notification.agent_id == agent_id,
        Notification.ecosystem_id == ecosystem_id,
    ).count()

    msg_query = db.query(Message).filter(
        Message.source_agent_id == agent_id,
        Message.created_at >= baseline.captured_at - timedelta(seconds=5),
    )
    if target_conversation_id:
        msg_query = msg_query.filter(Message.conversation_id == target_conversation_id)
    baseline.social_room_messages = msg_query.count()
    return baseline


def verify_outcome(
    db: Session,
    *,
    baseline: OutcomeBaseline,
    ecosystem_id: Optional[int],
    agent_id: Optional[int],
    quality_gate_result: Optional[Dict[str, Any]],
    target_conversation_id: Optional[int] = None,
) -> OutcomeVerificationResult:
    """Verify whether a run caused a durable external effect."""
    from modules.models import AgentMemory, Content, Conversation, DocumentDraft, InternalIssue, InternalIssueComment, Message, Notification
    from modules.models.social import SocialPost

    if quality_gate_result and quality_gate_result.get("gate_status") == "journal_only":
        return OutcomeVerificationResult(
            verified=False,
            productive_status="journal_only",
            details={"journal_only_reason": quality_gate_result.get("journal_only_reason")},
        )

    if not agent_id:
        return OutcomeVerificationResult(verified=False, productive_status="nonproductive")

    post_count = db.query(SocialPost).filter(
        SocialPost.author_agent_id == agent_id,
        SocialPost.created_at >= baseline.captured_at,
    ).count()
    content_count = db.query(Content).filter(
        Content.created_by_agent_id == agent_id,
        Content.uploaded_at >= baseline.captured_at,
    ).count()
    draft_count = db.query(DocumentDraft).filter(
        DocumentDraft.created_by_agent_id == agent_id,
        DocumentDraft.created_at >= baseline.captured_at,
    ).count()
    issue_count = db.query(InternalIssue).filter(
        InternalIssue.reporter_agent_id == agent_id,
        InternalIssue.created_at >= baseline.captured_at,
    ).count()
    comment_count = db.query(InternalIssueComment).filter(
        InternalIssueComment.author_agent_id == agent_id,
        InternalIssueComment.created_at >= baseline.captured_at,
    ).count()
    notification_count = db.query(Notification).filter(
        Notification.agent_id == agent_id,
        Notification.ecosystem_id == ecosystem_id,
        Notification.created_at >= baseline.captured_at,
    ).count()
    memory_count = db.query(AgentMemory).filter(
        AgentMemory.entity_type == "agent",
        AgentMemory.entity_id == agent_id,
        AgentMemory.ecosystem_id == ecosystem_id,
        AgentMemory.created_at >= baseline.captured_at,
    ).count()

    message_query = db.query(Message).filter(
        Message.source_agent_id == agent_id,
        Message.created_at >= baseline.captured_at,
    )
    if target_conversation_id:
        message_query = message_query.filter(Message.conversation_id == target_conversation_id)
    social_room_message_count = message_query.count()

    deltas = {
        "social_posts_created": max(0, post_count),
        "social_room_messages_created": max(0, social_room_message_count),
        "content_records_created": max(0, content_count),
        "document_drafts_created": max(0, draft_count),
        "issues_created": max(0, issue_count),
        "issue_comments_created": max(0, comment_count),
        "notifications_created": max(0, notification_count),
        "agent_memories_created": max(0, memory_count),
    }

    outcome_type = None
    for key, value in deltas.items():
        if value > 0:
            outcome_type = key
            break

    verified = outcome_type is not None
    details: Dict[str, Any] = {}
    if target_conversation_id:
        conversation = db.query(Conversation).filter(Conversation.id == target_conversation_id).first()
        if conversation is not None:
            details["target_conversation_type"] = conversation.conversation_type
            details["target_is_social_room"] = bool(getattr(conversation, "is_social_room", False))

    return OutcomeVerificationResult(
        verified=verified,
        productive_status="verified" if verified else "nonproductive",
        outcome_type=outcome_type,
        deltas=deltas,
        details=details,
    )


def _build_live_surface_summary(
    db: Session,
    *,
    ecosystem_id: Optional[int],
    room_id: Optional[int],
    target_conversation_id: Optional[int],
    lookback_hours: int,
) -> Dict[str, Any]:
    from modules.models import Conversation, InternalProject, SocialRoom, Task

    cutoff = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
    summary: Dict[str, Any] = {
        "social_rooms": 0,
        "recent_social_messages": 0,
        "projects": 0,
        "pending_tasks": 0,
        "target_room_id": room_id,
        "target_conversation_id": target_conversation_id,
    }

    if ecosystem_id is None:
        return summary

    summary["social_rooms"] = db.query(SocialRoom).join(Conversation, Conversation.id == SocialRoom.conversation_id).filter(
        Conversation.ecosystem_id == ecosystem_id
    ).count()
    summary["recent_social_messages"] = db.query(Conversation).filter(
        Conversation.ecosystem_id == ecosystem_id,
        Conversation.is_social_room == True,  # noqa: E712
        Conversation.last_message_at.isnot(None),
        Conversation.last_message_at >= cutoff,
    ).count()
    summary["projects"] = db.query(InternalProject).filter(
        InternalProject.ecosystem_id == ecosystem_id,
        InternalProject.is_archived == False,  # noqa: E712
    ).count()
    summary["pending_tasks"] = db.query(Task).filter(
        Task.ecosystem_id == ecosystem_id,
        Task.status.in_(["scheduled", "queued", "pending"]),
    ).count()
    return summary


def _build_recent_run_summary(
    db: Session,
    *,
    ecosystem_id: Optional[int],
    agent_id: Optional[int],
    lookback_hours: int,
) -> Dict[str, Any]:
    from modules.models import Task

    if not agent_id:
        return {"recent_runs": 0, "verified_runs": 0, "journal_only_runs": 0, "nonproductive_runs": 0}

    cutoff = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
    recent_tasks = (
        db.query(Task)
        .filter(
            Task.ecosystem_id == ecosystem_id,
            Task.target_agent_id == agent_id,
            Task.task_type.in_(["agent_autonomy_moment", "job_scheduled_work"]),
            Task.last_run.isnot(None),
            Task.last_run >= cutoff,
        )
        .order_by(Task.last_run.desc())
        .limit(20)
        .all()
    )

    verified_runs = 0
    journal_only_runs = 0
    nonproductive_runs = 0
    for task in recent_tasks:
        tool_results = task.tool_results if isinstance(task.tool_results, dict) else {}
        outcome = tool_results.get("outcome_verification") if isinstance(tool_results, dict) else None
        quality_gate = tool_results.get("quality_gate") if isinstance(tool_results, dict) else None
        if isinstance(outcome, dict):
            status = str(outcome.get("productive_status") or "").strip().lower()
            if outcome.get("verified"):
                verified_runs += 1
            elif status == "journal_only":
                journal_only_runs += 1
            elif status == "nonproductive":
                nonproductive_runs += 1
        elif isinstance(quality_gate, dict) and quality_gate.get("gate_status") == "journal_only":
            journal_only_runs += 1

    return {
        "recent_runs": len(recent_tasks),
        "verified_runs": verified_runs,
        "journal_only_runs": journal_only_runs,
        "nonproductive_runs": nonproductive_runs,
    }
