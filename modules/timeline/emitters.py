"""
Timeline Event Emitters

Convenience functions for emitting timeline events from various code paths.
These are fire-and-forget operations that don't block the main flow.
"""

import logging
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List

from sqlalchemy.orm import Session

from modules.models import (
    AgentEvent,
    Message,
    Task,
    MCPToolCallLog,
    Conversation,
    Agent,
    Content,
    EcosystemDocument,
    Summary,
    Notification,
    AgentAvatar,
)

logger = logging.getLogger(__name__)


SCOPED_EVENT_TARGETS: Dict[str, Dict[str, Any]] = {
    "workflow_execution": {
        "target_scope_type": "workflow",
        "target_kinds": ["workflow_updates"],
    },
    "workflow": {
        "target_scope_type": "workflow",
        "target_kinds": ["workflow_updates"],
    },
    "workflow_approval": {
        "target_scope_type": "workflow",
        "target_kinds": ["workflow_approvals"],
    },
    "job_template": {
        "target_scope_type": "job_template",
        "target_kinds": ["job_updates"],
    },
    "job_install": {
        "target_scope_type": "job_install",
        "target_kinds": ["job_install_updates"],
    },
    "agent_job_assignment": {
        "target_scope_type": "job_install",
        "target_kinds": ["job_install_updates"],
    },
    "internal_issue": {
        "target_scope_type": "internal_issue",
        "target_kinds": ["issue_updates"],
    },
    "mcp_server_definition": {
        "target_scope_type": "mcp_server_definition",
        "target_kinds": ["mcp_server_updates"],
    },
    "mcp_server_instance": {
        "target_scope_type": "mcp_server_instance",
        "target_kinds": ["mcp_instance_health"],
    },
    "mcp_discovered_tool": {
        "target_scope_type": "mcp_server_definition",
        "target_kinds": ["mcp_server_updates"],
    },
    "mcp_oauth_event": {
        "target_scope_type": "mcp_server_instance",
        "target_kinds": ["mcp_instance_health"],
    },
    "mcp_task": {
        "target_scope_type": "mcp_server_instance",
        "target_kinds": ["mcp_instance_health"],
    },
    "degradation_event": {
        "target_scope_type": "degradation_scope",
        "target_kinds": ["admin_degradation_stream"],
    },
}


def emit_message_event(
    db: Session,
    message: Message,
    conversation: Conversation,
    include_snapshot: bool = False
) -> Optional[str]:
    """
    Emit timeline event for a message.
    
    Args:
        db: Database session
        message: Message that was sent
        conversation: Parent conversation
        include_snapshot: Whether to capture agent snapshot
        
    Returns:
        Event ID or None if emission failed
    """
    try:
        from modules.timeline.event_aggregator import emit_timeline_event
        
        # Determine event type
        if message.sender_type == "user":
            event_type = "message_sent"
            title = "User message"
        else:
            event_type = "message_received"
            title = "Agent response"
        
        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=conversation.ecosystem_id,
            agent_id=conversation.agent_id,
            title=title,
            summary=message.content[:200] + "..." if len(message.content) > 200 else message.content,
            source_type="message",
            source_id=message.id,
            metadata={
                "conversation_id": conversation.id,
                "sender": message.sender,
                "role": message.role,
                "tokens_used": message.tokens_used,
                "model_used": message.model_used,
                "response_time_ms": message.response_time_ms,
                "has_tool_calls": message.has_tool_calls,
            },
            duration_ms=message.response_time_ms,
            status="completed",
            include_snapshot=include_snapshot,
            db=db,
        )
        
        return event.event_id if event else None
        
    except Exception as e:
        logger.warning(f"Failed to emit message event: {e}")
        return None


