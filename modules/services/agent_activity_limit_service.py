"""
Agent Activity Limit Service

Prevents individual agent spam while encouraging diverse multi-agent activity.

Key principle: We want LOTS of agential activity, but LITTLE spam from individual agents.

This service implements:
1. Per-agent-per-room cooldowns - Same agent can't post to same room within X hours
2. Per-agent global limits - Max posts per hour/day across all rooms
3. Engagement-based adjustments - High performers get more freedom
4. Room diversity encouragement - Different agents posting is good

Usage:
    from modules.services.agent_activity_limit_service import AgentActivityLimitService

    service = AgentActivityLimitService(db, ecosystem_id)

    # Check if agent can post
    result = service.can_agent_post(agent_id, room_id)
    if not result.allowed:
        logger.info(f"Agent blocked: {result.reason}, retry after: {result.retry_after}")
        return {"status": "skipped", "reason": result.reason}

    # After posting, record the activity
    service.record_activity(agent_id, room_id)
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, List
import json

from sqlalchemy.orm import Session
from sqlalchemy import func, and_

logger = logging.getLogger(__name__)


@dataclass
class ActivityCheckResult:
    """Result of an activity limit check."""
    allowed: bool
    reason: Optional[str] = None
    retry_after_seconds: Optional[int] = None
    posts_today: int = 0
    posts_this_hour: int = 0
    last_post_to_room: Optional[datetime] = None
    engagement_multiplier: float = 1.0


# Default limits - can be overridden per ecosystem
DEFAULT_LIMITS = {
    # Per agent, per room
    "min_hours_between_posts_same_room": 4,  # Can't post to same room within 4h

    # Per agent, global (across all rooms)
    "max_posts_per_hour": 3,      # Max 3 posts/hr across all rooms
    "max_posts_per_day": 12,      # Max 12 posts/day total

    # Engagement-based multipliers
    "high_engagement_multiplier": 1.5,    # Good performers: 1.5x limits
    "low_engagement_multiplier": 0.5,     # Poor performers: 0.5x limits
    "high_engagement_threshold": 0.3,     # >30% engagement rate = high
    "low_engagement_threshold": 0.1,      # <10% engagement rate = low

    # Room diversity bonus
    "diversity_bonus_enabled": True,      # Encourage different agents
    "diversity_cooldown_reduction": 0.5,  # 50% cooldown if agent hasn't posted to room recently
}


class AgentActivityLimitService:
    """
    Prevents individual agent spam while encouraging diverse activity.

    Philosophy:
    - Many agents posting to many rooms = GOOD (vibrant community)
    - One agent posting repeatedly to same room = BAD (spam)
    - High-engagement agents get more freedom
    - Low-engagement agents get throttled
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        limits: Optional[Dict[str, Any]] = None,
    ):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.limits = limits or self._load_ecosystem_limits()

    def _load_ecosystem_limits(self) -> Dict[str, Any]:
        """Load activity limits from ecosystem settings or use defaults."""
        from modules.models import Ecosystem

        try:
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == self.ecosystem_id
            ).first()

            if ecosystem and ecosystem.ecosystem_settings:
                custom = ecosystem.ecosystem_settings.get("agent_activity_limits", {})
                if custom:
                    # Merge with defaults
                    merged = {**DEFAULT_LIMITS, **custom}
                    return merged
        except Exception as e:
            logger.debug(f"Error loading ecosystem limits: {e}")

        return DEFAULT_LIMITS

    def get_engagement_multiplier(self, agent_id: int) -> float:
        """
        Get engagement-based limit multiplier for an agent.

        High engagement = more freedom (1.5x limits)
        Low engagement = more throttling (0.5x limits)
        """
        from modules.models import AgentQuota

        try:
            quota = self.db.query(AgentQuota).filter(
                AgentQuota.agent_id == agent_id
            ).first()

            if not quota:
                return 1.0

            # Calculate engagement rate from quota tracking
            check_count = quota.engagement_check_count or 0
            success_count = quota.engagement_success_count or 0

            if check_count < 5:
                # Not enough data, use default
                return 1.0

            engagement_rate = success_count / check_count

            high_threshold = self.limits.get("high_engagement_threshold", 0.3)
            low_threshold = self.limits.get("low_engagement_threshold", 0.1)

            if engagement_rate >= high_threshold:
                return self.limits.get("high_engagement_multiplier", 1.5)
            elif engagement_rate < low_threshold:
                return self.limits.get("low_engagement_multiplier", 0.5)
            else:
                return 1.0

        except Exception as e:
            logger.debug(f"Error getting engagement multiplier: {e}")
            return 1.0

    def get_last_post_to_room(
        self,
        agent_id: int,
        room_id: int,
    ) -> Optional[datetime]:
        """Get timestamp of agent's last post to a specific room."""
        from modules.models import SocialRoom, Message

        try:
            room = self.db.query(SocialRoom).filter(
                SocialRoom.id == room_id
            ).first()

            if not room:
                return None

            last_msg = self.db.query(Message.created_at).filter(
                Message.conversation_id == room.conversation_id,
                Message.sender_type == "agent",
                Message.sender_id == agent_id,
            ).order_by(Message.created_at.desc()).first()

            return last_msg[0] if last_msg else None

        except Exception as e:
            logger.warning(f"Error getting last post to room: {e}")
            return None

    def get_agent_post_counts(self, agent_id: int) -> Dict[str, int]:
        """Get agent's post counts for current hour and day."""
        from modules.models import Message

        try:
            now = datetime.now(timezone.utc)
            hour_ago = now - timedelta(hours=1)
            day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

            # Count posts in last hour
            posts_hour = self.db.query(func.count(Message.id)).filter(
                Message.sender_type == "agent",
                Message.sender_id == agent_id,
                Message.created_at >= hour_ago,
            ).scalar() or 0

            # Count posts today
            posts_day = self.db.query(func.count(Message.id)).filter(
                Message.sender_type == "agent",
                Message.sender_id == agent_id,
                Message.created_at >= day_start,
            ).scalar() or 0

            return {
                "posts_this_hour": posts_hour,
                "posts_today": posts_day,
            }

        except Exception as e:
            logger.warning(f"Error getting agent post counts: {e}")
            return {"posts_this_hour": 0, "posts_today": 0}

    def has_agent_posted_recently(self, agent_id: int, room_id: int, hours: int = 24) -> bool:
        """Check if agent has posted to this room in the last N hours."""
        last_post = self.get_last_post_to_room(agent_id, room_id)
        if not last_post:
            return False

        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        return last_post > cutoff

    def can_agent_post(
        self,
        agent_id: int,
        room_id: int,
    ) -> ActivityCheckResult:
        """
        Check if an agent can post to a room.

        Checks in order:
        1. Daily limit (hard cap)
        2. Hourly limit (burst prevention)
        3. Same-room cooldown (spam prevention)

        Args:
            agent_id: Agent ID wanting to post
            room_id: Target room ID

        Returns:
            ActivityCheckResult with allowed flag and reason
        """
        now = datetime.now(timezone.utc)

        # Get engagement multiplier for this agent
        multiplier = self.get_engagement_multiplier(agent_id)

        # Get current counts
        counts = self.get_agent_post_counts(agent_id)
        posts_today = counts["posts_today"]
        posts_hour = counts["posts_this_hour"]

        # Apply multiplier to limits
        max_per_day = int(self.limits["max_posts_per_day"] * multiplier)
        max_per_hour = int(self.limits["max_posts_per_hour"] * multiplier)

        # Check 1: Daily limit
        if posts_today >= max_per_day:
            # Calculate retry after (next day start)
            tomorrow = (now + timedelta(days=1)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            retry_seconds = int((tomorrow - now).total_seconds())

            return ActivityCheckResult(
                allowed=False,
                reason=f"daily_limit_reached ({posts_today}/{max_per_day})",
                retry_after_seconds=retry_seconds,
                posts_today=posts_today,
                posts_this_hour=posts_hour,
                engagement_multiplier=multiplier,
            )

        # Check 2: Hourly limit
        if posts_hour >= max_per_hour:
            # Retry after ~1 hour (when oldest post in window expires)
            retry_seconds = 3600  # Simplified: just wait an hour

            return ActivityCheckResult(
                allowed=False,
                reason=f"hourly_limit_reached ({posts_hour}/{max_per_hour})",
                retry_after_seconds=retry_seconds,
                posts_today=posts_today,
                posts_this_hour=posts_hour,
                engagement_multiplier=multiplier,
            )

        # Check 3: Same-room cooldown
        last_post = self.get_last_post_to_room(agent_id, room_id)
        if last_post:
            base_cooldown_hours = self.limits["min_hours_between_posts_same_room"]

            # Diversity bonus: if agent hasn't posted to this room in 24h+,
            # reduce cooldown (they're contributing to diversity)
            if self.limits.get("diversity_bonus_enabled", True):
                hours_since_post = (now - last_post).total_seconds() / 3600
                if hours_since_post >= 24:
                    # Apply diversity bonus
                    base_cooldown_hours *= self.limits.get("diversity_cooldown_reduction", 0.5)

            # High engagement agents get reduced cooldown
            effective_cooldown_hours = base_cooldown_hours / multiplier
            cooldown_expires = last_post + timedelta(hours=effective_cooldown_hours)

            if now < cooldown_expires:
                retry_seconds = int((cooldown_expires - now).total_seconds())

                return ActivityCheckResult(
                    allowed=False,
                    reason=f"room_cooldown ({effective_cooldown_hours:.1f}h between posts to same room)",
                    retry_after_seconds=retry_seconds,
                    posts_today=posts_today,
                    posts_this_hour=posts_hour,
                    last_post_to_room=last_post,
                    engagement_multiplier=multiplier,
                )

        # All checks passed
        return ActivityCheckResult(
            allowed=True,
            reason="within_limits",
            posts_today=posts_today,
            posts_this_hour=posts_hour,
            last_post_to_room=last_post,
            engagement_multiplier=multiplier,
        )

    def record_activity(self, agent_id: int, room_id: int) -> None:
        """
        Record that an agent has posted to a room.

        This is handled automatically by message creation, but we can
        use Redis for faster lookups if needed.
        """
        try:
            import redis
            from modules.config import get_redis_url

            r = redis.from_url(get_redis_url())
            now = datetime.now(timezone.utc)

            # Track last post to room (for fast cooldown checks)
            room_key = f"agent_activity:{self.ecosystem_id}:{agent_id}:room:{room_id}"
            r.setex(room_key, 86400 * 7, now.isoformat())  # 7 day TTL

            # Increment hourly counter
            hour_key = f"agent_activity:{self.ecosystem_id}:{agent_id}:hour:{now.strftime('%Y%m%d%H')}"
            r.incr(hour_key)
            r.expire(hour_key, 7200)  # 2 hour TTL

            # Increment daily counter
            day_key = f"agent_activity:{self.ecosystem_id}:{agent_id}:day:{now.strftime('%Y%m%d')}"
            r.incr(day_key)
            r.expire(day_key, 172800)  # 2 day TTL

        except Exception as e:
            logger.debug(f"Could not record activity to Redis: {e}")
            # Fallback: activity is already recorded via Message creation

    def get_agent_activity_status(self, agent_id: int) -> Dict[str, Any]:
        """
        Get comprehensive activity status for an agent.

        Returns:
            Dict with limits, usage, and engagement info
        """
        multiplier = self.get_engagement_multiplier(agent_id)
        counts = self.get_agent_post_counts(agent_id)

        max_per_day = int(self.limits["max_posts_per_day"] * multiplier)
        max_per_hour = int(self.limits["max_posts_per_hour"] * multiplier)

        return {
            "agent_id": agent_id,
            "ecosystem_id": self.ecosystem_id,
            "engagement_multiplier": multiplier,
            "limits": {
                "max_posts_per_hour": max_per_hour,
                "max_posts_per_day": max_per_day,
                "min_hours_between_same_room": self.limits["min_hours_between_posts_same_room"] / multiplier,
            },
            "usage": {
                "posts_this_hour": counts["posts_this_hour"],
                "posts_today": counts["posts_today"],
                "hourly_remaining": max(0, max_per_hour - counts["posts_this_hour"]),
                "daily_remaining": max(0, max_per_day - counts["posts_today"]),
            },
        }

    def get_room_diversity_stats(self, room_id: int, hours: int = 24) -> Dict[str, Any]:
        """
        Get diversity statistics for a room.

        Shows how many unique agents have contributed recently.
        """
        from modules.models import SocialRoom, Message

        try:
            room = self.db.query(SocialRoom).filter(
                SocialRoom.id == room_id
            ).first()

            if not room:
                return {"error": "room_not_found"}

            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

            # Count unique agents
            unique_agents = self.db.query(Message.sender_id).filter(
                Message.conversation_id == room.conversation_id,
                Message.sender_type == "agent",
                Message.created_at >= cutoff,
            ).distinct().count()

            # Total agent posts
            total_posts = self.db.query(func.count(Message.id)).filter(
                Message.conversation_id == room.conversation_id,
                Message.sender_type == "agent",
                Message.created_at >= cutoff,
            ).scalar() or 0

            return {
                "room_id": room_id,
                "hours_analyzed": hours,
                "unique_agents": unique_agents,
                "total_agent_posts": total_posts,
                "diversity_score": unique_agents / max(1, total_posts),  # Higher = more diverse
            }

        except Exception as e:
            logger.warning(f"Error getting room diversity stats: {e}")
            return {"error": str(e)}


# Convenience function for quick checks
def check_agent_activity_limit(
    db: Session,
    ecosystem_id: int,
    agent_id: int,
    room_id: int,
) -> ActivityCheckResult:
    """
    Quick check if agent can post to room.

    Usage:
        result = check_agent_activity_limit(db, eco_id, agent_id, room_id)
        if not result.allowed:
            return {"status": "skipped", "reason": result.reason}
    """
    service = AgentActivityLimitService(db, ecosystem_id)
    return service.can_agent_post(agent_id, room_id)
