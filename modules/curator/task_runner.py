from __future__ import annotations

import logging
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from modules.activity_control.gates import check_activity_allowed
from modules.models import Agent, Conversation, Ecosystem, Message, Task
from modules.curator.artifact_conversion import convert_contextual_artifact_to_structured
from modules.services.contextual_artifacts_service import ContextualArtifactsService
from modules.utils import utcnow, safe_str

logger = logging.getLogger(__name__)


from modules.mcp.ecosystem_roles import (
    update_role_agent_progress as _update_mcp_task_progress,
    complete_role_agent_task as _complete_mcp_task,
    fail_role_agent_task as _fail_mcp_task,
)


def _build_conversation_context(
    db: Session,
    *,
    conversation_id: int,
    before_message_id: int,
    max_messages: int = 8,
) -> List[str]:
    """
    Build a small context window for Curator analysis.
    This is intentionally compact to control token spend.
    """
    rows = (
        db.query(Message)
        .filter(
            Message.conversation_id == int(conversation_id),
            Message.id <= int(before_message_id),
        )
        .order_by(Message.created_at.desc())
        .limit(int(max_messages))
        .all()
    )
    rows = list(reversed(rows))
    out: List[str] = []
    for m in rows:
        role = "user" if (m.role == "user" or m.sender == "user") else "assistant"
        content = safe_str(getattr(m, "content", ""))
        if not content:
            continue
        out.append(f"[{role}]: {content[:1500]}")
    return out


def _collect_keywords(artifacts_result: Dict[str, Any]) -> List[str]:
    kw = artifacts_result.get("keywords", [])
    if isinstance(kw, list):
        return [str(x) for x in kw if str(x).strip()]
    return []


