"""Transient LLM queue-status artifact for the chat "Thinking…" phase.

When a user sends a message, the agent may not start instantly — interactive
chat acquires an LLM slot through ``priority_llm_manager`` (CRITICAL priority,
serialised by ``total_slots``). This builds a small ``status_brief`` artifact
event the chat SSE endpoints emit at turn start, so the frontend can show
"Working — N of M model slots in use" during the wait instead of an opaque
spinner. It is the first user-visible exercise of the inline-artifact pipeline.

Fail-soft by contract: any error returns ``None`` and the caller simply skips
the event — a status hint must never break or delay a real turn.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from modules.conversations import stream_events

logger = logging.getLogger(__name__)


def build_llm_queue_status_event() -> Optional[Dict[str, Any]]:
    """Return a transient ``status_brief`` artifact SSE event, or None.

    Shape (consumed by frontend StreamingChatHandler → ArtifactRenderer):
        {"type": "artifact", "transient": true,
         "artifact": {"display_type": "status_brief", "data": {...}}}
    """
    try:
        from modules.providers.priority_llm_manager import get_priority_llm_metrics

        metrics = get_priority_llm_metrics() or {}
        slots = metrics.get("slots") or {}
        totals = metrics.get("totals") or {}

        total = int(slots.get("total") or 0)
        active = int(slots.get("active") or 0)
        available = int(slots.get("available", max(total - active, 0)))
        queued = int(totals.get("queued") or 0)

        if total <= 0:
            # No meaningful capacity signal — don't show a misleading card.
            return None

        busy = available <= 0
        if busy and queued > 0:
            summary = f"Waiting for an open model slot — {queued} request(s) ahead."
        elif busy:
            summary = "Waiting for an open model slot."
        else:
            summary = "Working — sent your message to the model."

        return {
            "type": stream_events.ARTIFACT,
            "transient": True,
            "artifact": {
                "id": "llm-queue-status",
                "artifact_id": "llm-queue-status",
                "display_type": "status_brief",
                "title": "Model availability",
                "data": {
                    "scope": "platform",
                    "scope_label": "Model queue",
                    "status": "warn" if busy else "ok",
                    "summary": summary,
                    "awareness_label": "live",
                    "key_metrics": [
                        {
                            "label": "Active",
                            "value": f"{active}/{total}",
                            "tone": "warning" if busy else "success",
                        },
                        {
                            "label": "Queued",
                            "value": queued,
                            "tone": "warning" if queued > 0 else "default",
                        },
                    ],
                },
            },
        }
    except Exception as exc:  # never break a turn for a status hint
        logger.debug("[queue_status] skipped queue-status artifact: %s", exc)
        return None
