"""
Conversation Diagnostics Export Helpers

Single source of truth for exporting conversation diagnostics used by:
- Public export: /api/conversations/export
- Internal admin tools: /api/internal/conversations/*

Includes:
- Message-level tool/debug fields (tool_usage_details, tool_calls, debug_context, raw_response)
- Authoritative MCPToolCallLog audit trail
- Diagnostic LogEntry rows (tool/mcp categories, tool_surface_mismatch)

Design goals:
- Keep exports safe (best-effort redaction for secrets)
- Keep exports bounded (limits / truncation)
- Avoid circular imports between routers
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional


SENSITIVE_KEY_SUBSTRINGS = (
    "api_key",
    "apikey",
    "token",
    "password",
    "secret",
    "authorization",
)


def redact_secrets(obj: Any) -> Any:
    """
    Best-effort redaction for export payloads.

    Notes:
    - We intentionally do not try to infer secrets by value, only by key name.
    - This keeps behavior predictable and avoids false positives on ordinary text.
    """
    if isinstance(obj, list):
        return [redact_secrets(x) for x in obj]
    if not isinstance(obj, dict):
        return obj
    out: Dict[str, Any] = {}
    for k, v in obj.items():
        key = str(k).lower()
        if any(s in key for s in SENSITIVE_KEY_SUBSTRINGS):
            out[k] = "[REDACTED]"
        else:
            out[k] = redact_secrets(v) if isinstance(v, (dict, list)) else v
    return out


def build_message_export(
    *,
    msg: Any,
    include_message_debug_fields: bool,
) -> Dict[str, Any]:
    """
    Convert a Message ORM row into an export-friendly dict.
    """
    # Allow callers (like export endpoints) to provide synthetic messages when DB persistence failed.
    # This keeps exports useful even when a conversation has 0 stored Message rows.
    if isinstance(msg, dict):
        mm = msg.get("message_metadata") if isinstance(msg.get("message_metadata"), dict) else msg.get("metadata")
        out_dict: Dict[str, Any] = {
            "id": msg.get("id"),
            "role": msg.get("role"),
            "sender": msg.get("sender"),
            "content": msg.get("content"),
            "created_at": msg.get("created_at"),
            "metadata": redact_secrets(mm or {}) if isinstance(mm, dict) else None,
            "provider_used": msg.get("provider_used"),
            "model_used": msg.get("model_used"),
            "tokens_used": msg.get("tokens_used"),
            "input_tokens": msg.get("input_tokens"),
            "output_tokens": msg.get("output_tokens"),
            "response_time_ms": msg.get("response_time_ms"),
        }
        if include_message_debug_fields:
            out_dict.update(
                {
                    "tool_calls": redact_secrets(msg.get("tool_calls")),
                    "has_tool_calls": bool(msg.get("has_tool_calls", False)),
                    "tool_usage_details": redact_secrets(msg.get("tool_usage_details")),
                    "tools_used": redact_secrets(msg.get("tools_used")),
                    "raw_response": msg.get("raw_response"),
                    "reasoning_details": msg.get("reasoning_details"),
                    "debug_context": redact_secrets(msg.get("debug_context")),
                }
            )
        else:
            out_dict.update(
                {
                    "tool_calls": None,
                    "has_tool_calls": None,
                    "tool_usage_details": None,
                    "tools_used": None,
                    "raw_response": None,
                    "reasoning_details": None,
                    "debug_context": None,
                }
            )
        return out_dict

    out: Dict[str, Any] = {
        "id": getattr(msg, "id", None),
        "role": getattr(msg, "role", None),
        "sender": getattr(msg, "sender", None),
        "content": getattr(msg, "content", None),
        "created_at": getattr(msg, "created_at", None).isoformat() if getattr(msg, "created_at", None) else None,
        "metadata": redact_secrets(getattr(msg, "message_metadata", None) or {}) if getattr(msg, "message_metadata", None) else None,
        # Analytics fields (useful for diagnosing tool behavior)
        "provider_used": getattr(msg, "provider_used", None),
        "model_used": getattr(msg, "model_used", None),
        "tokens_used": getattr(msg, "tokens_used", None),
        "input_tokens": getattr(msg, "input_tokens", None),
        "output_tokens": getattr(msg, "output_tokens", None),
        "response_time_ms": getattr(msg, "response_time_ms", None),
    }

    if include_message_debug_fields:
        out.update(
            {
                "tool_calls": redact_secrets(getattr(msg, "tool_calls", None)),
                "has_tool_calls": bool(getattr(msg, "has_tool_calls", False)),
                "tool_usage_details": redact_secrets(getattr(msg, "tool_usage_details", None)),
                "tools_used": redact_secrets(getattr(msg, "tools_used", None)),
                "raw_response": getattr(msg, "raw_response", None),
                "reasoning_details": getattr(msg, "reasoning_details", None),
                "debug_context": redact_secrets(getattr(msg, "debug_context", None)),
            }
        )
    else:
        out.update(
            {
                "tool_calls": None,
                "has_tool_calls": None,
                "tool_usage_details": None,
                "tools_used": None,
                "raw_response": None,
                "reasoning_details": None,
                "debug_context": None,
            }
        )

    return out


def fetch_mcp_tool_call_logs(
    *,
    db: Any,
    conversation_id: int,
    limit: int = 2000,
) -> List[Dict[str, Any]]:
    """
    Fetch authoritative MCP tool call audit logs for a conversation.
    """
    try:
        from modules.models import MCPToolCallLog, MCPServerInstance, MCPServerDefinition

        rows = (
            db.query(MCPToolCallLog, MCPServerDefinition.name)
            .join(MCPServerInstance, MCPServerInstance.id == MCPToolCallLog.mcp_instance_id)
            .join(MCPServerDefinition, MCPServerDefinition.id == MCPServerInstance.definition_id)
            .filter(MCPToolCallLog.conversation_id == conversation_id)
            .order_by(MCPToolCallLog.timestamp.asc())
            .limit(limit)
            .all()
        )

        out: List[Dict[str, Any]] = []
        for log_row, definition_name in rows:
            out.append(
                {
                    "id": int(getattr(log_row, "id")),
                    "timestamp": getattr(log_row, "timestamp", None).isoformat() if getattr(log_row, "timestamp", None) else None,
                    "agent_id": getattr(log_row, "agent_id", None),
                    "ecosystem_id": getattr(log_row, "ecosystem_id", None),
                    "mcp_instance_id": getattr(log_row, "mcp_instance_id", None),
                    "mcp_definition": definition_name,
                    "tool_name": getattr(log_row, "tool_name", None),
                    "arguments": redact_secrets(getattr(log_row, "arguments", None) or {}),
                    "success": bool(getattr(log_row, "success", False)),
                    "error_message": getattr(log_row, "error_message", None),
                    "duration_ms": getattr(log_row, "duration_ms", None),
                    "result": redact_secrets(getattr(log_row, "result", None))
                    if isinstance(getattr(log_row, "result", None), (dict, list))
                    else getattr(log_row, "result", None),
                }
            )
        return out
    except Exception:
        return []


def fetch_diagnostic_logs(
    *,
    db: Any,
    conversation_id: int,
    diagnostic_log_limit: int,
) -> List[Dict[str, Any]]:
    """
    Fetch diagnostic LogEntry rows for a conversation (tool/mcp categories + strict tool-surface mismatch).
    """
    if diagnostic_log_limit <= 0:
        return []

    try:
        from modules.models import LogEntry, DetailedLogContext
        from sqlalchemy import or_

        logs = (
            db.query(LogEntry)
            .filter(
                LogEntry.conversation_id == conversation_id,
                or_(
                    LogEntry.category.in_(["tool", "mcp"]),
                    LogEntry.error_type == "tool_surface_mismatch",
                ),
            )
            .order_by(LogEntry.timestamp.asc())
            .limit(diagnostic_log_limit)
            .all()
        )

        log_ids = [l.log_id for l in logs if getattr(l, "log_id", None)]
        detailed_by_log_id: Dict[str, Any] = {}
        if log_ids:
            for d in db.query(DetailedLogContext).filter(DetailedLogContext.log_id.in_(log_ids)).all():
                detailed_by_log_id[d.log_id] = {
                    "detailed_context": redact_secrets(getattr(d, "detailed_context", None) or {}),
                    "traceback": getattr(d, "traceback", None),
                }

        out: List[Dict[str, Any]] = []
        for l in logs:
            log_id = getattr(l, "log_id", None)
            out.append(
                {
                    "log_id": log_id,
                    "timestamp": getattr(l, "timestamp", None).isoformat() if getattr(l, "timestamp", None) else None,
                    "level": getattr(l, "level", None),
                    "severity": getattr(l, "severity", None),
                    "category": getattr(l, "category", None),
                    "logger": getattr(l, "logger", None),
                    "message": getattr(l, "message", None),
                    "operation_name": getattr(l, "operation_name", None),
                    "error_type": getattr(l, "error_type", None),
                    "tool_name": getattr(l, "tool_name", None),
                    "duration_ms": getattr(l, "duration_ms", None),
                    "context": redact_secrets(getattr(l, "context", None) or {}),
                    "details": detailed_by_log_id.get(log_id),
                }
            )

        return out
    except Exception:
        return []


def fetch_conversation_log_entries(
    *,
    db: Any,
    conversation_id: int,
    limit: int = 2000,
    min_level: int = 20,
) -> List[Dict[str, Any]]:
    """
    Fetch general LogEntry rows for a conversation.

    This is a broader slice than fetch_diagnostic_logs(): it includes request/perf/agent errors
    that often explain "why did the agent not respond?" even when tool calls succeeded.
    """
    if limit <= 0:
        return []

    try:
        from modules.models import LogEntry, DetailedLogContext

        logs = (
            db.query(LogEntry)
            .filter(
                LogEntry.conversation_id == conversation_id,
                LogEntry.level >= min_level,
            )
            .order_by(LogEntry.timestamp.asc())
            .limit(limit)
            .all()
        )

        log_ids = [l.log_id for l in logs if getattr(l, "log_id", None)]
        detailed_by_log_id: Dict[str, Any] = {}
        if log_ids:
            for d in db.query(DetailedLogContext).filter(DetailedLogContext.log_id.in_(log_ids)).all():
                detailed_by_log_id[d.log_id] = {
                    "detailed_context": redact_secrets(getattr(d, "detailed_context", None) or {}),
                    "traceback": getattr(d, "traceback", None),
                }

        out: List[Dict[str, Any]] = []
        for l in logs:
            log_id = getattr(l, "log_id", None)
            out.append(
                {
                    "log_id": log_id,
                    "timestamp": getattr(l, "timestamp", None).isoformat() if getattr(l, "timestamp", None) else None,
                    "level": getattr(l, "level", None),
                    "severity": getattr(l, "severity", None),
                    "category": getattr(l, "category", None),
                    "logger": getattr(l, "logger", None),
                    "message": getattr(l, "message", None),
                    "operation_name": getattr(l, "operation_name", None),
                    "error_type": getattr(l, "error_type", None),
                    # Trace/request linking
                    "request_id": getattr(l, "request_id", None),
                    "trace_id": getattr(l, "trace_id", None),
                    "span_id": getattr(l, "span_id", None),
                    "parent_span_id": getattr(l, "parent_span_id", None),
                    # Context ids
                    "ecosystem_id": getattr(l, "ecosystem_id", None),
                    "user_id": getattr(l, "user_id", None),
                    "agent_id": getattr(l, "agent_id", None),
                    "conversation_id": getattr(l, "conversation_id", None),
                    "workflow_id": getattr(l, "workflow_id", None),
                    "task_id": getattr(l, "task_id", None),
                    # LLM/tool surface
                    "provider": getattr(l, "provider", None),
                    "model": getattr(l, "model", None),
                    "input_tokens": getattr(l, "input_tokens", None),
                    "output_tokens": getattr(l, "output_tokens", None),
                    "total_tokens": getattr(l, "total_tokens", None),
                    "tool_name": getattr(l, "tool_name", None),
                    "tool_success": getattr(l, "tool_success", None),
                    "duration_ms": getattr(l, "duration_ms", None),
                    "status_code": getattr(l, "status_code", None),
                    # Redacted contextual payloads
                    "context": redact_secrets(getattr(l, "context", None) or {}),
                    "tool_input": redact_secrets(getattr(l, "tool_input", None)),
                    "tool_output": redact_secrets(getattr(l, "tool_output", None)),
                    # Optional detailed context
                    "details": detailed_by_log_id.get(log_id),
                }
            )

        return out
    except Exception:
        return []


def fetch_conversation_tasks(
    *,
    db: Any,
    conversation_id: int,
    limit: int = 500,
) -> List[Dict[str, Any]]:
    """
    Fetch Task rows spawned from this conversation.

    Tasks are a common source of "silent failures" when execution is async and the agent returns early.
    """
    if limit <= 0:
        return []

    try:
        from modules.models import Task

        tasks = (
            db.query(Task)
            .filter(Task.source_conversation_id == conversation_id)
            .order_by(Task.created_at.asc())
            .limit(limit)
            .all()
        )

        out: List[Dict[str, Any]] = []
        for t in tasks:
            out.append(
                {
                    "id": getattr(t, "id", None),
                    "task_id": getattr(t, "task_id", None),
                    "ecosystem_id": getattr(t, "ecosystem_id", None),
                    "created_at": getattr(t, "created_at", None).isoformat() if getattr(t, "created_at", None) else None,
                    "updated_at": getattr(t, "updated_at", None).isoformat() if getattr(t, "updated_at", None) else None,
                    "status": getattr(t, "status", None),
                    "priority": getattr(t, "priority", None),
                    "task_type": getattr(t, "task_type", None),
                    "task_category": getattr(t, "task_category", None),
                    "provider": getattr(t, "provider", None),
                    "action_type": getattr(t, "action_type", None),
                    "description": getattr(t, "description", None),
                    "scheduled_for": getattr(t, "scheduled_for", None).isoformat() if getattr(t, "scheduled_for", None) else None,
                    "last_run": getattr(t, "last_run", None).isoformat() if getattr(t, "last_run", None) else None,
                    "next_run": getattr(t, "next_run", None).isoformat() if getattr(t, "next_run", None) else None,
                    "error": getattr(t, "error", None),
                    "last_error": getattr(t, "last_error", None),
                    "retry_count": getattr(t, "retry_count", None),
                    "max_retries": getattr(t, "max_retries", None),
                    "execution_timeout": getattr(t, "execution_timeout", None),
                    "created_by_user_id": getattr(t, "created_by_user_id", None),
                    "created_by_agent_id": getattr(t, "created_by_agent_id", None),
                    "target_agent_id": getattr(t, "target_agent_id", None),
                    "source_conversation_id": getattr(t, "source_conversation_id", None),
                    # Redacted payload-ish fields
                    "input_data": redact_secrets(getattr(t, "input_data", None) or {}),
                    "function_params": redact_secrets(getattr(t, "function_params", None) or {}),
                    "tools_used": redact_secrets(getattr(t, "tools_used", None)),
                    "tool_results": redact_secrets(getattr(t, "tool_results", None)),
                    "execution_history": redact_secrets(getattr(t, "execution_history", None) or []),
                }
            )

        return out
    except Exception:
        return []


def build_conversation_export(
    *,
    conv: Any,
    agent: Optional[Any],
    messages: List[Any],
    summary: Optional[Any],
    include_mcp_tool_call_logs: bool,
    include_message_debug_fields: bool,
    include_diagnostic_logs: bool,
    diagnostic_log_limit: int,
    mcp_tool_call_logs: Optional[List[Dict[str, Any]]] = None,
    diagnostic_logs: Optional[List[Dict[str, Any]]] = None,
    log_entries: Optional[List[Dict[str, Any]]] = None,
    tasks: Optional[List[Dict[str, Any]]] = None,
    actual_message_count: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Build the common export shape used by public and internal APIs.

    Args:
        actual_message_count: The true count of messages in the database for this conversation.
            If provided, this is used for the message_count field to ensure accurate counts
            even when include_messages=False (which results in an empty messages list).
    """
    # Use actual_message_count if provided, otherwise fall back to len(messages).
    # This ensures message_count is accurate even when messages aren't included in export.
    message_count = actual_message_count if actual_message_count is not None else len(messages)

    conv_dict: Dict[str, Any] = {
        "id": getattr(conv, "id", None),
        "title": getattr(conv, "title", None) or f"Conversation {getattr(conv, 'id', '')}",
        "conversation_type": getattr(conv, "conversation_type", None) or "user-agent",
        "status": getattr(conv, "status", None),
        "created_at": getattr(conv, "created_at", None).isoformat() if getattr(conv, "created_at", None) else None,
        "updated_at": getattr(conv, "updated_at", None).isoformat() if getattr(conv, "updated_at", None) else None,
        "ecosystem_id": getattr(conv, "ecosystem_id", None),
        "agent": {
            "id": getattr(agent, "id", None) if agent else None,
            "name": getattr(agent, "name", None) if agent else "Unknown Agent",
            "persona": getattr(agent, "persona", None) if agent else None,
            "instructions": getattr(agent, "instructions", None) if agent else None,
        },
        "participants": getattr(conv, "participants", None) or [],
        "message_count": message_count,
        "summary": (
            {
                "title": getattr(summary, "title", None),
                "content": getattr(summary, "summary", None),
                "key_points": getattr(summary, "key_points", None) or [],
                "sentiment": getattr(summary, "sentiment", None),
                "category": getattr(summary, "category", None),
            }
            if summary
            else None
        ),
        "messages": [
            build_message_export(msg=m, include_message_debug_fields=include_message_debug_fields) for m in messages
        ],
    }

    if include_mcp_tool_call_logs:
        conv_dict["mcp_tool_call_logs"] = mcp_tool_call_logs or []
    if include_diagnostic_logs and diagnostic_log_limit > 0:
        conv_dict["diagnostic_logs"] = diagnostic_logs or []
    if log_entries is not None:
        conv_dict["log_entries"] = log_entries
    if tasks is not None:
        conv_dict["tasks"] = tasks

    return conv_dict


