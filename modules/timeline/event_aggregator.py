"""
Event Aggregator Service

Normalizes events from multiple source tables (messages, tasks, tool_calls, etc.)
into the unified AgentEvent format for timeline visualization.

Handles:
- Event normalization from source tables
- Parent-child relationship determination for branching
- Agent state snapshot capture
- Event emission for real-time updates
"""

import logging
import uuid
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, desc

from modules.models import (
    AgentEvent,
    Message,
    Task,
    MCPToolCallLog,
    LogEntry,
    AgentMemory,
    Content,
    EcosystemDocument,
    Summary,
    Notification,
    AgentAvatar,
    ActionCostAssessment,
    WorkflowExecution,
    WorkflowNodeExecution,
    Agent,
    AgentQuota,
    FocusStatus,
    Conversation,
    DegradationEvent,
    Ecosystem,
)
from modules.utils.resource_reference import get_event_display_name
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


# Event Categories and Types
EVENT_CATEGORIES = {
    "conversation": ["message_sent", "message_received", "tool_called", "reasoning_step", "mention_routed"],
    "task": ["task_created", "task_started", "task_completed", "task_failed"],
    "tool": ["tool_invoked", "tool_completed", "tool_failed"],
    "memory": ["memory_saved", "memory_recalled", "memory_merged"],
    "action": ["action_assessed", "action_flagged"],
    # Instinct = constrained-output reflex agent (see docs/architecture/INSTINCTS.md)
    "instinct": ["instinct_invoked"],
    "workflow": [
        "workflow_started",
        "node_executed",
        "workflow_completed",
        "workflow_execution_started",
        "workflow_execution_paused",
        "workflow_execution_cancelled",
        "workflow_execution_failed",
        "workflow_definition_created",
        "workflow_definition_updated",
        "workflow_definition_deleted",
        "workflow_approval_requested",
        "workflow_approval_approved",
        "workflow_approval_rejected",
        "workflow_approval_cancelled",
        "workflow_approval_expired",
    ],
    "job": [
        "job_template_created",
        "job_template_updated",
        "job_template_published",
        "job_template_deleted",
        "job_install_created",
        "job_install_updated",
        "job_install_deleted",
        "job_assignment_updated",
    ],
    "issue": [
        "internal_issue_created",
        "internal_issue_updated",
        "internal_issue_commented",
        "internal_issue_deleted",
        "internal_issue_watched",
        "internal_issue_unwatched",
    ],
    "mcp": [
        "mcp_server_created",
        "mcp_server_updated",
        "mcp_server_deleted",
        "mcp_registry_installed",
        "mcp_registry_discovery_started",
        "mcp_instance_status_changed",
        "mcp_instance_recovered",
        "mcp_discovery_updated",
        "mcp_oauth_status_changed",
        "mcp_task_updated",
    ],
    "state": ["status_changed", "focus_changed", "quota_updated"],
    "system": ["check_in_started", "check_in_completed", "error"],
    # Model catalog + ecosystem availability (LiteLLM-first)
    "model": [
        "model_seen",
        "model_snapshot_refreshed",
        "model_pricing_refreshed",
        "model_pricing_missing_detected",
        "model_research_task_enqueued",
        "model_pricing_updated",
        "llm_cost_reconciled",
    ],
    "social": ["social_post_created", "social_comment_added", "social_reaction"],
    "document": ["document_uploaded", "document_processed", "document_chunked", "document_indexed", "document_accessed"],
    "content": ["content_uploaded", "content_processed", "content_vectorized"],
    "summary": ["summary_generated", "summary_updated", "summary_viewed"],
    "notification": ["notification_created", "notification_updated", "notification_read", "notification_archived"],
    "incident": [
        "incident_review_signal",
        "incident_review_task_created",
        "incident_review_signal_deduped",
    ],
    "avatar": ["avatar_generated", "avatar_activated", "avatar_updated"],
    "vector": ["vector_query_executed", "embedding_generated", "chunk_created", "collection_created"],
    "file": ["file_uploaded", "file_processed", "file_versioned", "file_deleted"],
    "consent": [
        "consent_workflow_initiated",
        "consent_consented",
        "consent_declined",
        "consent_deferred",
        "consent_conditions_pending",
        "consent_followup",
    ],
    # Degradation and recovery events (unified event backbone)
    "degradation": [
        "degradation.threshold_exceeded",
        "degradation.entity_degraded",
        "degradation.entity_disabled",
        "degradation.recovery_attempted",
        "degradation.recovery_blocked",
        "degradation.entity_recovered",
    ],
    # Entity lifecycle events
    "lifecycle": [
        "agent_enabled",
        "agent_disabled",
        "lifecycle.agent_enabled",
        "lifecycle.agent_disabled",
        "ecosystem_enabled",
        "ecosystem_disabled",
        "lifecycle.ecosystem_enabled",
        "lifecycle.ecosystem_disabled",
    ],
}


def generate_event_id() -> str:
    """Generate a unique event ID."""
    return str(uuid.uuid4())