def emit_task_event(
    db: Session,
    task: Task,
    event_type: str = None,
    include_snapshot: bool = False
) -> Optional[str]:
    """
    Emit timeline event for a task status change.
    
    Args:
        db: Database session
        task: Task that changed
        event_type: Override event type (auto-detected from status if None)
        include_snapshot: Whether to capture agent snapshot
        
    Returns:
        Event ID or None if emission failed
    """
    try:
        from modules.timeline.event_aggregator import emit_timeline_event
        
        # Determine event type from task status
        if not event_type:
            status_to_event = {
                "scheduled": "task_created",
                "pending": "task_created",
                "running": "task_started",
                "completed": "task_completed",
                "failed": "task_failed",
            }
            event_type = status_to_event.get(task.status, "task_created")
        
        # Calculate duration
        duration_ms = None
        if task.last_run and task.updated_at:
            duration_ms = int((task.updated_at - task.last_run).total_seconds() * 1000)
        
        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=task.ecosystem_id,
            agent_id=task.target_agent_id or task.created_by_agent_id,
            title=task.description[:100] if task.description else f"Task {task.task_id[:8]}",
            summary=task.description,
            source_type="task",
            source_id=task.id,
            metadata={
                "task_id": task.task_id,
                "task_type": task.task_type,
                "action_type": task.action_type,
                "priority": task.priority,
                "function_name": task.function_name,
                "result_preview": task.result[:200] if task.result else None,
            },
            duration_ms=duration_ms,
            status=task.status,
            include_snapshot=include_snapshot,
            db=db,
        )
        
        return event.event_id if event else None
        
    except Exception as e:
        logger.warning(f"Failed to emit task event: {e}")
        return None


def emit_tool_call_event(
    db: Session,
    tool_call: MCPToolCallLog,
    parent_event_id: Optional[str] = None,
    include_snapshot: bool = False
) -> Optional[str]:
    """
    Emit timeline event for a tool call.
    
    Args:
        db: Database session
        tool_call: MCP tool call log entry
        parent_event_id: Parent event if this was triggered by another event
        include_snapshot: Whether to capture agent snapshot
        
    Returns:
        Event ID or None if emission failed
    """
    try:
        from modules.timeline.event_aggregator import emit_timeline_event
        
        event_type = "tool_completed" if tool_call.success else "tool_failed"
        
        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=tool_call.ecosystem_id,
            agent_id=tool_call.agent_id,
            title=f"Tool: {tool_call.tool_name}",
            summary=f"{'Success' if tool_call.success else 'Failed'}: {tool_call.tool_name}",
            source_type="mcp_tool_call",
            source_id=tool_call.id,
            parent_event_id=parent_event_id,
            metadata={
                "tool_name": tool_call.tool_name,
                "arguments": tool_call.arguments,
                "result_preview": str(tool_call.result)[:200] if tool_call.result else None,
                "error_message": tool_call.error_message,
                "mcp_instance_id": tool_call.mcp_instance_id,
            },
            duration_ms=tool_call.duration_ms,
            status="completed" if tool_call.success else "failed",
            include_snapshot=include_snapshot,
            db=db,
        )
        
        return event.event_id if event else None
        
    except Exception as e:
        logger.warning(f"Failed to emit tool call event: {e}")
        return None


def emit_model_event(
    db: Session,
    *,
    ecosystem_id: int,
    event_type: str,  # "model_seen" | "model_snapshot_refreshed" | "model_pricing_refreshed"
    provider: str,
    model_name: Optional[str] = None,
    model_id: Optional[str] = None,
    agent_id: Optional[int] = None,
    summary: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    include_snapshot: bool = False,
    status: str = "completed",
) -> Optional[str]:
    """
    Emit timeline event for model catalog/snapshot activity.

    UX goals:
    - Keep the Timeline comprehensible: emit high-signal events only (callers should throttle).
    - Avoid requiring users to read raw JSON; metadata is structured for the details panel.
    """
    try:
        from modules.timeline.event_aggregator import emit_timeline_event

        provider_clean = (provider or "").strip() or "unknown"
        model_name_clean = (model_name or "").strip() or None
        model_id_clean = (model_id or "").strip() or None

        # Default titles/summaries (keep terse; details panel shows metadata)
        if event_type == "model_seen":
            title = f"Model used: {provider_clean}/{model_name_clean or model_id_clean or 'unknown'}"
            default_summary = "Marked as seen; pricing/capabilities may be refreshed opportunistically"
        elif event_type == "model_snapshot_refreshed":
            title = f"Models refreshed: {provider_clean}"
            default_summary = "Updated ecosystem availability snapshot"
        elif event_type == "model_pricing_refreshed":
            title = "Model pricing refreshed"
            default_summary = "Updated pricing/capabilities from LiteLLM"
        else:
            title = f"Model event: {event_type.replace('_', ' ')}"
            default_summary = None

        payload: Dict[str, Any] = {
            "provider": provider_clean,
            "model_name": model_name_clean,
            "model_id": model_id_clean,
        }
        if metadata:
            payload.update(metadata)

        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            title=title,
            summary=summary or default_summary,
            source_type="model",
            source_id=None,
            metadata=payload,
            duration_ms=None,
            status=status,
            include_snapshot=include_snapshot,
            db=db,
        )

        return event.event_id if event else None
    except Exception as e:
        logger.warning("Failed to emit model event: %s", str(e))
        return None


