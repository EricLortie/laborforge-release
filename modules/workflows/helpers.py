"""
Workflow Helper Functions - Shared utilities for workflow execution.

This module provides common helper functions used across multiple workflow definitions,
particularly for the Summary System workflows.
"""

import logging
import json
import re
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timezone

from modules.workflows.helpers.summary_tool_results import parse_summary_id_from_tool_result

logger = logging.getLogger(__name__)


def detect_reasoning_only_response(
    agent_response: str,
    tool_calls: List[Dict[str, Any]],
    required_tool: str
) -> Tuple[bool, Optional[str]]:
    """
    Detect if a model returned reasoning/explanation without calling required tools.

    Reasoning models (o1, o3, DeepSeek R1, etc.) sometimes return reasoning_content
    explaining what they would do, but don't actually call the required tools.
    This helper detects that pattern.

    Args:
        agent_response: The agent's text response
        tool_calls: List of tool calls made by the agent
        required_tool: The tool name that should have been called

    Returns:
        Tuple of (is_reasoning_only, detected_pattern)
        - is_reasoning_only: True if response looks like reasoning without action
        - detected_pattern: Description of what was detected (for logging)
    """
    # Normalize tool_calls
    if tool_calls is None or tool_calls == "None":
        tool_calls = []

    # Check if the required tool was called
    tool_was_called = False
    for tc in tool_calls:
        if isinstance(tc, dict):
            tool_name = tc.get("tool") or tc.get("name")
            if tool_name == required_tool or (tool_name and tool_name.endswith(f"_{required_tool}")):
                tool_was_called = True
                break
        elif hasattr(tc, "tool") or hasattr(tc, "name"):
            tool_name = getattr(tc, "tool", None) or getattr(tc, "name", None)
            if tool_name == required_tool or (tool_name and tool_name.endswith(f"_{required_tool}")):
                tool_was_called = True
                break

    if tool_was_called:
        return False, None

    # No tool call - check for reasoning patterns in the response
    if not agent_response:
        return False, None

    response_lower = agent_response.lower()

    # Reasoning-only patterns (model explains what it would do but doesn't do it)
    reasoning_patterns = [
        (r"i would (call|use|invoke)", "stated intention without action"),
        (r"i will (call|use|invoke)", "stated intention without action"),
        (r"let me (analyze|summarize|review)", "analysis statement without tool call"),
        (r"based on (my|the) analysis", "analysis conclusion without tool call"),
        (r"the summary (would be|is|should be)", "summary description without tool call"),
        (r"key (points|findings|takeaways)", "key points without tool call"),
        (r"in (summary|conclusion)", "summary statement without tool call"),
    ]

    for pattern, description in reasoning_patterns:
        if re.search(pattern, response_lower):
            # Check response length - long responses with no tool calls are suspicious
            if len(agent_response) > 200:
                return True, f"{description} (response length: {len(agent_response)} chars)"

    # Check for very long responses with no tool calls (reasoning dump)
    if len(agent_response) > 500 and not tool_calls:
        return True, f"long response without tool calls ({len(agent_response)} chars)"

    return False, None


async def create_skip_result(
    conversation_id: Optional[int] = None,
    content_id: Optional[int] = None,
    skip_reason: str = "",
    **kwargs
) -> Dict[str, Any]:
    """
    Create a standardized skip result for workflows.
    
    Used when a workflow determines it should not proceed (e.g., conversation
    too short, document already analyzed, etc.).
    
    Args:
        conversation_id: ID of conversation (if applicable)
        content_id: ID of content/document (if applicable)
        skip_reason: Human-readable reason for skipping
        **kwargs: Additional context to include
    
    Returns:
        Dictionary containing:
        - skipped: True
        - reason: Skip reason
        - conversation_id or content_id (if provided)
        - Any additional kwargs
    
    Example:
        result = await create_skip_result(
            conversation_id=123,
            skip_reason="Conversation has fewer than 2 messages",
            message_count=1
        )
        # Returns: {
        #   "skipped": True,
        #   "reason": "Conversation has fewer than 2 messages",
        #   "conversation_id": 123,
        #   "message_count": 1
        # }
    """
    logger.info(f"Creating skip result: {skip_reason}")
    
    result = {
        "skipped": True,
        "reason": skip_reason,
    }
    
    if conversation_id is not None:
        result["conversation_id"] = conversation_id
    
    if content_id is not None:
        result["content_id"] = content_id
    
    # Add any additional context
    result.update(kwargs)
    
    return result


