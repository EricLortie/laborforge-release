"""
Public shared-conversation JSON: message rows and envelope fields.

Allowlisted fields only — tool bodies truncated, metadata filtered, URLs must be http(s).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Agent, Conversation, Message

logger = logging.getLogger(__name__)

_MAX_TOOL_SNIPPET = 500
_METADATA_KEYS_ALLOWED = frozenset(
    {
        "is_voice_message",
        "content_type",
        "routed_agent",
    }
)


def _public_http_url(url: Optional[str]) -> bool:
    if not url or not isinstance(url, str):
        return False
    u = url.strip()
    return u.startswith("http://") or u.startswith("https://")


def _truncate(s: Any, max_len: int = _MAX_TOOL_SNIPPET) -> str:
    if s is None:
        return ""
    t = str(s)
    if len(t) <= max_len:
        return t
    return t[: max_len - 3] + "..."


def _sanitize_tool_usage_details(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = item.get("tool_name") or item.get("name")
        if not name:
            continue
        row: Dict[str, Any] = {
            "tool_name": str(name),
            "status": str(item.get("status") or "completed"),
        }
        ti = item.get("tool_input")
        if ti is not None:
            row["tool_input"] = _truncate(ti)
        tout = item.get("tool_output")
        if tout is not None:
            row["tool_output"] = _truncate(tout)
        out.append(row)
    return out


def _sanitize_attachments_like(key: str, raw: Any) -> Any:
    """Keep attachment/image/file entries that expose only public http(s) URLs."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        url = raw.get("url") or raw.get("content")
        if _public_http_url(url if isinstance(url, str) else None):
            return {
                k: raw[k]
                for k in ("url", "name", "filename", "mimeType", "mime_type", "size", "thumbnail")
                if k in raw
            }
        return None
    if isinstance(raw, list):
        cleaned = []
        for it in raw:
            c = _sanitize_attachments_like(key, it)
            if c:
                cleaned.append(c)
        return cleaned or None
    return None


def _sanitize_message_metadata(meta: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(meta, dict):
        return {}
    out: Dict[str, Any] = {}
    for k in _METADATA_KEYS_ALLOWED:
        if k in meta:
            out[k] = meta[k]
    for key in ("attachments", "images", "files"):
        if key in meta:
            s = _sanitize_attachments_like(key, meta[key])
            if s:
                out[key] = s
    return out


def _artifacts_for_public(
    artifacts: Any,
    display_hints: Any,
) -> Optional[List[Dict[str, Any]]]:
    if not artifacts:
        return None
    if isinstance(display_hints, dict) and display_hints.get("hide_in_transcript"):
        return None
    if not isinstance(artifacts, list):
        return None
    # Pass through minimal artifact envelopes (type + truncated data str)
    pub: List[Dict[str, Any]] = []
    for a in artifacts[:20]:
        if not isinstance(a, dict):
            continue
        t = a.get("type")
        if not t:
            continue
        data = a.get("data")
        pub.append(
            {
                "type": str(t),
                "data": _truncate(data, 2000) if not isinstance(data, dict) else _truncate(str(data), 2000),
            }
        )
    return pub or None


def build_public_message_payload(
    msg: Message,
    *,
    sender_label: str,
    tool_names: List[str],
) -> Dict[str, Any]:
    """Build one sanitized message dict for GET /api/public/conversations/{token}."""
    raw_tools = msg.tool_usage_details
    if not raw_tools and msg.message_metadata and isinstance(msg.message_metadata, dict):
        raw_tools = msg.message_metadata.get("tool_usage_details")

    tool_details = _sanitize_tool_usage_details(raw_tools) if raw_tools else []
    meta = _sanitize_message_metadata(msg.message_metadata if isinstance(msg.message_metadata, dict) else None)

    has_reasoning = bool(
        getattr(msg, "reasoning_details", None)
        or getattr(msg, "reasoning", None)
        or (isinstance(msg.message_metadata, dict) and msg.message_metadata.get("reasoning_details"))
    )

    artifacts = _artifacts_for_public(
        msg.artifacts,
        msg.display_hints,
    )

    row: Dict[str, Any] = {
        "id": msg.id,
        "role": msg.role,
        "sender": sender_label,
        "content": msg.content,
        "content_type": getattr(msg, "content_type", None) or "text",
        "created_at": msg.created_at.isoformat(),
        "has_tool_usage": bool(tool_names),
        "tools_used": tool_names[:20],
        "has_reasoning": has_reasoning,
    }

    if msg.response_type:
        row["response_type"] = msg.response_type

    if tool_details:
        row["tool_usage_details"] = tool_details

    if meta:
        row["metadata"] = meta

    if artifacts:
        row["artifacts"] = artifacts

    return row


def enrich_public_conversation_envelope(
    sanitized: Dict[str, Any],
    conversation: Conversation,
) -> Dict[str, Any]:
    """Merge non-sensitive envelope fields for transcript consumers."""
    out = dict(sanitized)
    out["slug"] = conversation.slug
    out["conversation_type"] = conversation.conversation_type or "user-agent"
    return out


def batch_agent_map_for_messages(db: Session, messages: List[Message]) -> Dict[int, Agent]:
    """Map agent id -> Agent for source_agent_id resolution on agent messages."""
    ids = set()
    for m in messages:
        if m.sender == "agent" and getattr(m, "source_agent_id", None):
            ids.add(int(m.source_agent_id))
    if not ids:
        return {}
    rows = db.query(Agent).filter(Agent.id.in_(ids)).all()
    return {a.id: a for a in rows}


def resolve_sender_label(
    msg: Message,
    *,
    conversation: Conversation,
    conversation_config: Dict[str, Any],
    agent_by_id: Dict[int, Agent],
) -> str:
    """Public-facing sender label respecting access_config and multi-agent rows."""
    show_participants = conversation_config.get("show_participants", False)
    anonymize = conversation_config.get("anonymize_participants", True)

    if msg.sender not in ("user", "agent"):
        return "System"

    if msg.sender == "user":
        if show_participants and not anonymize and conversation.created_by_user:
            return conversation.created_by_user.username
        return "User"

    # agent: prefer source_agent_id when present so multi-agent / onboarding threads
    # show the true speaker on shared transcripts (not only when show_participants).
    ag: Optional[Agent] = None
    if getattr(msg, "source_agent_id", None):
        ag = agent_by_id.get(int(msg.source_agent_id))
    if ag is None and show_participants and not anonymize and getattr(conversation, "agent", None):
        ag = conversation.agent
    if ag is not None:
        return ag.name
    return "Agent"


def collect_tool_names(msg: Message) -> List[str]:
    tool_names: List[str] = []
    try:
        if isinstance(msg.tools_used, list):
            tool_names.extend([str(t) for t in msg.tools_used if t])
        if isinstance(msg.tool_usage_details, list):
            tool_names.extend(
                [str(t.get("tool_name")) for t in msg.tool_usage_details if isinstance(t, dict) and t.get("tool_name")]
            )
        if isinstance(msg.tool_calls, list):
            tool_names.extend([str(t.get("name")) for t in msg.tool_calls if isinstance(t, dict) and t.get("name")])
    except Exception:
        pass
    return [t for t in (dict.fromkeys(tool_names).keys()) if t]
