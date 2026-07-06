"""
RLHF Feedback Service

Service for managing RLHF (Reinforcement Learning from Human Feedback) style feedback
on LLM message responses. Wraps the polymorphic reaction system with RLHF-specific
validation, metadata, and export capabilities.

Usage:
    from modules.services.rlhf_feedback_service import RLHFFeedbackService

    service = RLHFFeedbackService(db, ecosystem_id=1)
    result = await service.add_feedback(
        message_id=123,
        reaction_type="helpful",
        reactor_user_id=456,
        issue_categories=["verbose"],
        feedback_text="Could be more concise",
    )

    # Export for model training
    training_data = await service.export_for_training(
        start_date=datetime(2024, 1, 1),
        include_negative_only=False,
    )
"""

import logging
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum

from sqlalchemy.orm import Session
from sqlalchemy import func, and_, or_

from modules.models import Reaction, Message, Conversation, Agent
from modules.services.reaction_service import ReactionService, ReactionResult

logger = logging.getLogger(__name__)


# RLHF-specific reaction types
RLHF_REACTION_TYPES = {
    "helpful",
    "not_helpful",
    "accurate",
    "inaccurate",
}

# Positive vs negative RLHF reactions
POSITIVE_REACTIONS = {"helpful", "accurate"}
NEGATIVE_REACTIONS = {"not_helpful", "inaccurate"}

# Valid issue categories for feedback
RLHF_ISSUE_CATEGORIES = {
    "hallucination",
    "off_topic",
    "harmful",
    "verbose",
    "incomplete",
    "wrong_format",
    "outdated",
    "confused_context",
}

# Issue severity mapping
ISSUE_SEVERITY = {
    "hallucination": "high",
    "off_topic": "medium",
    "harmful": "critical",
    "verbose": "low",
    "incomplete": "medium",
    "wrong_format": "low",
    "outdated": "medium",
    "confused_context": "medium",
}

FEEDBACK_VERSION = "1.0"


class FeedbackType(str, Enum):
    """RLHF feedback types."""
    HELPFUL = "helpful"
    NOT_HELPFUL = "not_helpful"
    ACCURATE = "accurate"
    INACCURATE = "inaccurate"


@dataclass
class FeedbackResult:
    """Result of an RLHF feedback operation."""
    success: bool
    reaction_id: Optional[int] = None
    message_id: Optional[int] = None
    reaction_type: Optional[str] = None
    is_new: bool = False
    is_update: bool = False
    feedback_metadata: Optional[Dict[str, Any]] = None
    reaction_counts: Optional[Dict[str, int]] = None
    error: Optional[str] = None


@dataclass
class TrainingExample:
    """A single training example for RLHF."""
    message_id: int
    conversation_id: int
    ecosystem_id: int
    prompt: str  # User message that led to this response
    response: str  # Assistant response being rated
    feedback_type: str
    is_positive: bool
    issue_categories: List[str] = field(default_factory=list)
    feedback_text: Optional[str] = None
    model_used: Optional[str] = None
    provider_used: Optional[str] = None
    reactor_type: str = "user"  # "user" or "agent"
    reactor_id: Optional[int] = None
    created_at: Optional[datetime] = None


@dataclass
class FeedbackAnalytics:
    """Aggregated RLHF feedback analytics."""
    total_feedback: int = 0
    positive_count: int = 0
    negative_count: int = 0
    positive_rate: float = 0.0
    issue_distribution: Dict[str, int] = field(default_factory=dict)
    model_performance: Dict[str, Dict[str, int]] = field(default_factory=dict)
    feedback_by_date: Dict[str, int] = field(default_factory=dict)


