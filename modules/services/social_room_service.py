"""
Social Room Service

Manages social room operations including:
- Publishing events when messages are posted
- Agent response generation and posting
- Subscription management
- Event processing coordination

This is the main orchestration service for the event-driven social room architecture.
"""

import logging
import re
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    Conversation,
    Message,
    SocialRoom,
    SocialRoomSubscription,
    SocialRoomEvent,
)
from modules.conversations.extraction_evidence import is_extraction_eligible_message
from modules.services.social_engagement_service import (
    SocialEngagementService,
    EngagementDecision,
    EngagementPriority,
)

logger = logging.getLogger(__name__)


# Hardcoded fallback for the `social_room.response` template. Used by
# CascadingConfigManager._get_hardcoded_template_fallback when no DB-backed
# template exists for a given ecosystem. Matches the prior hardcoded
# behavior of _build_social_response_prompt verbatim so no regression on
# unknown ecosystems. Ecosystem-specific overrides live in
# imports/packages/platform/ecosystems/*/prompt_templates.yaml and resolve
# via the cascading config lookup.
SOCIAL_ROOM_RESPONSE_PROMPT_TEMPLATE = """You are {agent_name}, participating in a social room conversation.

{agent_persona}

Room: {room_name}

{trigger_info}

Recent conversation:
{conversation_context}

Guidelines for your response:
- Be {response_style} in tone
- Keep responses focused and valuable (don't ramble)
- Don't repeat what others have said
- Add something new to the conversation
- If you don't have anything valuable to add, you can keep it brief
- Don't start with "As an AI" or similar disclaimers
- Respond naturally as if you're a participant in the conversation

Generate a single, contextually appropriate response."""


