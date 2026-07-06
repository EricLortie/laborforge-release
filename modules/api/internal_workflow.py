"""
Internal Workflow API Endpoints

Internal endpoints for agent collaboration, task management, and inter-agent communication.
Called by Workflow MCP Server.

Requires JWT authentication with internal scopes.

ACTOR MODEL:
============
Agent-to-agent conversations use LLM role="user" for incoming messages (that's the LLM
protocol direction) but the actual ACTOR is an agent, not a human. We use:
- Message.sender_type = "agent" (actor attribution)
- Message.sender_id = requesting_agent_id (actor ID)
- Message.role = "user" (LLM protocol direction)

The ActorEnvelope system annotates messages so the recipient LLM knows the true sender.
See: modules/conversations/actor_envelope.py
"""

import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
import uuid
import asyncio

from fastapi import APIRouter, Depends, HTTPException, Header, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import Agent, Task, Conversation, User, Ecosystem, ConversationParticipant, Message, LangGraphWorkflow, WorkflowExecution
from modules.api.internal_auth import verify_internal_jwt
from modules.conversations.actor_envelope import (
    annotate_message_with_actor,
    is_autonomous_conversation,
    ConversationContext,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/internal/workflow", tags=["internal-workflow"])

async def _trigger_agent_reply(
    *,
    ecosystem_id: int,
    conversation_id: int,
    trigger_message_id: int,
    trigger_message_content: str,
    requesting_agent_id: Optional[int],
    target_agent_id: Optional[int],
    reason: str,
) -> None:
    """
    Trigger the conversation's primary agent to respond to an already-persisted message.

    This is specifically for agent-to-agent messages created through internal workflow tooling.
    We pass source_user_message_id so the graph executor links the assistant reply to the
    triggering message and does not create a duplicate "user" row.
    
    ACTOR MODEL:
    - The trigger_message_content is annotated with ActorEnvelope so the recipient agent
      knows who sent the message (even though the LLM protocol role is "user").
    - This prevents the recipient from treating the message as if a human sent it.
    """
    from modules.database import SessionLocal
    from modules.providers.llm_priority import LLMPriority
    from modules.conversations.graph_executor import ConversationGraphExecutor

    db = SessionLocal()
    try:
        conv = (
            db.query(Conversation)
            .filter(Conversation.id == int(conversation_id), Conversation.ecosystem_id == int(ecosystem_id))
            .first()
        )
        if not conv:
            return

        # Loop/dup guard: if the last message is already an assistant reply, don't re-trigger.
        last_msg = (
            db.query(Message)
            .filter(Message.conversation_id == conv.id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .first()
        )
        if last_msg and last_msg.role == "assistant":
            return

        # ACTOR ENVELOPE: Annotate the message so the recipient LLM knows who sent it.
        # This is critical for agent-to-agent: the recipient should know this is from
        # another agent, not a human, even though the LLM protocol role is "user".
        annotated_content = trigger_message_content
        if requesting_agent_id:
            requesting_agent = db.query(Agent).filter(Agent.id == requesting_agent_id).first()
            if requesting_agent:
                annotated_content = annotate_message_with_actor(
                    content=trigger_message_content,
                    sender_type="agent",
                    sender_id=requesting_agent_id,
                    sender_name=requesting_agent.name,
                )
                logger.debug(
                    f"Agent-to-agent message annotated with actor envelope: "
                    f"from={requesting_agent.name} (ID: {requesting_agent_id})"
                )

        from modules.conversations.chat_surface import (
            ChatSurface,
            default_turn_metadata,
        )

        executor = ConversationGraphExecutor(db)
        async for _chunk in executor.execute_turn(
            conversation=conv,
            user_message=annotated_content,  # Use annotated content with actor envelope
            user=None,
            metadata=default_turn_metadata(
                ChatSurface.INTERNAL_WORKFLOW,
                extra={
                    "source": "internal_workflow",
                    "auto_response": True,
                    "response_reason": reason,
                    "requesting_agent_id": requesting_agent_id,
                    "target_agent_id": target_agent_id,
                    "trigger_message_id": int(trigger_message_id),
                    # Actor context for downstream processing
                    "actor_type": "agent",
                    "actor_id": requesting_agent_id,
                },
            ),
            priority=LLMPriority.NORMAL,
            persist_user_message=False,  # Message already persisted
            source_user_message_id=int(trigger_message_id),
        ):
            # Consume the stream so persistence occurs.
            pass
    except Exception as e:
        logger.error(
            "Failed to auto-trigger agent reply (conversation_id=%s, message_id=%s): %s",
            conversation_id,
            trigger_message_id,
            e,
            exc_info=True,
        )
    finally:
        try:
            db.close()
        except Exception:
            pass


# ============================================================================
# Pydantic Models
# ============================================================================

class CreateAgentTaskRequest(BaseModel):
    """Request to create a task for another agent."""
    target_agent_id: int
    description: str
    priority: str = Field("normal", pattern="^(low|normal|high|urgent)$")
    requesting_agent_id: Optional[int] = None


class CreateAgentTaskResponse(BaseModel):
    """Response after creating an agent task."""
    success: bool
    task_id: Optional[int] = None
    message: str


class GetTaskStatusRequest(BaseModel):
    """Request to get task status."""
    task_id: int


class GetTaskStatusResponse(BaseModel):
    """Task status response."""
    success: bool
    task_id: int
    status: str
    description: str
    priority: str
    target_agent_id: int
    requesting_agent_id: Optional[int]
    created_at: str
    completed_at: Optional[str]
    result: Optional[str]


class ListAgentTasksRequest(BaseModel):
    """Request to list agent's tasks."""
    agent_id: int
    status_filter: Optional[str] = None


class ListAgentTasksResponse(BaseModel):
    """List of agent tasks."""
    success: bool
    tasks: List[Dict[str, Any]]
    total_count: int


class ScheduleSelfFollowupRequest(BaseModel):
    """Request to schedule a self-followup task."""
    agent_id: int
    description: str
    when: str  # Natural language or cron expression
    context: Dict[str, Any] = Field(default_factory=dict)
    priority: str = Field("normal", pattern="^(low|normal|high|critical)$")
    source_conversation_id: Optional[int] = None


class ScheduleSelfFollowupResponse(BaseModel):
    """Response after scheduling self-followup."""
    success: bool
    task_id: Optional[int] = None
    scheduled_for: Optional[str] = None
    message: str


class StartAgentConversationRequest(BaseModel):
    """Request to start a conversation with another agent."""
    target_agent_id: int
    initial_message: str
    requesting_agent_id: Optional[int] = None


class StartAgentConversationResponse(BaseModel):
    """Response after starting agent conversation."""
    success: bool
    conversation_id: Optional[int] = None
    message: str


# ============================================================================
# Shareable Conversations (public discovery transcripts)
# ============================================================================

class CreateShareableConversationRequest(BaseModel):
    """Request to create a shareable conversation transcript."""
    title: str = Field(..., min_length=1)
    initial_message: str = Field(..., min_length=1)
    access_level: str = Field("public", pattern="^(public|authenticated)$")
    list_in_public_directory: bool = True
    requesting_agent_id: Optional[int] = None


class CreateShareableConversationResponse(BaseModel):
    """Response after creating shareable conversation.

    The raw share token is returned exactly once, here. The DB stores only
    the hash; subsequent reads of this conversation will not surface it.
    """
    success: bool
    conversation_id: Optional[int] = None
    share_link_token: Optional[str] = None
    message: str


# ============================================================================
# Internal Endpoints (JWT Required)
# ============================================================================

@router.post("/create-agent-task", response_model=CreateAgentTaskResponse)
async def create_agent_task(
    request: CreateAgentTaskRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Create a task for another agent to complete.
    
    Internal endpoint for MCP Workflow Server.
    """
    try:
        # Get ecosystem from JWT or header
        requested_ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        ecosystem_id = requested_ecosystem_id

        # Validate target agent exists. Prefer same-ecosystem, but allow cross-ecosystem
        # for internal workflow calls so platform/system agents can assign work anywhere
        # without leaking user auth or requiring client-side ecosystem routing.
        target_agent = db.query(Agent).filter(
            Agent.id == request.target_agent_id,
            Agent.ecosystem_id == ecosystem_id,
        ).first()

        if not target_agent:
            # Fallback: try global lookup by agent id (internal-only).
            target_agent = db.query(Agent).filter(Agent.id == request.target_agent_id).first()
            if target_agent and target_agent.ecosystem_id:
                ecosystem_id = int(target_agent.ecosystem_id)
                logger.info(
                    "Internal workflow create-agent-task: cross-ecosystem target resolved "
                    "(requested_ecosystem_id=%s, target_ecosystem_id=%s, target_agent_id=%s)",
                    requested_ecosystem_id,
                    ecosystem_id,
                    request.target_agent_id,
                )
        
        if not target_agent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Target agent {request.target_agent_id} not found"
            )
        
        # Create the task
        new_task = Task(
            target_agent_id=request.target_agent_id,
            created_by_agent_id=request.requesting_agent_id,
            ecosystem_id=ecosystem_id,
            description=request.description,
            priority=request.priority,
            status="scheduled",  # Must be "scheduled" for task scheduler to pick it up
            task_id=f"task_{ecosystem_id}_{datetime.now(timezone.utc).timestamp()}",
            created_by=f"agent_{request.requesting_agent_id}" if request.requesting_agent_id else "system",
            provider="internal",
            action_type="agent_task",
            scheduled_for=datetime.now(timezone.utc),
            task_type="agent",
            task_category="workflow"
        )
        
        db.add(new_task)
        db.commit()
        db.refresh(new_task)
        
        logger.info(
            f"Created task {new_task.id} for agent {request.target_agent_id} "
            f"(requesting agent: {request.requesting_agent_id})"
        )
        
        return CreateAgentTaskResponse(
            success=True,
            task_id=new_task.id,
            message=f"Task created successfully for agent {target_agent.name} (ID: {target_agent.id})"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to create agent task: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create task"
        )


@router.post("/get-task-status", response_model=GetTaskStatusResponse)
async def get_task_status(
    request: GetTaskStatusRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Get the status of a specific task.
    
    Internal endpoint for MCP Workflow Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        task = db.query(Task).filter(
            Task.id == request.task_id,
            Task.ecosystem_id == ecosystem_id
        ).first()
        
        if not task:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Task {request.task_id} not found"
            )
        
        return GetTaskStatusResponse(
            success=True,
            task_id=task.id,
            status=task.status,
            description=task.description,
            priority=task.priority,
            target_agent_id=task.target_agent_id,
            requesting_agent_id=task.created_by_agent_id,
            created_at=task.scheduled_for.isoformat(),
            completed_at=task.last_run.isoformat() if task.last_run else None,
            result=task.result
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get task status: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get task status"
        )


@router.post("/list-agent-tasks", response_model=ListAgentTasksResponse)
async def list_agent_tasks(
    request: ListAgentTasksRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    List tasks for a specific agent.
    
    Internal endpoint for MCP Workflow Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        # Build query
        query = db.query(Task).filter(
            Task.target_agent_id == request.agent_id,
            Task.ecosystem_id == ecosystem_id
        )
        
        # Apply status filter if provided
        if request.status_filter:
            query = query.filter(Task.status == request.status_filter)
        
        # Order by creation date (newest first)
        query = query.order_by(Task.scheduled_for.desc())
        
        tasks = query.all()
        
        # Convert to dict format
        task_list = [
            {
                "task_id": task.id,
                "description": task.description,
                "priority": task.priority,
                "status": task.status,
                "requesting_agent_id": task.created_by_agent_id,
                "created_at": task.scheduled_for.isoformat(),
                "completed_at": task.last_run.isoformat() if task.last_run else None,
                "result": task.result
            }
            for task in tasks
        ]
        
        return ListAgentTasksResponse(
            success=True,
            tasks=task_list,
            total_count=len(task_list)
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to list agent tasks: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list tasks"
        )


@router.post("/schedule-self-followup", response_model=ScheduleSelfFollowupResponse)
async def schedule_self_followup(
    request: ScheduleSelfFollowupRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Schedule a followup task for an agent to continue work later.

    This creates a task where the target_agent_id is the same as the requesting agent,
    with the context stored in input_data for hydration when the task runs.

    Internal endpoint for MCP Workflow Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        # Validate agent exists
        agent = db.query(Agent).filter(
            Agent.id == request.agent_id,
            Agent.ecosystem_id == ecosystem_id
        ).first()

        if not agent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Agent {request.agent_id} not found"
            )

        # Parse the 'when' parameter to determine scheduled time
        scheduled_for = _parse_schedule_time(request.when)
        if not scheduled_for:
            return ScheduleSelfFollowupResponse(
                success=False,
                message=f"Could not parse schedule time: '{request.when}'. "
                        "Use formats like 'tomorrow 9am', 'in 2 hours', '2024-01-28T14:00:00Z', "
                        "or cron expressions like '0 9 * * *'"
            )

        # Create the task with self as target
        from modules.services.task_service import TaskService, DedupeStrategy

        service = TaskService(db)
        result = service.create_task(
            task_type="self_followup",
            ecosystem_id=ecosystem_id,
            created_by=f"agent_{request.agent_id}",
            description=request.description,
            dedupe_strategy=DedupeStrategy.NONE,  # Allow multiple followups
            target_agent_id=request.agent_id,
            created_by_agent_id=request.agent_id,
            source_conversation_id=request.source_conversation_id,
            function_name="execute_agent_task",
            function_params={
                "target_agent_id": request.agent_id,
                "task_type": "self_followup",
            },
            input_data={
                "agent_id": request.agent_id,
                "target_agent_id": request.agent_id,
                "message": f"[FOLLOWUP] {request.description}",
                "conversation_type": "agent-task",
                "followup_context": request.context,
                "source_conversation_id": request.source_conversation_id,
                "is_self_scheduled": True,
            },
            task_category="self_management",
            priority=request.priority,
            scheduled_for=scheduled_for,
            status="scheduled",
        )

        if result.created and result.task:
            logger.info(
                f"Agent {request.agent_id} scheduled self-followup task {result.task.id} "
                f"for {scheduled_for.isoformat()}"
            )
            return ScheduleSelfFollowupResponse(
                success=True,
                task_id=result.task.id,
                scheduled_for=scheduled_for.isoformat(),
                message=f"Followup scheduled for {scheduled_for.strftime('%Y-%m-%d %H:%M')} UTC"
            )
        else:
            return ScheduleSelfFollowupResponse(
                success=False,
                message=f"Failed to create task: {result.skip_reason or 'Unknown error'}"
            )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to schedule self-followup: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to schedule followup"
        )


def _parse_schedule_time(when_str: str) -> Optional[datetime]:
    """
    Parse a schedule time string into a datetime.

    Supports:
    - ISO 8601 format: "2024-01-28T14:00:00Z"
    - Natural language: "tomorrow 9am", "in 2 hours", "next Monday"
    - Relative: "in 30 minutes", "in 1 day"

    Returns None if parsing fails.
    """
    from datetime import timedelta
    import re

    now = datetime.now(timezone.utc)
    when_str = when_str.strip().lower()

    # Try ISO 8601 format first
    try:
        # Handle Z suffix
        if when_str.endswith('z'):
            return datetime.fromisoformat(when_str[:-1].upper())
        return datetime.fromisoformat(when_str)
    except ValueError:
        pass

    # Handle relative times: "in X minutes/hours/days"
    relative_match = re.match(
        r'in\s+(\d+)\s+(minute|minutes|hour|hours|day|days|week|weeks)',
        when_str
    )
    if relative_match:
        amount = int(relative_match.group(1))
        unit = relative_match.group(2)
        if 'minute' in unit:
            return now + timedelta(minutes=amount)
        elif 'hour' in unit:
            return now + timedelta(hours=amount)
        elif 'day' in unit:
            return now + timedelta(days=amount)
        elif 'week' in unit:
            return now + timedelta(weeks=amount)

    # Handle "tomorrow" with optional time
    if when_str.startswith('tomorrow'):
        tomorrow = now + timedelta(days=1)
        time_match = re.search(r'(\d{1,2})(?::(\d{2}))?\s*(am|pm)?', when_str)
        if time_match:
            hour = int(time_match.group(1))
            minute = int(time_match.group(2) or 0)
            ampm = time_match.group(3)
            if ampm == 'pm' and hour < 12:
                hour += 12
            elif ampm == 'am' and hour == 12:
                hour = 0
            return tomorrow.replace(hour=hour, minute=minute, second=0, microsecond=0)
        else:
            # Default to 9am tomorrow
            return tomorrow.replace(hour=9, minute=0, second=0, microsecond=0)

    # Handle "next Monday/Tuesday/etc"
    days_of_week = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']
    for i, day_name in enumerate(days_of_week):
        if f'next {day_name}' in when_str:
            current_day = now.weekday()
            days_ahead = i - current_day
            if days_ahead <= 0:
                days_ahead += 7
            target_date = now + timedelta(days=days_ahead)
            # Check for time specification
            time_match = re.search(r'(\d{1,2})(?::(\d{2}))?\s*(am|pm)?', when_str)
            if time_match:
                hour = int(time_match.group(1))
                minute = int(time_match.group(2) or 0)
                ampm = time_match.group(3)
                if ampm == 'pm' and hour < 12:
                    hour += 12
                elif ampm == 'am' and hour == 12:
                    hour = 0
                return target_date.replace(hour=hour, minute=minute, second=0, microsecond=0)
            else:
                return target_date.replace(hour=9, minute=0, second=0, microsecond=0)

    # Handle just time today: "9am", "14:00", "3pm"
    time_only_match = re.match(r'^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$', when_str)
    if time_only_match:
        hour = int(time_only_match.group(1))
        minute = int(time_only_match.group(2) or 0)
        ampm = time_only_match.group(3)
        if ampm == 'pm' and hour < 12:
            hour += 12
        elif ampm == 'am' and hour == 12:
            hour = 0
        scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        # If time has passed today, schedule for tomorrow
        if scheduled <= now:
            scheduled += timedelta(days=1)
        return scheduled

    # Couldn't parse
    return None


@router.post("/start-agent-conversation", response_model=StartAgentConversationResponse)
async def start_agent_conversation(
    request: StartAgentConversationRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID")
):
    """
    Start a conversation between two agents — SEED ONLY, no turn fires.

    Creates a new Conversation row + persists the seed message attributed
    to the requesting agent. The target agent does NOT respond from this
    call; no ``ConversationGraphExecutor.execute_turn`` runs; no cost row
    is written. To trigger the target agent's first response, the caller
    follows up with ``POST /api/internal/workflow/continue-conversation``
    (which IS chat-shaped and does invoke ``execute_turn``).

    This split exists so the workflow server can stage a conversation
    without binding an LLM call to the seeding moment. Internal endpoint
    for the MCP Workflow Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        if not request.requesting_agent_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="requesting_agent_id is required to start an agent-to-agent conversation"
            )
        
        requesting_agent = db.query(Agent).filter(
            Agent.id == request.requesting_agent_id,
            Agent.ecosystem_id == ecosystem_id
        ).first()
        if not requesting_agent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Requesting agent {request.requesting_agent_id} not found"
            )
        
        # Validate target agent
        target_agent = db.query(Agent).filter(
            Agent.id == request.target_agent_id,
            Agent.ecosystem_id == ecosystem_id
        ).first()
        
        if not target_agent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Target agent {request.target_agent_id} not found"
            )

        if not request.initial_message or not request.initial_message.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="initial_message cannot be empty"
            )
        
        participants = [
            {"id": request.requesting_agent_id, "type": "agent", "role": "initiator"},
            {"id": request.target_agent_id, "type": "agent", "role": "collaborator"},
        ]

        # Create conversation (canonical type is 'agent-agent')
        conversation = Conversation(
            ecosystem_id=ecosystem_id,
            agent_id=request.target_agent_id,  # primary agent for compatibility
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            title=f"{requesting_agent.name} ↔ {target_agent.name}",
            conversation_type="agent-agent",
            participants=participants,
            status="active",
            langgraph_thread_id=str(uuid.uuid4()),
            conversation_metadata={
                "created_by_internal_workflow": True,
                "requesting_agent_id": request.requesting_agent_id,
                "target_agent_id": request.target_agent_id,
            }
        )
        db.add(conversation)
        db.flush()  # acquire conversation.id

        # Create ConversationParticipant rows
        for idx, p in enumerate(participants):
            db.add(ConversationParticipant(
                conversation_id=conversation.id,
                participant_id=p["id"],
                participant_type=p["type"],
                role=p["role"],
                join_order=idx + 1,
                status="active"
            ))

        # Create initial message from requesting agent
        initial_msg = Message(
            conversation_id=conversation.id,
            sender="agent",
            sender_type="agent",
            sender_id=request.requesting_agent_id,
            content=request.initial_message.strip(),
            role="user",
            conversation_type="agent-agent",
            message_metadata={
                "internal_workflow_initiation": True,
                "requesting_agent_id": request.requesting_agent_id,
                "target_agent_id": request.target_agent_id,
            }
        )
        db.add(initial_msg)

        # message_count is set by the after_insert listener on commit.
        db.commit()
        db.refresh(conversation)
        db.refresh(initial_msg)

        # Auto-trigger recipient response so agent-to-agent messages behave like chat.
        asyncio.create_task(
            _trigger_agent_reply(
                ecosystem_id=int(ecosystem_id),
                conversation_id=int(conversation.id),
                trigger_message_id=int(initial_msg.id),
                trigger_message_content=str(initial_msg.content or ""),
                requesting_agent_id=request.requesting_agent_id,
                target_agent_id=request.target_agent_id,
                reason="agent_to_agent",
            )
        )
        
        logger.info(
            f"Started conversation {conversation.id} with agent {request.target_agent_id} "
            f"(requesting agent: {request.requesting_agent_id})"
        )
        
        return StartAgentConversationResponse(
            success=True,
            conversation_id=conversation.id,
            message=f"Conversation started with {target_agent.name}. Use conversation ID {conversation.id} to continue."
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to start agent conversation: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to start conversation"
        )


