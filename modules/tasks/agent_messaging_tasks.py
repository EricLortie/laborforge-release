"""
Agent Messaging Tasks

Celery tasks for processing agent-to-agent messages.
When an agent sends a message to another agent, we queue a task
to have the target agent process and respond to it.
"""

import logging
from typing import Optional

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    name="tasks.agent_messaging.process_incoming_message",
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    # Routing handled by task_routes in celery_app.py -> low_priority queue
)
def process_incoming_agent_message(
    self,
    conversation_id: int,
    message_id: int,
    target_agent_id: int,
    source_agent_id: int,
    ecosystem_id: int,
):
    """
    Process an incoming message from another agent.

    This task is triggered when send_message_to_agent creates a new message.
    It runs the target agent's LangGraph to generate a response.

    Args:
        conversation_id: The conversation where the message was sent
        message_id: The incoming message ID
        target_agent_id: The agent who should respond
        source_agent_id: The agent who sent the message
        ecosystem_id: The ecosystem context
    """
    import asyncio
    from modules.database import SessionLocal
    from modules.models import Agent, Conversation, Message
    from modules.conversations.graph_executor import ConversationGraphExecutor
    from modules.providers.llm_priority import LLMPriority

    db = SessionLocal()
    try:
        # Load target agent
        target_agent = db.query(Agent).filter(
            Agent.id == target_agent_id,
            Agent.enabled == True
        ).first()

        if not target_agent:
            logger.warning(f"[AgentMsg] Target agent {target_agent_id} not found or disabled")
            return {"status": "skipped", "reason": "agent_not_found"}

        # Load the conversation
        conversation = db.query(Conversation).filter(
            Conversation.id == conversation_id
        ).first()

        if not conversation:
            logger.warning(f"[AgentMsg] Conversation {conversation_id} not found")
            return {"status": "skipped", "reason": "conversation_not_found"}

        # Load the incoming message
        incoming_message = db.query(Message).filter(
            Message.id == message_id
        ).first()

        if not incoming_message:
            logger.warning(f"[AgentMsg] Message {message_id} not found")
            return {"status": "skipped", "reason": "message_not_found"}

        # Get source agent info for context
        source_agent = db.query(Agent).filter(Agent.id == source_agent_id).first()
        source_name = source_agent.name if source_agent else f"Agent {source_agent_id}"

        logger.info(
            f"[AgentMsg] Processing message from {source_name} to {target_agent.name} "
            f"(conv={conversation_id}, msg={message_id})"
        )

        # Build executor
        executor = ConversationGraphExecutor(db=db)

        # Run the target agent to generate a response
        # Use execute_turn like invoke_agent does - this is the standard path for agent responses
        try:
            async def run_turn():
                """Run the conversation turn and collect the response."""
                response_chunks = []
                async for chunk in executor.execute_turn(
                    conversation=conversation,
                    user_message=incoming_message.content,  # Message to respond to
                    user=None,  # Agent-only conversation (no user)
                    priority=LLMPriority.LOW,  # Agent-to-agent is lower priority
                    persist_user_message=False,  # Message already saved
                    source_user_message_id=incoming_message.id,  # Reference the existing message
                    metadata={
                        "trigger": "agent_message",
                        "source_agent_id": source_agent_id,
                        "source_agent_name": source_name,
                    }
                ):
                    if chunk.get("type") == "token":
                        response_chunks.append(chunk.get("content", ""))
                return "".join(response_chunks)

            response_text = asyncio.run(run_turn())

            logger.info(
                f"[AgentMsg] {target_agent.name} responded to {source_name} "
                f"(conv={conversation_id})"
            )

            return {
                "status": "success",
                "conversation_id": conversation_id,
                "target_agent": target_agent.name,
                "source_agent": source_name,
                "response_length": len(response_text),
            }

        except Exception as exec_error:
            logger.exception(f"[AgentMsg] Execution error: {exec_error}")
            # Don't retry execution errors - they're usually model/prompt issues
            return {
                "status": "error",
                "error": str(exec_error),
                "conversation_id": conversation_id,
            }

    except Exception as e:
        logger.exception(f"[AgentMsg] Task error: {e}")
        # Retry on infrastructure errors
        raise self.retry(exc=e)

    finally:
        db.close()


@shared_task(name="tasks.agent_messaging.check_unread_messages")
def check_unread_agent_messages(agent_id: int, ecosystem_id: int):
    """
    Check for unread messages for a specific agent.

    This can be called during autonomy cycles or on-demand.
    Returns a summary of unread conversations.

    Args:
        agent_id: The agent to check messages for
        ecosystem_id: The ecosystem context
    """
    from modules.database import SessionLocal
    from modules.database_rls import rls_ecosystem_context
    from modules.models import Agent, Conversation, Message
    from sqlalchemy import func, and_

    db = SessionLocal()
    try:
        with rls_ecosystem_context(ecosystem_id):
            agent = db.query(Agent).filter(
                Agent.id == agent_id,
                Agent.ecosystem_id == ecosystem_id,
            ).first()
            if not agent:
                return {"status": "error", "error": "Agent not found"}

            # Find agent-to-agent conversations where this agent is the target
            # and there are unread messages (messages after the last response)
            conversations_with_unread = db.query(
                Conversation.id,
                Conversation.title,
                func.count(Message.id).label("unread_count")
            ).join(
                Message, Message.conversation_id == Conversation.id
            ).filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.conversation_type == "agent-agent",
                Conversation.agent_id == agent_id,
                Conversation.status == "active",
                Message.role == "user",  # Messages from the other agent
                Message.sender == "agent",
            ).group_by(
                Conversation.id,
                Conversation.title
            ).all()

            unread_summary = [
                {
                    "conversation_id": conv_id,
                    "title": title,
                    "unread_count": count,
                }
                for conv_id, title, count in conversations_with_unread
            ]

            return {
                "status": "success",
                "agent_id": agent_id,
                "agent_name": agent.name,
                "unread_conversations": unread_summary,
                "total_unread": sum(c["unread_count"] for c in unread_summary),
            }

    except Exception as e:
        logger.exception(f"[AgentMsg] Error checking unread messages: {e}")
        return {"status": "error", "error": str(e)}

    finally:
        db.close()