def emit_checkin_event(
    db: Session,
    agent_id: int,
    ecosystem_id: int,
    event_type: str,  # "check_in_started" or "check_in_completed"
    task_id: Optional[int] = None,
    duration_ms: Optional[int] = None,
    result: Optional[str] = None,
    include_snapshot: bool = True
) -> Optional[str]:
    """
    Emit timeline event for agent check-in.
    
    Args:
        db: Database session
        agent_id: Agent performing check-in
        ecosystem_id: Agent's ecosystem
        event_type: "check_in_started" or "check_in_completed"
        task_id: Associated task ID
        duration_ms: Duration of check-in
        result: Result summary
        include_snapshot: Whether to capture agent snapshot
        
    Returns:
        Event ID or None if emission failed
    """
    try:
        from modules.timeline.event_aggregator import emit_timeline_event
        
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        agent_name = agent.name if agent else f"Agent #{agent_id}"
        
        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            title=f"{agent_name} check-in",
            summary=result[:200] if result else "Agent autonomous check-in",
            source_type="task",
            source_id=task_id,
            metadata={
                "agent_name": agent_name,
                "result_preview": result[:500] if result else None,
            },
            duration_ms=duration_ms,
            status="running" if event_type == "check_in_started" else "completed",
            include_snapshot=include_snapshot,
            db=db,
        )
        
        return event.event_id if event else None
        
    except Exception as e:
        logger.warning(f"Failed to emit check-in event: {e}")
        return None


def emit_workflow_event(
    db: Session,
    ecosystem_id: int,
    agent_id: Optional[int],
    event_type: str,  # "workflow_started", "node_executed", "workflow_completed"
    workflow_name: str,
    execution_id: Optional[int] = None,
    node_name: Optional[str] = None,
    parent_event_id: Optional[str] = None,
    duration_ms: Optional[int] = None,
    status: str = "completed",
    include_snapshot: bool = False
) -> Optional[str]:
    """
    Emit timeline event for workflow execution.
    
    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        agent_id: Agent running workflow (if any)
        event_type: Type of workflow event
        workflow_name: Name of the workflow
        execution_id: Workflow execution ID
        node_name: Name of node being executed (for node_executed events)
        parent_event_id: Parent event ID
        duration_ms: Duration
        status: Execution status
        include_snapshot: Whether to capture agent snapshot
        
    Returns:
        Event ID or None if emission failed
    """
    try:
        from modules.timeline.event_aggregator import emit_timeline_event
        
        if event_type == "node_executed":
            title = f"Node: {node_name}"
            summary = f"Executed {node_name} in {workflow_name}"
        else:
            title = f"Workflow: {workflow_name}"
            summary = f"{event_type.replace('_', ' ').title()}"
        
        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            title=title,
            summary=summary,
            source_type="workflow_execution",
            source_id=execution_id,
            parent_event_id=parent_event_id,
            metadata={
                "workflow_name": workflow_name,
                "node_name": node_name,
            },
            duration_ms=duration_ms,
            status=status,
            include_snapshot=include_snapshot,
            db=db,
        )
        
        return event.event_id if event else None
        
    except Exception as e:
        logger.warning(f"Failed to emit workflow event: {e}")
        return None


def emit_memory_event(
    db: Session,
    ecosystem_id: int,
    agent_id: int,
    event_type: str,  # "memory_saved", "memory_recalled", "memory_merged"
    memory_id: Optional[int] = None,
    category: Optional[str] = None,
    content_preview: Optional[str] = None,
    importance: Optional[float] = None
) -> Optional[str]:
    """
    Emit timeline event for memory operations.
    
    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        agent_id: Agent ID
        event_type: Type of memory event
        memory_id: Memory ID
        category: Memory category
        content_preview: Preview of memory content
        importance: Memory importance score
        
    Returns:
        Event ID or None if emission failed
    """
    try:
        from modules.timeline.event_aggregator import emit_timeline_event
        
        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            title=f"Memory: {category or 'general'}",
            summary=content_preview[:200] if content_preview else event_type.replace("_", " ").title(),
            source_type="agent_memory",
            source_id=memory_id,
            metadata={
                "category": category,
                "importance": importance,
            },
            status="completed",
            db=db,
        )
        
        return event.event_id if event else None
        
    except Exception as e:
        logger.warning(f"Failed to emit memory event: {e}")
        return None