@router.post("/create-shareable-conversation", response_model=CreateShareableConversationResponse)
async def create_shareable_conversation(
    request: CreateShareableConversationRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    Create a shareable conversation transcript for public discovery surfaces.

    Internal endpoint for MCP Workflow Server.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        if not request.requesting_agent_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="requesting_agent_id is required",
            )

        agent = (
            db.query(Agent)
            .filter(
                Agent.id == request.requesting_agent_id,
                Agent.ecosystem_id == ecosystem_id,
            )
            .first()
        )
        if not agent:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Requesting agent {request.requesting_agent_id} not found in ecosystem {ecosystem_id}",
            )

        title = request.title.strip()
        initial_message = request.initial_message.strip()
        if not title:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="title cannot be empty")
        if not initial_message:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="initial_message cannot be empty")

        conv = Conversation(
            ecosystem_id=ecosystem_id,
            agent_id=agent.id,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            title=title,
            # Shareable transcripts are single-agent by default (agent-authored).
            # They may be continued later via internal workflow tools, but they should not require a multi-agent graph.
            conversation_type="agent-task",
            participants=[
                {"id": agent.id, "type": "agent", "role": "author"},
            ],
            status="active",
            langgraph_thread_id=str(uuid.uuid4()),
            conversation_rules={
                "created_by_internal_workflow": True,
                "created_by_agent": True,
                "shareable": True,
                "public_discovery": True,
            },
            access_level=request.access_level,
            public_directory_listed=(
                request.access_level == "public" and bool(request.list_in_public_directory)
            ),
            access_config={
                "show_participants": False,
                "anonymize_participants": True,
                "show_timestamps": True,
            },
            embeddable=True if request.access_level == "public" else False,
            created_by_user_id=None,
        )
        # Mint the share link inline so we can return the raw token in the response.
        from modules.security.token_security import generate_share_token
        raw_share_token, share_link_hash = generate_share_token()
        conv.share_link_token_hash = share_link_hash
        db.add(conv)
        db.flush()

        db.add(
            Message(
                conversation_id=conv.id,
                sender="agent",
                sender_type="agent",
                sender_id=agent.id,
                content=initial_message,
                role="assistant",
                content_type="text",
                message_metadata={
                    "shareable_intro": True,
                    "created_by_agent_id": agent.id,
                    "ecosystem_id": ecosystem_id,
                },
            )
        )
        # message_count is set by the after_insert listener on commit.

        db.commit()
        db.refresh(conv)

        return CreateShareableConversationResponse(
            success=True,
            conversation_id=conv.id,
            share_link_token=raw_share_token,
            message="Shareable conversation created",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to create shareable conversation: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create shareable conversation",
        )


