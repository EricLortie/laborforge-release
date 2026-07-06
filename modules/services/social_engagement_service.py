"""
Social Engagement Service

Decides whether an agent should engage in a social room based on events.
This is the core decision-making service for event-driven social interactions.

The service evaluates:
1. Explicit triggers (mentions, direct questions)
2. Topic relevance (semantic match to agent expertise)
3. Anti-spam controls (min interval, daily limits)
4. Value assessment (would response be redundant?)
5. Ambient engagement (probabilistic participation)
"""

import logging
import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Optional, List, Dict, Any

from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    Conversation,
    Message,
    SocialRoomSubscription,
    SocialRoomEvent,
)

logger = logging.getLogger(__name__)


class EngagementPriority(str, Enum):
    """Priority level for engagement decisions."""
    CRITICAL = "critical"  # Must respond (direct question, urgent mention)
    HIGH = "high"  # Should respond (mention, relevant question)
    MEDIUM = "medium"  # May respond (topic match, can add value)
    LOW = "low"  # Optional response (ambient engagement)
    NONE = "none"  # Should not respond


class DeclineReason(str, Enum):
    """Reasons for declining to engage."""
    NOT_SUBSCRIBED = "not_subscribed"
    SUBSCRIPTION_INACTIVE = "subscription_inactive"
    NOT_MY_DOMAIN = "not_my_domain"
    TOO_RECENT = "too_recent"
    DAILY_LIMIT = "daily_limit"
    REDUNDANT = "redundant"
    EVENT_NOT_RELEVANT = "event_not_relevant"
    AGENT_DISABLED = "agent_disabled"
    PROBABILISTIC_SKIP = "probabilistic_skip"
    CHAIN_DEPTH = "chain_depth"          # Too many consecutive agent messages without a human
    ROOM_RATE_LIMIT = "room_rate_limit"  # Whole-room RPM cap (anti token-burn)


# Anti-token-burn / anti-runaway defaults. Apply to every social room; rooms
# may override by setting these keys in Conversation.social_room_config.
#
# Chain depth tuned for organic multi-agent dialogue: with
# max_agents_per_response=2 bounding cascade width, a depth of 5 permits
# natural A→B→A→B→A intro/brainstorm patterns while still halting runaway
# agent-to-agent loops well before token burn becomes painful. Drop to 3 for
# rooms where the cost envelope is tight; raise to 7 for rooms meant to
# sustain longer multi-agent exchanges without human intervention.
DEFAULT_MAX_CHAIN_DEPTH = 5        # consecutive agent messages without a human
DEFAULT_ROOM_RPM_CAP = 20          # total messages/min (humans + agents)
DEFAULT_ROOM_RPH_CAP = 300         # total messages/hour


@dataclass
class EngagementDecision:
    """Result of engagement decision."""
    engage: bool
    priority: EngagementPriority
    reason: str
    decline_reason: Optional[DeclineReason] = None
    context: Optional[Dict[str, Any]] = None

    def __bool__(self):
        return self.engage