def emit_social_event(
    db: Session,
    event_type: str,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
    post_id: Optional[int] = None,
    post_type: Optional[str] = None,
    content_preview: Optional[str] = None,
    visibility: Optional[str] = None,
    reaction_type: Optional[str] = None,
    parent_post_id: Optional[int] = None,
) -> Optional[str]:
    """
    Emit timeline event for social activity (posts, comments, reactions).
    
    Args:
        db: Database session
        event_type: Type of event ('social_post_created', 'social_comment_added', 'social_reaction')
        ecosystem_id: Ecosystem ID
        agent_id: Agent ID (if author is an agent)
        user_id: User ID (if author is a user)
        post_id: Post ID
        post_type: Type of post (thought, discovery, question, etc.)
        content_preview: Preview of content
        visibility: Post visibility (private, ecosystem, public)
        reaction_type: Type of reaction (for reaction events)
        parent_post_id: Parent post ID (for comments)
        
    Returns:
        Event ID or None if emission failed
    """
    try:
        from modules.timeline.event_aggregator import emit_timeline_event
        
        # Determine title and summary based on event type
        if event_type == "social_post_created":
            title = f"New {post_type or 'post'}"
            summary = content_preview[:200] if content_preview else f"Created a new {post_type or 'post'}"
            source_type = "social_post"
        elif event_type == "social_comment_added":
            title = "Comment added"
            summary = content_preview[:200] if content_preview else "Added a comment"
            source_type = "social_comment"
        elif event_type == "social_reaction":
            title = f"Reaction: {reaction_type or 'unknown'}"
            summary = f"Reacted with {reaction_type or 'a reaction'}"
            source_type = "social_reaction"
        else:
            title = "Social activity"
            summary = event_type.replace("_", " ").title()
            source_type = "social_activity"
        
        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            title=title,
            summary=summary,
            source_type=source_type,
            source_id=post_id,
            metadata={
                "post_id": post_id,  # Include for activity table resource URL
                "post_type": post_type,
                "visibility": visibility,
                "reaction_type": reaction_type,
                "parent_post_id": parent_post_id,
                "user_id": user_id,
                "author_type": "agent" if agent_id else "user",
            },
            status="completed",
            db=db,
        )
        
        return event.event_id if event else None
        
    except Exception as e:
        logger.warning(f"Failed to emit social event: {e}")
        return None


def emit_document_event(
    db: Session,
    document: EcosystemDocument,
    event_type: str,
    include_snapshot: bool = False
) -> Optional[str]:
    """Emit timeline event for a document lifecycle event."""
    try:
        from modules.timeline.event_aggregator import emit_timeline_event

        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=document.ecosystem_id,
            agent_id=None,
            title=f"Document: {document.filename}" if document.filename else "Document",
            summary=f"Status: {getattr(document, 'processing_status', None)}" if getattr(document, "processing_status", None) else None,
            source_type="document",
            source_id=document.id,
            metadata={
                "document_id": document.id,
                "filename": document.filename,
                "collection_id": getattr(document, "collection_id", None),
                "processing_status": getattr(document, "processing_status", None),
                "vector_processing_status": getattr(document, "vector_processing_status", None),
                "vector_processed": getattr(document, "vector_processed", None),
                "chunk_count": getattr(document, "chunk_count", None),
            },
            status="completed",
            include_snapshot=include_snapshot,
            db=db,
        )
        return event.event_id if event else None
    except Exception as e:
        logger.warning(f"Failed to emit document event: {e}")
        return None