async def run_curator_artifacts_task(db: Session, *, task: Task) -> Dict[str, Any]:
    """
    Execute a queued curator_artifacts Task by invoking ContextualArtifactsService and persisting a Curator message.

    MCP Integration:
    - Reads mcp_task_id from task.task_metadata for progress tracking
    - Updates MCPTask progress at key stages (0.1, 0.5, 0.9, 1.0)
    - Completes or fails the MCPTask based on outcome
    - Frontend can poll /tasks/get/{mcp_task_id} for real-time updates
    """
    input_data = task.input_data if isinstance(task.input_data, dict) else {}
    ecosystem_id = int(input_data.get("ecosystem_id") or (task.ecosystem_id or 0) or 0)
    conversation_id = int(input_data.get("conversation_id") or (task.source_conversation_id or 0) or 0)
    source_message_id = int(input_data.get("source_message_id") or 0)
    conv_agent_id = input_data.get("conversation_agent_id")
    conv_agent_id_int = int(conv_agent_id) if conv_agent_id is not None else None

    # Extract MCPTask ID for progress tracking
    task_metadata = task.task_metadata if isinstance(task.task_metadata, dict) else {}
    mcp_task_id = task_metadata.get("mcp_task_id")

    # Update MCP progress: Starting validation
    await _update_mcp_task_progress(mcp_task_id, 0.1, "Validating context...")

    eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not eco or getattr(eco, "is_active", True) is False:
        await _fail_mcp_task(mcp_task_id, "Ecosystem inactive")
        return {"success": False, "skipped": True, "reason": "ecosystem_inactive"}

    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conv or int(conv.ecosystem_id) != ecosystem_id:
        await _fail_mcp_task(mcp_task_id, "Conversation not found")
        return {"success": False, "skipped": True, "reason": "conversation_not_found"}

    # Agent enable gate (only after ecosystem gate)
    if conv_agent_id_int is None and conv.agent_id is not None:
        conv_agent_id_int = int(conv.agent_id)
    if conv_agent_id_int is not None:
        agent = db.query(Agent).filter(Agent.id == conv_agent_id_int).first()
        if agent and getattr(agent, "enabled", True) is False:
            await _fail_mcp_task(mcp_task_id, "Agent disabled")
            return {"success": False, "skipped": True, "reason": "agent_disabled"}

    decision = check_activity_allowed(
        db,
        ecosystem_id=ecosystem_id,
        category="curator_artifacts",
        agent_id=conv_agent_id_int,
        conversation_id=conversation_id,
    )
    if not decision.allowed:
        await _fail_mcp_task(mcp_task_id, f"Activity blocked: {decision.scope}")
        return {"success": False, "skipped": True, "reason": f"activity_blocked:{decision.scope}"}

    source_msg = db.query(Message).filter(Message.id == source_message_id).first()
    if not source_msg or int(source_msg.conversation_id) != conversation_id:
        await _fail_mcp_task(mcp_task_id, "Source message not found")
        return {"success": False, "skipped": True, "reason": "source_message_not_found"}

    message_content = safe_str(getattr(source_msg, "content", "")).strip()
    if not message_content:
        await _fail_mcp_task(mcp_task_id, "Empty source message")
        return {"success": False, "skipped": True, "reason": "empty_source_message"}

    # Update MCP progress: Running Curator analysis
    await _update_mcp_task_progress(mcp_task_id, 0.3, "Analyzing conversation...")

    # Run Curator analysis (agent-as-code via ContextualArtifactsService)
    service = ContextualArtifactsService(db, ecosystem_id)
    conversation_context = _build_conversation_context(
        db, conversation_id=conversation_id, before_message_id=source_message_id, max_messages=8
    )
    artifacts_result = await service.get_contextual_artifacts(
        message_content=message_content,
        conversation_context=conversation_context,
        max_artifacts=5,
        min_relevance=0.65,
        agent_id=conv_agent_id_int,
        conversation_id=conversation_id,
    )

    # Update MCP progress: Processing artifacts
    await _update_mcp_task_progress(mcp_task_id, 0.7, "Processing artifacts...")

    raw_artifacts = artifacts_result.get("artifacts", [])
    if not isinstance(raw_artifacts, list) or len(raw_artifacts) == 0:
        result = {"success": True, "created": 0, "keywords": _collect_keywords(artifacts_result)}
        await _complete_mcp_task(mcp_task_id, result)
        return result

    # If the service already persisted an in-conversation Curator message, do not create a duplicate.
    persisted_id = artifacts_result.get("curator_message_id")
    if persisted_id:
        result = {
            "success": True,
            "created": len(raw_artifacts),
            "keywords": _collect_keywords(artifacts_result),
            "curator_message_id": persisted_id,
            "persisted_by": "contextual_artifacts_service",
        }
        await _complete_mcp_task(mcp_task_id, result)
        return result

    structured: List[Dict[str, Any]] = []
    for a in raw_artifacts:
        if not isinstance(a, dict):
            continue
        converted = convert_contextual_artifact_to_structured(a)
        if converted:
            structured.append(converted)

    if not structured:
        result = {"success": True, "created": 0, "keywords": _collect_keywords(artifacts_result)}
        await _complete_mcp_task(mcp_task_id, result)
        return result

    # Update MCP progress: Persisting artifacts
    await _update_mcp_task_progress(mcp_task_id, 0.9, "Saving artifacts...")

    # Persist a Curator context message (hidden from transcript; surfaced via context panels)
    from modules.services.entity_management.agent_service import AgentService

    curator_agent = AgentService(db, ecosystem_id=ecosystem_id).resolve_role_agent(
        "curator", require_enabled=True
    )
    curator_agent_id = int(curator_agent.id) if curator_agent else None

    curator_message = Message(
        conversation_id=conversation_id,
        sender="agent",
        role="assistant",
        content_type="text",
        content="",  # intentionally empty; artifacts carry the value
        created_at=utcnow(),
        source_agent_id=curator_agent_id,
        sender_id=curator_agent_id,
        sender_type="agent",
        response_type="CuratorContext:1.0",
        artifacts=structured,
        display_hints={
            "surface": "context_panel",
            "hide_in_transcript": True,
        },
        message_metadata={
            "curator_context": True,
            "source_message_id": source_message_id,
            "keywords": _collect_keywords(artifacts_result),
            "generated_at": utcnow().isoformat(),
        },
    )
    db.add(curator_message)
    db.commit()
    db.refresh(curator_message)

    # Real-time: push the curator context to any live WS subscribers so the
    # artifacts appear in the context/curator panel without a reload or poll.
    # This task is async and already runs inside an event loop (asyncio.run in
    # the Celery worker), so await directly — do NOT spin a new loop. Non-fatal:
    # the message is durable above regardless of delivery. Cross-worker fanout
    # goes through the same Redis channel the API's WS manager subscribes to.
    try:
        from modules.api.conversation_websocket import publish_curator_context

        await publish_curator_context(conversation_id, curator_message, structured)
    except Exception as e:
        logger.debug("[CURATOR_TASK] WS broadcast failed (non-fatal): %s", e)

    # Populate ArtifactManifest for searchability and analytics
    try:
        from modules.models import ArtifactManifest
        import json

        for artifact in structured:
            artifact_id = artifact.get("artifact_id", "")
            display_type = artifact.get("display_type", "unknown")
            version = artifact.get("version", "1.0")
            title = artifact.get("title", "")
            priority = artifact.get("priority", 0)

            # Estimate size in bytes
            size_bytes = len(json.dumps(artifact, default=str))

            manifest_entry = ArtifactManifest(
                message_id=curator_message.id,
                artifact_id=artifact_id,
                display_type=display_type,
                version=version,
                title=title[:500] if title else None,  # Truncate to column limit
                size_bytes=size_bytes,
                priority=priority,
            )
            db.add(manifest_entry)

        db.commit()
        logger.debug(
            "[CURATOR_TASK] Created %d ArtifactManifest entries for message %d",
            len(structured), curator_message.id
        )
    except Exception as e:
        logger.warning(
            "[CURATOR_TASK] Failed to create ArtifactManifest entries: %s", e
        )
        # Don't fail the task - the artifacts are still in the message

    result = {"success": True, "created": len(structured), "curator_message_id": curator_message.id}
    await _complete_mcp_task(mcp_task_id, result)
    return result