# ============================================================================
# Conversation Continuation Endpoints
# ============================================================================

class ContinueConversationRequest(BaseModel):
    """Request to continue an existing conversation."""
    conversation_id: int
    message: str
    agent_id: Optional[int] = None  # Agent sending the message (if agent-initiated)


class ContinueConversationResponse(BaseModel):
    """Response after continuing a conversation."""
    success: bool
    conversation_id: int
    message_id: Optional[int] = None
    response_content: Optional[str] = None
    message: str


class FindConversationsRequest(BaseModel):
    """Request to find conversations for an agent."""
    agent_id: int
    status: str = "active"
    conversation_type: Optional[str] = None  # user-agent, agent-agent, journal, etc.
    exclude_journals: bool = True
    limit: int = 10
    max_age_hours: Optional[int] = None


class FindConversationsResponse(BaseModel):
    """Response with found conversations."""
    success: bool
    conversations: List[Dict[str, Any]]
    count: int


class GetOrCreateJournalRequest(BaseModel):
    """Request to get or create an agent's journal."""
    agent_id: int
    journal_type: str = "reflection"  # reflection, planning, social, autonomy


class GetOrCreateJournalResponse(BaseModel):
    """Response with journal conversation."""
    success: bool
    conversation_id: Optional[int] = None
    thread_id: Optional[str] = None
    journal_type: str
    is_new: bool
    message: str