def normalize_message_events(
    message: Message,
    db: Session,
    parent_event_id: Optional[str] = None,
    root_event_id: Optional[str] = None
) -> List[AgentEvent]:
    """
    Convert a Message into timeline events.
    
    Creates one event for the message itself, and additional events
    for any tool calls made during processing.
    
    Args:
        message: Message model instance
        db: Database session
        parent_event_id: Parent event ID for branching
        root_event_id: Root of the event thread
        
    Returns:
        List of AgentEvent instances
    """
    events = []
    
    # Get conversation and agent info
    conversation = db.query(Conversation).filter(Conversation.id == message.conversation_id).first()
    if not conversation:
        logger.warning(f"Conversation {message.conversation_id} not found for message {message.id}")
        return events
    
    agent_id = conversation.agent_id
    ecosystem_id = conversation.ecosystem_id
    
    # Determine event type based on sender
    if message.sender == "user":
        event_type = "message_sent"
        title = f"User message"
    elif message.sender == "agent":
        event_type = "message_received"
        title = f"Agent response"
    else:
        event_type = "message_received"
        title = f"System message"
    
    # Create message event
    event_id = generate_event_id()
    if not root_event_id:
        root_event_id = event_id
    
    # Ensure title is always present (use aliasing if needed)
    event_title = title if title else f"{event_type.replace('_', ' ').title()}"
    
    message_event = AgentEvent(
        event_id=event_id,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        category="conversation",
        event_type=event_type,
        parent_event_id=parent_event_id,
        root_event_id=root_event_id,
        depth=0 if not parent_event_id else 1,
        source_type="message",
        source_id=message.id,
        title=event_title,
        summary=message.content[:200] + "..." if len(message.content) > 200 else message.content,
        event_metadata={
            "conversation_id": conversation.id,
            "sender": message.sender,
            "role": message.role,
            "tokens_used": message.tokens_used,
            "model_used": message.model_used,
            "response_time_ms": message.response_time_ms,
        },
        timestamp=message.created_at or datetime.now(timezone.utc),
        duration_ms=message.response_time_ms,
        status="completed",
        # Carry the source trace_id forward so this event joins the correlation
        # spine. The batch aggregator runs without an active trace context, so
        # the AgentEvent before_insert listener can't recover it — copy it here.
        trace_id=message.trace_id,
    )
    events.append(message_event)
    
    # Check for tool calls in message.
    #
    # Scratchpad / todo primitives (todos_add / todos_update / todos_clear
    # — see modules.conversations.todos._TODO_TOOL_NAMES) are LangGraph
    # runtime artefacts, not agent decisions. They land in Message.tool_calls
    # because they pass through the same write path as real MCP tool calls,
    # but emitting them as `tool_called` timeline events pollutes the agent
    # activity feed and inflates the per-agent tool-utilization rate by an
    # order of magnitude. The 2026-06-04 tool-utilization audit caught the
    # symptom: 50 todos_clear + 6 todos_update dominated the per-message
    # tool-call counter while genuine tool reach (web_search, rag_search,
    # recall_agent_memory) sat at zero.
    #
    # Filter the scratchpad ops out here. The Message.tool_calls field
    # still records them (we want evidence that the scratchpad ran), but
    # they don't surface as timeline events. F17.
    if message.tool_calls:
        from modules.conversations.todos import _TODO_TOOL_NAMES

        for i, tool_call in enumerate(message.tool_calls):
            tool_name = tool_call.get('name', '')
            if tool_name in _TODO_TOOL_NAMES:
                continue
            tool_event = AgentEvent(
                event_id=generate_event_id(),
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                category="conversation",
                event_type="tool_called",
                parent_event_id=event_id,
                root_event_id=root_event_id,
                depth=1 if not parent_event_id else 2,
                source_type="message_tool_call",
                source_id=message.id,
                title=f"Tool: {tool_name or 'unknown'}",
                summary=f"Tool call: {tool_name or 'unknown'}",
                event_metadata=tool_call,
                timestamp=message.created_at or datetime.now(timezone.utc),
                status=tool_call.get('status', 'completed'),
                trace_id=message.trace_id,
            )
            events.append(tool_event)
    
    # Check for reasoning
    if message.reasoning:
        reasoning_event = AgentEvent(
            event_id=generate_event_id(),
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            category="conversation",
            event_type="reasoning_step",
            parent_event_id=event_id,
            root_event_id=root_event_id,
            depth=1 if not parent_event_id else 2,
            source_type="message_reasoning",
            source_id=message.id,
            title="Agent reasoning",
            summary=message.reasoning[:200] + "..." if len(message.reasoning) > 200 else message.reasoning,
            event_metadata={"full_reasoning": message.reasoning},
            timestamp=message.created_at or datetime.now(timezone.utc),
            status="completed",
            trace_id=message.trace_id,
        )
        events.append(reasoning_event)
    
    return events


def normalize_task_event(
    task: Task,
    db: Session,
    event_type: str = None
) -> AgentEvent:
    """
    Convert a Task into a timeline event.
    
    Args:
        task: Task model instance
        db: Database session
        event_type: Override event type (task_created, task_started, task_completed, task_failed)
        
    Returns:
        AgentEvent instance
    """
    # Determine event type from task status if not specified
    if not event_type:
        status_to_event = {
            "scheduled": "task_created",
            "pending": "task_created",
            "running": "task_started",
            "completed": "task_completed",
            "failed": "task_failed",
        }
        event_type = status_to_event.get(task.status, "task_created")
    
    # Determine parent event from task lineage
    parent_event_id = None
    root_event_id = None
    depth = 0
    
    # If task has a parent task, link to it
    if task.parent_task_id:
        parent_task = db.query(Task).filter(Task.id == task.parent_task_id).first()
        if parent_task:
            # Look for existing event for parent task
            parent_event = db.query(AgentEvent).filter(
                AgentEvent.source_type == "task",
                AgentEvent.source_id == parent_task.id
            ).first()
            if parent_event:
                parent_event_id = parent_event.event_id
                root_event_id = parent_event.root_event_id
                depth = parent_event.depth + 1
    
    # Calculate duration if task has last_run
    duration_ms = None
    if task.last_run and task.updated_at:
        duration = (task.updated_at - task.last_run).total_seconds() * 1000
        duration_ms = int(duration)
    
    event_id = generate_event_id()
    if not root_event_id:
        root_event_id = event_id
    
    # Ensure title is always present (use aliasing if needed)
    if task.description:
        event_title = task.description[:100] if len(task.description) > 100 else task.description
    else:
        event_title = f"Task {task.task_id[:8]}"
    
    return AgentEvent(
        event_id=event_id,
        ecosystem_id=task.ecosystem_id,
        agent_id=task.target_agent_id or task.created_by_agent_id,
        category="task",
        event_type=event_type,
        parent_event_id=parent_event_id,
        root_event_id=root_event_id,
        depth=depth,
        source_type="task",
        source_id=task.id,
        title=event_title,
        summary=task.description,
        event_metadata={
            "task_id": task.task_id,
            "task_type": task.task_type,
            "action_type": task.action_type,
            "priority": task.priority,
            "function_name": task.function_name,
            "result_preview": task.result[:200] if task.result else None,
        },
        timestamp=task.last_run or task.created_at or datetime.now(timezone.utc),
        duration_ms=duration_ms,
        status=task.status,
    )


def normalize_tool_call_event(
    tool_call: MCPToolCallLog,
    db: Session,
    parent_event_id: Optional[str] = None,
    root_event_id: Optional[str] = None
) -> AgentEvent:
    """
    Convert an MCP tool call into a timeline event.
    
    Args:
        tool_call: MCPToolCallLog model instance
        db: Database session
        parent_event_id: Parent event ID for branching
        root_event_id: Root of the event thread
        
    Returns:
        AgentEvent instance
    """
    event_type = "tool_completed" if tool_call.success else "tool_failed"
    
    event_id = generate_event_id()
    if not root_event_id:
        root_event_id = event_id
    
    # Ensure title is always present
    event_title = f"Tool: {tool_call.tool_name}" if tool_call.tool_name else "Tool Call"
    
    return AgentEvent(
        event_id=event_id,
        ecosystem_id=tool_call.ecosystem_id,
        agent_id=tool_call.agent_id,
        category="tool",
        event_type=event_type,
        parent_event_id=parent_event_id,
        root_event_id=root_event_id,
        depth=1 if parent_event_id else 0,
        source_type="mcp_tool_call",
        source_id=tool_call.id,
        title=event_title,
        summary=f"{'Success' if tool_call.success else 'Failed'}: {tool_call.tool_name}",
        event_metadata={
            "tool_name": tool_call.tool_name,
            "arguments": tool_call.arguments,
            "result_preview": str(tool_call.result)[:200] if tool_call.result else None,
            "error_message": tool_call.error_message,
            "mcp_instance_id": tool_call.mcp_instance_id,
        },
        timestamp=tool_call.timestamp,
        duration_ms=tool_call.duration_ms,
        status="completed" if tool_call.success else "failed",
        trace_id=tool_call.trace_id,
    )


