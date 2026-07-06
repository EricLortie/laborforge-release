"""
Workflow helpers for communications strategy orchestration.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def prepare_comms_payload(
    *,
    message_class: str,
    lane_key: str,
    strategy_slug: str,
    phase: str,
    audience: str,
    channels: Optional[List[str]] = None,
    ecosystem_id: Optional[int] = None,
    intent_id: Optional[str] = None,
    window_key: Optional[str] = None,
    **_: Any,
) -> Dict[str, Any]:
    channels = channels or []
    title = f"{message_class.replace('_', ' ').title()} · {phase.replace('_', ' ').title()}"
    message = (
        f"Strategy `{strategy_slug}` produced a `{message_class}` communication lane "
        f"for `{audience}` via {', '.join(channels) if channels else 'no channels'}."
    )
    return {
        "title": title,
        "message": message,
        "intent_id": intent_id,
        "lane_key": lane_key,
        "audience": audience,
        "channels": channels,
        "ecosystem_id": ecosystem_id,
        "phase": phase,
        "window_key": window_key,
        "prepared_at": datetime.now(timezone.utc).isoformat(),
    }


def summarize_comms_orchestration(
    *,
    title: str,
    message: str,
    lane_key: str,
    channels: Optional[List[str]] = None,
    **_: Any,
) -> Dict[str, Any]:
    channels = channels or []
    return {
        "status": "prepared",
        "title": title,
        "message": message,
        "lane_key": lane_key,
        "channels": channels,
        "channel_count": len(channels),
        "prepared_at": datetime.now(timezone.utc).isoformat(),
    }