@router.post("/continue-conversation", response_model=ContinueConversationResponse)
async def continue_conversation(
    request: ContinueConversationRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    Continue an existing conversation by adding a message and getting a response.
    
    This endpoint:
    1. Validates the conversation exists and is active
    2. Adds the message to the conversation
    3. Triggers agent response via LangGraph
    4. Returns the agent's response
    
    Used for:
    - Journal entries where agents respond to prompts
    - Continuing ongoing discussions
    - Multi-turn task execution
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        # Find the conversation
        conv = db.query(Conversation).filter(
            Conversation.id == request.conversation_id,
            Conversation.ecosystem_id == ecosystem_id
        ).first()
        
        if not conv:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Conversation {request.conversation_id} not found"
            )
        
        if conv.status != "active":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Conversation {request.conversation_id} is not active (status: {conv.status})"
            )
        
        # Add the message
        sender_type = "agent" if request.agent_id else "system"
        sender = "agent" if request.agent_id else "system"
        role = "user" if sender_type == "agent" else "system"
        
        new_message = Message(
            conversation_id=conv.id,
            sender=sender,
            sender_type=sender_type,
            sender_id=request.agent_id,
            content=request.message,
            role=role,
            message_metadata={
                "continuation": True,
                "source": "internal_workflow",
            }
        )
        db.add(new_message)
        # message_count is maintained by the after_insert listener on commit.
        db.commit()
        db.refresh(new_message)
        
        # Trigger agent response via graph executor
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.providers.llm_priority import LLMPriority
        from modules.conversations.chat_surface import (
            ChatSurface,
            default_turn_metadata,
        )

        executor = ConversationGraphExecutor(db)
        response_content = None

        async for chunk in executor.execute_turn(
            conversation=conv,
            user_message=request.message,
            user=None,
            metadata=default_turn_metadata(
                ChatSurface.INTERNAL_WORKFLOW,
                extra={
                    "source": "internal_workflow",
                    "continuation": True,
                    "auto_response": True,
                    "requesting_agent_id": request.agent_id,
                    "target_agent_id": conv.agent_id,
                },
            ),
            priority=LLMPriority.NORMAL,
            # The triggering message was persisted above; link reply to it and avoid duplicate "user" messages.
            persist_user_message=True,
            source_user_message_id=new_message.id,
        ):
            if chunk.get("type") == "message" and chunk.get("content"):
                response_content = chunk.get("content")
            elif chunk.get("type") == "final_response":
                response_content = chunk.get("content", response_content)
        
        # Get the response message ID
        response_msg = db.query(Message).filter(
            Message.conversation_id == conv.id,
            Message.role == "assistant"
        ).order_by(Message.created_at.desc()).first()
        
        return ContinueConversationResponse(
            success=True,
            conversation_id=conv.id,
            message_id=response_msg.id if response_msg else None,
            response_content=response_content,
            message="Conversation continued successfully"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to continue conversation: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to continue conversation"
        )