class SocialEngagementService:
    """
    Service for deciding whether an agent should engage in a social room.

    This replaces the poll-based execution model with an event-driven approach
    where each agent independently decides whether to respond to events.
    """

    def __init__(self, db: Session):
        self.db = db

    async def should_engage(
        self,
        agent: Agent,
        event: SocialRoomEvent,
        subscription: Optional[SocialRoomSubscription] = None,
    ) -> EngagementDecision:
        """
        Determine if an agent should engage based on a social room event.

        Args:
            agent: The agent considering engagement
            event: The social room event to evaluate
            subscription: Optional pre-loaded subscription (loaded if not provided)

        Returns:
            EngagementDecision with engage flag, priority, and reasoning
        """
        # Load subscription if not provided
        if subscription is None:
            subscription = self.db.query(SocialRoomSubscription).filter(
                SocialRoomSubscription.conversation_id == event.conversation_id,
                SocialRoomSubscription.agent_id == agent.id,
            ).first()

        # Check basic eligibility
        eligibility = self._check_eligibility(agent, subscription)
        if not eligibility.engage:
            return eligibility

        # Check event type relevance
        if not self._is_event_relevant(event, subscription):
            return EngagementDecision(
                engage=False,
                priority=EngagementPriority.NONE,
                reason="Event type not in subscription triggers",
                decline_reason=DeclineReason.EVENT_NOT_RELEVANT,
            )

        # Check anti-spam controls
        spam_check = self._check_anti_spam(agent, subscription, event)
        if not spam_check.engage:
            return spam_check

        # Evaluate by event type
        if event.event_type == "agent.mentioned":
            return self._evaluate_mention(agent, event, subscription)

        elif event.event_type == "message.created":
            return self._evaluate_message(agent, event, subscription)

        elif event.event_type == "topic.matched":
            return self._evaluate_topic_match(agent, event, subscription)

        elif event.event_type == "scheduled.checkin":
            return self._evaluate_checkin(agent, event, subscription)

        elif event.event_type == "conversation.stale":
            return self._evaluate_stale(agent, event, subscription)

        # Unknown event type
        return EngagementDecision(
            engage=False,
            priority=EngagementPriority.NONE,
            reason=f"Unknown event type: {event.event_type}",
            decline_reason=DeclineReason.EVENT_NOT_RELEVANT,
        )

    def _check_eligibility(
        self,
        agent: Agent,
        subscription: Optional[SocialRoomSubscription],
    ) -> EngagementDecision:
        """Check if agent is eligible to engage at all."""
        # Agent must be enabled
        if not agent.enabled:
            return EngagementDecision(
                engage=False,
                priority=EngagementPriority.NONE,
                reason="Agent is disabled",
                decline_reason=DeclineReason.AGENT_DISABLED,
            )

        # Must have subscription
        if subscription is None:
            return EngagementDecision(
                engage=False,
                priority=EngagementPriority.NONE,
                reason="Agent not subscribed to this room",
                decline_reason=DeclineReason.NOT_SUBSCRIBED,
            )

        # Subscription must be active
        if not subscription.is_active:
            return EngagementDecision(
                engage=False,
                priority=EngagementPriority.NONE,
                reason="Subscription is inactive",
                decline_reason=DeclineReason.SUBSCRIPTION_INACTIVE,
            )

        # Eligible
        return EngagementDecision(
            engage=True,
            priority=EngagementPriority.MEDIUM,
            reason="Eligible to engage",
        )

    def _is_event_relevant(
        self,
        event: SocialRoomEvent,
        subscription: SocialRoomSubscription,
    ) -> bool:
        """Check if this event type is in the subscription's triggers."""
        triggers = subscription.event_triggers or ["agent.mentioned"]
        return event.event_type in triggers

    def _check_anti_spam(
        self,
        agent: Agent,
        subscription: SocialRoomSubscription,
        event: SocialRoomEvent,
    ) -> EngagementDecision:
        """Check anti-spam controls."""
        now = datetime.now(timezone.utc)
        is_direct_mention = (
            event.event_type == "agent.mentioned" and event.target_agent_id == agent.id
        )

        # Check minimum response interval
        if subscription.last_post_at:
            min_interval = subscription.min_response_interval_minutes or 5
            cooldown_until = subscription.last_post_at + timedelta(minutes=min_interval)

            if now < cooldown_until:
                # Exception: Always respond to direct mentions even during cooldown
                if is_direct_mention:
                    pass  # Allow mention responses during cooldown
                else:
                    return EngagementDecision(
                        engage=False,
                        priority=EngagementPriority.NONE,
                        reason=f"Posted too recently (cooldown until {cooldown_until})",
                        decline_reason=DeclineReason.TOO_RECENT,
                        context={"cooldown_until": cooldown_until.isoformat()},
                    )

        # Check daily post limit
        agent_config = agent.social_engagement_config or {}
        max_daily = agent_config.get("max_daily_posts_per_room", 20)

        # Count posts today
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        posts_today = self.db.query(Message).filter(
            Message.conversation_id == event.conversation_id,
            Message.source_agent_id == agent.id,
            Message.created_at >= today_start,
        ).count()

        if posts_today >= max_daily:
            return EngagementDecision(
                engage=False,
                priority=EngagementPriority.NONE,
                reason=f"Daily post limit reached ({posts_today}/{max_daily})",
                decline_reason=DeclineReason.DAILY_LIMIT,
                context={"posts_today": posts_today, "max_daily": max_daily},
            )

        # Resolve room-level limits (yaml may override defaults)
        conversation = self.db.query(Conversation).get(event.conversation_id)
        room_config = (conversation.social_room_config or {}) if conversation else {}
        max_chain_depth = int(room_config.get("max_chain_depth_without_human", DEFAULT_MAX_CHAIN_DEPTH))
        room_rpm_cap = int(room_config.get("room_rpm_cap", DEFAULT_ROOM_RPM_CAP))
        room_rph_cap = int(room_config.get("room_rph_cap", DEFAULT_ROOM_RPH_CAP))

        # Chain-depth guard: prevent agent-to-agent infinite loops. Count
        # consecutive agent messages ending at the most recent message; if the
        # streak reached the cap, only direct mentions may still post. This is
        # the primary anti-token-burn guardrail for large rooms.
        if max_chain_depth > 0:
            recent = self.db.query(Message).filter(
                Message.conversation_id == event.conversation_id,
            ).order_by(Message.created_at.desc()).limit(max_chain_depth + 1).all()
            consecutive_agent = 0
            for m in recent:
                if (m.sender_type or "").lower() == "agent":
                    consecutive_agent += 1
                else:
                    break
            if consecutive_agent >= max_chain_depth and not is_direct_mention:
                return EngagementDecision(
                    engage=False,
                    priority=EngagementPriority.NONE,
                    reason=(
                        f"Chain-depth cap reached "
                        f"({consecutive_agent} consecutive agent messages; "
                        f"waiting for human input)"
                    ),
                    decline_reason=DeclineReason.CHAIN_DEPTH,
                    context={
                        "consecutive_agent_messages": consecutive_agent,
                        "cap": max_chain_depth,
                    },
                )

        # Room-level RPM / RPH caps (whole-room, across all senders). Uses a
        # SQL count on Message so no Redis is required; cheap because we always
        # filter by conversation_id which is indexed. Direct mentions get 2x
        # headroom as a backstop for urgent addressing.
        if room_rpm_cap > 0:
            rpm_window_start = now - timedelta(seconds=60)
            rpm_count = self.db.query(Message).filter(
                Message.conversation_id == event.conversation_id,
                Message.created_at >= rpm_window_start,
            ).count()
            effective_rpm_cap = room_rpm_cap * (2 if is_direct_mention else 1)
            if rpm_count >= effective_rpm_cap:
                return EngagementDecision(
                    engage=False,
                    priority=EngagementPriority.NONE,
                    reason=f"Room RPM cap exceeded ({rpm_count}/{effective_rpm_cap}/min)",
                    decline_reason=DeclineReason.ROOM_RATE_LIMIT,
                    context={"rpm_count": rpm_count, "cap": effective_rpm_cap},
                )

        if room_rph_cap > 0:
            rph_window_start = now - timedelta(seconds=3600)
            rph_count = self.db.query(Message).filter(
                Message.conversation_id == event.conversation_id,
                Message.created_at >= rph_window_start,
            ).count()
            if rph_count >= room_rph_cap:
                return EngagementDecision(
                    engage=False,
                    priority=EngagementPriority.NONE,
                    reason=f"Room hourly cap exceeded ({rph_count}/{room_rph_cap}/hour)",
                    decline_reason=DeclineReason.ROOM_RATE_LIMIT,
                    context={"rph_count": rph_count, "cap": room_rph_cap},
                )

        return EngagementDecision(
            engage=True,
            priority=EngagementPriority.MEDIUM,
            reason="Passed anti-spam checks",
        )

    def _evaluate_mention(
        self,
        agent: Agent,
        event: SocialRoomEvent,
        subscription: SocialRoomSubscription,
    ) -> EngagementDecision:
        """Evaluate a direct mention event."""
        # Direct mention to this agent
        if event.target_agent_id == agent.id:
            return EngagementDecision(
                engage=True,
                priority=EngagementPriority.HIGH,
                reason="Directly mentioned by name",
                context={"mention_type": "direct"},
            )

        # Group mention (mentioned_agent_ids in payload)
        payload = event.payload or {}
        mentioned_ids = payload.get("mentioned_agent_ids", [])
        if agent.id in mentioned_ids:
            return EngagementDecision(
                engage=True,
                priority=EngagementPriority.HIGH,
                reason="Mentioned in group mention",
                context={"mention_type": "group"},
            )

        return EngagementDecision(
            engage=False,
            priority=EngagementPriority.NONE,
            reason="Mention not directed at this agent",
            decline_reason=DeclineReason.EVENT_NOT_RELEVANT,
        )

    def _evaluate_message(
        self,
        agent: Agent,
        event: SocialRoomEvent,
        subscription: SocialRoomSubscription,
    ) -> EngagementDecision:
        """Evaluate a new message event (not a direct mention)."""
        payload = event.payload or {}
        content_preview = payload.get("content_preview", "")
        sender_type = payload.get("sender_type", "")

        # Don't respond to own messages
        if sender_type == "agent" and payload.get("sender_agent_id") == agent.id:
            return EngagementDecision(
                engage=False,
                priority=EngagementPriority.NONE,
                reason="Won't respond to own message",
                decline_reason=DeclineReason.REDUNDANT,
            )

        agent_config = agent.social_engagement_config or {}

        # Check if message contains a question we might answer
        if agent_config.get("engage_on_questions", True):
            if self._contains_question(content_preview):
                # Check topic relevance
                relevance = self._calculate_topic_relevance(agent, content_preview)
                threshold = subscription.topic_relevance_threshold or 0.5

                if relevance >= threshold:
                    return EngagementDecision(
                        engage=True,
                        priority=EngagementPriority.MEDIUM,
                        reason=f"Question in domain (relevance: {relevance:.2f})",
                        context={"relevance_score": relevance, "trigger": "question"},
                    )

        # Check topic keyword triggers
        topic_keywords = agent_config.get("topic_keywords", [])
        if topic_keywords:
            matched_keywords = [
                kw for kw in topic_keywords
                if kw.lower() in content_preview.lower()
            ]
            if matched_keywords:
                return EngagementDecision(
                    engage=True,
                    priority=EngagementPriority.MEDIUM,
                    reason=f"Topic keyword match: {matched_keywords}",
                    context={"matched_keywords": matched_keywords},
                )

        # Ambient engagement (probabilistic)
        ambient_rate = subscription.ambient_engagement_rate or 0.0
        if ambient_rate > 0 and random.random() < ambient_rate:
            return EngagementDecision(
                engage=True,
                priority=EngagementPriority.LOW,
                reason=f"Ambient engagement (rate: {ambient_rate})",
                context={"trigger": "ambient"},
            )

        return EngagementDecision(
            engage=False,
            priority=EngagementPriority.NONE,
            reason="No engagement trigger matched",
            decline_reason=DeclineReason.NOT_MY_DOMAIN,
        )

    def _evaluate_topic_match(
        self,
        agent: Agent,
        event: SocialRoomEvent,
        subscription: SocialRoomSubscription,
    ) -> EngagementDecision:
        """Evaluate a topic match event (semantic similarity detected)."""
        payload = event.payload or {}
        relevance_score = payload.get("relevance_score", 0.0)
        matched_keywords = payload.get("matched_keywords", [])

        threshold = subscription.topic_relevance_threshold or 0.5

        if relevance_score >= threshold:
            return EngagementDecision(
                engage=True,
                priority=EngagementPriority.MEDIUM,
                reason=f"Topic match (score: {relevance_score:.2f})",
                context={
                    "relevance_score": relevance_score,
                    "matched_keywords": matched_keywords,
                },
            )

        return EngagementDecision(
            engage=False,
            priority=EngagementPriority.NONE,
            reason=f"Topic relevance below threshold ({relevance_score:.2f} < {threshold})",
            decline_reason=DeclineReason.NOT_MY_DOMAIN,
        )

    def _evaluate_checkin(
        self,
        agent: Agent,
        event: SocialRoomEvent,
        subscription: SocialRoomSubscription,
    ) -> EngagementDecision:
        """Evaluate a scheduled check-in event."""
        # For check-ins, agent should review recent activity and decide if they have something to contribute
        return EngagementDecision(
            engage=True,
            priority=EngagementPriority.LOW,
            reason="Scheduled check-in",
            context={"trigger": "scheduled_checkin"},
        )

    def _evaluate_stale(
        self,
        agent: Agent,
        event: SocialRoomEvent,
        subscription: SocialRoomSubscription,
    ) -> EngagementDecision:
        """Evaluate a stale conversation event."""
        # Only facilitator/moderator roles should respond to stale events
        if subscription.role in ("moderator", "facilitator"):
            return EngagementDecision(
                engage=True,
                priority=EngagementPriority.LOW,
                reason="Facilitator responding to stale conversation",
                context={"trigger": "stale_conversation"},
            )

        return EngagementDecision(
            engage=False,
            priority=EngagementPriority.NONE,
            reason="Non-facilitator ignoring stale event",
            decline_reason=DeclineReason.EVENT_NOT_RELEVANT,
        )

    def _contains_question(self, content: str) -> bool:
        """Check if content contains a question."""
        question_markers = ["?", "how", "what", "why", "when", "where", "who", "which", "can you", "could you", "would you", "do you"]
        content_lower = content.lower()
        return any(marker in content_lower for marker in question_markers)

    def _calculate_topic_relevance(self, agent: Agent, content: str) -> float:
        """
        Calculate topic relevance between agent's domain and content.

        This is a simplified version. In production, this would use
        semantic similarity with embeddings.
        """
        # Simple keyword-based relevance for now
        agent_config = agent.social_engagement_config or {}
        topic_keywords = agent_config.get("topic_keywords", [])

        if not topic_keywords:
            # Use capabilities as proxy for domain
            topic_keywords = agent.capabilities or []

        if not topic_keywords:
            return 0.0

        content_lower = content.lower()
        matches = sum(1 for kw in topic_keywords if kw.lower() in content_lower)

        return min(1.0, matches / max(1, len(topic_keywords) * 0.5))

    async def record_engagement_decision(
        self,
        agent: Agent,
        event: SocialRoomEvent,
        decision: EngagementDecision,
    ) -> None:
        """Record the engagement decision for analytics."""
        subscription = self.db.query(SocialRoomSubscription).filter(
            SocialRoomSubscription.conversation_id == event.conversation_id,
            SocialRoomSubscription.agent_id == agent.id,
        ).first()

        if subscription:
            subscription.last_engaged_at = datetime.now(timezone.utc)
            if not decision.engage:
                subscription.engagements_declined += 1

        logger.info(
            f"Agent {agent.slug} engagement decision for event {event.id}: "
            f"engage={decision.engage}, priority={decision.priority}, reason={decision.reason}"
        )