def normalize_log_entry_event(
    log_entry: LogEntry,
    *,
    ecosystem_fallback_id: int = 1,
    parent_event_id: Optional[str] = None,
    root_event_id: Optional[str] = None,
) -> AgentEvent:
    """
    Convert a LogEntry row into a timeline event.

    Intended for high-signal operational issues (e.g., MCP discovery failures),
    not as a generic log viewer.
    """
    event_id = generate_event_id()
    if not root_event_id:
        root_event_id = event_id

    eco_id = int(log_entry.ecosystem_id) if log_entry.ecosystem_id is not None else int(ecosystem_fallback_id)
    level = int(getattr(log_entry, "level", 0) or 0)
    status = "failed" if level >= 40 else "completed"

    ctx = log_entry.context if isinstance(log_entry.context, dict) else {}
    server_id = ctx.get("server_id")
    op = ctx.get("operation") or log_entry.operation_name

    title = "System log"
    if log_entry.category == "mcp" and server_id:
        title = f"MCP discovery error: server {server_id}"
    elif log_entry.category:
        title = f"{log_entry.category.upper()} log"

    return AgentEvent(
        event_id=event_id,
        ecosystem_id=eco_id,
        agent_id=log_entry.agent_id,
        category="system",
        event_type="error",
        parent_event_id=parent_event_id,
        root_event_id=root_event_id,
        depth=1 if parent_event_id else 0,
        source_type="log_entry",
        source_id=log_entry.id,
        title=title,
        summary=log_entry.message,
        event_metadata={
            "log_id": log_entry.log_id,
            "category": log_entry.category,
            "severity": log_entry.severity,
            "error_type": log_entry.error_type,
            "operation": op,
            "server_id": server_id,
            "logger": log_entry.logger,
            "context": ctx,
        },
        timestamp=log_entry.timestamp,
        duration_ms=int(log_entry.duration_ms) if getattr(log_entry, "duration_ms", None) else None,
        status=status,
        trace_id=log_entry.trace_id,
        span_id=log_entry.span_id,
    )


def normalize_memory_event(
    memory: AgentMemory,
    db: Session,
    event_type: str = "memory_saved"
) -> AgentEvent:
    """
    Convert an AgentMemory operation into a timeline event.
    
    Args:
        memory: AgentMemory model instance
        db: Database session
        event_type: Type of memory event (memory_saved, memory_recalled, memory_merged)
        
    Returns:
        AgentEvent instance
    """
    event_id = generate_event_id()
    
    # Ensure title is always present
    if memory.memory_category:
        event_title = f"Memory: {memory.memory_category}"
    else:
        event_title = "Memory Saved"
    
    return AgentEvent(
        event_id=event_id,
        ecosystem_id=memory.ecosystem_id,
        agent_id=memory.entity_id if memory.entity_type == "agent" else None,
        category="memory",
        event_type=event_type,
        parent_event_id=None,
        root_event_id=event_id,
        depth=0,
        source_type="agent_memory",
        source_id=memory.id,
        title=event_title,
        summary=memory.content[:200] + "..." if len(memory.content) > 200 else memory.content,
        event_metadata={
            "memory_id": memory.memory_id,
            "category": memory.memory_category,
            "importance": memory.importance_score,
            "accessed_count": memory.accessed_count,
        },
        timestamp=memory.created_at,
        status="completed",
    )


def normalize_document_event(
    ecosystem_document: EcosystemDocument,
    db: Session,
    event_type: str
) -> AgentEvent:
    """
    Convert an EcosystemDocument into a timeline event.
    """
    event_id = generate_event_id()
    title = f"Document: {ecosystem_document.filename}" if ecosystem_document.filename else "Document"

    summary = None
    if ecosystem_document.processing_status:
        summary = f"Status: {ecosystem_document.processing_status}"
    if ecosystem_document.vector_processing_status:
        summary = f"{summary or ''} Vector: {ecosystem_document.vector_processing_status}".strip()

    return AgentEvent(
        event_id=event_id,
        ecosystem_id=ecosystem_document.ecosystem_id,
        agent_id=None,
        category="document",
        event_type=event_type,
        parent_event_id=None,
        root_event_id=event_id,
        depth=0,
        source_type="document",
        source_id=ecosystem_document.id,
        title=title,
        summary=summary,
        event_metadata={
            "document_id": ecosystem_document.id,
            "filename": ecosystem_document.filename,
            "collection_id": ecosystem_document.collection_id,
            "mime_type": ecosystem_document.mime_type,
            "file_size_bytes": ecosystem_document.file_size_bytes,
            "processing_status": ecosystem_document.processing_status,
            "vector_processed": ecosystem_document.vector_processed,
            "vector_processing_status": ecosystem_document.vector_processing_status,
            "chunk_count": ecosystem_document.chunk_count,
            "total_tokens": ecosystem_document.total_tokens,
        },
        timestamp=ecosystem_document.uploaded_at or ecosystem_document.created_at or datetime.now(timezone.utc),
        duration_ms=None,
        status="completed",
    )


def normalize_content_event(
    content: Content,
    db: Session,
    event_type: str
) -> AgentEvent:
    """
    Convert a Content record into a timeline event.
    """
    event_id = generate_event_id()
    title = f"Content: {content.filename}" if content.filename else f"Content #{content.id}"

    summary = None
    if getattr(content, "vector_processing_status", None):
        summary = f"Vector: {content.vector_processing_status}"

    metadata: Dict[str, Any] = {
        "content_id": content.id,
        "filename": content.filename,
        "path": content.path,
        "category": getattr(content, "category", None),
        "category_id": getattr(content, "category_id", None),
        "vector_processing_status": getattr(content, "vector_processing_status", None),
        "vector_document_id": getattr(content, "vector_document_id", None),
        "vector_collection_id": getattr(content, "vector_collection_id", None),
        "vector_processed_at": getattr(content, "vector_processed_at", None).isoformat() if getattr(content, "vector_processed_at", None) else None,
        "vector_processing_error": getattr(content, "vector_processing_error", None),
    }
    if getattr(content, "conversation_id", None):
        metadata["conversation_id"] = content.conversation_id

    return AgentEvent(
        event_id=event_id,
        ecosystem_id=content.ecosystem_id,
        agent_id=content.agent_id,
        category="content",
        event_type=event_type,
        parent_event_id=None,
        root_event_id=event_id,
        depth=0,
        source_type="content",
        source_id=content.id,
        title=title,
        summary=summary,
        event_metadata=metadata,
        timestamp=content.uploaded_at or datetime.now(timezone.utc),
        duration_ms=None,
        status="completed",
    )


