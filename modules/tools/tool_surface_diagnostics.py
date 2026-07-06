"""
Tool Surface Diagnostics

Strict mode support:
- If an agent/job tool allowlist resolves to zero real tools, we do NOT fall back.
- We emit a single, deduplicated database-backed log entry so the failure is visible in /logging.

This module intentionally has no hard dependency on LangGraph/LangChain.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional

from modules.log_handlers_utils import EventCategory, get_logger
from modules.tools.tool_cache import ToolCache


_DEDUP_TTL_SECONDS = 300  # Avoid spamming logs on every request/turn


def _stable_hash(payload: Dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:16]


def emit_tool_surface_mismatch(
    *,
    agent_id: int,
    ecosystem_id: int,
    reason: str,
    requested_tools: List[str],
    discovered_tools: List[str],
    missing_requested_tools: List[str],
    fallback_to_all: bool,
    invocation_allowlist_applied: bool,
    conversation_id: Optional[int] = None,
    user_id: Optional[int] = None,
    required_mcp_surfaces_missing: Optional[List[Dict[str, Any]]] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """
    Emit a strict-mode diagnostic when the agent tool surface does not resolve as expected.

    This should be called when:
    - requested_tools is non-empty
    - and the resolved runtime tool list is empty (or materially smaller than expected)
    """
    payload: Dict[str, Any] = {
        "error_type": "tool_surface_mismatch",
        "operation_name": "agent.tool_surface",
        "agent_id": int(agent_id),
        "ecosystem_id": int(ecosystem_id),
        "conversation_id": int(conversation_id) if conversation_id is not None else None,
        "user_id": int(user_id) if user_id is not None else None,
        "reason": reason,
        "strict_mode": True,
        "fallback_to_all": bool(fallback_to_all),
        "invocation_allowlist_applied": bool(invocation_allowlist_applied),
        "requested_tools_count": len(requested_tools),
        "discovered_tools_count": len(discovered_tools),
        "missing_requested_tools_count": len(missing_requested_tools),
        # Keep payload bounded (store a sample, but include full missing list as it is the actionable part)
        "requested_tools_sample": requested_tools[:50],
        "discovered_tools_sample": discovered_tools[:50],
        "missing_requested_tools": missing_requested_tools[:200],
        "required_mcp_surfaces_missing": required_mcp_surfaces_missing or [],
    }
    if extra:
        payload.update(extra)

    # Dedupe in Redis (best-effort)
    try:
        redis_client = ToolCache.get_redis_client()
        if redis_client:
            signature = _stable_hash(payload)
            dedupe_key = f"lf:tools:v1:diag:tool_surface_mismatch:{ecosystem_id}:{agent_id}:{signature}"
            if redis_client.get(dedupe_key):
                return
            redis_client.setex(dedupe_key, _DEDUP_TTL_SECONDS, "1")
    except Exception:
        # Diagnostics should never break the request
        pass

    tool_logger = get_logger("tool_surface")
    tool_logger.error(
        "Tool surface mismatch (strict): %s",
        reason,
        extra=payload,
        user_id=str(user_id) if user_id is not None else None,
        ecosystem_id=str(ecosystem_id),
        category=EventCategory.TOOL,
    )