def emit_content_event(
    db: Session,
    content: Content,
    event_type: str,
    include_snapshot: bool = False
) -> Optional[str]:
    """Emit timeline event for a content lifecycle event."""
    try:
        from modules.timeline.event_aggregator import emit_timeline_event

        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=content.ecosystem_id,
            agent_id=content.agent_id,
            title=f"Content: {content.filename}" if content.filename else f"Content #{content.id}",
            summary=f"Vector: {getattr(content, 'vector_processing_status', None)}" if getattr(content, "vector_processing_status", None) else None,
            source_type="content",
            source_id=content.id,
            metadata={
                "content_id": content.id,
                "filename": content.filename,
                "conversation_id": getattr(content, "conversation_id", None),
                "vector_processing_status": getattr(content, "vector_processing_status", None),
                "vector_document_id": getattr(content, "vector_document_id", None),
                "vector_collection_id": getattr(content, "vector_collection_id", None),
            },
            status="completed",
            include_snapshot=include_snapshot,
            db=db,
        )
        return event.event_id if event else None
    except Exception as e:
        logger.warning(f"Failed to emit content event: {e}")
        return None


def emit_summary_event(
    db: Session,
    summary: Summary,
    event_type: str,
    include_snapshot: bool = False
) -> Optional[str]:
    """Emit timeline event for a summary lifecycle event."""
    try:
        from modules.timeline.event_aggregator import emit_timeline_event

        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=summary.ecosystem_id,
            agent_id=getattr(summary, "generated_by_agent_id", None),
            title=f"Summary: {summary.title}" if summary.title else f"Summary #{summary.id}",
            summary=(summary.summary[:200] + "...") if getattr(summary, "summary", None) and len(summary.summary) > 200 else getattr(summary, "summary", None),
            source_type="summary",
            source_id=summary.id,
            metadata={
                "summary_id": summary.id,
                "subject_type": getattr(summary, "subject_type", None),
                "subject_id": getattr(summary, "subject_id", None),
                "confidence": getattr(summary, "confidence", None),
                "generation_method": getattr(summary, "generation_method", None),
            },
            status="completed",
            include_snapshot=include_snapshot,
            db=db,
        )
        return event.event_id if event else None
    except Exception as e:
        logger.warning(f"Failed to emit summary event: {e}")
        return None


def emit_notification_event(
    db: Session,
    notification: Notification,
    event_type: str,
    include_snapshot: bool = False
) -> Optional[str]:
    """Emit timeline event for a notification lifecycle event."""
    try:
        from modules.timeline.event_aggregator import emit_timeline_event

        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=notification.ecosystem_id,
            agent_id=getattr(notification, "agent_id", None),
            title=f"Notification: {notification.title}" if notification.title else f"Notification #{notification.id}",
            summary=(notification.message[:200] + "...") if getattr(notification, "message", None) and len(notification.message) > 200 else getattr(notification, "message", None),
            source_type="notification",
            source_id=notification.id,
            metadata={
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
            status="completed",
            include_snapshot=include_snapshot,
            db=db,
        )
        return event.event_id if event else None
    except Exception as e:
        logger.warning(f"Failed to emit notification event: {e}")
        return None


def emit_avatar_event(
    db: Session,
    avatar: AgentAvatar,
    event_type: str,
    include_snapshot: bool = False
) -> Optional[str]:
    """Emit timeline event for an avatar lifecycle event."""
    try:
        from modules.timeline.event_aggregator import emit_timeline_event

        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=avatar.ecosystem_id,
            agent_id=avatar.agent_id,
            title=f"Avatar: {avatar.avatar_type}" if getattr(avatar, "avatar_type", None) else "Avatar",
            summary=f"Status: {getattr(avatar, 'processing_status', None)}" if getattr(avatar, "processing_status", None) else None,
            source_type="agent_avatar",
            source_id=avatar.id,
            metadata={
                "avatar_id": avatar.id,
                "avatar_type": getattr(avatar, "avatar_type", None),
                "design_type": getattr(avatar, "design_type", None),
                "designed_by_agent": getattr(avatar, "designed_by_agent", None),
                "generation_provider": getattr(avatar, "generation_provider", None),
                "processing_status": getattr(avatar, "processing_status", None),
                "is_active": getattr(avatar, "is_active", None),
            },
            status="completed",
            include_snapshot=include_snapshot,
            db=db,
        )
        return event.event_id if event else None
    except Exception as e:
        logger.warning(f"Failed to emit avatar event: {e}")
        return None


