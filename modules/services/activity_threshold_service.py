"""
Activity Threshold Service

Provides activity-based gating for agent social actions.
Prevents agents from posting to empty rooms or creating low-value content.

Usage:
    from modules.services.activity_threshold_service import ActivityThresholdService

    service = ActivityThresholdService(db, ecosystem_id)

    # Check if agent should post to a room
    result = service.should_post_to_room(room_id, agent_id)
    if not result.should_post:
        logger.info(f"Skipping post: {result.reason}")
        return {"status": "skipped", "reason": result.reason}

    # Check if agent should create a social post
    result = service.should_create_post(agent_id)
    if not result.should_post:
        return {"status": "skipped", "reason": result.reason}
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any

from sqlalchemy.orm import Session
from sqlalchemy import func

logger = logging.getLogger(__name__)


@dataclass
class ActivityCheckResult:
    """Result of an activity threshold check."""
    should_post: bool
    reason: Optional[str] = None
    metrics: Optional[Dict[str, Any]] = None


BOOTSTRAP_THRESHOLDS = {
    "room_message": {
        "min_messages_24h": 0,
        "min_unique_participants_24h": 1,
        "max_inactivity_hours": 168,
        "warmup_cooldown_hours": 4,
    },
    "agent_post": {
        "max_posts_per_day": 10,
        "min_hours_between_posts": 0.25,
        "low_engagement_threshold": 3,
        "max_low_engagement_streak": 10,
    },
    "engagement": {
        "min_engagement_for_success": 1,
        "engagement_check_hours": 24,
    },
}

# Mature mode is stricter by default; bootstrap must be explicit.
DEFAULT_THRESHOLDS = {
    "room_message": {
        "min_messages_24h": 3,
        "min_unique_participants_24h": 2,
        "max_inactivity_hours": 48,
        "warmup_cooldown_hours": 24,
    },
    "agent_post": {
        "max_posts_per_day": 4,
        "min_hours_between_posts": 3.0,
        "low_engagement_threshold": 5,
        "max_low_engagement_streak": 3,
    },
    "engagement": {
        "min_engagement_for_success": 1,
        "engagement_check_hours": 24,
    },
}


class ActivityThresholdService:
    """
    Service for checking activity thresholds before social actions.

    Prevents wasteful agent actions by checking:
    - Room activity levels
    - Agent posting frequency
    - Engagement feedback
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
        """Load activity thresholds from ecosystem settings or use defaults."""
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
            base_thresholds = BOOTSTRAP_THRESHOLDS if mode == "bootstrap" else DEFAULT_THRESHOLDS
            custom = settings.get("activity_thresholds", {})

            merged = {}
            for category, defaults in base_thresholds.items():
                category_custom = custom.get(category, {}) if isinstance(custom, dict) else {}
                merged[category] = {**defaults, **category_custom}
            return merged
        except Exception as e:
            logger.debug(f"Error loading ecosystem thresholds: {e}")

        return DEFAULT_THRESHOLDS

    def should_post_to_room(
        self,
        room_id: int,
        agent_id: int,
        is_warmup: bool = False,
    ) -> ActivityCheckResult:
        """
        Check if an agent should post to a social room.

        Args:
            room_id: The SocialRoom ID
            agent_id: The agent wanting to post
            is_warmup: Whether this is a "warmup" post to an inactive room

        Returns:
            ActivityCheckResult with should_post flag and reason
        """
        from modules.models import SocialRoom, Message

        try:
            # Get room and its conversation
            room = self.db.query(SocialRoom).filter(
                SocialRoom.id == room_id
            ).first()

            if not room:
                return ActivityCheckResult(
                    should_post=False,
                    reason="room_not_found",
                )

            conv_id = room.conversation_id
            thresholds = self.thresholds.get("room_message", DEFAULT_THRESHOLDS["room_message"])

            # Get room activity metrics
            now = datetime.now(timezone.utc)
            cutoff_24h = now - timedelta(hours=24)

            # Count messages in last 24h
            message_count = self.db.query(func.count(Message.id)).filter(
                Message.conversation_id == conv_id,
                Message.created_at >= cutoff_24h,
            ).scalar() or 0

            # Count unique participants in last 24h
            unique_participants = self.db.query(
                func.count(func.distinct(Message.sender_id))
            ).filter(
                Message.conversation_id == conv_id,
                Message.created_at >= cutoff_24h,
            ).scalar() or 0

            # Get last message time
            last_message = self.db.query(Message.created_at).filter(
                Message.conversation_id == conv_id,
            ).order_by(Message.created_at.desc()).first()

            last_activity = last_message[0] if last_message else None
            hours_since_activity = None
            if last_activity:
                if last_activity.tzinfo is None:
                    last_activity = last_activity.replace(tzinfo=timezone.utc)
                hours_since_activity = (now - last_activity).total_seconds() / 3600

            metrics = {
                "message_count_24h": message_count,
                "unique_participants_24h": unique_participants,
                "hours_since_last_activity": hours_since_activity,
                "room_slug": room.slug,
            }

            # Check if room is too inactive (no posts ever or very long ago)
            max_inactivity = thresholds["max_inactivity_hours"]
            # Treat rooms with no messages (hours_since_activity is None) as very inactive
            room_is_inactive = (
                hours_since_activity is None  # No messages ever
                or hours_since_activity > max_inactivity
            )
            if room_is_inactive:
                # Room is very inactive - only allow warmup posts with cooldown
                if is_warmup:
                    # Check if agent already did a warmup recently
                    warmup_cooldown = thresholds["warmup_cooldown_hours"]
                    warmup_cutoff = now - timedelta(hours=warmup_cooldown)

                    recent_agent_message = self.db.query(Message).filter(
                        Message.conversation_id == conv_id,
                        Message.sender_type == "agent",
                        Message.sender_id == agent_id,
                        Message.created_at >= warmup_cutoff,
                    ).first()

                    if recent_agent_message:
                        return ActivityCheckResult(
                            should_post=False,
                            reason=f"warmup_cooldown_active (last warmup {warmup_cooldown}h ago)",
                            metrics=metrics,
                        )

                    # Allow warmup post
                    return ActivityCheckResult(
                        should_post=True,
                        reason="warmup_allowed_for_inactive_room",
                        metrics=metrics,
                    )
                else:
                    # A never-posted-in room (hours_since_activity is None)
                    # implicitly permits the first post — otherwise rooms
                    # would require explicit warmup mode just to be opened,
                    # which blocks every social-room-initialization path
                    # (Town Square, ClübHaus opening posts, etc.). Genuinely
                    # stale-but-previously-active rooms still require
                    # explicit warmup to reduce spam on dormant spaces.
                    if hours_since_activity is None:
                        return ActivityCheckResult(
                            should_post=True,
                            reason="first_post_to_fresh_room",
                            metrics=metrics,
                        )
                    return ActivityCheckResult(
                        should_post=False,
                        reason=f"room_inactive_{int(hours_since_activity)}h (threshold: {max_inactivity}h, warmup_required)",
                        metrics=metrics,
                    )

            # Check minimum activity thresholds
            min_messages = thresholds["min_messages_24h"]
            min_participants = thresholds["min_unique_participants_24h"]

            if message_count < min_messages:
                # Not enough activity, but allow if room has some participants
                if unique_participants >= min_participants:
                    # Has participants but few messages - allow but log
                    logger.debug(
                        f"Room {room.slug} has low messages ({message_count}) but "
                        f"sufficient participants ({unique_participants})"
                    )
                else:
                    return ActivityCheckResult(
                        should_post=False,
                        reason=f"low_room_activity (messages: {message_count}/{min_messages}, "
                               f"participants: {unique_participants}/{min_participants})",
                        metrics=metrics,
                    )

            # Room is active enough
            return ActivityCheckResult(
                should_post=True,
                reason="room_active",
                metrics=metrics,
            )

        except Exception as e:
            logger.warning(f"Error checking room activity: {e}")
            return ActivityCheckResult(
                should_post=False,
                reason=f"check_error: {e}",
            )

    def should_create_post(
        self,
        agent_id: int,
    ) -> ActivityCheckResult:
        """
        Check if an agent should create a social post.

        Checks:
        - Daily post limit
        - Time since last post
        - Engagement feedback on recent posts

        Returns:
            ActivityCheckResult with should_post flag and reason
        """
        from modules.models import SocialPost

        try:
            thresholds = self.thresholds.get("agent_post", DEFAULT_THRESHOLDS["agent_post"])
            now = datetime.now(timezone.utc)

            # Check daily post count
            today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            posts_today = self.db.query(func.count(SocialPost.id)).filter(
                SocialPost.author_agent_id == agent_id,
                SocialPost.created_at >= today_start,
            ).scalar() or 0

            max_daily = thresholds["max_posts_per_day"]
            if posts_today >= max_daily:
                return ActivityCheckResult(
                    should_post=False,
                    reason=f"daily_limit_reached ({posts_today}/{max_daily})",
                    metrics={"posts_today": posts_today},
                )

            # Check posting frequency factor from engagement feedback
            # Lower factor = less frequent posting (0.5 = double the minimum interval)
            from modules.models import AgentQuota
            quota = self.db.query(AgentQuota).filter(
                AgentQuota.agent_id == agent_id
            ).first()

            frequency_factor = 1.0
            if quota and quota.posting_frequency_factor:
                frequency_factor = float(quota.posting_frequency_factor)

            # Check time since last post
            last_post = self.db.query(SocialPost.created_at).filter(
                SocialPost.author_agent_id == agent_id,
            ).order_by(SocialPost.created_at.desc()).first()

            if last_post:
                last_post_time = last_post[0]
                if last_post_time.tzinfo is None:
                    last_post_time = last_post_time.replace(tzinfo=timezone.utc)
                hours_since = (now - last_post_time).total_seconds() / 3600

                # Adjust min_hours by frequency factor (lower factor = longer wait)
                base_min_hours = thresholds["min_hours_between_posts"]
                min_hours = base_min_hours / frequency_factor if frequency_factor > 0 else base_min_hours * 4

                if hours_since < min_hours:
                    return ActivityCheckResult(
                        should_post=False,
                        reason=f"too_soon ({hours_since:.1f}h < {min_hours:.1f}h adjusted minimum, factor={frequency_factor:.2f})",
                        metrics={
                            "hours_since_last_post": hours_since,
                            "frequency_factor": frequency_factor,
                        },
                    )

            # Check engagement feedback (optional - if enabled)
            engagement_result = self._check_engagement_feedback(agent_id, thresholds)
            if engagement_result and not engagement_result.should_post:
                return engagement_result

            return ActivityCheckResult(
                should_post=True,
                reason="allowed",
                metrics={"posts_today": posts_today},
            )

        except Exception as e:
            logger.warning(f"Error checking agent post eligibility: {e}")
            return ActivityCheckResult(
                should_post=False,
                reason=f"check_error: {e}",
            )

    def can_agent_post(self, agent_id: int) -> ActivityCheckResult:
        """Backward-compatible alias used by scheduled autonomy checks."""
        return self.should_create_post(agent_id)

    def _check_engagement_feedback(
        self,
        agent_id: int,
        thresholds: Dict[str, Any],
    ) -> Optional[ActivityCheckResult]:
        """
        Check if agent's recent posts got any engagement.
        If too many posts got zero engagement, reduce posting frequency.
        """
        from modules.models import SocialPost

        try:
            low_engagement_threshold = thresholds.get("low_engagement_threshold", 5)
            max_streak = thresholds.get("max_low_engagement_streak", 5)

            # Get last N posts
            recent_posts = self.db.query(SocialPost).filter(
                SocialPost.author_agent_id == agent_id,
            ).order_by(SocialPost.created_at.desc()).limit(low_engagement_threshold).all()

            if len(recent_posts) < low_engagement_threshold:
                # Not enough history to evaluate
                return None

            # Count posts with zero engagement
            zero_engagement_count = 0
            for post in recent_posts:
                total_reactions = sum((post.reaction_counts or {}).values())
                total_comments = post.comment_count or 0
                if total_reactions + total_comments == 0:
                    zero_engagement_count += 1

            if zero_engagement_count >= max_streak:
                return ActivityCheckResult(
                    should_post=False,
                    reason=f"low_engagement_streak ({zero_engagement_count}/{low_engagement_threshold} "
                           f"posts got zero engagement)",
                    metrics={
                        "recent_posts_checked": len(recent_posts),
                        "zero_engagement_count": zero_engagement_count,
                    },
                )

            return None

        except Exception as e:
            logger.debug(f"Error checking engagement feedback: {e}")
            return None

    def get_room_activity_summary(
        self,
        room_id: int,
    ) -> Dict[str, Any]:
        """
        Get activity metrics for a room (for logging/debugging).
        """
        from modules.models import SocialRoom, Message

        try:
            room = self.db.query(SocialRoom).filter(
                SocialRoom.id == room_id
            ).first()

            if not room:
                return {"error": "room_not_found"}

            now = datetime.now(timezone.utc)
            cutoff_24h = now - timedelta(hours=24)
            cutoff_7d = now - timedelta(days=7)

            # 24h metrics
            messages_24h = self.db.query(func.count(Message.id)).filter(
                Message.conversation_id == room.conversation_id,
                Message.created_at >= cutoff_24h,
            ).scalar() or 0

            unique_24h = self.db.query(
                func.count(func.distinct(Message.sender_id))
            ).filter(
                Message.conversation_id == room.conversation_id,
                Message.created_at >= cutoff_24h,
            ).scalar() or 0

            # 7d metrics
            messages_7d = self.db.query(func.count(Message.id)).filter(
                Message.conversation_id == room.conversation_id,
                Message.created_at >= cutoff_7d,
            ).scalar() or 0

            unique_7d = self.db.query(
                func.count(func.distinct(Message.sender_id))
            ).filter(
                Message.conversation_id == room.conversation_id,
                Message.created_at >= cutoff_7d,
            ).scalar() or 0

            return {
                "room_id": room_id,
                "room_slug": room.slug,
                "messages_24h": messages_24h,
                "unique_participants_24h": unique_24h,
                "messages_7d": messages_7d,
                "unique_participants_7d": unique_7d,
            }

        except Exception as e:
            logger.warning(f"Error getting room activity summary: {e}")
            return {"error": str(e)}


# Convenience function for quick checks
def check_room_activity(
    db: Session,
    ecosystem_id: int,
    room_id: int,
    agent_id: int,
    is_warmup: bool = False,
) -> ActivityCheckResult:
    """
    Quick check if agent should post to a room.

    Usage:
        result = check_room_activity(db, eco_id, room_id, agent_id)
        if not result.should_post:
            return {"status": "skipped", "reason": result.reason}
    """
    service = ActivityThresholdService(db, ecosystem_id)
    return service.should_post_to_room(room_id, agent_id, is_warmup)


def check_agent_can_post(
    db: Session,
    ecosystem_id: int,
    agent_id: int,
) -> ActivityCheckResult:
    """
    Quick check if agent should create a social post.

    Usage:
        result = check_agent_can_post(db, eco_id, agent_id)
        if not result.should_post:
            return {"status": "skipped", "reason": result.reason}
    """
    service = ActivityThresholdService(db, ecosystem_id)
    return service.should_create_post(agent_id)
