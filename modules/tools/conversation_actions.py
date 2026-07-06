"""
Conversation Action Tools

These tools enable agents to autonomously start and participate in conversations
with other agents. Critical for agent-to-agent collaboration and self-check-in workflows.

Use Cases:
- Agent initiates collaboration with specialist agents
- Agent follows up on existing conversations
- Agent creates multi-agent discussions
- Agent coordinates with peers for complex tasks

Created: 2025-11-02
"""

import logging
import json
import uuid
from typing import List, Optional, Annotated
from datetime import datetime, timezone
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

logger = logging.getLogger(__name__)


@tool
def start_conversation(
    target_agent_ids: List[int],
    initial_message: str,
    conversation_type: str = "agent-agent",
    title: Optional[str] = None,
    state: Annotated[dict, InjectedState] = None
) -> str:
    """
    Start a new conversation with one or more agents.
    
    Use this when you want to:
    - Ask another agent for help or collaboration
    - Start a multi-agent discussion
    - Request information from a specialist agent
    - Coordinate with peers on a task
    
    Args:
        target_agent_ids: List of agent IDs to include (e.g., [2, 3, 5])
        initial_message: Your opening message to the agents
        conversation_type: "agent-agent" (1-on-1) or "supervised-group" (multi-agent with orchestrator)
        title: Optional conversation title (auto-generated if not provided)
        state: Injected graph state (provides agent_id, ecosystem_id)
    
    Returns:
        JSON string with conversation_id, participants, and status
    
    Examples:
        # 1-on-1 with specialist
        start_conversation(
            target_agent_ids=[5],
            initial_message="I need help analyzing user feedback data. Can you assist?",
            conversation_type="agent-agent"
        )
        
        # Multi-agent collaboration
        start_conversation(
            target_agent_ids=[3, 7, 9],
            initial_message="Let's coordinate on the Q4 report. Each of you brings unique expertise.",
            conversation_type="supervised-group",
            title="Q4 Report Collaboration"
        )
    """
    try:
        from modules.database import SessionLocal
        from modules.models import Conversation, ConversationParticipant, Message, Agent
        
        # Extract agent context from injected state (LangGraph provides this automatically)
        calling_agent_id = state.get('agent_id') if state else None
        ecosystem_id = state.get('ecosystem_id') if state else None
        
        logger.info(
            f"[START_CONVERSATION] Called by agent_id={calling_agent_id}, "
            f"targets={target_agent_ids}, type={conversation_type}"
        )
        
        if not calling_agent_id or not ecosystem_id:
            error_msg = "Agent context not available. This tool requires agent execution context."
            logger.error(f"[START_CONVERSATION] {error_msg}")
            return json.dumps({
                "status": "error",
                "error": error_msg,
                "hint": "This tool must be called from within an agent's LangGraph execution"
            })
        
        # Validate inputs
        if not target_agent_ids or len(target_agent_ids) == 0:
            return json.dumps({
                "status": "error",
                "error": "target_agent_ids cannot be empty. Provide at least one agent ID."
            })
        
        if not initial_message or len(initial_message.strip()) == 0:
            return json.dumps({
                "status": "error",
                "error": "initial_message cannot be empty. Provide a message to start the conversation."
            })
        
        if conversation_type not in ["agent-agent", "supervised-group"]:
            return json.dumps({
                "status": "error",
                "error": f"Invalid conversation_type: {conversation_type}. Must be 'agent-agent' or 'supervised-group'."
            })
        
        db = SessionLocal()
        try:
            # 1. Validate calling agent exists
            calling_agent = db.query(Agent).filter(
                Agent.id == calling_agent_id,
                Agent.enabled == True
            ).first()
            
            if not calling_agent:
                return json.dumps({
                    "status": "error",
                    "error": f"Calling agent (ID: {calling_agent_id}) not found or disabled"
                })
            
            logger.info(
                f"[START_CONVERSATION] Calling agent: {calling_agent.name} "
                f"(ID: {calling_agent_id}, ecosystem: {ecosystem_id})"
            )
            
            # 2. Validate target agents exist in same ecosystem
            target_agents = db.query(Agent).filter(
                Agent.id.in_(target_agent_ids),
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True
            ).all()
            
            if len(target_agents) == 0:
                return json.dumps({
                    "status": "error",
                    "error": "No valid target agents found. Check agent IDs and ensure they're in your ecosystem."
                })
            
            if len(target_agents) != len(target_agent_ids):
                found_ids = [a.id for a in target_agents]
                missing_ids = [aid for aid in target_agent_ids if aid not in found_ids]
                logger.warning(
                    f"[START_CONVERSATION] Some target agents not found or disabled: {missing_ids}"
                )
                # Continue with found agents rather than failing
            
            target_names = [a.name for a in target_agents]
            logger.info(
                f"[START_CONVERSATION] Target agents: {', '.join(target_names)} "
                f"(IDs: {[a.id for a in target_agents]})"
            )
            
            # 3. Build participants list
            participants = [{
                "id": calling_agent_id,
                "type": "agent",
                "role": "initiator"
            }]
            
            for agent in target_agents:
                if agent.id != calling_agent_id:  # Don't duplicate if agent included themselves
                    participants.append({
                        "id": agent.id,
                        "type": "agent",
                        "role": "participant"
                    })
            
            # 4. Generate conversation title if not provided
            if not title:
                if len(target_agents) == 1:
                    title = f"{calling_agent.name} → {target_agents[0].name}"
                else:
                    title = f"{calling_agent.name} → {len(target_agents)} agents"
            
            # 5. Create Conversation record (following LaborForge patterns)
            from modules.cascading_config import (
                resolve_default_conversation_access_level,
            )
            conversation = Conversation(
                ecosystem_id=ecosystem_id,
                # Ecosystem opt-in: transparent tenants make agent-initiated
                # collaboration chats public; defaults to 'private' otherwise.
                access_level=resolve_default_conversation_access_level(
                    db, ecosystem_id
                ),
                title=title,
                conversation_type=conversation_type,
                agent_id=calling_agent_id,  # Primary agent (for compatibility)
                participants=participants,
                conversation_rules={
                    "initiated_by_agent": True,
                    "autonomous_collaboration": True,
                    "initiator_agent_id": calling_agent_id,
                    "max_iterations": 20,
                    "description": f"Agent-initiated conversation: {calling_agent.name} starting collaboration"
                },
                status="active",
                langgraph_thread_id=str(uuid.uuid4()),  # LangGraph checkpoint integration
                created_by_user_id=None,  # Agent-initiated, no user
                created_at=datetime.now(timezone.utc)
            )
            db.add(conversation)
            db.flush()  # Get conversation ID
            
            logger.info(
                f"[START_CONVERSATION] Created conversation {conversation.id} "
                f"(thread_id: {conversation.langgraph_thread_id})"
            )
            
            # 6. Create ConversationParticipant records (following existing pattern)
            for idx, participant in enumerate(participants):
                conv_participant = ConversationParticipant(
                    conversation_id=conversation.id,
                    participant_id=participant["id"],
                    participant_type=participant["type"],
                    role=participant["role"],
                    join_order=idx + 1,
                    status="active",
                    joined_at=datetime.now(timezone.utc)
                )
                db.add(conv_participant)
            
            # 7. Create initial message from calling agent. role="user"
            # is deliberate — the initial seed acts as user input that
            # the LangGraph turn responds to. The factory's `role`
            # override accepts this without complaint.
            from modules.conversations.message_builder import MessageBuilder
            message = MessageBuilder.from_agent(
                calling_agent,
                initial_message,
                conversation=conversation,
                role="user",  # graph treats this as input, not an assistant turn
                message_metadata={
                    "autonomous_initiation": True,
                    "initiator_agent_id": calling_agent_id,
                    "target_agent_ids": [a.id for a in target_agents],
                },
                created_at=datetime.now(timezone.utc),
            )
            db.add(message)
            # Counter sync handled by the model trigger — no manual set.

            db.commit()
            
            logger.info(
                f"[START_CONVERSATION] SUCCESS - Agent {calling_agent_id} ({calling_agent.name}) "
                f"started conversation {conversation.id} with {len(target_agents)} agent(s): "
                f"{', '.join(target_names)}"
            )
            
            # Build response
            result = {
                "status": "success",
                "conversation_id": conversation.id,
                "conversation_title": title,
                "conversation_type": conversation_type,
                "participants": [
                    {
                        "id": p["id"],
                        "role": p["role"],
                        "name": calling_agent.name if p["id"] == calling_agent_id 
                               else next((a.name for a in target_agents if a.id == p["id"]), "Unknown")
                    }
                    for p in participants
                ],
                "initial_message_id": message.id,
                "langgraph_thread_id": conversation.langgraph_thread_id,
                "message": f"Started {conversation_type} conversation with {len(target_agents)} agent(s): {', '.join(target_names)}"
            }
            
            return json.dumps(result, indent=2)
        
        finally:
            db.close()
    
    except Exception as e:
        logger.error(
            f"[START_CONVERSATION] Error starting conversation: {e}",
            exc_info=True
        )
        return json.dumps({
            "status": "error",
            "error": str(e),
            "error_type": type(e).__name__
        })


