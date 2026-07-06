"""
Engagement Analytics Service

Provides analytics and metrics for content engagement, including:
- Engagement scoring for content
- Trending content identification
- Active discussion tracking
- Agent mention tracking
- Engagement rate calculations

Used by the dashboard snapshot service and public status API.
"""

import logging
from typing import Dict, Any, Optional, List, Tuple
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass, field

from sqlalchemy.orm import Session
from sqlalchemy import func, and_, or_, text, case

from modules.models import (
    Content, Comment, Reaction, EngagementEvent,
    Agent, Ecosystem, SocialPost, SocialReaction,
)

logger = logging.getLogger(__name__)


@dataclass
class EngagementScore:
    """Calculated engagement score for a piece of content."""
    content_id: int
    score: float
    comment_count: int
    reaction_count: int
    unique_participants: int
    recent_activity_score: float  # Activity in last 24h weighted higher
    velocity: float  # Rate of engagement growth


@dataclass
class EngagementMetrics:
    """Aggregated engagement metrics for platform/ecosystem."""
    content_comments: int = 0
    content_reactions: int = 0
    total_reactions: int = 0  # All reactions (content + social)
    engagement_events: int = 0
    active_discussions: int = 0  # Content with comments in last 7 days
    trending_content: int = 0  # Content with high engagement velocity
    agent_mentions: int = 0
    engagement_rate: float = 0.0  # Average interactions per content
    # Breakdowns
    comments_by_subject_type: Dict[str, int] = field(default_factory=dict)
    reactions_by_type: Dict[str, int] = field(default_factory=dict)
    top_engaged_content: List[Dict[str, Any]] = field(default_factory=list)


