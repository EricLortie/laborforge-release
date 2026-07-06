"""
Agent Outreach Task Executor

Handles individual agent outreach tasks spawned by the agent-outreach-pipeline workflow.

This executor:
- Finds existing agent-agent conversations or creates new ones
- Sends personalized outreach messages
- Logs results for admin agent memory

Created: 2025-11-09
"""

import logging
from typing import Dict, Any
from sqlalchemy.orm import Session
import uuid
from modules.models import Agent, Conversation, Message, ConversationParticipant
from modules.utils.slug_generator import generate_conversation_slug
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


async def execute_agent_outreach(task_data: Dict[str, Any], db: Session) -> Dict[str, Any]:
    """
    Execute an individual agent outreach task.
    
    This function is called by the task scheduler for each spawned outreach task.
    It handles conversation lookup/creation and message sending.
    
    Args:
        task_data: Task input data containing:
            - parent_agent_id: Admin agent ID (sender)
            - target_id: Target agent ID (recipient)
            - target_slug: Target agent slug
            - target_name: Target agent name
            - ecosystem_id: Ecosystem ID
            - outreach_type: Type of outreach (default: "platform_sync")
        db: Database session
    
    Returns:
        Execution result with success status and details
    """
    try:
        # Extract task data
        admin_agent_id = task_data.get("parent_agent_id")
        target_agent_id = task_data.get("target_id")
        target_agent_slug = task_data.get("target_slug")
        target_agent_name = task_data.get("target_name")
        ecosystem_id = task_data.get("ecosystem_id")
        outreach_type = task_data.get("outreach_type", "platform_sync")
        
        if not all([admin_agent_id, target_agent_id, target_agent_name, ecosystem_id]):
            raise ValueError("Missing required task data fields")
        
        # Activity control gate: outreach is autonomous agent-to-agent behavior.
        try:
            from modules.activity_control.gates import check_activity_allowed
            decision = check_activity_allowed(
                db,
                ecosystem_id=int(ecosystem_id),
                category="agent_to_agent",
                agent_id=int(admin_agent_id),
                conversation_id=None,
            )
            if not decision.allowed:
                logger.info(
                    "Skipping outreach (activity paused): ecosystem_id=%s scope=%s reason=%s",
                    ecosystem_id,
                    decision.scope,
                    decision.reason,
                )
                return {
                    "success": False,
                    "skipped": True,
                    "reason": "activity_blocked",
                    "blocked_scope": decision.scope,
                    "blocked_detail": decision.reason,
                }
        except Exception:
            pass

        logger.info(f"Executing outreach: Admin → {target_agent_name} ({target_agent_slug})")

        # Check quota before executing outreach
        from modules.resource_management.quota_manager import QuotaManager
        from modules.resource_management.action_costs import get_action_cost_service, ActionType

        cost_service = get_action_cost_service()
        action_cost = cost_service.get_action_cost(
            int(ecosystem_id), ActionType.AGENT_TO_AGENT.value, db=db
        )

        quota_manager = QuotaManager(db)
        quota_check = quota_manager.check_action_allowed_sync(
            agent_id=admin_agent_id,
            action_type=ActionType.AGENT_TO_AGENT.value,
            context={
                "target_agent_id": target_agent_id,
                "ecosystem_id": ecosystem_id,
                "outreach_type": outreach_type,
            },
            estimated_cost=action_cost.cost,
        )

        if not quota_check.allowed:
            logger.info(
                f"Skipping outreach (quota exceeded): agent_id={admin_agent_id}, reason={quota_check.reason}",
                extra={
                    "agent_id": admin_agent_id,
                    "remaining_quota": quota_check.remaining_quota,
                    "category": "quota",
                }
            )
            return {
                "success": False,
                "skipped": True,
                "reason": "quota_exceeded",
                "quota_reason": quota_check.reason,
                "retry_after": quota_check.retry_after,
            }

        # Step 1: Find existing conversation
        conversation = find_or_create_agent_conversation(
            db=db,
            agent1_id=admin_agent_id,
            agent2_id=target_agent_id,
            ecosystem_id=ecosystem_id,
            target_agent_name=target_agent_name
        )
        
        is_new_conversation = conversation.message_count == 0
        
        # Step 2: Generate outreach message
        message_content = generate_outreach_message(
            target_agent_name=target_agent_name,
            target_agent_slug=target_agent_slug,
            is_new_conversation=is_new_conversation,
            outreach_type=outreach_type
        )
        
        # Step 3: Create message
        outreach_message = Message(
            conversation_id=conversation.id,
            sender="agent",
            sender_id=admin_agent_id,
            sender_type="agent",
            content=message_content,
            role="user",
            content_type="text",
            message_metadata={
                "automated_outreach": True,
                "outreach_type": outreach_type,
                "spawned_by_workflow": True
            }
        )
        db.add(outreach_message)

        # message_count is maintained by the after_insert listener on commit;
        # only updated_at (not listener-owned) is touched here.
        conversation.updated_at = datetime.now(timezone.utc)

        db.commit()
        db.refresh(outreach_message)

        # Deduct action points after successful outreach
        deduction_result = quota_manager.deduct_action_points(
            agent_id=admin_agent_id,
            action_type=ActionType.AGENT_TO_AGENT.value,
            cost=action_cost.cost,
            action_details={
                "target_agent_id": target_agent_id,
                "conversation_id": conversation.id,
                "message_id": outreach_message.id,
                "outreach_type": outreach_type,
            },
        )

        logger.info(
            "[OK] Outreach sent to %s in conversation %s (new: %s)",
            target_agent_name,
            conversation.id,
            is_new_conversation,
            extra={
                "points_deducted": deduction_result.get("points_deducted", 0),
                "remaining_quota": deduction_result.get("remaining_quota"),
            }
        )

        return {
            "success": True,
            "conversation_id": conversation.id,
            "message_id": outreach_message.id,
            "is_new_conversation": is_new_conversation,
            "target_agent": {
                "id": target_agent_id,
                "slug": target_agent_slug,
                "name": target_agent_name
            },
            "message": f"Outreach sent to {target_agent_name}",
            "points_deducted": deduction_result.get("points_deducted", 0),
        }
        
    except Exception as e:
        logger.error(
            "Failed outreach to %s: %s",
            task_data.get("target_name", "unknown"),
            e,
            exc_info=True,
        )
        return {
            "success": False,
            "target_agent": {
                "name": task_data.get("target_name", "unknown"),
                "slug": task_data.get("target_slug"),
                "id": task_data.get("target_id")
            },
            "error": str(e)
        }