def normalize_summary_event(
    summary: Summary,
    db: Session,
    event_type: str
) -> AgentEvent:
    """
    Convert a Summary record into a timeline event.
    """
    event_id = generate_event_id()
    title = f"Summary: {summary.title}" if summary.title else f"Summary #{summary.id}"

    summary_text = None
    if getattr(summary, "summary", None):
        summary_text = summary.summary[:200] + "..." if len(summary.summary) > 200 else summary.summary

    return AgentEvent(
        event_id=event_id,
        ecosystem_id=summary.ecosystem_id,
        agent_id=getattr(summary, "generated_by_agent_id", None),
        category="summary",
        event_type=event_type,
        parent_event_id=None,
        root_event_id=event_id,
        depth=0,
        source_type="summary",
        source_id=summary.id,
        title=title,
        summary=summary_text,
        event_metadata={
            "summary_id": summary.id,
            "subject_type": getattr(summary, "subject_type", None),
            "subject_id": getattr(summary, "subject_id", None),
            "sentiment": getattr(summary, "sentiment", None),
            "status": getattr(summary, "status", None),
            "category": getattr(summary, "category", None),
            "tags": getattr(summary, "tags", None),
            "confidence": getattr(summary, "confidence", None),
            "generation_method": getattr(summary, "generation_method", None),
        },
        timestamp=summary.created_at or datetime.now(timezone.utc),
        duration_ms=None,
        status="completed",
    )


def normalize_notification_event(
    notification: Notification,
    db: Session,
    event_type: str
) -> AgentEvent:
    """
    Convert a Notification record into a timeline event.
    """
    event_id = generate_event_id()
    title = f"Notification: {notification.title}" if notification.title else f"Notification #{notification.id}"

    message = getattr(notification, "message", None)
    message_preview = None
    if message:
        message_preview = message[:200] + "..." if len(message) > 200 else message

    return AgentEvent(
        event_id=event_id,
        ecosystem_id=notification.ecosystem_id,
        agent_id=getattr(notification, "agent_id", None),
        category="notification",
        event_type=event_type,
        parent_event_id=None,
        root_event_id=event_id,
        depth=0,
        source_type="notification",
        source_id=notification.id,
        title=title,
        summary=message_preview,
        event_metadata={
            "notification_id": notification.id,
            "type": getattr(notification, "type", None),
            "category": getattr(notification, "category", None),
            "priority": getattr(notification, "priority", None),
            "user_id": getattr(notification, "user_id", None),
            "agent_id": getattr(notification, "agent_id", None),
            "action_url": getattr(notification, "action_url", None),
            "is_read": getattr(notification, "is_read", None),
            "is_archived": getattr(notification, "is_archived", None),
        },
        timestamp=notification.created_at or datetime.now(timezone.utc),
        duration_ms=None,
        status="completed",
    )


def normalize_avatar_event(
    avatar: AgentAvatar,
    db: Session,
    event_type: str
) -> AgentEvent:
    """
    Convert an AgentAvatar record into a timeline event.
    """
    event_id = generate_event_id()
    title = f"Avatar: {avatar.avatar_type}" if avatar.avatar_type else "Avatar"

    return AgentEvent(
        event_id=event_id,
        ecosystem_id=avatar.ecosystem_id,
        agent_id=avatar.agent_id,
        category="avatar",
        event_type=event_type,
        parent_event_id=None,
        root_event_id=event_id,
        depth=0,
        source_type="agent_avatar",
        source_id=avatar.id,
        title=title,
        summary=f"Status: {avatar.processing_status}" if getattr(avatar, "processing_status", None) else None,
        event_metadata={
            "avatar_id": avatar.id,
            "avatar_type": getattr(avatar, "avatar_type", None),
            "design_type": getattr(avatar, "design_type", None),
            "designed_by_agent": getattr(avatar, "designed_by_agent", None),
            "generation_provider": getattr(avatar, "generation_provider", None),
            "processing_status": getattr(avatar, "processing_status", None),
            "is_active": getattr(avatar, "is_active", None),
        },
        timestamp=avatar.created_at or datetime.now(timezone.utc),
        duration_ms=None,
        status="completed",
    )


def normalize_degradation_event(
    degradation_event: DegradationEvent,
    db: Session,
) -> AgentEvent:
    """
    Convert a DegradationEvent into a timeline event.

    Maps degradation state transitions into the unified event backbone.

    Args:
        degradation_event: DegradationEvent model instance
        db: Database session

    Returns:
        AgentEvent instance
    """
    event_id = generate_event_id()

    # Determine ecosystem_id and agent_id from scope/entity_id
    ecosystem_id = None
    agent_id = None

    if degradation_event.scope == "agent":
        agent_id = degradation_event.entity_id
        # Look up the agent's ecosystem
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if agent:
            ecosystem_id = agent.ecosystem_id
    elif degradation_event.scope == "ecosystem":
        ecosystem_id = degradation_event.entity_id
    elif degradation_event.scope == "platform":
        # Platform-level events go to admin ecosystem
        ecosystem_id = ADMIN_ECOSYSTEM_ID

    # Default to admin ecosystem if we couldn't determine
    if ecosystem_id is None:
        ecosystem_id = ADMIN_ECOSYSTEM_ID

    # Map event_type to our unified event types
    event_type_mapping = {
        "degradation": "degradation.entity_degraded",
        "escalation": "degradation.entity_disabled",
        "recovery": "degradation.entity_recovered",
        "manual_override": "degradation.entity_recovered",
    }
    event_type = event_type_mapping.get(
        degradation_event.event_type,
        f"degradation.{degradation_event.event_type}"
    )

    # Determine severity based on new_status
    severity_mapping = {
        "disabled": "error",
        "degraded": "warning",
        "maintenance": "warning",
        "healthy": "info",
    }
    severity = severity_mapping.get(degradation_event.new_status, "info")

    # Build title
    scope_display = degradation_event.scope.capitalize()
    if degradation_event.scope == "agent" and agent_id:
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if agent:
            scope_display = f"Agent {agent.name}"
    elif degradation_event.scope == "ecosystem" and ecosystem_id:
        eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if eco:
            scope_display = f"Ecosystem {eco.name}"

    title = f"{scope_display}: {degradation_event.previous_status or 'unknown'} → {degradation_event.new_status}"

    return AgentEvent(
        event_id=event_id,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        category="degradation",
        event_type=event_type,
        parent_event_id=None,
        root_event_id=event_id,
        depth=0,
        source_type="degradation_event",
        source_id=degradation_event.id,
        title=title,
        summary=degradation_event.reason,
        event_metadata={
            "scope": degradation_event.scope,
            "entity_id": degradation_event.entity_id,
            "subscription_scope_type": "degradation_scope",
            "subscription_scope_id": degradation_event.entity_id or ADMIN_ECOSYSTEM_ID,
            "subscription_target_kinds": ["admin_degradation_stream"],
            "subscription_target_label": scope_display,
            "previous_status": degradation_event.previous_status,
            "new_status": degradation_event.new_status,
            "original_event_type": degradation_event.event_type,
            "triggered_by": degradation_event.triggered_by,
            "threshold_key": degradation_event.threshold_key,
            "threshold_value": degradation_event.threshold_value,
            "actual_value": degradation_event.actual_value,
            "metrics_snapshot": degradation_event.metrics_snapshot,
            "actor_type": degradation_event.actor_type,
            "actor_id": degradation_event.actor_id,
            "severity": severity,  # Stored in metadata since AgentEvent doesn't have severity column
        },
        timestamp=degradation_event.created_at,
        duration_ms=None,
        status="completed",
    )


