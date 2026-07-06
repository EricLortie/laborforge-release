"""Resume-after-bug instrumentation helpers (Capability B / B1c).

When an agent turn runs while the conversation carries a recorded execution
error (``consecutive_errors`` > 0 — set by a prior failed turn and cleared on
success by ``graph_executor._reset_consecutive_errors``), this turn is a *resume*.

``build_resume_cost_tags`` produces the ``extra_metadata`` tags that attribute the
turn's cost record (``UnifiedCostRecord.request_metadata``) to the resume, so
retry-waste is visible in cost analytics rather than a phantom zero — see
``docs/architecture/AGENT_MODES_AND_RESUMPTION_KEYSTONE.md`` (Part V).

Pure + fail-safe: returns ``None`` on a clean (non-resuming) turn and never raises.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


def build_resume_cost_tags(
    conversation: Any, conv_meta: Optional[Dict[str, Any]] = None
) -> Optional[Dict[str, Any]]:
    """Cost-attribution tags for a resuming turn, or ``None`` if not resuming.

    Args:
        conversation: the current Conversation (duck-typed; ``None`` tolerated).
        conv_meta: ``conversation.conversation_metadata`` (used to recover the
            originating scheduled-task id, when present).
    """
    if conversation is None:
        return None
    try:
        consecutive = int(getattr(conversation, "consecutive_errors", 0) or 0)
    except (TypeError, ValueError):
        consecutive = 0
    if consecutive <= 0:
        return None

    tags: Dict[str, Any] = {"resume_attempt": consecutive}

    last_error = getattr(conversation, "last_execution_error", None)
    if last_error:
        tags["resumed_after_error"] = str(last_error)[:200]

    meta = conv_meta or {}
    original_task_id = (
        meta.get("task_id")
        or meta.get("task_execution_id")
        or meta.get("job_install_id")
    )
    if original_task_id is not None:
        tags["original_task_id"] = original_task_id

    return tags