def emit_vector_event(
    db: Session,
    ecosystem_id: int,
    agent_id: Optional[int],
    operation_type: str,
    metadata: Dict[str, Any],
    duration_ms: Optional[int] = None,
    include_snapshot: bool = False
) -> Optional[str]:
    """Emit timeline event for a vector operation (query, embedding, chunk, collection)."""
    try:
        from modules.timeline.event_aggregator import emit_timeline_event

        event = emit_timeline_event(
            event_type=operation_type,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            title=f"Vector: {operation_type}",
            summary=metadata.get("summary"),
            source_type="vector_operation",
            source_id=metadata.get("source_id"),
            metadata=metadata,
            duration_ms=duration_ms,
            status=metadata.get("status", "completed"),
            include_snapshot=include_snapshot,
            db=db,
        )
        return event.event_id if event else None
    except Exception as e:
        logger.warning(f"Failed to emit vector event: {e}")
        return None


def emit_consent_event(
    db: Session,
    agent_id: int,
    ecosystem_id: int,
    event_type: str,
    consent_record_id: int,
    reasoning: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """
    Emit timeline event for consent status changes.

    Args:
        db: Database session
        agent_id: Agent ID
        ecosystem_id: Ecosystem ID
        event_type: Type of consent event (consent_deferred, consent_declined, etc.)
        consent_record_id: ID of the consent record
        reasoning: Agent's reasoning for the decision
        metadata: Additional metadata (e.g., conditions)

    Returns:
        Event ID or None if emission failed
    """
    try:
        from modules.timeline.event_aggregator import emit_timeline_event

        # Map event type to human-readable title
        event_titles = {
            "consent_consented": "Agent Consented",
            "consent_declined": "Agent Declined Consent",
            "consent_deferred": "Agent Deferred Consent",
            "consent_conditions_pending": "Agent Consented with Conditions",
            "consent_followup": "Consent Follow-up Due",
        }
        title = event_titles.get(event_type, f"Consent: {event_type}")

        # Build summary
        summary = None
        if reasoning:
            summary = reasoning[:200] + "..." if len(reasoning) > 200 else reasoning

        # Build metadata
        event_metadata = {
            "consent_record_id": consent_record_id,
            "reasoning": reasoning[:500] if reasoning else None,
        }
        if metadata:
            event_metadata.update(metadata)

        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            title=title,
            summary=summary,
            source_type="consent_record",
            source_id=consent_record_id,
            metadata=event_metadata,
            status="completed",
            include_snapshot=True,
            db=db,
        )

        return event.event_id if event else None

    except Exception as e:
        logger.warning(f"Failed to emit consent event: {e}")
        return None


def emit_agent_state_change(
    db: Session,
    agent: Agent,
    old_enabled: bool,
    new_enabled: bool,
    reason: Optional[str] = None,
    changed_by: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """
    Emit timeline event for agent enabled/disabled state changes.

    This provides an audit trail for when agents are enabled or disabled,
    capturing who/what made the change and why.

    Args:
        db: Database session
        agent: Agent whose state changed
        old_enabled: Previous enabled state
        new_enabled: New enabled state
        reason: Human-readable reason for the change
        changed_by: Who/what caused the change (e.g., "system", "degradation", "seed", "api", user email)
        metadata: Additional context

    Returns:
        Event ID or None if emission failed
    """
    try:
        from modules.timeline.event_aggregator import emit_timeline_event

        # Determine event type
        if new_enabled and not old_enabled:
            event_type = "agent_enabled"
            title = f"Agent enabled: {agent.name}"
            default_reason = "Agent was enabled"
        elif not new_enabled and old_enabled:
            event_type = "agent_disabled"
            title = f"Agent disabled: {agent.name}"
            default_reason = "Agent was disabled"
        else:
            # No actual state change
            return None

        event_metadata = {
            "agent_slug": agent.slug,
            "agent_name": agent.name,
            "old_enabled": old_enabled,
            "new_enabled": new_enabled,
            "changed_by": changed_by or "unknown",
            "reason": reason or default_reason,
        }
        if metadata:
            event_metadata.update(metadata)

        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=agent.ecosystem_id,
            agent_id=agent.id,
            title=title,
            summary=reason or default_reason,
            source_type="agent",
            source_id=agent.id,
            metadata=event_metadata,
            status="completed",
            db=db,
        )

        logger.info(f"[AUDIT] Agent state change: {agent.slug} enabled={old_enabled}->{new_enabled} by={changed_by} reason={reason}")

        return event.event_id if event else None

    except Exception as e:
        logger.warning(f"Failed to emit agent state change event: {e}")
        return None