def normalize_vector_event(
    operation_type: str,
    metadata: Dict[str, Any],
    db: Session,
) -> AgentEvent:
    """
    Convert a vector operation into a generic timeline event.
    """
    event_id = generate_event_id()
    ecosystem_id = metadata.get("ecosystem_id")
    if ecosystem_id is None:
        raise ValueError("Vector event metadata must include ecosystem_id")

    agent_id = metadata.get("agent_id")
    title = f"Vector: {operation_type}"
    summary = metadata.get("summary")

    return AgentEvent(
        event_id=event_id,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        category="vector",
        event_type=operation_type,
        parent_event_id=metadata.get("parent_event_id"),
        root_event_id=metadata.get("root_event_id") or event_id,
        depth=metadata.get("depth", 0),
        source_type="vector_operation",
        source_id=metadata.get("source_id"),
        title=title,
        summary=summary,
        event_metadata=metadata,
        timestamp=metadata.get("timestamp") or datetime.now(timezone.utc),
        duration_ms=metadata.get("duration_ms"),
        status=metadata.get("status", "completed"),
    )


def capture_agent_snapshot(agent_id: int, db: Session) -> Dict[str, Any]:
    """
    Capture current state of an agent for timeline events.

    Routes the agent fields (tools, capabilities) through `AgentSnapshot.build_minimal`
    so this stays in lockstep with the canonical SNAPSHOT_FIELDS schema —
    the original body of this function was a parallel implementation that
    read raw ORM columns and would silently drift if those columns were
    ever renamed or restructured.

    Quota and focus_status remain timeline-specific: they're operational
    state (action points consumed, current focus target), not part of the
    agent's identity / configuration. They stay loaded here rather than
    being pulled into the snapshot schema.

    Args:
        agent_id: Agent ID to capture snapshot for
        db: Database session

    Returns:
        Dictionary containing agent state snapshot. Shape preserved
        byte-compatible with the legacy implementation so AgentEvent rows
        already in `timeline_events` keep parsing.
    """
    from modules.snapshots import AgentSnapshot

    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        return {}

    snap = AgentSnapshot.build_minimal(db, agent)

    # Get quota info (timeline-specific operational state)
    quota = db.query(AgentQuota).filter(AgentQuota.agent_id == agent_id).first()

    # Get focus status (timeline-specific operational state)
    focus = db.query(FocusStatus).filter(
        FocusStatus.entity_type == "agent",
        FocusStatus.entity_id == agent_id
    ).order_by(desc(FocusStatus.created_at)).first()

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "status": agent.status if hasattr(agent, 'status') else "active",
        # Agent identity fields come from the canonical snapshot's raw layer
        # (SNAPSHOT_FIELDS["agent"]) — renames to the underlying columns
        # picked up automatically instead of silently drifting.
        "tools": snap.raw.get("tools") or [],
        "capabilities": snap.raw.get("capabilities") or [],
        "quota": {
            "current_points": quota.current_action_points if quota else None,
            "max_points": quota.max_action_points if quota else None,
            "actions_today": quota.actions_today if quota else None,
        } if quota else None,
        "focus_status": {
            "type": focus.focus_type if focus else "idle",
            "entity_type": focus.target_type if focus else None,
            "entity_id": focus.target_id if focus else None,
        } if focus else {"type": "idle"},
    }


def emit_timeline_event(
    event_type: str,
    ecosystem_id: int,
    agent_id: Optional[int],
    title: str,
    summary: Optional[str] = None,
    source_type: Optional[str] = None,
    source_id: Optional[int] = None,
    parent_event_id: Optional[str] = None,
    root_event_id: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    duration_ms: Optional[int] = None,
    status: str = "completed",
    include_snapshot: bool = False,
    db: Session = None,
) -> Optional[AgentEvent]:
    """
    Emit a new timeline event.
    
    This is the primary API for creating timeline events from other modules.
    
    Args:
        event_type: Type of event (e.g., "message_received", "task_completed")
        ecosystem_id: Ecosystem ID
        agent_id: Agent ID (optional for ecosystem-level events)
        title: Short title for the event
        summary: Longer description
        source_type: Type of source entity (message, task, etc.)
        source_id: ID of source entity
        parent_event_id: Parent event for branching
        root_event_id: Root of the event thread
        metadata: Additional event data
        duration_ms: Duration of the operation
        status: Event status (pending, running, completed, failed)
        include_snapshot: Whether to capture agent state snapshot
        db: Database session (required to persist)
        
    Returns:
        Created AgentEvent or None if db not provided
    """
    # Determine category from event type
    category = None
    for cat, types in EVENT_CATEGORIES.items():
        if event_type in types:
            category = cat
            break
    
    if not category:
        category = "system"
        logger.warning(f"Unknown event type '{event_type}', defaulting to 'system' category")
    
    event_id = generate_event_id()
    if not root_event_id:
        root_event_id = event_id
    
    # Capture snapshot if requested
    agent_snapshot = None
    if include_snapshot and agent_id and db:
        agent_snapshot = capture_agent_snapshot(agent_id, db)
    
    # Ensure title is always present (use aliasing if needed)
    event_title = title
    if not event_title:
        if summary:
            # Use summary as title if available
            event_title = summary[:80] + "..." if len(summary) > 80 else summary
        else:
            # Fallback to event type formatted
            event_title = event_type.replace("_", " ").title()
    
    event = AgentEvent(
        event_id=event_id,
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        category=category,
        event_type=event_type,
        parent_event_id=parent_event_id,
        root_event_id=root_event_id,
        depth=1 if parent_event_id else 0,
        source_type=source_type,
        source_id=source_id,
        title=event_title,
        summary=summary,
        event_metadata=metadata or {},
        agent_snapshot=agent_snapshot,
        timestamp=datetime.now(timezone.utc),
        duration_ms=duration_ms,
        status=status,
    )
    
    if db:
        db.add(event)
        db.commit()
        db.refresh(event)
        
        # Broadcast to WebSocket clients (async, fire and forget)
        try:
            from modules.timeline.broadcaster import broadcast_event_sync
            # IMPORTANT: broadcast dict payload, not ORM instance (avoids DetachedInstanceError)
            broadcast_event_sync(event.to_dict())
        except Exception as e:
            logger.debug(f"Could not broadcast event: {e}")
    
    return event