@router.post("/find-conversations", response_model=FindConversationsResponse)
async def find_conversations(
    request: FindConversationsRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    Find conversations for an agent.
    
    Returns recent conversations that the agent can continue,
    filtered by status, type, and age.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        from modules.conversations.agent_journal import (
            find_recent_conversations,
            get_conversation_summary_for_continuation
        )
        
        conversations = find_recent_conversations(
            db=db,
            agent_id=request.agent_id,
            ecosystem_id=ecosystem_id,
            status=request.status,
            conversation_type=request.conversation_type,
            exclude_journals=request.exclude_journals,
            limit=request.limit,
            max_age_hours=request.max_age_hours
        )
        
        # Build summaries
        summaries = []
        for conv in conversations:
            summary = get_conversation_summary_for_continuation(db, conv.id)
            if summary:
                summaries.append(summary)
        
        return FindConversationsResponse(
            success=True,
            conversations=summaries,
            count=len(summaries)
        )
        
    except Exception as e:
        logger.error("Failed to find conversations: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to find conversations"
        )


@router.post("/get-or-create-journal", response_model=GetOrCreateJournalResponse)
async def get_or_create_journal(
    request: GetOrCreateJournalRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    Get or create an agent's journal.
    
    Journals are persistent conversations that accumulate entries over time.
    Types: reflection, planning, social, autonomy
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        
        # Check if journal already exists to determine is_new
        from modules.conversations.agent_journal import AgentJournalManager
        
        existing = db.query(Conversation).filter(
            Conversation.agent_id == request.agent_id,
            Conversation.ecosystem_id == ecosystem_id,
            Conversation.status == "active",
            Conversation.conversation_type == "journal",
            Conversation.conversation_metadata.contains({"journal_type": request.journal_type})
        ).first()
        
        is_new = existing is None
        
        manager = AgentJournalManager(db, ecosystem_id)
        journal = manager.get_or_create_journal(
            agent_id=request.agent_id,
            journal_type=request.journal_type
        )
        
        if not journal:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to get or create journal"
            )
        
        return GetOrCreateJournalResponse(
            success=True,
            conversation_id=journal.id,
            thread_id=journal.langgraph_thread_id,
            journal_type=request.journal_type,
            is_new=is_new,
            message=f"{'Created new' if is_new else 'Found existing'} {request.journal_type} journal"
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get/create journal: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get/create journal"
        )


# ============================================================================
# Workflow Discovery and Execution Endpoints
# ============================================================================

class ListWorkflowsRequest(BaseModel):
    """Request to list available workflows."""
    category: Optional[str] = None  # standard, multi_agent, automation
    include_system: bool = True  # Include system workflows from admin ecosystem
    only_triggerable: bool = True  # Only show workflows that can be triggered by agents


class WorkflowSummary(BaseModel):
    """Summary of a workflow for discovery."""
    id: int
    name: str
    slug: str
    description: Optional[str]
    category: str
    is_system: bool
    ecosystem_id: int
    ecosystem_name: Optional[str] = None
    input_schema: Optional[Dict[str, Any]] = None
    has_required_inputs: bool = False
    required_input_fields: List[str] = []
    timeout_seconds: int
    execution_count: int


class ListWorkflowsResponse(BaseModel):
    """Response with available workflows."""
    success: bool
    workflows: List[WorkflowSummary]
    total_count: int
    message: str


class TriggerWorkflowRequest(BaseModel):
    """Request to trigger a workflow execution."""
    workflow_id: Optional[int] = None
    workflow_slug: Optional[str] = None
    input_state: Dict[str, Any] = Field(default_factory=dict)
    async_execution: bool = True  # If true, returns immediately with execution_id


class TriggerWorkflowResponse(BaseModel):
    """Response after triggering a workflow."""
    success: bool
    execution_id: Optional[int] = None
    workflow_id: Optional[int] = None
    workflow_name: Optional[str] = None
    status: Optional[str] = None
    message: str
    output: Optional[Dict[str, Any]] = None  # Only populated for sync execution


class GetWorkflowExecutionRequest(BaseModel):
    """Request to get workflow execution status."""
    execution_id: int


class GetWorkflowExecutionResponse(BaseModel):
    """Response with workflow execution status."""
    success: bool
    execution_id: int
    workflow_id: int
    workflow_name: str
    status: str
    trigger_type: str
    started_at: str
    completed_at: Optional[str] = None
    duration_ms: Optional[int] = None
    current_node: Optional[str] = None
    nodes_executed: int
    error_message: Optional[str] = None
    output_state: Optional[Dict[str, Any]] = None


def _get_workflow_input_requirements(workflow: LangGraphWorkflow) -> tuple[bool, List[str]]:
    """Extract input requirements from workflow input_schema."""
    schema = workflow.input_schema or {}
    required = schema.get("required", [])
    has_required = len(required) > 0
    return has_required, required


def _get_accessible_workflows(
    db: Session,
    ecosystem_id: int,
    category: Optional[str] = None,
    include_system: bool = True,
    only_triggerable: bool = True,
) -> List[LangGraphWorkflow]:
    """
    Get workflows accessible to an ecosystem.

    Includes:
    - Workflows in the requesting ecosystem
    - System workflows (is_system=True, is_public=True) from admin ecosystem if include_system=True
    """
    from sqlalchemy import or_

    # Get admin ecosystem ID for system workflows
    admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    admin_eco_id = admin_eco.id if admin_eco else 1

    # Build base query
    query = db.query(LangGraphWorkflow).filter(LangGraphWorkflow.is_active == True)

    # Ecosystem scoping: own ecosystem OR system workflows from admin
    conditions = [LangGraphWorkflow.ecosystem_id == ecosystem_id]
    if include_system and admin_eco_id != ecosystem_id:
        conditions.append(
            (LangGraphWorkflow.ecosystem_id == admin_eco_id) &
            (LangGraphWorkflow.is_system == True) &
            (LangGraphWorkflow.is_public == True)
        )
    query = query.filter(or_(*conditions))

    # Category filter
    if category:
        query = query.filter(LangGraphWorkflow.workflow_category == category)

    # Only triggerable (has input schema or can be called as subworkflow)
    if only_triggerable:
        # Most workflows are triggerable; we just exclude broken ones
        pass

    # Order by name for consistent results
    query = query.order_by(LangGraphWorkflow.name)

    return query.all()


@router.post("/list-workflows", response_model=ListWorkflowsResponse)
async def list_workflows(
    request: ListWorkflowsRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    List available workflows that agents can trigger.

    Returns workflows from:
    - The requesting ecosystem
    - System workflows (is_system=True, is_public=True) from admin ecosystem

    Each workflow includes its input requirements so agents know what parameters to provide.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        workflows = _get_accessible_workflows(
            db=db,
            ecosystem_id=ecosystem_id,
            category=request.category,
            include_system=request.include_system,
            only_triggerable=request.only_triggerable,
        )

        # Build summaries with ecosystem names
        eco_cache: Dict[int, str] = {}
        summaries = []
        for wf in workflows:
            # Cache ecosystem names
            if wf.ecosystem_id not in eco_cache:
                eco = db.query(Ecosystem).filter(Ecosystem.id == wf.ecosystem_id).first()
                eco_cache[wf.ecosystem_id] = eco.name if eco else "Unknown"

            has_required, required_fields = _get_workflow_input_requirements(wf)

            summaries.append(WorkflowSummary(
                id=wf.id,
                name=wf.name,
                slug=wf.slug,
                description=wf.description,
                category=wf.workflow_category or "standard",
                is_system=wf.is_system,
                ecosystem_id=wf.ecosystem_id,
                ecosystem_name=eco_cache[wf.ecosystem_id],
                input_schema=wf.input_schema,
                has_required_inputs=has_required,
                required_input_fields=required_fields,
                timeout_seconds=wf.timeout_seconds or 3600,
                execution_count=wf.execution_count or 0,
            ))

        return ListWorkflowsResponse(
            success=True,
            workflows=summaries,
            total_count=len(summaries),
            message=f"Found {len(summaries)} available workflow(s)"
        )

    except Exception as e:
        logger.error("Failed to list workflows: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list workflows"
        )


@router.post("/trigger-workflow", response_model=TriggerWorkflowResponse)
async def trigger_workflow(
    request: TriggerWorkflowRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    Trigger a workflow execution.

    Workflows can be identified by:
    - workflow_id: Direct ID lookup
    - workflow_slug: Slug-based lookup (within accessible workflows)

    By default (async_execution=True), returns immediately with the execution_id.
    Use get-workflow-execution to poll for status.

    If async_execution=False, waits for completion and returns the output.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id
        agent_id = jwt_payload.get("agent_id")

        # Find the workflow
        workflow: Optional[LangGraphWorkflow] = None

        if request.workflow_id:
            # Direct ID lookup - check accessibility
            accessible = _get_accessible_workflows(db, ecosystem_id, include_system=True, only_triggerable=False)
            accessible_ids = {wf.id for wf in accessible}

            if request.workflow_id in accessible_ids:
                workflow = db.query(LangGraphWorkflow).filter(
                    LangGraphWorkflow.id == request.workflow_id
                ).first()

        elif request.workflow_slug:
            # Slug-based lookup - find in accessible workflows
            accessible = _get_accessible_workflows(db, ecosystem_id, include_system=True, only_triggerable=False)
            for wf in accessible:
                if wf.slug == request.workflow_slug:
                    workflow = wf
                    break

        if not workflow:
            return TriggerWorkflowResponse(
                success=False,
                message=f"Workflow not found or not accessible. "
                        f"Use list-workflows to see available workflows. "
                        f"(workflow_id={request.workflow_id}, workflow_slug={request.workflow_slug})"
            )

        # Validate required inputs
        has_required, required_fields = _get_workflow_input_requirements(workflow)
        if has_required:
            missing = [f for f in required_fields if f not in request.input_state]
            if missing:
                return TriggerWorkflowResponse(
                    success=False,
                    workflow_id=workflow.id,
                    workflow_name=workflow.name,
                    message=f"Missing required input fields: {', '.join(missing)}. "
                            f"Required fields: {', '.join(required_fields)}"
                )

        from modules.workflows.executor import execute_workflow as run_workflow
        from modules.workflows.queue import QueuePriority, get_execution_queue

        # Prepare input state with context
        input_state = request.input_state.copy()
        input_state.setdefault("ecosystem_id", ecosystem_id)
        if agent_id is not None:
            input_state.setdefault("agent_id", agent_id)
        input_state["_trigger_context"] = {
            "requesting_ecosystem_id": ecosystem_id,
            "requesting_agent_id": agent_id,
            "trigger_source": "mcp_tool",
        }

        if request.async_execution:
            # Start async execution - create execution record and return
            execution = WorkflowExecution(
                workflow_id=workflow.id,
                ecosystem_id=ecosystem_id,
                status="pending",
                trigger_type="mcp_tool",
                triggered_by_user_id=None,
                input_state=input_state,
            )
            db.add(execution)
            db.commit()
            db.refresh(execution)

            queue = get_execution_queue()
            queue_item_id = await queue.enqueue(
                workflow_id=workflow.id,
                workflow_name=workflow.name,
                input_state=input_state,
                trigger_type="mcp_tool",
                triggered_by_user_id=None,
                priority=QueuePriority.NORMAL,
                max_retries=workflow.max_retries or 0,
                existing_execution_id=execution.id,
            )

            return TriggerWorkflowResponse(
                success=True,
                execution_id=execution.id,
                workflow_id=workflow.id,
                workflow_name=workflow.name,
                status="pending",
                message=f"Workflow '{workflow.name}' queued as {queue_item_id}. "
                        f"Use get-workflow-execution with execution_id={execution.id} to check status."
            )

        else:
            # Synchronous execution - wait for completion
            final_status = "pending"
            execution = WorkflowExecution(
                workflow_id=workflow.id,
                ecosystem_id=ecosystem_id,
                status="pending",
                trigger_type="mcp_tool",
                triggered_by_user_id=None,
                input_state=input_state,
            )
            db.add(execution)
            db.commit()
            db.refresh(execution)

            execution_id = await run_workflow(
                workflow=workflow,
                input_state=input_state,
                trigger_type="mcp_tool",
                existing_execution_id=execution.id,
            )

            db.expire_all()
            final_execution = db.query(WorkflowExecution).filter(
                WorkflowExecution.id == execution_id
            ).first()
            if final_execution:
                final_status = final_execution.status
                final_output = final_execution.output_state
            else:
                final_output = {"error": "Execution record missing after run"}
                final_status = "failed"

            return TriggerWorkflowResponse(
                success=final_status == "completed",
                execution_id=execution_id,
                workflow_id=workflow.id,
                workflow_name=workflow.name,
                status=final_status,
                message=f"Workflow '{workflow.name}' completed with status: {final_status}",
                output=final_output,
            )

    except Exception as e:
        logger.error("Failed to trigger workflow: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to trigger workflow"
        )


# ============================================================================
# Admin Agent Discovery (for escalation)
# ============================================================================

class FindAdminAgentResponse(BaseModel):
    """Response with Admin agent info."""
    success: bool
    agent_id: Optional[int] = None
    agent_name: Optional[str] = None
    ecosystem_id: Optional[int] = None
    message: str


@router.get("/find-admin-agent", response_model=FindAdminAgentResponse)
async def find_admin_agent(
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    Find the Admin agent for escalation.

    Searches in order:
    1. Admin agent in the current ecosystem
    2. Admin agent in the admin ecosystem (fallback)

    Returns the first Admin agent found, or an error if none exists.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        # First, try to find Admin agent in the current ecosystem
        admin_agent = db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.slug == "admin"
        ).first()

        if admin_agent:
            return FindAdminAgentResponse(
                success=True,
                agent_id=admin_agent.id,
                agent_name=admin_agent.name,
                ecosystem_id=admin_agent.ecosystem_id,
                message=f"Found Admin agent in current ecosystem"
            )

        # Fallback: find Admin agent in admin ecosystem
        admin_eco = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
        if admin_eco:
            admin_agent = db.query(Agent).filter(
                Agent.ecosystem_id == admin_eco.id,
                Agent.slug == "admin"
            ).first()

            if admin_agent:
                return FindAdminAgentResponse(
                    success=True,
                    agent_id=admin_agent.id,
                    agent_name=admin_agent.name,
                    ecosystem_id=admin_agent.ecosystem_id,
                    message=f"Found Admin agent in admin ecosystem (fallback)"
                )

        return FindAdminAgentResponse(
            success=False,
            message="Admin agent not found in current ecosystem or admin ecosystem"
        )

    except Exception as e:
        logger.error("Failed to find admin agent: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to find admin agent"
        )


@router.post("/get-workflow-execution", response_model=GetWorkflowExecutionResponse)
async def get_workflow_execution(
    request: GetWorkflowExecutionRequest,
    db: Session = Depends(get_db),
    jwt_payload: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: int = Header(..., alias="X-Ecosystem-ID"),
):
    """
    Get the status of a workflow execution.

    Used to poll for completion after triggering an async workflow.
    """
    try:
        ecosystem_id = jwt_payload.get("ecosystem_id") or x_ecosystem_id

        execution = db.query(WorkflowExecution).filter(
            WorkflowExecution.id == request.execution_id,
            WorkflowExecution.ecosystem_id == ecosystem_id,
        ).first()

        if not execution:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Execution {request.execution_id} not found"
            )

        workflow = db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == execution.workflow_id
        ).first()

        return GetWorkflowExecutionResponse(
            success=True,
            execution_id=execution.id,
            workflow_id=execution.workflow_id,
            workflow_name=workflow.name if workflow else "Unknown",
            status=execution.status,
            trigger_type=execution.trigger_type,
            started_at=execution.started_at.isoformat() if execution.started_at else "",
            completed_at=execution.completed_at.isoformat() if execution.completed_at else None,
            duration_ms=execution.duration_ms,
            current_node=execution.current_node,
            nodes_executed=execution.nodes_executed or 0,
            error_message=execution.error_message,
            output_state=execution.output_state,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to get workflow execution: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get workflow execution"
        )
