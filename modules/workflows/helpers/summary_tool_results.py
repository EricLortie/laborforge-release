"""
Parse results from the content MCP `create_summary` tool.

The MCP returns payloads shaped like:
  {"status": "success", "summary_id": 123, "action": "created", ...}

Older extraction logic only looked for ``success: true``, which never matches and
caused ``summary_id`` to stay None through ``extract_summary_data`` →
``mark_summarized`` failures.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


def mcp_create_summary_result_ok(data: dict) -> bool:
    """Return True if the payload indicates the summary was persisted."""
    if not isinstance(data, dict):
        return False
    if data.get("success") is True:
        return True
    st = str(data.get("status", "")).lower()
    if st in ("success", "ok", "completed"):
        return True
    if data.get("action") in ("created", "updated"):
        return True
    return False


def parse_summary_id_from_tool_result(tool_result: Any) -> Optional[int]:
    """
    Extract summary_id from a create_summary tool result (dict or JSON string).

    Returns None if the result is missing, unsuccessful, or has no summary_id.
    """
    if tool_result is None:
        return None

    data: Optional[dict] = None
    if isinstance(tool_result, str):
        try:
            parsed = json.loads(tool_result)
        except json.JSONDecodeError:
            return None
        data = parsed if isinstance(parsed, dict) else None
    elif isinstance(tool_result, dict):
        data = tool_result

    if not data:
        return None

    sid = data.get("summary_id")
    if sid is None:
        return None

    if not mcp_create_summary_result_ok(data):
        logger.debug(
            "create_summary result has summary_id=%s but not marked ok: keys=%s",
            sid,
            list(data.keys()),
        )
        return None

    try:
        return int(sid)
    except (TypeError, ValueError):
        return None