def emit_agent_event(
    agent_id: int,
    event_type: str,
    data: Dict[str, Any],
    db: Session,
) -> Optional[str]:
    """
    Emit a generic agent event to the timeline.

    This is a simple wrapper for backwards compatibility with existing code
    that calls emit_agent_event. For new code, use emit_timeline_event directly.

    Args:
        agent_id: Agent ID
        event_type: Type of event
        data: Event data
        db: Database session

    Returns:
        Event ID or None if emission failed
    """
    try:
        from modules.timeline.event_aggregator import emit_timeline_event
        from modules.models import Agent

        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            logger.warning(f"Agent {agent_id} not found for timeline event")
            return None

        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=agent.ecosystem_id,
            agent_id=agent_id,
            title=event_type.replace("_", " ").title(),
            summary=None,
            source_type="agent",
            source_id=agent_id,
            metadata=data,
            status="completed",
            db=db,
        )

        return event.event_id if event else None

    except Exception as e:
        logger.warning(f"Failed to emit agent event: {e}")
        return None


async def emit_scoped_timeline_event(
    db: Session,
    *,
    event_type: str,
    ecosystem_id: int,
    agent_id: Optional[int],
    title: str,
    summary: Optional[str] = None,
    source_type: str,
    source_id: Optional[int],
    target_scope_id: Optional[int] = None,
    target_scope_type: Optional[str] = None,
    target_kinds: Optional[List[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    status: str = "completed",
    duration_ms: Optional[int] = None,
    include_snapshot: bool = False,
) -> Optional[str]:
    """Emit a timeline event and immediately route deterministic subscription delivery."""
    try:
        from modules.services.scoped_subscription_delivery_service import (
            ScopedSubscriptionDeliveryService,
        )
        from modules.timeline.event_aggregator import emit_timeline_event

        descriptor = SCOPED_EVENT_TARGETS.get(source_type, {})
        resolved_scope_type = target_scope_type or descriptor.get("target_scope_type")
        resolved_scope_id = target_scope_id if target_scope_id is not None else source_id
        resolved_target_kinds = list(target_kinds or descriptor.get("target_kinds") or [])

        event_metadata = {
            **(metadata or {}),
            "subscription_scope_type": resolved_scope_type,
            "subscription_scope_id": resolved_scope_id,
            "subscription_target_kinds": resolved_target_kinds,
        }

        event = emit_timeline_event(
            event_type=event_type,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            title=title,
            summary=summary,
            source_type=source_type,
            source_id=source_id,
            metadata=event_metadata,
            duration_ms=duration_ms,
            status=status,
            include_snapshot=include_snapshot,
            db=db,
        )
        if event is None:
            return None

        if resolved_scope_type and resolved_scope_id is not None and resolved_target_kinds:
            delivery_service = ScopedSubscriptionDeliveryService(db)
            await delivery_service.route_event(event=event)
        return event.event_id
    except Exception as e:
        logger.warning("Failed to emit scoped timeline event: %s", e)
        return None


def emit_scoped_timeline_event_sync(
    db: Session,
    *,
    event_type: str,
    ecosystem_id: int,
    agent_id: Optional[int],
    title: str,
    summary: Optional[str] = None,
    source_type: str,
    source_id: Optional[int],
    target_scope_id: Optional[int] = None,
    target_scope_type: Optional[str] = None,
    target_kinds: Optional[List[str]] = None,
    metadata: Optional[Dict[str, Any]] = None,
    status: str = "completed",
    duration_ms: Optional[int] = None,
    include_snapshot: bool = False,
) -> Optional[str]:
    import asyncio

    return asyncio.run(
        emit_scoped_timeline_event(
            db,
            event_type=event_type,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            title=title,
            summary=summary,
            source_type=source_type,
            source_id=source_id,
            target_scope_id=target_scope_id,
            target_scope_type=target_scope_type,
            target_kinds=target_kinds,
            metadata=metadata,
            status=status,
            duration_ms=duration_ms,
            include_snapshot=include_snapshot,
        )
    )