async def create_error_result(
    error_type: str,
    message: str,
    campaign_id: Optional[int] = None,
    execution_id: Optional[int] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Create a standardized error payload for orchestration workflows."""
    result = {
        "success": False,
        "error_type": error_type,
        "error_message": message,
    }
    if campaign_id is not None:
        result["campaign_id"] = campaign_id
    if execution_id is not None:
        result["execution_id"] = execution_id
    result.update(kwargs)
    return result


async def create_campaign_result(
    success: bool,
    campaign_id: int,
    execution_id: int,
    final_status: str,
    phases_completed: Optional[int] = None,
    total_phases: Optional[int] = None,
    error_message: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Create normalized campaign workflow output payload."""
    result: Dict[str, Any] = {
        "success": success,
        "campaign_id": campaign_id,
        "execution_id": execution_id,
        "final_status": final_status,
    }
    if phases_completed is not None:
        result["phases_completed"] = phases_completed
    if total_phases is not None:
        result["total_phases"] = total_phases
    if error_message:
        result["error_message"] = error_message
    result.update(kwargs)
    return result


async def extract_summary_data(
    agent_response: str,
    tool_calls: List[Dict[str, Any]],
    conversation_id: Optional[int] = None,
    content_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Parse Summarizer agent's response and extract summary data.
    
    This function looks for the `create_summary` tool call in the agent's
    response and extracts key metrics like summary_id, quality_score,
    sentiment, etc.
    
    Args:
        agent_response: Text response from Summarizer agent
        tool_calls: List of tool calls made by the agent
        conversation_id: ID of conversation (if analyzing conversation)
        content_id: ID of content (if analyzing document)
    
    Returns:
        Dictionary containing:
        - summary_id: ID of created summary (if found)
        - quality_score: Quality score (for conversations)
        - sentiment: Sentiment assessment
        - document_type: Document type classification (for documents)
        - key_topics: List of key topics (for documents)
        - escalation_reason: Reason for escalation (if applicable)
        - success: Whether summary was created successfully
        - error: Error message (if failed)
    
    Raises:
        ValueError: If no create_summary tool call found
        RuntimeError: On parsing errors
    
    Example:
        data = await extract_summary_data(
            agent_response="I've analyzed the conversation...",
            tool_calls=[{
                "tool": "create_summary",
                "result": '{"success": true, "summary_id": 42}'
            }],
            conversation_id=123
        )
        # Returns: {"summary_id": 42, "success": True, ...}
    """
    try:
        logger.debug(
            f"Extracting summary data from agent response "
            f"({len(tool_calls)} tool calls)"
        )

        # Defensive: some agent_call node implementations may pass `None` (or even the string "None")
        # for tool_calls. Normalize early so downstream logic is stable.
        if tool_calls is None or tool_calls == "None":
            tool_calls = []
        
        # Find create_summary tool call (legacy or MCP)
        # MCP tools use base names (e.g., "create_summary") for agent compatibility
        # This code is flexible and accepts both base names and prefixed names (mcp_*_create_summary)
        summary_tool_call = None
        for tool_call in tool_calls:
            # Handle both dict/object format and string format (defensive)
            if isinstance(tool_call, str):
                # String format - check if it's a tool name
                if tool_call == "create_summary" or tool_call.endswith("_create_summary"):
                    logger.warning(f"Tool call is a string, not a dict: {tool_call}")
                    # Try to find the actual tool call dict in the list
                    continue
            elif isinstance(tool_call, dict):
                tool_name = tool_call.get("tool") or tool_call.get("name")
                # Check for both legacy tool name and MCP tool names (mcp_*_create_summary)
                if tool_name == "create_summary" or (tool_name and tool_name.endswith("_create_summary")):
                    summary_tool_call = tool_call
                    logger.debug(f"Found summary tool call: {tool_name}")
                    break
            else:
                # Object format - use getattr
                tool_name = getattr(tool_call, "tool", None) or getattr(tool_call, "name", None)
                if tool_name == "create_summary" or (tool_name and tool_name.endswith("_create_summary")):
                    summary_tool_call = tool_call
                    logger.debug(f"Found summary tool call: {tool_name}")
                    break
        
        if not summary_tool_call:
            # Best-effort fallback:
            # Even if tool_calls aren't surfaced back to the workflow runtime, the create_summary MCP tool
            # may still have executed and persisted a Summary row. Prefer reading the DB to confirm.
            try:
                from modules.database import SessionLocal
                from modules.models import Summary

                inferred_subject_type = "document" if content_id is not None else "conversation" if conversation_id is not None else None
                inferred_subject_id = int(content_id) if content_id is not None else int(conversation_id) if conversation_id is not None else None

                if inferred_subject_type and inferred_subject_id is not None:
                    db = SessionLocal()
                    try:
                        q = (
                            db.query(Summary)
                            .filter(
                                Summary.subject_id == inferred_subject_id,
                                Summary.status.notin_(["draft", "archived"]),
                            )
                        )
                        if inferred_subject_type == "document":
                            q = q.filter(Summary.subject_type.in_(["document", "content"]))
                        else:
                            q = q.filter(Summary.subject_type == inferred_subject_type)
                        row = q.order_by(Summary.id.desc()).first()
                        if row:
                            logger.info(
                                "Summary fallback: found persisted Summary row without tool_calls (type=%s id=%s summary_id=%s)",
                                inferred_subject_type,
                                inferred_subject_id,
                                row.id,
                            )
                            # Provide required downstream fields (workflow YAML expects these keys).
                            if inferred_subject_type == "document":
                                return {
                                    "success": True,
                                    "summary_id": int(row.id),
                                    "document_type": (row.category or "unknown"),
                                    "key_topics": list(row.tags or []),
                                }
                            return {
                                "success": True,
                                "summary_id": int(row.id),
                                "sentiment": getattr(row, "sentiment", "neutral"),
                                "quality_score": None,
                                "escalation_reason": None,
                            }
                    finally:
                        db.close()
            except Exception:
                # Fall through to hard failure below.
                pass

            # Hard fail: no tool_calls AND no persisted Summary row.
            # Check if this looks like a reasoning-only response (model explained but didn't act)
            is_reasoning_only, reasoning_pattern = detect_reasoning_only_response(
                agent_response, tool_calls, "create_summary"
            )

            available_tools: list[str] = []
            for tc in tool_calls or []:
                if isinstance(tc, str):
                    available_tools.append(tc)
                elif isinstance(tc, dict):
                    available_tools.append(str(tc.get("tool") or tc.get("name") or "unknown"))
                else:
                    available_tools.append(str(getattr(tc, "tool", None) or getattr(tc, "name", None) or "unknown"))

            # Graceful-skip instead of raising — see matching change in
            # modules/workflows/helpers/summarization.py for rationale.
            # When the Summarizer declines to call create_summary, return
            # a skipped result so the workflow can branch rather than
            # hard-failing on provider blips.
            if is_reasoning_only:
                skip_reason = f"reasoning_only_response: {reasoning_pattern}"
            else:
                skip_reason = (
                    f"no_summary_tool_call_and_no_persisted_row: available={available_tools}"
                )
            logger.warning("[SUMMARIZER] Skipping (%s)", skip_reason)
            return {
                "success": False,
                "skipped": True,
                "skip_reason": skip_reason,
                "summary_id": None,
                "sentiment": "neutral",
                "quality_score": None,
                "escalation_reason": None,
            }
        
        # First, try to extract summary_id from tool result (if tool executed successfully)
        tool_result = summary_tool_call.get("result") or summary_tool_call.get("output") or summary_tool_call.get("content")
        summary_id = parse_summary_id_from_tool_result(tool_result)
        if summary_id is not None:
            logger.info("Extracted summary_id=%s from create_summary tool result", summary_id)
        
        # Extract tool call arguments (the agent's structured request)
        # These contain the summary data the agent wanted to create
        tool_args = summary_tool_call.get("arguments") or summary_tool_call.get("args") or {}
        
        if not tool_args:
            msg = "create_summary tool call has no arguments"
            logger.error(msg)
            raise RuntimeError(msg)
        
        # Parse if string (some LLMs return JSON string)
        if isinstance(tool_args, str):
            try:
                tool_args = json.loads(tool_args)
            except json.JSONDecodeError as e:
                logger.error(f"Failed to parse tool arguments JSON: {e}")
                raise RuntimeError(f"Failed to parse create_summary tool arguments: {str(e)}") from e
        
        # Validate required fields are present in arguments
        if not tool_args.get("subject_id") or not tool_args.get("title"):
            logger.error("Tool arguments missing required fields")
            return {
                "success": False,
                "error": "create_summary arguments missing subject_id or title",
                "summary_id": summary_id,  # Use summary_id from result if available
                "document_type": "unknown",
                "key_topics": [],
                "quality_score": None,  # Required for workflow continuation
                "sentiment": None,
                "escalation_reason": None,
            }
        
        logger.debug(f"Extracted tool arguments: subject_type={tool_args.get('subject_type')}, "
                    f"subject_id={tool_args.get('subject_id')}, summary_id={summary_id}")
        
        # Build extracted data from tool call arguments
        extracted = {
            "success": True,
            # Core summary fields
            "summary_id": summary_id,  # Use summary_id from tool result if available
            "subject_type": tool_args.get("subject_type"),
            "subject_id": tool_args.get("subject_id"),
            "title": tool_args.get("title"),
            "summary": tool_args.get("summary"),
            "key_points": tool_args.get("key_points"),
            "sentiment": tool_args.get("sentiment"),
            "status": tool_args.get("status", "completed"),
            "category": tool_args.get("category"),
            "tags": tool_args.get("tags"),
            "confidence": tool_args.get("confidence", 0.8),
            # Initialize document fields (will be populated if content_id provided)
            "document_type": None,
            "key_topics": []
        }
        
        # Parse extended_data if present
        extended_data = tool_args.get("extended_data", {})
        if isinstance(extended_data, str):
            try:
                extended_data = json.loads(extended_data)
            except json.JSONDecodeError:
                logger.warning("Failed to parse extended_data JSON string")
                extended_data = {}
        
        extracted["extended_data"] = extended_data
        
        # Extract conversation-specific data
        if conversation_id is not None:
            # Try to extract quality score from extended_data
            quality_score = extended_data.get("quality_score") if isinstance(extended_data, dict) else None

            # Fallback: try to extract from agent response text
            if quality_score is None:
                quality_match = re.search(
                    r'quality[_\s]*score[:\s]+(\d+)',
                    agent_response,
                    re.IGNORECASE
                )
                if quality_match:
                    quality_score = int(quality_match.group(1))

            extracted["quality_score"] = quality_score

            # Check for escalation
            sentiment = extracted.get("sentiment", "")
            is_escalation = (
                sentiment == "escalation_needed" or
                (quality_score is not None and quality_score < 40)
            )

            extracted["needs_escalation"] = is_escalation

            if is_escalation:
                # Try to extract escalation reason
                escalation_reason = _extract_escalation_reason(
                    agent_response,
                    quality_score,
                    sentiment
                )
                extracted["escalation_reason"] = escalation_reason
        else:
            # Ensure quality_score is always present for workflow compatibility
            extracted["quality_score"] = None
            extracted["escalation_reason"] = None
            extracted["needs_escalation"] = False
        
        # Extract document-specific data
        logger.info(f"[EXTRACT] content_id={content_id}, type={type(content_id)}")
        
        if content_id is not None:
            logger.info(f"[EXTRACT] Extracting document-specific data for content {content_id}")
            
            # Document type from category or extended_data
            document_type = tool_args.get("category")
            
            if isinstance(extended_data, dict):
                document_type = extended_data.get("document_type") or document_type
                extracted["key_topics"] = extended_data.get("key_topics", [])
            else:
                extracted["key_topics"] = []
            
            # Ensure document_type has a default value
            extracted["document_type"] = document_type or "document"
            
            logger.info(
                f"[EXTRACT] Set document_type={extracted['document_type']}, "
                f"key_topics count={len(extracted['key_topics'])}"
            )
        else:
            logger.warning("[EXTRACT] content_id is None, skipping document-specific extraction")
        
        # If we don't have summary_id from tool result, try to find it in the database
        # (the tool might have created it successfully but we couldn't extract the result)
        if not summary_id and extracted.get("subject_type") and extracted.get("subject_id"):
            try:
                from modules.database import SessionLocal
                from modules.models import Summary
                
                db = SessionLocal()
                try:
                    st = extracted.get("subject_type")
                    sid = extracted.get("subject_id")
                    q = db.query(Summary).filter(Summary.subject_id == sid)
                    if st == "document":
                        q = q.filter(Summary.subject_type.in_(["document", "content"]))
                    else:
                        q = q.filter(Summary.subject_type == st)
                    existing_summary = q.order_by(Summary.created_at.desc()).first()
                    
                    if existing_summary:
                        summary_id = existing_summary.id
                        logger.info(f"Found existing summary_id={summary_id} in database for {extracted.get('subject_type')}/{extracted.get('subject_id')}")
                        extracted["summary_id"] = summary_id
                finally:
                    db.close()
            except Exception as e:
                logger.warning(f"Failed to query database for summary: {e}")

        if not extracted.get("summary_id") and content_id is not None:
            try:
                from modules.database import SessionLocal
                from modules.models import Summary

                db = SessionLocal()
                try:
                    existing_summary = (
                        db.query(Summary)
                        .filter(
                            Summary.subject_id == int(content_id),
                            Summary.subject_type.in_(["document", "content"]),
                            Summary.status.notin_(["draft", "archived"]),
                        )
                        .order_by(Summary.id.desc())
                        .first()
                    )
                    if existing_summary:
                        extracted["summary_id"] = int(existing_summary.id)
                        if not extracted.get("document_type"):
                            extracted["document_type"] = existing_summary.category or "document"
                        if not extracted.get("key_topics") and existing_summary.tags:
                            extracted["key_topics"] = list(existing_summary.tags)
                finally:
                    db.close()
            except Exception as e:
                logger.warning("Content-id summary fallback failed: %s", e)
        
        logger.info(
            f"Successfully extracted summary data from tool arguments: "
            f"subject_type={extracted.get('subject_type')}, "
            f"subject_id={extracted.get('subject_id')}, "
            f"summary_id={extracted.get('summary_id')}, "
            f"sentiment={extracted.get('sentiment')}"
        )
        
        return extracted
    
    except Exception as e:
        logger.error(
            "Unexpected error extracting summary data: %s",
            e,
            exc_info=True
        )
        raise RuntimeError(f"Failed to extract summary data: {str(e)}") from e


def _extract_escalation_reason(
    agent_response: str,
    quality_score: Optional[int],
    sentiment: str
) -> str:
    """
    Extract escalation reason from agent response.
    
    Args:
        agent_response: Agent's text response
        quality_score: Quality score (if available)
        sentiment: Sentiment assessment
    
    Returns:
        Human-readable escalation reason
    """
    reasons = []
    
    if quality_score is not None and quality_score < 40:
        reasons.append(f"Low quality score ({quality_score}/100)")
    
    if sentiment == "escalation_needed":
        reasons.append("Sentiment indicates escalation needed")
    
    # Look for keywords in response
    frustration_keywords = [
        "frustrated", "angry", "upset", "disappointed",
        "unresolved", "failed", "broken", "bug"
    ]
    
    response_lower = agent_response.lower()
    found_keywords = [kw for kw in frustration_keywords if kw in response_lower]
    
    if found_keywords:
        reasons.append(f"Issues detected: {', '.join(found_keywords)}")
    
    if not reasons:
        reasons.append("Analysis flagged for review")
    
    return "; ".join(reasons)


async def create_summary_from_data(
    summary_data: Dict[str, Any],
    ecosystem_id: int,
    agent_id: Optional[int] = None
) -> Dict[str, Any]:
    """
    Create a Summary database entry from extracted tool call data.
    
    This function takes the data extracted from an agent's create_summary tool call
    and persists it to the database as a Summary record.
    
    Args:
        summary_data: Dictionary containing summary fields (from extract_summary_data)
        ecosystem_id: Ecosystem ID
        agent_id: ID of agent that generated the summary (optional)
    
    Returns:
        Dictionary with:
        - success: Boolean
        - summary_id: Created summary ID (if successful)
        - error: Error message (if failed)
    
    Example:
        result = await create_summary_from_data(
            summary_data={
                "subject_type": "document",
                "subject_id": 42,
                "title": "Technical spec for API",
                "summary": "...",
                "key_points": ["...", "..."],
                "sentiment": "neutral",
                "status": "completed",
                "category": "technical",
                "tags": "api,spec,technical",
                "confidence": 0.85
            },
            ecosystem_id=1,
            agent_id=3
        )
        # Returns: {"success": True, "summary_id": 123}
    """
    from modules.database import SessionLocal
    from modules.models import Summary
    from sqlalchemy.exc import SQLAlchemyError
    
    db = SessionLocal()
    
    try:
        logger.info(
            f"Creating Summary for {summary_data.get('subject_type')} "
            f"ID {summary_data.get('subject_id')}"
        )
        
        # Validate required fields
        required_fields = ["subject_type", "subject_id", "title", "summary", "key_points"]
        missing_fields = [f for f in required_fields if not summary_data.get(f)]
        
        if missing_fields:
            error_msg = f"Missing required fields: {', '.join(missing_fields)}"
            logger.error(error_msg)
            return {
                "success": False,
                "error": error_msg,
                "summary_id": None
            }
        
        # Parse tags if string (comma-separated)
        tags = summary_data.get("tags", [])
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        elif tags is None:
            tags = []
        
        # Parse key_points if string
        key_points = summary_data.get("key_points", [])
        if isinstance(key_points, str):
            # Try to parse as JSON array first
            try:
                key_points = json.loads(key_points)
            except json.JSONDecodeError:
                # Fall back to splitting by newlines
                key_points = [p.strip() for p in key_points.split("\n") if p.strip()]
        
        # Parse extended_data if string
        extended_data = summary_data.get("extended_data", {})
        if isinstance(extended_data, str):
            try:
                extended_data = json.loads(extended_data)
            except json.JSONDecodeError:
                logger.warning("Failed to parse extended_data JSON, using empty dict")
                extended_data = {}
        
        # Check if summary already exists (update instead of create)
        existing_summary = db.query(Summary).filter(
            Summary.subject_type == summary_data["subject_type"],
            Summary.subject_id == summary_data["subject_id"]
        ).first()
        
        if existing_summary:
            # Update existing
            logger.info(f"Updating existing Summary ID {existing_summary.id}")
            previous_extended_data = (
                existing_summary.extended_data
                if isinstance(existing_summary.extended_data, dict)
                else {}
            )
            existing_summary.title = summary_data["title"]
            existing_summary.summary = summary_data["summary"]
            existing_summary.key_points = key_points
            existing_summary.sentiment = summary_data.get("sentiment", "neutral")
            # A workflow save represents finalized summary content. Do not
            # preserve the pre-queue draft status from reservation metadata.
            existing_summary.status = "completed"
            existing_summary.category = summary_data.get("category")
            existing_summary.tags = tags
            from modules.services.summary_dedupe_service import mark_summary_generation_completed
            existing_summary.extended_data = {
                **previous_extended_data,
                **extended_data,
            }
            mark_summary_generation_completed(existing_summary)
            existing_summary.confidence = summary_data.get("confidence", 0.8)
            existing_summary.generated_by_agent_id = agent_id
            existing_summary.generation_method = "workflow"
            existing_summary.version += 1
            existing_summary.updated_at = datetime.now(timezone.utc)
            
            summary_id = existing_summary.id
        else:
            # Create new
            logger.info("Creating new Summary")
            new_summary = Summary(
                ecosystem_id=ecosystem_id,
                subject_type=summary_data["subject_type"],
                subject_id=summary_data["subject_id"],
                title=summary_data["title"],
                summary=summary_data["summary"],
                key_points=key_points,
                sentiment=summary_data.get("sentiment", "neutral"),
                status="completed",
                category=summary_data.get("category"),
                tags=tags,
                extended_data=extended_data,
                confidence=summary_data.get("confidence", 0.8),
                generated_by_agent_id=agent_id,
                generation_method="workflow",
                version=1,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc)
            )
            
            db.add(new_summary)
            db.flush()  # Get ID before commit
            summary_id = new_summary.id
        
        # Commit transaction
        db.commit()
        
        logger.info(f"Successfully created/updated Summary ID {summary_id}")

        # Emit timeline event for summary lifecycle (best-effort)
        try:
            from modules.timeline.emitters import emit_summary_event
            summary_obj = existing_summary if existing_summary is not None else new_summary  # type: ignore[name-defined]
            emit_summary_event(
                db,
                summary_obj,
                event_type="summary_updated" if existing_summary is not None else "summary_generated",
                include_snapshot=False,
            )
        except Exception as e:
            logger.debug("Could not emit timeline event for summary: %s", e)

        # Update conversation metadata if this is a conversation summary
        # This is CRITICAL for preventing infinite summarization loops
        if summary_data.get("subject_type") == "conversation":
            try:
                from modules.models import Conversation
                conv_id = int(summary_data["subject_id"])
                conv = db.query(Conversation).filter(Conversation.id == conv_id).first()
                if conv:
                    meta = conv.conversation_metadata or {}
                    smeta = meta.get("summarization", {})
                    now_iso = datetime.now(timezone.utc).isoformat()
                    summary_obj = existing_summary if existing_summary is not None else new_summary  # type: ignore[name-defined]
                    smeta.update({
                        "status": "completed",
                        "summary_id": summary_obj.id,
                        "summary_version": summary_obj.version,
                        "summary_updated_at": summary_obj.updated_at.isoformat() if summary_obj.updated_at else now_iso,
                        "message_count_at_summary": conv.message_count or 0,
                        "last_success_at": now_iso,
                    })
                    meta["summarization"] = smeta
                    conv.conversation_metadata = meta
                    db.commit()
                    logger.debug(f"Updated conversation {conv_id} summarization metadata")
            except Exception as e:
                logger.warning(f"Failed to update conversation metadata: {e}")

        return {
            "success": True,
            "summary_id": summary_id,
            "was_update": existing_summary is not None
        }
    
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(f"Database error creating summary: {e}", exc_info=True)
        return {
            "success": False,
            "error": f"Database error: {str(e)}",
            "summary_id": None
        }
    
    except Exception as e:
        db.rollback()
        logger.error(f"Unexpected error creating summary: {e}", exc_info=True)
        return {
            "success": False,
            "error": f"Failed to create summary: {str(e)}",
            "summary_id": None
        }
    
    finally:
        db.close()