@tool
def continue_conversation(
    conversation_id: int,
    message: str,
    state: Annotated[dict, InjectedState] = None
) -> str:
    """
    Add a message to an existing conversation.
    
    Use this to:
    - Follow up on a previous conversation
    - Respond to another agent
    - Share updates or findings
    - Continue collaboration
    
    Args:
        conversation_id: ID of the conversation to add message to
        message: Your message content
        state: Injected graph state (provides agent_id, ecosystem_id)
    
    Returns:
        JSON string with message_id, conversation details, and status
    
    Examples:
        # Follow up on previous conversation
        continue_conversation(
            conversation_id=42,
            message="I've completed the analysis you requested. Here are the findings..."
        )
        
        # Share updates
        continue_conversation(
            conversation_id=15,
            message="Update: The issue has been resolved. All systems operational."
        )
    """
    try:
        from modules.database import SessionLocal
        from modules.models import Conversation, Message, ConversationParticipant, Agent
        
        # Extract agent context from injected state (LangGraph provides this automatically)
        agent_id = state.get('agent_id') if state else None
        ecosystem_id = state.get('ecosystem_id') if state else None
        
        logger.info(
            f"[CONTINUE_CONVERSATION] Called by agent_id={agent_id}, "
            f"conversation_id={conversation_id}"
        )
        
        if not agent_id or not ecosystem_id:
            error_msg = "Agent context not available. This tool requires agent execution context."
            logger.error(f"[CONTINUE_CONVERSATION] {error_msg}")
            return json.dumps({
                "status": "error",
                "error": error_msg,
                "hint": "This tool must be called from within an agent's LangGraph execution"
            })
        
        # Validate inputs
        if not message or len(message.strip()) == 0:
            return json.dumps({
                "status": "error",
                "error": "message cannot be empty. Provide content for your message."
            })
        
        db = SessionLocal()
        try:
            # 1. Get conversation
            conversation = db.query(Conversation).filter(
                Conversation.id == conversation_id,
                Conversation.ecosystem_id == ecosystem_id
            ).first()
            
            if not conversation:
                logger.warning(
                    f"[CONTINUE_CONVERSATION] Conversation {conversation_id} not found "
                    f"in ecosystem {ecosystem_id}"
                )
                return json.dumps({
                    "status": "error",
                    "error": f"Conversation {conversation_id} not found or not in your ecosystem"
                })
            
            # 2. Verify agent is participant
            is_participant = db.query(ConversationParticipant).filter(
                ConversationParticipant.conversation_id == conversation_id,
                ConversationParticipant.participant_id == agent_id,
                ConversationParticipant.participant_type == "agent",
                ConversationParticipant.status == "active"
            ).first()
            
            if not is_participant:
                logger.warning(
                    f"[CONTINUE_CONVERSATION] Agent {agent_id} not a participant "
                    f"in conversation {conversation_id}"
                )
                return json.dumps({
                    "status": "error",
                    "error": "You are not a participant in this conversation",
                    "hint": "Use start_conversation to create a new conversation, or check the conversation ID"
                })
            
            # 3. Get agent info for logging
            agent = db.query(Agent).get(agent_id)
            agent_name = agent.name if agent else f"Agent {agent_id}"
            
            logger.info(
                f"[CONTINUE_CONVERSATION] Agent {agent_name} (ID: {agent_id}) "
                f"adding message to conversation '{conversation.title}' (ID: {conversation_id})"
            )
            
            # 4. Check if conversation is still active
            if conversation.status != "active":
                logger.warning(
                    f"[CONTINUE_CONVERSATION] Conversation {conversation_id} "
                    f"has status '{conversation.status}'"
                )
                return json.dumps({
                    "status": "warning",
                    "conversation_id": conversation_id,
                    "conversation_status": conversation.status,
                    "message": f"Conversation status is '{conversation.status}' (not active). Message may not be processed.",
                    "action": "Message added but conversation may be inactive"
                })
            
            # 5. Create message. role="user" — follow-up acts as input
            # to the LangGraph turn (same pattern as start_conversation).
            from modules.conversations.message_builder import MessageBuilder
            new_message = MessageBuilder.from_agent(
                agent,
                message,
                conversation=conversation,
                role="user",
                message_metadata={
                    "autonomous_followup": True,
                    "agent_id": agent_id,
                    "agent_name": agent_name,
                },
                created_at=datetime.now(timezone.utc),
            )
            db.add(new_message)

            # 6. Counter sync handled by the model trigger.
            conversation.updated_at = datetime.now(timezone.utc)

            db.commit()
            
            logger.info(
                f"[CONTINUE_CONVERSATION] SUCCESS - Agent {agent_id} ({agent_name}) "
                f"added message {new_message.id} to conversation {conversation_id}. "
                f"Total messages: {conversation.message_count}"
            )
            
            # 7. Get participant count for response
            participant_count = db.query(ConversationParticipant).filter(
                ConversationParticipant.conversation_id == conversation_id,
                ConversationParticipant.status == "active"
            ).count()
            
            # Build response
            result = {
                "status": "success",
                "message_id": new_message.id,
                "conversation_id": conversation.id,
                "conversation_title": conversation.title,
                "conversation_type": conversation.conversation_type,
                "message_count": conversation.message_count,
                "participant_count": participant_count,
                "message": f"Message added to conversation '{conversation.title}' (total: {conversation.message_count} messages)"
            }
            
            return json.dumps(result, indent=2)
        
        finally:
            db.close()
    
    except Exception as e:
        logger.error(
            f"[CONTINUE_CONVERSATION] Error adding message to conversation: {e}",
            exc_info=True
        )
        return json.dumps({
            "status": "error",
            "error": str(e),
            "error_type": type(e).__name__
        })


# Tool list for easy registration
CONVERSATION_ACTION_TOOLS = [
    start_conversation,
    continue_conversation
]


__all__ = [
    "start_conversation",
    "continue_conversation",
    "CONVERSATION_ACTION_TOOLS"
]

