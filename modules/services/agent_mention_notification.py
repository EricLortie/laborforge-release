"""
Agent Mention Notification Service

Handles notifying agents when they're mentioned in conversations.
Provides mechanisms for mentioned agents to respond.
"""

import logging
import os
import asyncio
from typing import List, Dict, Optional
from sqlalchemy.orm import Session
from datetime import datetime, timezone

from modules.models import Agent, Conversation, Message, User

logger = logging.getLogger(__name__)


class AgentMentionNotificationService:
    """Service for notifying and handling mentioned agents in conversations."""

    @classmethod
    def _already_has_mention_reply(
        cls,
        conversation_id: int,
        source_user_message_id: int,
        agent_id: int,
        db: Session
    ) -> bool:
        """
        Best-effort idempotency check: do not create duplicate mention replies.

        We intentionally avoid schema changes; we key off message_metadata + sender_id.
        """
        try:
            recent = (
                db.query(Message)
                .filter(
                    Message.conversation_id == conversation_id,
                    Message.role == "assistant",
                    Message.sender_type == "agent",
                    Message.sender_id == agent_id,
                )
                .order_by(Message.created_at.desc())
                .limit(50)
                .all()
            )
            for m in recent:
                md = m.message_metadata or {}
                if md.get("auto_response") and md.get("response_reason") == "mention" and md.get("response_to_message_id") == source_user_message_id:
                    return True
            return False
        except Exception:
            # If we can't verify, be conservative and allow (but still avoid crashing the request)
            return False
    
    @classmethod
    async def notify_mentioned_agents(
        cls,
        mentions: List[Dict],
        conversation: Conversation,
        message: Message,
        db: Session
    ) -> Dict[str, List]:
        """
        Notify agents that they've been mentioned in a conversation.
        
        For MVP: Simply logs mentions and makes agents aware they're in conversation.
        Future: Can trigger active notifications, tasks, or agent responses.
        
        Args:
            mentions: List of parsed mention dicts
            conversation: Conversation where mention occurred
            message: Message containing the mentions
            db: Database session
            
        Returns:
            {
                "notified": [list of notified agent IDs],
                "failed": [list of failed notification attempts]
            }
        """
        notified = []
        failed = []

        # Resolve the author user so auto-replies are attributed to an existing user turn
        # (but we will not persist a new user message; see persist_user_message=False).
        author_user = None
        try:
            if message.sender_type == "user" and message.sender_id:
                author_user = db.query(User).filter(User.id == message.sender_id).first()
        except Exception:
            author_user = None
        
        for mention in mentions:
            agent_id = mention["agent_id"]
            agent_slug = mention["agent_slug"]

            try:
                # Log mention for agent awareness
                logger.info(
                    f"Agent @{agent_slug} (ID: {agent_id}) mentioned in conversation {conversation.id} "
                    f"by message {message.id}"
                )

                # Check if agent is now in participants
                is_participant = any(
                    p.get("id") == agent_id and p.get("type") == "agent"
                    for p in (conversation.participants or [])
                )

                if is_participant:
                    logger.info(
                        f"Agent {agent_id} is now a participant in conversation {conversation.id} "
                        f"(role: tagged, can respond)"
                    )
                    notified.append(agent_id)

                    # Auto-reply: mentioned agents should be able to respond and be visible in the same conversation.
                    # Availability pre-check: skip the auto-reply dispatch entirely
                    # for unavailable agents (consent pending/declined/etc., disabled,
                    # archived). The consent gate would refuse the execute_turn anyway,
                    # but pre-checking here saves the async-task overhead + log noise.
                    # Surface as a `failed` entry with reason so callers can show the
                    # user "Agent X is currently in onboarding" instead of silently
                    # dropping the mention.
                    target_agent_obj = db.query(Agent).filter(Agent.id == agent_id).first()
                    if target_agent_obj is not None:
                        from modules.agents.availability import is_agent_available
                        target_available, target_reason = is_agent_available(
                            target_agent_obj, conversation=conversation, db=db,
                        )
                        if not target_available:
                            logger.info(
                                "Mention auto-reply suppressed: agent %s (%s) unavailable (%s)",
                                agent_slug, agent_id, target_reason,
                            )
                            failed.append({
                                "agent_id": agent_id,
                                "agent_slug": agent_slug,
                                "reason": "agent_unavailable",
                                "availability_reason": target_reason,
                            })
                            continue
                    if message.id and not cls._already_has_mention_reply(conversation.id, message.id, agent_id, db):
                        if not author_user:
                            logger.warning(
                                "Skipping mention auto-reply: could not resolve author user (message_id=%s, conversation_id=%s)",
                                message.id,
                                conversation.id,
                            )
                        else:
                            try:
                                from modules.conversations.graph_executor import ConversationGraphExecutor

                                # Synthetic prompt: ensure the intended agent is the FIRST mention so mention routing selects them.
                                # This synthetic message is NOT persisted; it only drives the LLM turn.
                                prompt = (
                                    f"@{agent_slug} You were mentioned in this conversation. "
                                    f"Reply to the latest message in your voice.\n\n"
                                    f"Latest message:\n{message.content}"
                                )

                                async def run_reply():
                                    from modules.database import SessionLocal
                                    sess = SessionLocal()
                                    try:
                                        conv = sess.query(Conversation).filter(Conversation.id == conversation.id).first()
                                        if not conv:
                                            return
                                        exec_ = ConversationGraphExecutor(sess)
                                        async for _chunk in exec_.execute_turn(
                                            conversation=conv,
                                            user_message=prompt,
                                            user=author_user,
                                            metadata={
                                                "mention_auto_reply": True,
                                                "mentioned_agent_id": agent_id,
                                                "source_user_message_id": message.id,
                                            },
                                            persist_user_message=False,
                                            source_user_message_id=message.id,
                                        ):
                                            pass
                                    finally:
                                        sess.close()

                                if os.getenv("TEST_MODE") == "true":
                                    await run_reply()
                                else:
                                    asyncio.create_task(run_reply())
                            except Exception as e:
                                logger.warning("Failed to trigger mention auto-reply (non-fatal): %s", str(e))
                else:
                    logger.warning(
                        f"Agent {agent_id} was mentioned but not added to participants "
                        f"(conversation {conversation.id})"
                    )
                    failed.append(agent_id)
                    
            except Exception as e:
                logger.error(f"Failed to notify agent {agent_id}: {e}", exc_info=True)
                failed.append(agent_id)
        
        return {
            "notified": notified,
            "failed": failed
        }
    
    @classmethod
    def can_agent_respond_to_mention(
        cls,
        agent_id: int,
        conversation: Conversation
    ) -> bool:
        """
        Check if an agent can respond in a conversation they were mentioned in.
        
        Args:
            agent_id: Agent ID to check
            conversation: Conversation to check
            
        Returns:
            True if agent can respond, False otherwise
        """
        # Check if agent is in participants list
        if not conversation.participants:
            return False
        
        is_participant = any(
            p.get("id") == agent_id and p.get("type") == "agent"
            for p in conversation.participants
        )
        
        return is_participant
    
    @classmethod
    async def generate_mention_response(
        cls,
        agent_id: int,
        conversation_id: int,
        db: Session
    ) -> Optional[Message]:
        """
        Generate a response from a mentioned agent.
        
        This allows mentioned agents to respond to conversations they've been tagged in.
        Uses the existing conversation graph executor to generate responses.
        
        Args:
            agent_id: ID of mentioned agent who should respond
            conversation_id: Conversation to respond in
            db: Database session
            
        Returns:
            Generated message, or None if agent cannot respond
        """
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.models import Conversation, Agent
        
        # Get conversation and agent
        conversation = db.query(Conversation).filter_by(id=conversation_id).first()
        if not conversation:
            logger.error(f"Conversation {conversation_id} not found")
            return None
        
        agent = db.query(Agent).filter_by(id=agent_id).first()
        if not agent:
            logger.error(f"Agent {agent_id} not found")
            return None
        
        # Check if agent can respond
        if not cls.can_agent_respond_to_mention(agent_id, conversation):
            logger.warning(
                f"Agent {agent_id} cannot respond to conversation {conversation_id} "
                f"(not in participants)"
            )
            return None
        
        # For user-agent conversations with mentioned agents:
        # Mentioned agents can analyze the conversation and provide input
        # but the primary agent remains the responder
        
        # Get recent conversation context
        recent_messages = db.query(Message).filter(
            Message.conversation_id == conversation_id
        ).order_by(Message.created_at.desc()).limit(5).all()
        
        recent_messages.reverse()  # Chronological order
        
        context = "\n".join([
            f"{msg.sender}: {msg.content[:200]}"
            for msg in recent_messages
        ])
        
        logger.info(
            f"Agent {agent_id} (@{agent.slug}) can analyze conversation {conversation_id}. "
            f"Context: {len(recent_messages)} recent messages"
        )
        
        # For MVP: Log that agent is aware of mention
        # Future: Generate actual response using graph executor
        # For now, mentioned agents are passive participants until explicitly invoked
        
        return None
    
    @classmethod
    def get_agent_mentions_in_conversation(
        cls,
        conversation_id: int,
        agent_id: Optional[int] = None,
        db: Session = None
    ) -> List[Dict]:
        """
        Get all mentions of agents in a conversation.
        
        Args:
            conversation_id: Conversation to check
            agent_id: Optional agent ID to filter mentions for specific agent
            db: Database session
            
        Returns:
            List of mention occurrences with message context
        """
        messages_with_mentions = db.query(Message).filter(
            Message.conversation_id == conversation_id,
            Message.mentioned_agents != None,
            Message.mentioned_agents != []
        ).order_by(Message.created_at).all()
        
        mention_occurrences = []
        
        for message in messages_with_mentions:
            for mention in (message.mentioned_agents or []):
                # Filter by agent_id if specified
                if agent_id and mention.get("agent_id") != agent_id:
                    continue
                
                mention_occurrences.append({
                    "message_id": message.id,
                    "message_content": message.content,
                    "message_created_at": message.created_at,
                    "sender": message.sender,
                    "agent_id": mention.get("agent_id"),
                    "agent_slug": mention.get("agent_slug"),
                    "agent_name": mention.get("agent_name"),
                    "mention_position": (mention.get("position_start"), mention.get("position_end"))
                })
        
        return mention_occurrences