class RLHFFeedbackService:
    """
    Service for RLHF-style feedback on LLM messages.

    Wraps the polymorphic reaction system with:
    - Validation for assistant messages only
    - Rich feedback metadata (issue categories, text)
    - Training data export
    - Aggregated analytics
    """

    def __init__(self, db: Session, ecosystem_id: int = 1):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.reaction_service = ReactionService(db)

    def _validate_message(self, message_id: int) -> Optional[Message]:
        """
        Validate that the message exists and is an assistant message.

        Returns the message if valid, None otherwise.
        """
        message = self.db.query(Message).filter(Message.id == message_id).first()
        if not message:
            return None

        # Only assistant messages can receive RLHF feedback
        if message.role != "assistant":
            return None

        return message

    def _build_feedback_metadata(
        self,
        message: Message,
        issue_categories: Optional[List[str]] = None,
        feedback_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Build the feedback_metadata JSON for the reaction."""
        # Get conversation turn number
        conversation_turn = self.db.query(func.count(Message.id)).filter(
            Message.conversation_id == message.conversation_id,
            Message.created_at <= message.created_at,
        ).scalar() or 0

        metadata = {
            "feedback_version": FEEDBACK_VERSION,
            "conversation_turn": conversation_turn,
            "model_used": message.model_used,
            "provider_used": message.provider_used,
        }

        if issue_categories:
            # Validate issue categories
            valid_categories = [c for c in issue_categories if c in RLHF_ISSUE_CATEGORIES]
            if valid_categories:
                metadata["issue_categories"] = valid_categories
                # Add severity breakdown
                metadata["issue_severities"] = {
                    cat: ISSUE_SEVERITY.get(cat, "medium")
                    for cat in valid_categories
                }

        if feedback_text:
            # Truncate to reasonable length
            metadata["feedback_text"] = feedback_text[:2000]

        return metadata

    async def add_feedback(
        self,
        message_id: int,
        reaction_type: str,
        reactor_user_id: Optional[int] = None,
        reactor_agent_id: Optional[int] = None,
        issue_categories: Optional[List[str]] = None,
        feedback_text: Optional[str] = None,
    ) -> FeedbackResult:
        """
        Add RLHF feedback to a message.

        Args:
            message_id: ID of the assistant message to rate
            reaction_type: One of helpful, not_helpful, accurate, inaccurate
            reactor_user_id: User providing feedback (mutually exclusive with reactor_agent_id)
            reactor_agent_id: Agent providing feedback (for agent self-evaluation)
            issue_categories: List of issue category slugs (for negative feedback)
            feedback_text: Optional freeform feedback text

        Returns:
            FeedbackResult with operation details
        """
        # Validate reaction type
        if reaction_type not in RLHF_REACTION_TYPES:
            return FeedbackResult(
                success=False,
                error=f"Invalid reaction_type: {reaction_type}. Must be one of {RLHF_REACTION_TYPES}",
            )

        # Validate reactor
        if not reactor_user_id and not reactor_agent_id:
            return FeedbackResult(
                success=False,
                error="Either reactor_user_id or reactor_agent_id required",
            )
        if reactor_user_id and reactor_agent_id:
            return FeedbackResult(
                success=False,
                error="Only one of reactor_user_id or reactor_agent_id allowed",
            )

        # Validate message
        message = self._validate_message(message_id)
        if not message:
            return FeedbackResult(
                success=False,
                error=f"Message {message_id} not found or is not an assistant message",
            )

        # Build feedback metadata
        feedback_metadata = self._build_feedback_metadata(
            message,
            issue_categories=issue_categories,
            feedback_text=feedback_text,
        )

        try:
            # Use the reaction service to add the reaction
            result = await self.reaction_service.add_reaction(
                subject_type="message",
                subject_id=message_id,
                reaction_type=reaction_type,
                reactor_user_id=reactor_user_id,
                reactor_agent_id=reactor_agent_id,
                reactor_ecosystem_id=self.ecosystem_id,
            )

            if not result.success:
                return FeedbackResult(
                    success=False,
                    error=result.error,
                )

            # Update the reaction with feedback metadata
            reaction = self.db.query(Reaction).filter(
                Reaction.id == result.reaction_id
            ).first()
            if reaction:
                reaction.feedback_metadata = feedback_metadata
                self.db.commit()

            return FeedbackResult(
                success=True,
                reaction_id=result.reaction_id,
                message_id=message_id,
                reaction_type=reaction_type,
                is_new=result.is_new,
                is_update=result.is_update,
                feedback_metadata=feedback_metadata,
                reaction_counts=result.reaction_counts,
            )

        except Exception as e:
            self.db.rollback()
            logger.exception(f"Error adding RLHF feedback: {e}")
            return FeedbackResult(success=False, error=str(e))

    async def remove_feedback(
        self,
        message_id: int,
        reactor_user_id: Optional[int] = None,
        reactor_agent_id: Optional[int] = None,
    ) -> FeedbackResult:
        """Remove RLHF feedback from a message."""
        result = await self.reaction_service.remove_reaction(
            subject_type="message",
            subject_id=message_id,
            reactor_user_id=reactor_user_id,
            reactor_agent_id=reactor_agent_id,
        )

        return FeedbackResult(
            success=result.success,
            message_id=message_id,
            reaction_counts=result.reaction_counts,
            error=result.error,
        )

    def get_message_feedback(self, message_id: int) -> List[Dict[str, Any]]:
        """
        Get all RLHF feedback for a message.

        Returns list of feedback with reactor info and metadata.
        """
        reactions = self.reaction_service.get_reactions(
            subject_type="message",
            subject_id=message_id,
        )

        # Filter to RLHF reaction types only
        rlhf_reactions = [r for r in reactions if r.reaction_type in RLHF_REACTION_TYPES]

        result = []
        for reaction in rlhf_reactions:
            feedback = {
                "id": reaction.id,
                "reaction_type": reaction.reaction_type,
                "is_positive": reaction.reaction_type in {"helpful", "accurate"},
                "reactor_type": reaction.reactor_type,
                "reactor_id": reaction.reactor_id,
                "feedback_metadata": reaction.feedback_metadata or {},
                "created_at": reaction.created_at.isoformat() if reaction.created_at else None,
            }
            result.append(feedback)

        return result

    def get_user_feedback(
        self,
        message_id: int,
        user_id: int,
    ) -> Optional[Dict[str, Any]]:
        """Get a specific user's feedback on a message."""
        reaction_type = self.reaction_service.get_reactor_reaction(
            subject_type="message",
            subject_id=message_id,
            reactor_user_id=user_id,
        )

        if not reaction_type or reaction_type not in RLHF_REACTION_TYPES:
            return None

        # Get full reaction details
        reaction = self.db.query(Reaction).filter(
            Reaction.subject_type == "message",
            Reaction.subject_id == message_id,
            Reaction.reactor_user_id == user_id,
        ).first()

        if not reaction:
            return None

        return {
            "reaction_type": reaction.reaction_type,
            "is_positive": reaction.reaction_type in {"helpful", "accurate"},
            "feedback_metadata": reaction.feedback_metadata or {},
            "created_at": reaction.created_at.isoformat() if reaction.created_at else None,
        }

    async def export_for_training(
        self,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        include_negative_only: bool = False,
        model_filter: Optional[str] = None,
        limit: int = 10000,
    ) -> List[TrainingExample]:
        """
        Export RLHF feedback data for model training.

        Args:
            start_date: Only include feedback after this date
            end_date: Only include feedback before this date
            include_negative_only: Only include negative feedback (for error analysis)
            model_filter: Only include feedback for this model
            limit: Maximum examples to return

        Returns:
            List of TrainingExample objects ready for fine-tuning
        """
        query = self.db.query(Reaction).filter(
            Reaction.subject_type == "message",
            Reaction.reaction_type.in_(RLHF_REACTION_TYPES),
        )

        if self.ecosystem_id:
            query = query.filter(Reaction.subject_ecosystem_id == self.ecosystem_id)

        if start_date:
            query = query.filter(Reaction.created_at >= start_date)

        if end_date:
            query = query.filter(Reaction.created_at <= end_date)

        if include_negative_only:
            query = query.filter(
                Reaction.reaction_type.in_({"not_helpful", "inaccurate"})
            )

        reactions = query.order_by(Reaction.created_at.desc()).limit(limit).all()

        examples = []
        for reaction in reactions:
            # Get the message
            message = self.db.query(Message).filter(
                Message.id == reaction.subject_id
            ).first()
            if not message:
                continue

            # Filter by model if specified
            if model_filter and message.model_used != model_filter:
                continue

            # Get the preceding user message as the prompt
            prompt_message = self.db.query(Message).filter(
                Message.conversation_id == message.conversation_id,
                Message.created_at < message.created_at,
                Message.role == "user",
            ).order_by(Message.created_at.desc()).first()

            prompt = prompt_message.content if prompt_message else ""

            # Get conversation for ecosystem_id
            conversation = self.db.query(Conversation).filter(
                Conversation.id == message.conversation_id
            ).first()

            # Extract issue categories from metadata
            issue_categories = []
            feedback_text = None
            if reaction.feedback_metadata:
                issue_categories = reaction.feedback_metadata.get("issue_categories", [])
                feedback_text = reaction.feedback_metadata.get("feedback_text")

            example = TrainingExample(
                message_id=message.id,
                conversation_id=message.conversation_id,
                ecosystem_id=conversation.ecosystem_id if conversation else 0,
                prompt=prompt,
                response=message.content,
                feedback_type=reaction.reaction_type,
                is_positive=reaction.reaction_type in {"helpful", "accurate"},
                issue_categories=issue_categories,
                feedback_text=feedback_text,
                model_used=message.model_used,
                provider_used=message.provider_used,
                reactor_type=reaction.reactor_type,
                reactor_id=reaction.reactor_id,
                created_at=reaction.created_at,
            )
            examples.append(example)

        return examples

    def get_feedback_analytics(
        self,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> FeedbackAnalytics:
        """
        Get aggregated RLHF feedback analytics.

        Args:
            start_date: Start of analysis period
            end_date: End of analysis period

        Returns:
            FeedbackAnalytics with aggregated metrics
        """
        query = self.db.query(Reaction).filter(
            Reaction.subject_type == "message",
            Reaction.reaction_type.in_(RLHF_REACTION_TYPES),
        )

        if self.ecosystem_id:
            query = query.filter(Reaction.subject_ecosystem_id == self.ecosystem_id)

        if start_date:
            query = query.filter(Reaction.created_at >= start_date)

        if end_date:
            query = query.filter(Reaction.created_at <= end_date)

        reactions = query.all()

        analytics = FeedbackAnalytics()
        analytics.total_feedback = len(reactions)

        issue_counts: Dict[str, int] = {}
        model_stats: Dict[str, Dict[str, int]] = {}
        date_counts: Dict[str, int] = {}

        for reaction in reactions:
            # Count positive/negative
            is_positive = reaction.reaction_type in {"helpful", "accurate"}
            if is_positive:
                analytics.positive_count += 1
            else:
                analytics.negative_count += 1

            # Count issue categories
            if reaction.feedback_metadata:
                categories = reaction.feedback_metadata.get("issue_categories", [])
                for cat in categories:
                    issue_counts[cat] = issue_counts.get(cat, 0) + 1

                # Model performance
                model = reaction.feedback_metadata.get("model_used", "unknown")
                if model not in model_stats:
                    model_stats[model] = {"positive": 0, "negative": 0}
                if is_positive:
                    model_stats[model]["positive"] += 1
                else:
                    model_stats[model]["negative"] += 1

            # Date distribution
            if reaction.created_at:
                date_key = reaction.created_at.strftime("%Y-%m-%d")
                date_counts[date_key] = date_counts.get(date_key, 0) + 1

        analytics.issue_distribution = issue_counts
        analytics.model_performance = model_stats
        analytics.feedback_by_date = date_counts

        if analytics.total_feedback > 0:
            analytics.positive_rate = analytics.positive_count / analytics.total_feedback

        return analytics


# Convenience functions

async def add_rlhf_feedback(
    db: Session,
    message_id: int,
    reaction_type: str,
    ecosystem_id: int,
    reactor_user_id: Optional[int] = None,
    reactor_agent_id: Optional[int] = None,
    issue_categories: Optional[List[str]] = None,
    feedback_text: Optional[str] = None,
) -> FeedbackResult:
    """Add RLHF feedback - convenience wrapper."""
    service = RLHFFeedbackService(db, ecosystem_id)
    return await service.add_feedback(
        message_id=message_id,
        reaction_type=reaction_type,
        reactor_user_id=reactor_user_id,
        reactor_agent_id=reactor_agent_id,
        issue_categories=issue_categories,
        feedback_text=feedback_text,
    )


def get_rlhf_types(db: Optional[Session] = None) -> Dict[str, Any]:
    """
    Get all RLHF reaction types and issue categories.

    Loads from seeded database configuration when available,
    falls back to hardcoded values otherwise.
    """
    from modules.services.reaction_type_service import get_reaction_type_service

    # Get reaction type service for seeded data
    service = get_reaction_type_service()

    # Build reaction types - filter for RLHF types only
    reaction_types = []
    config = service.get_config(ecosystem_id=None, db=db)

    for reaction in config.reactions:
        if reaction.slug in RLHF_REACTION_TYPES:
            reaction_types.append({
                "slug": reaction.slug,
                "label": reaction.label,
                "icon": reaction.icon,
                "is_positive": reaction.slug in POSITIVE_REACTIONS,
                "category": reaction.category.replace("rlhf_", ""),  # Remove rlhf_ prefix
            })

    # Fallback if no RLHF types found in config
    if not reaction_types:
        reaction_types = [
            {"slug": "helpful", "label": "Helpful", "icon": "\U0001F44D", "is_positive": True, "category": "quality"},
            {"slug": "not_helpful", "label": "Not Helpful", "icon": "\U0001F44E", "is_positive": False, "category": "quality"},
            {"slug": "accurate", "label": "Accurate", "icon": "\U00002705", "is_positive": True, "category": "accuracy"},
            {"slug": "inaccurate", "label": "Inaccurate", "icon": "\U0000274C", "is_positive": False, "category": "accuracy"},
        ]

    # Build issue categories - try to load from seeded data
    issue_categories = []

    # Check if we can get issue categories from the admin ecosystem settings
    try:
        from modules.database import SessionLocal
        from modules.models import Ecosystem
        from modules.constants import ADMIN_ECOSYSTEM_ID

        close_session = False
        if db is None:
            db = SessionLocal()
            close_session = True

        try:
            admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and admin.settings:
                reaction_config = admin.settings.get("reaction_types_config", {})
                seeded_categories = reaction_config.get("rlhf_issue_categories", [])

                for cat in seeded_categories:
                    issue_categories.append({
                        "slug": cat.get("slug"),
                        "label": cat.get("label", cat.get("slug", "").replace("_", " ").title()),
                        "severity": cat.get("severity", "medium"),
                    })
        finally:
            if close_session:
                db.close()

    except Exception:
        pass  # Fall back to hardcoded

    # Fallback to hardcoded categories if none seeded
    if not issue_categories:
        issue_categories = [
            {"slug": cat, "label": cat.replace("_", " ").title(), "severity": ISSUE_SEVERITY.get(cat, "medium")}
            for cat in RLHF_ISSUE_CATEGORIES
        ]

    return {
        "reaction_types": reaction_types,
        "issue_categories": issue_categories,
    }


__all__ = [
    "RLHFFeedbackService",
    "FeedbackResult",
    "TrainingExample",
    "FeedbackAnalytics",
    "FeedbackType",
    "RLHF_REACTION_TYPES",
    "RLHF_ISSUE_CATEGORIES",
    "add_rlhf_feedback",
    "get_rlhf_types",
]