class EventAggregator:
    """
    Aggregates events from multiple source tables into the AgentEvent table.
    
    Can be run as a background task to backfill historical events or
    called on-demand to ensure recent events are aggregated.
    """
    
    def __init__(self, db: Session):
        self.db = db
    
    def aggregate_recent_events(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        since: Optional[datetime] = None,
        limit: int = 1000
    ) -> Dict[str, int]:
        """
        Aggregate recent events from source tables.
        
        Args:
            ecosystem_id: Filter to specific ecosystem
            agent_id: Filter to specific agent
            since: Only aggregate events since this time
            limit: Maximum events to process
            
        Returns:
            Dictionary with counts of events processed by category
        """
        if not since:
            since = datetime.now(timezone.utc) - timedelta(hours=24)
        
        counts = {
            "messages": 0,
            "tasks": 0,
            "tool_calls": 0,
            "logs": 0,
            "documents": 0,
            "content": 0,
            "summaries": 0,
            "memories": 0,
            "notifications": 0,
            "avatars": 0,
            "degradation": 0,
            "total": 0,
        }
        
        # Aggregate messages
        message_count = self._aggregate_messages(ecosystem_id, agent_id, since, limit)
        counts["messages"] = message_count
        counts["total"] += message_count
        
        # Aggregate tasks
        task_count = self._aggregate_tasks(ecosystem_id, agent_id, since, limit)
        counts["tasks"] = task_count
        counts["total"] += task_count
        
        # Aggregate tool calls
        tool_count = self._aggregate_tool_calls(ecosystem_id, agent_id, since, limit)
        counts["tool_calls"] = tool_count
        counts["total"] += tool_count

        # Aggregate high-signal log entries (e.g. MCP discovery failures)
        log_count = self._aggregate_log_entries(ecosystem_id, agent_id, since, limit)
        counts["logs"] = log_count
        counts["total"] += log_count

        # Aggregate documents
        doc_count = self._aggregate_documents(ecosystem_id, agent_id, since, limit)
        counts["documents"] = doc_count
        counts["total"] += doc_count

        # Aggregate content uploads/status
        content_count = self._aggregate_content(ecosystem_id, agent_id, since, limit)
        counts["content"] = content_count
        counts["total"] += content_count

        # Aggregate summaries
        summary_count = self._aggregate_summaries(ecosystem_id, agent_id, since, limit)
        counts["summaries"] = summary_count
        counts["total"] += summary_count

        # Aggregate memories
        memory_count = self._aggregate_memories(ecosystem_id, agent_id, since, limit)
        counts["memories"] = memory_count
        counts["total"] += memory_count

        # Aggregate notifications
        notification_count = self._aggregate_notifications(ecosystem_id, agent_id, since, limit)
        counts["notifications"] = notification_count
        counts["total"] += notification_count

        # Aggregate avatars
        avatar_count = self._aggregate_avatars(ecosystem_id, agent_id, since, limit)
        counts["avatars"] = avatar_count
        counts["total"] += avatar_count

        # Aggregate degradation events (unified event backbone)
        degradation_count = self._aggregate_degradation_events(ecosystem_id, agent_id, since, limit)
        counts["degradation"] = degradation_count
        counts["total"] += degradation_count

        logger.info(f"Aggregated {counts['total']} events: {counts}")
        return counts
    
    def _aggregate_messages(
        self,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        since: datetime,
        limit: int
    ) -> int:
        """Aggregate message events."""
        query = self.db.query(Message).join(Conversation).filter(
            Message.created_at >= since
        )
        
        if ecosystem_id:
            query = query.filter(Conversation.ecosystem_id == ecosystem_id)
        if agent_id:
            query = query.filter(Conversation.agent_id == agent_id)
        
        # Exclude already aggregated messages
        existing_ids = self.db.query(AgentEvent.source_id).filter(
            AgentEvent.source_type == "message"
        ).subquery()
        query = query.filter(~Message.id.in_(existing_ids))
        
        messages = query.order_by(Message.created_at).limit(limit).all()
        
        count = 0
        for message in messages:
            events = normalize_message_events(message, self.db)
            for event in events:
                self.db.add(event)
            count += len(events)
        
        if count > 0:
            self.db.commit()
        
        return count
    
    def _aggregate_tasks(
        self,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        since: datetime,
        limit: int
    ) -> int:
        """Aggregate task events."""
        query = self.db.query(Task).filter(
            or_(
                Task.created_at >= since,
                Task.updated_at >= since
            )
        )
        
        if ecosystem_id:
            query = query.filter(Task.ecosystem_id == ecosystem_id)
        if agent_id:
            query = query.filter(
                or_(
                    Task.target_agent_id == agent_id,
                    Task.created_by_agent_id == agent_id
                )
            )
        
        # Exclude already aggregated tasks
        existing_ids = self.db.query(AgentEvent.source_id).filter(
            AgentEvent.source_type == "task"
        ).subquery()
        query = query.filter(~Task.id.in_(existing_ids))
        
        tasks = query.order_by(Task.created_at).limit(limit).all()
        
        count = 0
        for task in tasks:
            event = normalize_task_event(task, self.db)
            self.db.add(event)
            count += 1
        
        if count > 0:
            self.db.commit()
        
        return count
    
    def _aggregate_tool_calls(
        self,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        since: datetime,
        limit: int
    ) -> int:
        """Aggregate MCP tool call events."""
        query = self.db.query(MCPToolCallLog).filter(
            MCPToolCallLog.timestamp >= since
        )
        
        if ecosystem_id:
            query = query.filter(MCPToolCallLog.ecosystem_id == ecosystem_id)
        if agent_id:
            query = query.filter(MCPToolCallLog.agent_id == agent_id)
        
        # Exclude already aggregated tool calls
        existing_ids = self.db.query(AgentEvent.source_id).filter(
            AgentEvent.source_type == "mcp_tool_call"
        ).subquery()
        query = query.filter(~MCPToolCallLog.id.in_(existing_ids))
        
        tool_calls = query.order_by(MCPToolCallLog.timestamp).limit(limit).all()
        
        count = 0
        for tool_call in tool_calls:
            event = normalize_tool_call_event(tool_call, self.db)
            self.db.add(event)
            count += 1
        
        if count > 0:
            self.db.commit()
        
        return count

    def _aggregate_log_entries(
        self,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        since: datetime,
        limit: int,
    ) -> int:
        """
        Aggregate selected LogEntry rows into timeline events.

        Narrow scope to avoid turning the timeline into a generic log viewer.
        Currently: MCP discovery failures (category='mcp', level>=ERROR, operation starts with 'discover').
        """
        query = self.db.query(LogEntry).filter(LogEntry.timestamp >= since)
        query = query.filter(LogEntry.category == "mcp").filter(LogEntry.level >= 40)

        if ecosystem_id:
            if int(ecosystem_id) == ADMIN_ECOSYSTEM_ID:
                query = query.filter(or_(LogEntry.ecosystem_id == ecosystem_id, LogEntry.ecosystem_id.is_(None)))
            else:
                query = query.filter(LogEntry.ecosystem_id == ecosystem_id)

        if agent_id:
            query = query.filter(LogEntry.agent_id == agent_id)

        existing_ids = self.db.query(AgentEvent.source_id).filter(
            AgentEvent.source_type == "log_entry"
        ).subquery()
        query = query.filter(~LogEntry.id.in_(existing_ids))

        rows = query.order_by(LogEntry.timestamp).limit(limit).all()

        def _is_discovery_row(le: LogEntry) -> bool:
            ctx = le.context if isinstance(le.context, dict) else {}
            op = (ctx.get("operation") or le.operation_name or "").lower()
            return op.startswith("discover") or op in {"discover_tools", "discover_and_sync_tools"}

        count = 0
        for le in rows:
            if not _is_discovery_row(le):
                continue
            event = normalize_log_entry_event(le, ecosystem_fallback_id=1)
            self.db.add(event)
            count += 1

        if count > 0:
            self.db.commit()

        return count

    def _aggregate_documents(
        self,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        since: datetime,
        limit: int
    ) -> int:
        """Aggregate ecosystem document events (RAG documents)."""
        # Documents are ecosystem-scoped; agent_id filter cannot be applied reliably.
        query = self.db.query(EcosystemDocument).filter(
            or_(
                EcosystemDocument.uploaded_at >= since,
                EcosystemDocument.created_at >= since,
                EcosystemDocument.updated_at >= since,
            )
        )

        if ecosystem_id:
            query = query.filter(EcosystemDocument.ecosystem_id == ecosystem_id)

        # Exclude already aggregated document rows
        existing_ids = self.db.query(AgentEvent.source_id).filter(
            AgentEvent.source_type == "document"
        ).subquery()
        query = query.filter(~EcosystemDocument.id.in_(existing_ids))

        documents = query.order_by(EcosystemDocument.uploaded_at.desc()).limit(limit).all()

        count = 0
        for doc in documents:
            # Best-effort event type inference for backfill
            inferred_event_type = "document_uploaded"
            if getattr(doc, "vector_processed", False) or getattr(doc, "vector_processing_status", "") in ["completed", "indexed", "ready"]:
                inferred_event_type = "document_indexed"
            elif getattr(doc, "chunk_count", 0) and getattr(doc, "chunk_count", 0) > 0:
                inferred_event_type = "document_chunked"
            elif getattr(doc, "processed_at", None) or getattr(doc, "processing_status", "") in ["processed", "ready"]:
                inferred_event_type = "document_processed"

            event = normalize_document_event(doc, self.db, inferred_event_type)
            self.db.add(event)
            count += 1

        if count > 0:
            self.db.commit()

        return count

    def _aggregate_content(
        self,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        since: datetime,
        limit: int
    ) -> int:
        """Aggregate content upload/vectorization events."""
        query = self.db.query(Content).filter(Content.uploaded_at >= since)

        if ecosystem_id:
            query = query.filter(Content.ecosystem_id == ecosystem_id)
        if agent_id:
            query = query.filter(Content.agent_id == agent_id)

        existing_ids = self.db.query(AgentEvent.source_id).filter(
            AgentEvent.source_type == "content"
        ).subquery()
        query = query.filter(~Content.id.in_(existing_ids))

        items = query.order_by(Content.uploaded_at.desc()).limit(limit).all()

        count = 0
        for item in items:
            inferred_event_type = "content_uploaded"
            status = getattr(item, "vector_processing_status", None)
            if status in ["completed", "done"] or getattr(item, "vector_document_id", None) is not None:
                inferred_event_type = "content_vectorized"
            elif status in ["processing", "queued", "pending"]:
                inferred_event_type = "content_processed"

            event = normalize_content_event(item, self.db, inferred_event_type)
            self.db.add(event)
            count += 1

        if count > 0:
            self.db.commit()

        return count

    def _aggregate_summaries(
        self,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        since: datetime,
        limit: int
    ) -> int:
        """Aggregate summary creation/update events."""
        query = self.db.query(Summary).filter(
            or_(
                Summary.created_at >= since,
                Summary.updated_at >= since,
            )
        )

        if ecosystem_id:
            query = query.filter(Summary.ecosystem_id == ecosystem_id)
        if agent_id:
            query = query.filter(Summary.generated_by_agent_id == agent_id)

        existing_ids = self.db.query(AgentEvent.source_id).filter(
            AgentEvent.source_type == "summary"
        ).subquery()
        query = query.filter(~Summary.id.in_(existing_ids))

        summaries = query.order_by(Summary.created_at.desc()).limit(limit).all()

        count = 0
        for s in summaries:
            inferred_event_type = "summary_generated"
            if getattr(s, "version", 1) and getattr(s, "version", 1) > 1:
                inferred_event_type = "summary_updated"
            event = normalize_summary_event(s, self.db, inferred_event_type)
            self.db.add(event)
            count += 1

        if count > 0:
            self.db.commit()

        return count

    def _aggregate_memories(
        self,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        since: datetime,
        limit: int
    ) -> int:
        """Aggregate agent memory creation events."""
        query = self.db.query(AgentMemory).filter(AgentMemory.created_at >= since)

        if ecosystem_id:
            query = query.filter(AgentMemory.ecosystem_id == ecosystem_id)
        if agent_id:
            query = query.filter(and_(AgentMemory.entity_type == "agent", AgentMemory.entity_id == agent_id))

        existing_ids = self.db.query(AgentEvent.source_id).filter(
            AgentEvent.source_type == "agent_memory"
        ).subquery()
        query = query.filter(~AgentMemory.id.in_(existing_ids))

        memories = query.order_by(AgentMemory.created_at.desc()).limit(limit).all()

        count = 0
        for mem in memories:
            event = normalize_memory_event(mem, self.db, event_type="memory_saved")
            self.db.add(event)
            count += 1

        if count > 0:
            self.db.commit()

        return count

    def _aggregate_notifications(
        self,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        since: datetime,
        limit: int
    ) -> int:
        """Aggregate notification creation/state events."""
        query = self.db.query(Notification).filter(Notification.created_at >= since)

        if ecosystem_id:
            query = query.filter(Notification.ecosystem_id == ecosystem_id)
        if agent_id:
            query = query.filter(Notification.agent_id == agent_id)

        existing_ids = self.db.query(AgentEvent.source_id).filter(
            AgentEvent.source_type == "notification"
        ).subquery()
        query = query.filter(~Notification.id.in_(existing_ids))

        notifications = query.order_by(Notification.created_at.desc()).limit(limit).all()

        count = 0
        for n in notifications:
            inferred_event_type = "notification_created"
            if getattr(n, "is_archived", False):
                inferred_event_type = "notification_archived"
            elif getattr(n, "is_read", False):
                inferred_event_type = "notification_read"
            event = normalize_notification_event(n, self.db, inferred_event_type)
            self.db.add(event)
            count += 1

        if count > 0:
            self.db.commit()

        return count

    def _aggregate_avatars(
        self,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        since: datetime,
        limit: int
    ) -> int:
        """Aggregate agent avatar creation events."""
        query = self.db.query(AgentAvatar).filter(
            or_(
                AgentAvatar.created_at >= since,
                AgentAvatar.updated_at >= since,
            )
        )

        if ecosystem_id:
            query = query.filter(AgentAvatar.ecosystem_id == ecosystem_id)
        if agent_id:
            query = query.filter(AgentAvatar.agent_id == agent_id)

        existing_ids = self.db.query(AgentEvent.source_id).filter(
            AgentEvent.source_type == "agent_avatar"
        ).subquery()
        query = query.filter(~AgentAvatar.id.in_(existing_ids))

        avatars = query.order_by(AgentAvatar.created_at.desc()).limit(limit).all()

        count = 0
        for a in avatars:
            inferred_event_type = "avatar_generated"
            if getattr(a, "is_active", False) and getattr(a, "updated_at", None):
                inferred_event_type = "avatar_activated"
            event = normalize_avatar_event(a, self.db, inferred_event_type)
            self.db.add(event)
            count += 1

        if count > 0:
            self.db.commit()

        return count

    def _aggregate_degradation_events(
        self,
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        since: datetime,
        limit: int
    ) -> int:
        """
        Aggregate degradation events into the unified timeline.

        Normalizes DegradationEvent records (degradation/recovery state transitions)
        into AgentEvent format for timeline queries and causal chain analysis.
        """
        query = self.db.query(DegradationEvent).filter(
            DegradationEvent.created_at >= since
        )

        # Filter by scope if ecosystem_id or agent_id provided
        if ecosystem_id and agent_id:
            # Agent-specific filter
            query = query.filter(
                and_(
                    DegradationEvent.scope == "agent",
                    DegradationEvent.entity_id == agent_id
                )
            )
        elif ecosystem_id:
            # Ecosystem-level: include ecosystem events and agent events for agents in this ecosystem
            agent_ids_in_ecosystem = self.db.query(Agent.id).filter(
                Agent.ecosystem_id == ecosystem_id
            ).subquery()
            query = query.filter(
                or_(
                    and_(
                        DegradationEvent.scope == "ecosystem",
                        DegradationEvent.entity_id == ecosystem_id
                    ),
                    and_(
                        DegradationEvent.scope == "agent",
                        DegradationEvent.entity_id.in_(agent_ids_in_ecosystem)
                    ),
                    DegradationEvent.scope == "platform"  # Platform events visible to all
                )
            )
        elif agent_id:
            # Just agent filter
            query = query.filter(
                and_(
                    DegradationEvent.scope == "agent",
                    DegradationEvent.entity_id == agent_id
                )
            )

        # Exclude already aggregated
        existing_ids = self.db.query(AgentEvent.source_id).filter(
            AgentEvent.source_type == "degradation_event"
        ).subquery()
        query = query.filter(~DegradationEvent.id.in_(existing_ids))

        degradation_events = query.order_by(DegradationEvent.created_at.desc()).limit(limit).all()

        count = 0
        for de in degradation_events:
            event = normalize_degradation_event(de, self.db)
            self.db.add(event)
            count += 1

        if count > 0:
            self.db.commit()

        return count

    def get_timeline(
        self,
        ecosystem_id: int,
        agent_id: Optional[int] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        categories: Optional[List[str]] = None,
        limit: int = 100,
        offset: int = 0,
        include_children: bool = True
    ) -> List[AgentEvent]:
        """
        Get timeline events for an agent or ecosystem.
        
        Args:
            ecosystem_id: Ecosystem ID
            agent_id: Agent ID (optional, shows all agents if not specified)
            start_time: Start of time range
            end_time: End of time range
            categories: Filter by categories
            limit: Maximum events to return
            offset: Pagination offset
            include_children: Include child events (branches)
            
        Returns:
            List of AgentEvent instances
        """
        query = self.db.query(AgentEvent).filter(
            AgentEvent.ecosystem_id == ecosystem_id
        )
        
        if agent_id:
            query = query.filter(AgentEvent.agent_id == agent_id)
        
        if start_time:
            query = query.filter(AgentEvent.timestamp >= start_time)
        
        if end_time:
            query = query.filter(AgentEvent.timestamp <= end_time)
        
        if categories:
            query = query.filter(AgentEvent.category.in_(categories))
        
        if not include_children:
            # Only get root events
            query = query.filter(AgentEvent.depth == 0)
        
        events = query.order_by(desc(AgentEvent.timestamp)).offset(offset).limit(limit).all()
        
        return events
    
    def get_event_tree(self, root_event_id: str) -> List[AgentEvent]:
        """
        Get all events in a thread (root and all descendants).
        
        Args:
            root_event_id: Root event ID
            
        Returns:
            List of AgentEvent instances in the tree
        """
        events = self.db.query(AgentEvent).filter(
            AgentEvent.root_event_id == root_event_id
        ).order_by(AgentEvent.timestamp).all()
        
        return events