def find_or_create_agent_conversation(
    db: Session,
    agent1_id: int,
    agent2_id: int,
    ecosystem_id: int,
    target_agent_name: str
) -> Conversation:
    """
    Find existing agent-agent conversation or create new one.
    
    Searches for conversation where both agents are participants.
    Creates new conversation if none exists.
    
    Args:
        db: Database session
        agent1_id: First agent ID (usually admin)
        agent2_id: Second agent ID (target)
        ecosystem_id: Ecosystem ID
        target_agent_name: Target agent name (for conversation title)
    
    Returns:
        Conversation object (existing or newly created)
    """
    # Search for existing conversation
    # Look for agent-agent conversations where both agents are participants
    conversations = db.query(Conversation).filter(
        Conversation.conversation_type == "agent-agent",
        Conversation.ecosystem_id == ecosystem_id,
        Conversation.status == "active"
    ).all()
    
    for conv in conversations:
        if conv.participants:
            participant_ids = {p.get("id") for p in conv.participants if p.get("type") == "agent"}
            if agent1_id in participant_ids and agent2_id in participant_ids:
                # Repair missing LangGraph thread id (older data)
                if not getattr(conv, "langgraph_thread_id", None):
                    conv.langgraph_thread_id = str(uuid.uuid4())

                # Ensure ConversationParticipant rows exist (canonical participant table)
                existing_rows = db.query(ConversationParticipant).filter(
                    ConversationParticipant.conversation_id == conv.id
                ).all()
                if not existing_rows:
                    for idx, p in enumerate(conv.participants):
                        db.add(ConversationParticipant(
                            conversation_id=conv.id,
                            participant_id=p.get("id"),
                            participant_type=p.get("type"),
                            role=p.get("role") or "participant",
                            join_order=idx + 1,
                            status="active",
                            joined_at=datetime.now(timezone.utc)
                        ))
                logger.info(f"Found existing conversation {conv.id} between agents {agent1_id} and {agent2_id}")
                return conv
    
    # No existing conversation found - create new one
    logger.info(f"Creating new agent-agent conversation: {agent1_id} ↔ {agent2_id}")

    # Get agent objects for names
    admin_agent = db.query(Agent).filter_by(id=agent1_id).first()
    target_agent = db.query(Agent).filter_by(id=agent2_id).first()

    admin_name = admin_agent.name if admin_agent else "Admin"
    target_name = target_agent.name if target_agent else target_agent_name

    # PRE-FLIGHT CHECK: Verify LLM provider is healthy before creating conversation
    # This prevents creating empty conversations when LLM is known to be unavailable
    from modules.models import Ecosystem
    from modules.services.provider_health_service import ProviderHealthService

    eco_for_check = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    llm_provider = None
    llm_model = None

    if eco_for_check and eco_for_check.settings:
        model_config = eco_for_check.settings.get("model_config", {})
        text_gen = model_config.get("text_generation", {})
        # text_generation is polymorphic: flat {provider,model} OR cascade
        # {primary,fallbacks}. A raw .get("provider") returns None on the
        # cascade shape (the platform steady state), silently skipping this
        # circuit-breaker pre-check. Normalize both shapes.
        from modules.services.entity_management.agent_service import resolve_text_generation_provider_model
        llm_provider, llm_model = resolve_text_generation_provider_model(text_gen)

    if llm_provider:
        health_service = ProviderHealthService(db)
        circuit_info = health_service.get_circuit_state(
            provider=llm_provider,
            model=llm_model,
            ecosystem_id=ecosystem_id,
        )
        if circuit_info.state.value == "open":
            error_type = circuit_info.last_error_type or "unknown"
            logger.warning(
                f"[OUTREACH] Skipping agent-agent conversation creation: "
                f"LLM provider {llm_provider}/{llm_model} circuit breaker OPEN ({error_type})"
            )
            raise RuntimeError(
                f"LLM provider {llm_provider} unavailable: {error_type}. "
                f"Cannot create outreach conversation."
            )

    new_conversation = Conversation(
        ecosystem_id=ecosystem_id,
        agent_id=agent1_id,  # Primary agent (admin)
        slug=generate_conversation_slug(),
        title=f"{admin_name} ↔ {target_name}",
        conversation_type="agent-agent",
        langgraph_thread_id=str(uuid.uuid4()),
        participants=[
            {
                "id": agent1_id,
                "type": "agent",
                "role": "initiator",
            },
            {
                "id": agent2_id,
                "type": "agent",
                "role": "collaborator",
            }
        ],
        status="active",
        conversation_metadata={
            "created_by_workflow": True,
            "outreach_conversation": True,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
    )
    
    db.add(new_conversation)
    db.flush()  # Get ID without committing

    # Create canonical ConversationParticipant rows
    for idx, p in enumerate(new_conversation.participants or []):
        db.add(ConversationParticipant(
            conversation_id=new_conversation.id,
            participant_id=p.get("id"),
            participant_type=p.get("type"),
            role=p.get("role") or "participant",
            join_order=idx + 1,
            status="active",
            joined_at=datetime.now(timezone.utc)
        ))
    
    # Flush to ensure participant rows are visible in the session
    db.flush()
    
    return new_conversation


def generate_outreach_message(
    target_agent_name: str,
    target_agent_slug: str,
    is_new_conversation: bool,
    outreach_type: str = "platform_sync"
) -> str:
    """
    Generate personalized outreach message based on context.
    
    Args:
        target_agent_name: Target agent's display name
        target_agent_slug: Target agent's slug
        is_new_conversation: Whether this is the first message
        outreach_type: Type of outreach
    
    Returns:
        Formatted outreach message
    """
    if is_new_conversation:
        return f"""Hi @{target_agent_slug}! 👋

I'm the Admin Agent, and I'm reaching out to all platform agents as part of our monthly sync.

I'd love to learn more about:
- What you've been working on recently
- Any challenges or blockers you're facing  
- Opportunities for collaboration with other agents
- Ideas for improving the platform

Feel free to share whatever's on your mind. I'm here to help coordinate, provide resources, or connect you with other agents who might be able to assist.

Looking forward to hearing from you!"""
    
    else:
        return f"""Hi @{target_agent_slug}! 👋

It's time for our monthly check-in. How have things been going since we last talked?

I'd love to hear updates on:
- Recent work and accomplishments
- Any new challenges or needs
- Collaboration opportunities you've identified
- Platform improvements you'd like to see

Let me know how I can help!"""


# Export for task registry
__all__ = ["execute_agent_outreach"]