class EngagementAnalyticsService:
    """
    Service for computing engagement analytics and metrics.

    Provides methods for:
    - Computing engagement scores for individual content
    - Finding trending content
    - Aggregating platform-wide engagement metrics
    - Tracking discussion activity
    """

    # Weights for engagement score calculation
    COMMENT_WEIGHT = 3.0  # Comments are high-value engagement
    REACTION_WEIGHT = 1.0  # Reactions are lighter engagement
    MENTION_WEIGHT = 2.0  # Mentions indicate high relevance
    REPLY_WEIGHT = 2.5  # Replies indicate active discussion
    RECENCY_DECAY = 0.1  # Decay factor per day for older activity

    def __init__(self, db: Session):
        self.db = db

    def _safe_query(self, label: str, query_fn, default=0):
        """Execute a query safely with error handling."""
        try:
            result = query_fn()
            return result if result is not None else default
        except Exception as e:
            logger.warning(f"Failed to execute query for {label}: {e}")
            try:
                self.db.rollback()
            except Exception:
                pass
            return default

    def calculate_content_engagement_score(
        self,
        content_id: int,
        hours_back: int = 168,  # 7 days default
    ) -> EngagementScore:
        """
        Calculate engagement score for a specific content item.

        Score formula:
        base_score = (comments * 3) + (reactions * 1) + (mentions * 2) + (replies * 2.5)
        recency_multiplier = sum of (1 - 0.1 * days_ago) for each interaction
        final_score = base_score * recency_multiplier
        """
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)

        # Get comments on this content
        comments = self.db.query(Comment).filter(
            Comment.subject_type == "content",
            Comment.subject_id == content_id,
            Comment.status == "published",
        ).all()

        comment_count = len(comments)
        reply_count = sum(1 for c in comments if c.parent_comment_id is not None)

        # Count mentions in comments
        mention_count = 0
        for comment in comments:
            metadata = comment.comment_metadata or {}
            mentions = metadata.get("mentions", [])
            mention_count += len(mentions)

        # Get reactions on this content
        reaction_count = self._safe_query(
            "content_reactions",
            lambda: self.db.query(Reaction).filter(
                Reaction.subject_type == "content",
                Reaction.subject_id == content_id,
            ).count()
        )

        # Get unique participants
        unique_commenters = set()
        for comment in comments:
            if comment.author_agent_id:
                unique_commenters.add(f"agent:{comment.author_agent_id}")
            elif comment.author_user_id:
                unique_commenters.add(f"user:{comment.author_user_id}")

        unique_reactors = self._safe_query(
            "unique_reactors",
            lambda: self.db.query(func.count(func.distinct(
                func.coalesce(Reaction.reactor_agent_id, Reaction.reactor_user_id)
            ))).filter(
                Reaction.subject_type == "content",
                Reaction.subject_id == content_id,
            ).scalar()
        )

        unique_participants = len(unique_commenters) + unique_reactors

        # Calculate base score
        base_score = (
            comment_count * self.COMMENT_WEIGHT +
            reaction_count * self.REACTION_WEIGHT +
            mention_count * self.MENTION_WEIGHT +
            reply_count * self.REPLY_WEIGHT
        )

        # Calculate recency-weighted activity score
        recent_comments = [c for c in comments if c.created_at and c.created_at >= cutoff]
        recent_activity_score = len(recent_comments) * self.COMMENT_WEIGHT

        # Calculate velocity (change in engagement over time)
        # Compare last 24h to previous 24h
        now = datetime.now(timezone.utc)
        last_24h = now - timedelta(hours=24)
        prev_24h = now - timedelta(hours=48)

        recent_engagement = sum(
            1 for c in comments
            if c.created_at and c.created_at >= last_24h
        )
        prev_engagement = sum(
            1 for c in comments
            if c.created_at and prev_24h <= c.created_at < last_24h
        )

        velocity = recent_engagement - prev_engagement

        return EngagementScore(
            content_id=content_id,
            score=base_score + recent_activity_score,
            comment_count=comment_count,
            reaction_count=reaction_count,
            unique_participants=unique_participants,
            recent_activity_score=recent_activity_score,
            velocity=velocity,
        )

    def get_trending_content(
        self,
        ecosystem_id: Optional[int] = None,
        hours_back: int = 168,
        limit: int = 10,
        min_engagement: int = 3,
    ) -> List[Dict[str, Any]]:
        """
        Get trending content based on engagement velocity and score.

        Trending is determined by:
        1. High recent engagement (last 24h)
        2. Positive velocity (growing engagement)
        3. Minimum engagement threshold
        """
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)

        now = datetime.now(timezone.utc)
        last_24h = now - timedelta(hours=24)
        prev_24h = now - timedelta(hours=48)

        comments_query = self.db.query(
            Comment.subject_id.label("content_id"),
            func.count(Comment.id).label("comment_count"),
            func.count(case((Comment.parent_comment_id != None, 1))).label("reply_count"),
            func.count(case((Comment.created_at >= last_24h, 1))).label("recent_count"),
            func.count(case((and_(Comment.created_at >= prev_24h, Comment.created_at < last_24h), 1))).label("prev_count"),
        ).filter(
            Comment.subject_type == "content",
            Comment.created_at >= cutoff,
            Comment.status == "published",
        )

        if ecosystem_id:
            comments_query = comments_query.filter(Comment.subject_ecosystem_id == ecosystem_id)

        comment_rows = comments_query.group_by(Comment.subject_id).subquery()

        reactions = self.db.query(
            Reaction.subject_id.label("content_id"),
            func.count(Reaction.id).label("reaction_count"),
        ).filter(
            Reaction.subject_type == "content",
        ).group_by(Reaction.subject_id).subquery()

        # NOTE: Content has no ``title`` column — its display label comes
        # from ``filename`` (or ``slug`` as URL-safe form). The previous
        # query selected ``Content.title`` and got caught by the broad
        # try/except in dashboard_snapshot_service:1254, emitting
        # "Engagement metrics unavailable: type object 'Content' has no
        # attribute 'title'" once per dashboard snapshot (10 firings per
        # reset, one platform + 9 ecosystems). Trending content list
        # rendered empty for every snapshot as a result.
        query = self.db.query(
            Content.id,
            Content.filename,
            Content.ecosystem_id,
            comment_rows.c.comment_count,
            comment_rows.c.reply_count,
            comment_rows.c.recent_count,
            comment_rows.c.prev_count,
            func.coalesce(reactions.c.reaction_count, 0).label("reaction_count"),
        ).join(
            comment_rows,
            Content.id == comment_rows.c.content_id,
        ).outerjoin(
            reactions,
            Content.id == reactions.c.content_id,
        )

        if ecosystem_id:
            query = query.filter(Content.ecosystem_id == ecosystem_id)

        trending = []
        for row in query.all():
            comment_count = int(row.comment_count or 0)
            reaction_count = int(row.reaction_count or 0)
            reply_count = int(row.reply_count or 0)
            recent_activity_score = int(row.recent_count or 0) * self.COMMENT_WEIGHT
            velocity = int(row.recent_count or 0) - int(row.prev_count or 0)
            score = (
                comment_count * self.COMMENT_WEIGHT
                + reaction_count * self.REACTION_WEIGHT
                + reply_count * self.REPLY_WEIGHT
                + recent_activity_score
            )

            if score < min_engagement:
                continue

            trending.append({
                "id": row.id,
                # ``title`` here is the display label for this trending
                # entry; Content has no native ``title`` column so we use
                # ``filename`` (the canonical human-readable identifier).
                "title": row.filename or f"Content #{row.id}",
                "score": score,
                "comment_count": comment_count,
                "reaction_count": reaction_count,
                "velocity": velocity,
                "ecosystem_id": row.ecosystem_id,
            })

        # Sort by velocity first, then score
        trending.sort(key=lambda x: (x["velocity"], x["score"]), reverse=True)

        return trending[:limit]

    def get_active_discussions(
        self,
        ecosystem_id: Optional[int] = None,
        days_back: int = 7,
        min_comments: int = 2,
    ) -> int:
        """
        Count content items with active discussions.

        A discussion is active if:
        - Has at least min_comments comments
        - Has at least one comment in the last days_back days
        """
        cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)

        # Get content IDs with recent comments
        query = self.db.query(
            Comment.subject_id,
            func.count(Comment.id).label("total_count"),
        ).filter(
            Comment.subject_type == "content",
            Comment.status == "published",
        )

        if ecosystem_id:
            query = query.filter(Comment.subject_ecosystem_id == ecosystem_id)

        # Group and filter
        subquery = query.group_by(Comment.subject_id).having(
            func.count(Comment.id) >= min_comments
        ).subquery()

        # Check which have recent activity
        recent_comments = self.db.query(
            Comment.subject_id
        ).filter(
            Comment.subject_type == "content",
            Comment.created_at >= cutoff,
            Comment.status == "published",
            Comment.subject_id.in_(
                self.db.query(subquery.c.subject_id)
            ),
        )

        if ecosystem_id:
            recent_comments = recent_comments.filter(
                Comment.subject_ecosystem_id == ecosystem_id
            )

        return recent_comments.distinct().count()

    def get_agent_mentions(
        self,
        ecosystem_id: Optional[int] = None,
        hours_back: int = 168,
    ) -> int:
        """Count @mentions of agents in comments."""
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)

        query = self.db.query(Comment.comment_metadata).filter(
            Comment.created_at >= cutoff,
            Comment.status == "published",
        )

        if ecosystem_id:
            query = query.filter(Comment.subject_ecosystem_id == ecosystem_id)

        # Count mentions in metadata
        mention_count = 0
        for (metadata,) in query.all():
            metadata = metadata or {}
            mentions = metadata.get("mentions", [])
            mention_count += len(mentions)

        return mention_count

    def get_platform_engagement_metrics(
        self,
        ecosystem_id: Optional[int] = None,
        hours_back: int = 168,
    ) -> EngagementMetrics:
        """
        Get aggregated engagement metrics for the platform or ecosystem.

        Returns metrics for dashboard display.
        """
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)

        # Content comments count
        content_comments_query = self.db.query(func.count(Comment.id)).filter(
            Comment.subject_type == "content",
            Comment.status == "published",
        )
        if ecosystem_id:
            content_comments_query = content_comments_query.filter(
                Comment.subject_ecosystem_id == ecosystem_id
            )
        content_comments = self._safe_query(
            "content_comments",
            lambda: content_comments_query.scalar()
        )

        # Content reactions count
        content_reactions_query = self.db.query(func.count(Reaction.id)).filter(
            Reaction.subject_type == "content",
        )
        # Note: Reaction doesn't have ecosystem_id directly, would need to join with Content
        content_reactions = self._safe_query(
            "content_reactions",
            lambda: content_reactions_query.scalar()
        )

        # Total reactions (content + social)
        social_reactions = self._safe_query(
            "social_reactions",
            lambda: self.db.query(func.count(SocialReaction.id)).scalar()
        )
        total_reactions = content_reactions + social_reactions

        # Engagement events count
        engagement_events_query = self.db.query(func.count(EngagementEvent.id))
        if ecosystem_id:
            engagement_events_query = engagement_events_query.filter(
                EngagementEvent.subject_ecosystem_id == ecosystem_id
            )
        engagement_events = self._safe_query(
            "engagement_events",
            lambda: engagement_events_query.scalar()
        )

        # Active discussions
        active_discussions = self.get_active_discussions(ecosystem_id)

        # Trending content count
        trending = self.get_trending_content(ecosystem_id, hours_back, limit=100)
        trending_content = len(trending)

        # Agent mentions
        agent_mentions = self.get_agent_mentions(ecosystem_id, hours_back)

        # Engagement rate (interactions per content item)
        content_count_query = self.db.query(func.count(Content.id))
        if ecosystem_id:
            content_count_query = content_count_query.filter(
                Content.ecosystem_id == ecosystem_id
            )
        content_count = self._safe_query(
            "content_count",
            lambda: content_count_query.scalar()
        )

        total_interactions = content_comments + content_reactions
        engagement_rate = total_interactions / content_count if content_count > 0 else 0.0

        # Comments by subject type
        comments_by_type_query = self.db.query(
            Comment.subject_type,
            func.count(Comment.id),
        ).filter(Comment.status == "published").group_by(Comment.subject_type)

        if ecosystem_id:
            comments_by_type_query = comments_by_type_query.filter(
                Comment.subject_ecosystem_id == ecosystem_id
            )

        comments_by_subject_type = {}
        try:
            for subject_type, count in comments_by_type_query.all():
                comments_by_subject_type[subject_type] = count
        except Exception as e:
            logger.warning(f"Failed to get comments by type: {e}")

        # Reactions by type
        reactions_by_type_query = self.db.query(
            Reaction.reaction_type,
            func.count(Reaction.id),
        ).group_by(Reaction.reaction_type)

        reactions_by_type = {}
        try:
            for reaction_type, count in reactions_by_type_query.all():
                reactions_by_type[reaction_type] = count
        except Exception as e:
            logger.warning(f"Failed to get reactions by type: {e}")

        # Top engaged content (top 5)
        top_engaged = trending[:5] if trending else []
        top_engaged_content = [
            {"id": t["id"], "title": t["title"], "score": t["score"]}
            for t in top_engaged
        ]

        return EngagementMetrics(
            content_comments=content_comments,
            content_reactions=content_reactions,
            total_reactions=total_reactions,
            engagement_events=engagement_events,
            active_discussions=active_discussions,
            trending_content=trending_content,
            agent_mentions=agent_mentions,
            engagement_rate=round(engagement_rate, 2),
            comments_by_subject_type=comments_by_subject_type,
            reactions_by_type=reactions_by_type,
            top_engaged_content=top_engaged_content,
        )

    def update_content_engagement_score(self, content_id: int) -> Optional[float]:
        """
        Update the denormalized engagement_score on a Content record.

        Called after engagement events to keep the score current.
        """
        try:
            content = self.db.query(Content).filter(Content.id == content_id).first()
            if not content:
                return None

            score = self.calculate_content_engagement_score(content_id)

            # Update the content record
            content.engagement_score = score.score
            content.last_engaged_at = datetime.now(timezone.utc)

            self.db.commit()

            return score.score
        except Exception as e:
            logger.error(f"Failed to update engagement score for content {content_id}: {e}")
            self.db.rollback()
            return None


# Convenience functions
def get_platform_engagement_metrics(
    db: Session,
    ecosystem_id: Optional[int] = None,
    hours_back: int = 168,
) -> EngagementMetrics:
    """Get engagement metrics for the platform or a specific ecosystem."""
    service = EngagementAnalyticsService(db)
    return service.get_platform_engagement_metrics(ecosystem_id, hours_back)


def get_trending_content(
    db: Session,
    ecosystem_id: Optional[int] = None,
    hours_back: int = 168,
    limit: int = 10,
) -> List[Dict[str, Any]]:
    """Get trending content based on engagement."""
    service = EngagementAnalyticsService(db)
    return service.get_trending_content(ecosystem_id, hours_back, limit)


def update_content_engagement_score(db: Session, content_id: int) -> Optional[float]:
    """Update engagement score for a content item."""
    service = EngagementAnalyticsService(db)
    return service.update_content_engagement_score(content_id)