class SocialRoomService:
    """
    Service for managing social room operations.

    Coordinates the event-driven flow:
    1. Message posted → Events published
    2. Events processed → Agents decide to engage
    3. Engaged agents → Generate and post responses
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.engagement_service = SocialEngagementService(db)

    async def publish_message_events(
        self,
        conversation: Conversation,
        message: Message,
    ) -> List[SocialRoomEvent]:
        """
        Publish events for a new message in a social room.

        Creates events based on:
        - message.created (always)
        - agent.mentioned (if @mentions detected)
        - topic.matched (if keywords match any subscribed agent's topics)

        Args:
            conversation: The social room conversation
            message: The newly posted message

        Returns:
            List of created SocialRoomEvent objects
        """
        if not conversation.is_social_room:
            logger.debug(f"Conversation {conversation.id} is not a social room, skipping event publishing")
            return []

        events = []
        now = datetime.now(timezone.utc)

        # Extract mentions only from agents subscribed to this room. Slugs and
        # names are not globally unique enough to resolve across tenants safely.
        mentioned_agent_ids = self._extract_mentions(message.content, conversation)

        # Create message.created event
        message_event = SocialRoomEvent(
            conversation_id=conversation.id,
            event_type="message.created",
            trigger_message_id=message.id,
            payload={
                "message_id": message.id,
                "sender_type": message.sender_type,
                "sender_id": message.sender_id,
                "sender_agent_id": message.source_agent_id,
                "content_preview": (message.content or "")[:500],
            },
            status="pending",
            created_at=now,
        )
        self.db.add(message_event)
        events.append(message_event)

        # Create mention events for each mentioned agent
        for agent_id in mentioned_agent_ids:
            mention_event = SocialRoomEvent(
                conversation_id=conversation.id,
                event_type="agent.mentioned",
                trigger_message_id=message.id,
                target_agent_id=agent_id,
                payload={
                    "message_id": message.id,
                    "mentioned_agent_ids": mentioned_agent_ids,
                    "content_preview": (message.content or "")[:500],
                },
                status="pending",
                created_at=now,
            )
            self.db.add(mention_event)
            events.append(mention_event)

        # Check for topic matches with subscribed agents
        topic_events = await self._create_topic_match_events(conversation, message)
        events.extend(topic_events)

        self.db.flush()

        logger.info(
            f"Published {len(events)} events for message {message.id} in room {conversation.id}"
        )

        return events

    def _extract_mentions(self, content: str, conversation: Conversation) -> List[int]:
        """
        Extract @mentioned agent IDs from message content.

        Supports formats:
        - @agent-slug
        - @AgentName
        - @agent_slug
        """
        if not content:
            return []

        # Find @mentions
        mention_pattern = r'@([\w\-]+)'
        matches = re.findall(mention_pattern, content)

        if not matches:
            return []

        # Look up active subscribed agents only; this preserves intentional
        # cross-tenant room participation without leaking global slug matches.
        agent_ids = []
        seen_agent_ids = set()
        for match in matches:
            agent = (
                self.db.query(Agent)
                .join(SocialRoomSubscription, SocialRoomSubscription.agent_id == Agent.id)
                .filter(
                    SocialRoomSubscription.conversation_id == conversation.id,
                    SocialRoomSubscription.is_active == True,  # noqa: E712
                    Agent.enabled == True,  # noqa: E712
                    (
                        (Agent.slug == match.lower())
                        | (Agent.name.ilike(match))
                    ),
                )
                .first()
            )
            if agent and agent.id not in seen_agent_ids:
                agent_ids.append(agent.id)
                seen_agent_ids.add(agent.id)

        return agent_ids

    async def _create_topic_match_events(
        self,
        conversation: Conversation,
        message: Message,
    ) -> List[SocialRoomEvent]:
        """Create topic.matched events for agents whose keywords match."""
        events = []
        now = datetime.now(timezone.utc)

        # Get all subscriptions with topic triggers
        subscriptions = self.db.query(SocialRoomSubscription).filter(
            SocialRoomSubscription.conversation_id == conversation.id,
            SocialRoomSubscription.is_active == True,
        ).all()

        content_lower = (message.content or "").lower()

        for sub in subscriptions:
            if "topic.matched" not in (sub.event_triggers or []):
                continue

            # Get agent's topic keywords
            agent = self.db.query(Agent).get(sub.agent_id)
            if not agent:
                continue

            agent_config = agent.social_engagement_config or {}
            topic_keywords = agent_config.get("topic_keywords", [])

            # Check for matches
            matched_keywords = [
                kw for kw in topic_keywords
                if kw.lower() in content_lower
            ]

            if matched_keywords:
                # Calculate simple relevance score
                relevance_score = min(1.0, len(matched_keywords) / max(1, len(topic_keywords) * 0.5))

                topic_event = SocialRoomEvent(
                    conversation_id=conversation.id,
                    event_type="topic.matched",
                    trigger_message_id=message.id,
                    target_agent_id=agent.id,
                    payload={
                        "message_id": message.id,
                        "matched_keywords": matched_keywords,
                        "relevance_score": relevance_score,
                        "content_preview": (message.content or "")[:500],
                    },
                    status="pending",
                    created_at=now,
                )
                self.db.add(topic_event)
                events.append(topic_event)

        return events

    async def post_agent_message(
        self,
        agent: Agent,
        conversation: Conversation,
        content: str,
        in_response_to_event: Optional[SocialRoomEvent] = None,
    ) -> Message:
        """
        Post a message from an agent to a social room.

        Args:
            agent: The agent posting the message
            conversation: The social room
            content: Message content
            in_response_to_event: Optional event that triggered this response

        Returns:
            The created Message object
        """
        now = datetime.now(timezone.utc)

        # Build the agent row through the canonical factory.
        from modules.conversations.message_builder import MessageBuilder
        message = MessageBuilder.from_agent(
            agent,
            content,
            conversation=conversation,
            message_metadata={
                "social_room": True,
                "triggered_by_event_id": in_response_to_event.id if in_response_to_event else None,
            },
            created_at=now,
        )
        self.db.add(message)

        # `Conversation.message_count`, `last_message_at`, and `last_activity_at`
        # are auto-synced by the model trigger. `last_assistant_message_at`
        # is not yet in the trigger's column set, so it's still set here.
        conversation.last_assistant_message_at = now

        # Update subscription tracking
        subscription = self.db.query(SocialRoomSubscription).filter(
            SocialRoomSubscription.conversation_id == conversation.id,
            SocialRoomSubscription.agent_id == agent.id,
        ).first()

        if subscription:
            subscription.last_post_at = now
            subscription.post_count += 1

        self.db.flush()

        logger.info(
            f"Agent {agent.slug} posted message {message.id} to room {conversation.id}"
        )

        # Publish events for this new message (so other agents can respond)
        # But exclude the posting agent from mention detection to avoid self-response
        await self.publish_message_events(conversation, message)

        # Live WS fanout — every connected participant sees this reply immediately.
        try:
            from modules.api.conversation_websocket import publish_message as _ws_publish
            await _ws_publish(int(conversation.id), message)
        except Exception as e:
            logger.debug(f"[CONVERSATION_WS] post_agent_message publish failed: {e}")

        # Enqueue curator for this agent-posted message so GameContextBar stays
        # current as the multi-agent conversation unfolds. The curator has its
        # own 10s debounce and cost gate, so rapid-fire agent posts don't blow
        # up LLM usage. Non-blocking — never fail the post on curator issues.
        try:
            from modules.curator.enqueue import enqueue_curator_artifacts
            enqueue_curator_artifacts(
                self.db,
                ecosystem_id=int(conversation.ecosystem_id or self.ecosystem_id),
                conversation_id=int(conversation.id),
                source_message_id=int(message.id),
            )
        except Exception as e:
            logger.debug(f"[CURATOR_ENQUEUE] social-room post_agent_message: {e}")

        # Trigger immediate fanout so OTHER subscribed agents can evaluate this
        # agent's message (e.g., the-host replies, and constable-memelord might
        # want to react). Bypass the 90s beat.
        try:
            from modules.tasks.social_room_tasks import process_social_events
            process_social_events.apply_async(countdown=0, queue="default")
        except Exception as e:
            logger.debug(f"[SOCIAL_ROOM_FANOUT] post_agent_message enqueue: {e}")

        return message

    async def generate_agent_response(
        self,
        agent: Agent,
        conversation: Conversation,
        event: SocialRoomEvent,
        decision: EngagementDecision,
    ) -> Optional[str]:
        """
        Generate a response from an agent for a social room.

        Uses the agent's standard conversation capabilities but with
        social-room-specific context and prompting.

        Args:
            agent: The agent generating the response
            conversation: The social room
            event: The triggering event
            decision: The engagement decision with context

        Returns:
            Generated response content, or None if generation failed
        """
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager

        try:
            conversation_context = self._get_recent_conversation_context(conversation)

            # Build the system prompt
            system_prompt = self._build_social_response_prompt(
                agent, conversation, event, decision, conversation_context
            )

            # Get LLM client - let UnifiedModelResolver handle model resolution via agent_id
            # Don't pass model in cfg - that bypasses proper prefix handling
            config_mgr = CascadingConfigManager(self.db)
            agent_ecosystem_id = int(agent.ecosystem_id or self.ecosystem_id)
            model_config = config_mgr.get_default_model_config(
                agent_ecosystem_id, "text_generation"
            ) or {}

            # Agent.provider can name non-text surfaces (for example avatar/video
            # providers). Social room replies are text-generation work, so resolve
            # the tenant's text provider and let UnifiedModelResolver select the
            # agent-specific model via agent_id below.
            provider = model_config.get("provider") or agent.provider
            if not provider:
                from modules.providers.unified_model_resolver import ModelResolutionScope, UnifiedModelResolver

                provider = UnifiedModelResolver().resolve_model(
                    ModelResolutionScope(
                        ecosystem_id=agent_ecosystem_id,
                        agent_id=agent.id,
                        capability="text_generation",
                    )
                ).provider_key

            # Empty cfg - model resolution happens via agent_id in UnifiedModelResolver
            cfg = {}

            llm_client = get_llm_client(
                provider=provider,
                cfg=cfg,
                ecosystem_id=agent_ecosystem_id,
                agent_id=agent.id,
            )

            # Generate response
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": "Generate your response to this social room conversation."},
            ]

            response = llm_client.chat(messages)
            content = response.get("content", "") if isinstance(response, dict) else str(response)

            return content.strip() if content else None

        except Exception as e:
            logger.error(f"Error generating social response for agent {agent.slug}: {e}", exc_info=True)
            return None

    def _build_governed_social_task_prompt(
        self,
        agent: Agent,
        conversation: Conversation,
        event: SocialRoomEvent,
        decision: EngagementDecision,
    ) -> str:
        """Build the governed executor prompt for social replies."""
        conversation_context = self._get_recent_conversation_context(conversation)
        system_prompt = self._build_social_response_prompt(
            agent, conversation, event, decision, conversation_context
        )
        return (
            f"{system_prompt}\n\n"
            "Response contract:\n"
            "- Add one concise, high-signal reply to the target social room.\n"
            "- Do not summarize the room.\n"
            "- Do not narrate your process.\n"
            "- Ground the reply in the fresh room context above.\n"
            "- If the governed quality gate blocks public output, the scheduler will downgrade or skip the run."
        )

    # Per-message and total-history caps for the context window we hand the
    # next governed response. These are defense-in-depth — the role filter
    # below is what actually breaks the recursion, but if any other path
    # ever puts oversized blobs into Message.content we still won't recurse.
    _CTX_PER_MESSAGE_CHARS = 2000
    _CTX_TOTAL_CHARS = 16000

    def _get_recent_conversation_context(self, conversation: Conversation) -> str:
        # CRITICAL: filter to actual conversational turns. Excluding
        # role='system' (and the sender_type='system' belt-and-suspenders)
        # is what stops the self-feeding recursion that previously grew
        # ClübHaus messages from 479 kB to 128 MB in 8 minutes — the
        # scheduler persists each task instruction as a role='system'
        # Message, so without this filter every governed-response prompt
        # baked the previous prompt right back in.
        recent_messages = self.db.query(Message).filter(
            Message.conversation_id == conversation.id,
            Message.role.in_(("user", "assistant")),
            Message.sender_type != "system",
        ).order_by(Message.created_at.desc()).limit(20).all()

        history: List[str] = []
        for msg in reversed(recent_messages):
            if not is_extraction_eligible_message(msg):
                continue
            if msg.source_agent_id:
                is_subscribed_author = (
                    self.db.query(SocialRoomSubscription.id)
                    .filter(
                        SocialRoomSubscription.conversation_id == conversation.id,
                        SocialRoomSubscription.agent_id == msg.source_agent_id,
                        SocialRoomSubscription.is_active == True,  # noqa: E712
                    )
                    .first()
                    is not None
                )
                if not is_subscribed_author:
                    continue
            if msg.source_agent_id:
                sender_agent = self.db.query(Agent).get(msg.source_agent_id)
                sender_name = sender_agent.name if sender_agent else "Agent"
            else:
                sender_name = "User" if msg.sender_type == "user" else "System"
            content = (msg.content or "")[: self._CTX_PER_MESSAGE_CHARS]
            history.append(f"[{sender_name}]: {content}")
        # Cap the joined output too, in case 15 messages × 2000 chars still
        # over-runs whatever sane prompt-window the next turn expects.
        joined = "\n".join(history[-15:])
        if len(joined) > self._CTX_TOTAL_CHARS:
            joined = joined[-self._CTX_TOTAL_CHARS:]
        return joined

    async def _dispatch_governed_social_response(
        self,
        agent: Agent,
        conversation: Conversation,
        event: SocialRoomEvent,
        decision: EngagementDecision,
    ) -> Dict[str, Any]:
        """Generate and post one governed, persona-authored social room reply."""
        from modules.services.autonomy_quality_gate import evaluate_quality_gate

        gate_context = {
            "agent_id": agent.id,
            "room_id": self.db.query(SocialRoom.id).filter(SocialRoom.conversation_id == conversation.id).scalar(),
            "target_conversation_id": conversation.id,
            "message": (event.payload or {}).get("content_preview") or "",
            "description": f"Governed social response for {agent.slug}",
        }
        quality_gate = evaluate_quality_gate(
            self.db,
            ecosystem_id=int(conversation.ecosystem_id or self.ecosystem_id),
            task_type="social_message",
            context=gate_context,
        )
        if quality_gate.gate_status != "allow" or not quality_gate.allow_public_post:
            return {
                "status": "skipped",
                "reason": quality_gate.journal_only_reason or quality_gate.defer_reason or "quality_gate_blocked",
                "quality_gate_result": quality_gate.to_dict(),
            }

        content = await self.generate_agent_response(agent, conversation, event, decision)
        if not content:
            return {
                "status": "skipped",
                "reason": "no_social_response_generated",
                "quality_gate_result": quality_gate.to_dict(),
            }

        message = await self.post_agent_message(
            agent=agent,
            conversation=conversation,
            content=content,
            in_response_to_event=event,
        )
        metadata = dict(message.message_metadata or {})
        metadata.update(
            {
                "quality_gate": quality_gate.to_dict(),
                "governed_social_response": True,
            }
        )
        message.message_metadata = metadata
        self.db.commit()

        return {
            "status": "success",
            "message_id": int(message.id),
            "quality_gate_result": quality_gate.to_dict(),
        }

    def _build_social_response_prompt(
        self,
        agent: Agent,
        conversation: Conversation,
        event: SocialRoomEvent,
        decision: EngagementDecision,
        conversation_context: str,
    ) -> str:
        """
        Build the system prompt for a social-room response turn.

        Resolution path (via CascadingConfigManager.get_system_prompt_template):
          1. Room's owning ecosystem's override (`social_room.response`)
          2. Admin-ecosystem default
          3. Hardcoded SOCIAL_ROOM_RESPONSE_PROMPT_TEMPLATE in this module

        The room's owning ecosystem determines the voice — so Uncertain Eric
        posting in ClübHaus gets Hipster Energy's room-response framing, while
        his own persona still layers in via {agent_persona}.
        """
        from modules.cascading_config import CascadingConfigManager

        agent_config = agent.social_engagement_config or {}
        response_style = agent_config.get("preferred_response_style", "conversational")

        trigger_info = ""
        if decision.context:
            if decision.context.get("trigger") == "question":
                trigger_info = "You're responding because someone asked a question in your area of expertise."
            elif decision.context.get("trigger") == "ambient":
                trigger_info = "You're making a casual contribution to the conversation."
            elif decision.context.get("trigger") == "scheduled_checkin":
                # Periodic check-in fired by the room's subscription
                # schedule. There is NO new user message or specific topic
                # to respond to. Without an explicit instruction here, the
                # agent's persona produces a default "convene the room"
                # opener every time — caught by the May 2026 substance
                # audit as a near-duplicate-post pattern (Gosling-Trubshaw
                # posted the same "The reading room is convened, Professor"
                # opener 2.5h apart on two different check-ins).
                #
                # The right instruction is: look at recent activity; speak
                # only if you have something genuinely new to add. If the
                # room has been quiet AND your last message was a similar
                # convening greeting, stay silent rather than restating.
                trigger_info = (
                    "This is a scheduled periodic check-in, not a response "
                    "to a specific user message. Read the recent conversation "
                    "context carefully and ONLY post if you have something "
                    "genuinely new to add — a fresh observation, a question "
                    "the room hasn't addressed, an update on work you're "
                    "doing. If the room has been quiet and your last message "
                    "was already a greeting or scene-setting opener, stay "
                    "silent this round rather than restating the room's "
                    "purpose. Returning an empty response is an acceptable "
                    "and often preferable choice for a check-in."
                )
            elif decision.context.get("trigger") == "stale_conversation":
                # Companion case to scheduled_checkin: facilitator wake-up
                # against a stale conversation. Similar guidance, but a
                # facilitator role IS expected to nudge.
                trigger_info = (
                    "The conversation has gone stale; you've been pinged "
                    "as a facilitator. A nudge that genuinely advances the "
                    "thread is welcome; restating the room's purpose is "
                    "not. If you have no substantive nudge to offer, "
                    "returning empty is fine — silence is preferable to "
                    "repetition."
                )
            elif decision.context.get("mention_type"):
                trigger_info = "You were directly mentioned in the conversation."
            elif decision.context.get("matched_keywords"):
                keywords = decision.context["matched_keywords"]
                trigger_info = f"The conversation touched on topics you know about: {', '.join(keywords)}"

        template_vars = {
            "agent_name": agent.name or "",
            "agent_persona": agent.persona or "",
            "room_name": conversation.title or "",
            "trigger_info": trigger_info,
            "conversation_context": conversation_context,
            "response_style": response_style,
        }

        config_mgr = CascadingConfigManager(self.db)
        return config_mgr.get_system_prompt_template(
            template_key="social_room.response",
            ecosystem_id=int(conversation.ecosystem_id or self.ecosystem_id),
            **template_vars,
        )

    async def process_pending_events(
        self,
        max_events: int = 50,
    ) -> Dict[str, Any]:
        """
        Process pending social room events.

        For each event:
        1. Find subscribed agents
        2. Ask each agent if they should engage
        3. Generate responses for engaging agents
        4. Post responses to room

        Args:
            max_events: Maximum events to process in this batch

        Returns:
            Dict with processing results
        """
        results = {
            "events_processed": 0,
            "responses_generated": 0,
            "errors": [],
        }

        # Get pending events
        pending_events = (
            self.db.query(SocialRoomEvent)
            .join(Conversation, Conversation.id == SocialRoomEvent.conversation_id)
            .filter(
                SocialRoomEvent.status == "pending",
                Conversation.ecosystem_id == self.ecosystem_id,
            )
            .order_by(SocialRoomEvent.created_at)
            .with_for_update(skip_locked=True, of=SocialRoomEvent)
            .limit(max_events)
            .all()
        )

        for event in pending_events:
            try:
                event.status = "processing"
                self.db.flush()

                await self._process_single_event(event, results)

                event.status = "completed"
                event.processed_at = datetime.now(timezone.utc)
                results["events_processed"] += 1
                # Commit per-event so a later event's failure doesn't roll
                # back the work this one already did. The prior end-of-loop
                # `self.db.commit()` lumped them all together, which meant
                # one PendingRollbackError mid-batch wiped every other
                # event's status update in the same pass.
                self.db.commit()

            except Exception as e:
                logger.error(f"Error processing event {event.id}: {e}", exc_info=True)
                # Defensive rollback: a flush failure inside
                # `_process_single_event` (commonly: postgres dropped the
                # connection during a long LLM call) leaves the session in
                # needs-rollback state. Without clearing it here, the next
                # event's `event.status = "processing"` flush — or the
                # historical end-of-loop commit — re-trips PendingRollback,
                # and the outer celery task logs THAT instead of the real
                # cause. Same shape as the agent_onboarding_service fix.
                try:
                    self.db.rollback()
                except Exception:
                    pass

                # Re-fetch the event on a clean session so we can record
                # the failure without re-tripping the rolled-back state.
                # Best-effort: if persisting the failure fails too, the
                # event simply stays pending and the next pass retries.
                try:
                    fresh = self.db.query(SocialRoomEvent).get(event.id)
                    if fresh is not None:
                        fresh.status = "failed"
                        fresh.processing_result = {"error": str(e)[:500]}
                        self.db.commit()
                except Exception:
                    try:
                        self.db.rollback()
                    except Exception:
                        pass

                results["errors"].append({"event_id": event.id, "error": str(e)})

        return results

    async def _process_single_event(
        self,
        event: SocialRoomEvent,
        results: Dict[str, Any],
    ) -> None:
        """Process a single social room event."""
        conversation = self.db.query(Conversation).get(event.conversation_id)
        if not conversation:
            return

        # Get room config for max agents per response
        room_config = conversation.social_room_config or {}
        max_agents = room_config.get("max_agents_per_response", 2)

        # Get subscriptions for this room
        subscriptions = self.db.query(SocialRoomSubscription).filter(
            SocialRoomSubscription.conversation_id == event.conversation_id,
            SocialRoomSubscription.is_active == True,
        ).all()

        # Collect engagement decisions
        engagement_decisions = []

        for subscription in subscriptions:
            agent = self.db.query(Agent).get(subscription.agent_id)
            if not agent or not agent.enabled:
                continue

            # Skip if this agent posted the triggering message
            payload = event.payload or {}
            if payload.get("sender_agent_id") == agent.id:
                continue

            decision = await self.engagement_service.should_engage(
                agent, event, subscription
            )

            if decision.engage:
                engagement_decisions.append((agent, subscription, decision))

                # Record the decision
                await self.engagement_service.record_engagement_decision(
                    agent, event, decision
                )

        # Sort by priority and limit to max_agents
        engagement_decisions.sort(
            key=lambda x: (
                0 if x[2].priority == EngagementPriority.CRITICAL else
                1 if x[2].priority == EngagementPriority.HIGH else
                2 if x[2].priority == EngagementPriority.MEDIUM else 3
            )
        )
        engagement_decisions = engagement_decisions[:max_agents]

        # Generate and post responses
        for agent, subscription, decision in engagement_decisions:
            try:
                governed_result = await self._dispatch_governed_social_response(
                    agent, conversation, event, decision
                )
                if governed_result.get("status") == "success":
                    results["responses_generated"] += 1

            except Exception as e:
                logger.error(
                    f"Error generating response for agent {agent.slug}: {e}",
                    exc_info=True
                )

        # Store processing result
        event.processing_result = {
            "subscriptions_checked": len(subscriptions),
            "agents_engaged": len(engagement_decisions),
            "agent_slugs": [d[0].slug for d in engagement_decisions],
        }

    async def create_scheduled_checkin_events(self) -> int:
        """
        Create scheduled check-in events for agents whose check-in time has arrived.

        This should be called periodically (e.g., every minute) to check for
        due check-ins.

        Returns:
            Number of check-in events created
        """
        from croniter import croniter

        now = datetime.now(timezone.utc)
        events_created = 0

        # Get subscriptions with check-in schedules
        subscriptions = (
            self.db.query(SocialRoomSubscription)
            .join(Conversation, Conversation.id == SocialRoomSubscription.conversation_id)
            .filter(
                SocialRoomSubscription.is_active == True,  # noqa: E712
                SocialRoomSubscription.check_in_schedule.isnot(None),
                Conversation.ecosystem_id == self.ecosystem_id,
            )
            .all()
        )

        for sub in subscriptions:
            try:
                cron = croniter(sub.check_in_schedule, now)
                prev_run = cron.get_prev(datetime)

                # Check if due (last check-in was before the previous scheduled time)
                should_checkin = (
                    sub.last_check_in_at is None or
                    sub.last_check_in_at < prev_run
                )

                if should_checkin:
                    # Create check-in event
                    event = SocialRoomEvent(
                        conversation_id=sub.conversation_id,
                        event_type="scheduled.checkin",
                        target_agent_id=sub.agent_id,
                        payload={
                            "subscription_id": sub.id,
                            "check_in_time": now.isoformat(),
                        },
                        status="pending",
                        created_at=now,
                    )
                    self.db.add(event)

                    # Update last check-in time
                    sub.last_check_in_at = now
                    events_created += 1

            except Exception as e:
                logger.error(
                    f"Error processing check-in for subscription {sub.id}: {e}"
                )

        if events_created > 0:
            self.db.flush()
            logger.info(f"Created {events_created} scheduled check-in events")

        return events_created

    # Default ceiling on active subscriptions per room. Prevents organic
    # accretion past the point where the room feels coherent. Rooms can
    # override via social_room_config["max_subscriptions"].
    DEFAULT_MAX_SUBSCRIPTIONS = 50

    class RoomFullError(Exception):
        """Raised when a room is at its max_subscriptions cap."""

    def subscribe_agent(
        self,
        agent: Agent,
        conversation: Conversation,
        event_triggers: Optional[List[str]] = None,
        role: str = "participant",
        check_in_schedule: Optional[str] = None,
    ) -> SocialRoomSubscription:
        """
        Subscribe an agent to a social room.

        Args:
            agent: The agent to subscribe
            conversation: The social room
            event_triggers: List of event types to trigger on
            role: Agent's role in the room
            check_in_schedule: Optional cron schedule for periodic check-ins

        Raises:
            RoomFullError: when the room is at its active-subscriptions cap and
                the caller is not reactivating an existing subscription.

        Returns:
            Created or updated SocialRoomSubscription
        """
        if event_triggers is None:
            event_triggers = ["agent.mentioned"]

        # Check for existing subscription (update path skips the cap check —
        # reactivating an already-subscribed agent shouldn't be blocked).
        existing = self.db.query(SocialRoomSubscription).filter(
            SocialRoomSubscription.conversation_id == conversation.id,
            SocialRoomSubscription.agent_id == agent.id,
        ).first()

        if existing:
            existing.is_active = True
            existing.event_triggers = event_triggers
            existing.role = role
            if check_in_schedule:
                existing.check_in_schedule = check_in_schedule
            return existing

        # New subscription: enforce max_subscriptions cap.
        room_config = conversation.social_room_config or {}
        max_subs = int(room_config.get("max_subscriptions", self.DEFAULT_MAX_SUBSCRIPTIONS))
        if max_subs > 0:
            active_count = self.db.query(SocialRoomSubscription).filter(
                SocialRoomSubscription.conversation_id == conversation.id,
                SocialRoomSubscription.is_active == True,  # noqa: E712
            ).count()
            if active_count >= max_subs:
                raise SocialRoomService.RoomFullError(
                    f"Room is at subscription cap ({active_count}/{max_subs}); "
                    f"an existing subscriber must leave before a new agent can join."
                )

        subscription = SocialRoomSubscription(
            conversation_id=conversation.id,
            agent_id=agent.id,
            is_active=True,
            role=role,
            event_triggers=event_triggers,
            check_in_schedule=check_in_schedule,
        )
        self.db.add(subscription)
        self.db.flush()

        logger.info(
            f"Subscribed agent {agent.slug} to room {conversation.id} "
            f"with triggers: {event_triggers}"
        )

        return subscription

    def unsubscribe_agent(
        self,
        agent: Agent,
        conversation: Conversation,
    ) -> bool:
        """
        Unsubscribe an agent from a social room.

        Args:
            agent: The agent to unsubscribe
            conversation: The social room

        Returns:
            True if unsubscribed, False if not subscribed
        """
        subscription = self.db.query(SocialRoomSubscription).filter(
            SocialRoomSubscription.conversation_id == conversation.id,
            SocialRoomSubscription.agent_id == agent.id,
        ).first()

        if subscription:
            subscription.is_active = False
            logger.info(f"Unsubscribed agent {agent.slug} from room {conversation.id}")
            return True

        return False
