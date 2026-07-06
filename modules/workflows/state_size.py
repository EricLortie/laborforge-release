"""Caps and helpers for keeping workflow state JSON bounded.

Why
---
``WorkflowExecution.output_state`` is a JSONB column written from the
LangGraph checkpointer's full ``channel_values`` at the end of a run
(see ``modules/workflows/executor.py``). When a multi-agent workflow
appends every agent turn to a shared ``messages`` channel — and the
nodes never trim it — the channel grows linearly with iteration
count.

Concrete observed bloat: a single multi-agent workflow execution
producing an output_state with >250k tokens, the bulk of it the
``messages`` array of dicts ``{role, content, sender, ...}``. The
nodes themselves only ever read ``messages[-5:]`` or ``messages[-10:]``
for context (see ``modules/workflows/nodes/multi_agent.py``), so the
unbounded tail is pure dead weight.

Two layers of defence
---------------------

1. **Node-level structural cap** (the right fix).
   ``trim_workflow_messages(state, max_messages=MAX_WORKFLOW_MESSAGES)``
   keeps the last ``MAX_WORKFLOW_MESSAGES`` entries (default 50). This
   is what ``OrchestratorNode`` and ``ParticipantAgentNode`` apply
   before publishing their state update. 50 is generously above the
   read window of 10 — large enough that no realistic context lookup
   ever loses information, small enough to bound state size.

2. **Persistence-boundary safety net** (the defence-in-depth).
   ``prune_workflow_state_for_persistence(state, max_messages=...)``
   runs at ``executor.py``'s final write to ``execution.output_state``.
   It applies a more permissive cap (default 100) so it doesn't mask
   node-level regressions — but bounds truly pathological cases
   regardless of which channel grows. Returns the pruned state PLUS
   a metrics dict for logging so we can spot growing problem patterns.

The two limits are deliberately different. If the safety net triggers
on a real-world workflow, that's a structural-fix opportunity, not a
new normal.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Tuple

logger = logging.getLogger(__name__)


# Node-level cap: the most messages a workflow's in-flight ``messages``
# array is allowed to carry. Read windows in the nodes are 5-10 entries;
# 50 is a generous buffer for any future widening of the context window.
MAX_WORKFLOW_MESSAGES = 50

# Persistence-boundary cap: applied at the executor's write to
# ``execution.output_state`` regardless of which node produced the
# state. Deliberately higher than ``MAX_WORKFLOW_MESSAGES`` so that
# correctly-behaved nodes flow through untouched, but pathological
# accumulation (or a future channel we haven't accounted for) still
# can't bloat the row.
MAX_PERSISTED_MESSAGES = 100

# Threshold for logging a warning when the persisted state appears
# unusually large. Not a cap — just a smoke detector so operators see
# the pattern in logs before it becomes a complaint. ~1MB of JSON is
# generally on the order of 250k tokens.
LARGE_STATE_BYTES_WARN = 1_000_000


def trim_workflow_messages(
    state: Dict[str, Any],
    *,
    max_messages: int = MAX_WORKFLOW_MESSAGES,
) -> Dict[str, Any]:
    """Return a shallow-copy of *state* with ``messages`` capped at the
    last ``max_messages`` entries.

    No-op (other than the shallow copy) if ``messages`` is missing,
    not a list, or already under the cap. Pure: never mutates input.

    Used by node ``execute()`` methods before publishing a state update
    so each iteration of a multi-agent loop keeps the shared
    ``messages`` channel bounded.
    """
    out = dict(state)
    msgs = out.get("messages")
    if isinstance(msgs, list) and len(msgs) > max_messages:
        out["messages"] = msgs[-max_messages:]
    return out


def _estimate_json_bytes(value: Any) -> int:
    """Cheap byte-size estimate via ``json.dumps``. Used only for the
    warning log, not for capping — falls back to 0 if the value isn't
    JSON-serializable (e.g. raw datetimes from a checkpointer pre-
    serialization). Returning 0 means "we couldn't measure" rather
    than triggering the warning falsely."""
    try:
        return len(json.dumps(value, default=str))
    except Exception:
        return 0


def prune_workflow_state_for_persistence(
    state: Dict[str, Any],
    *,
    max_messages: int = MAX_PERSISTED_MESSAGES,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Return ``(pruned_state, metrics)`` for safe persistence to
    ``WorkflowExecution.output_state``.

    Currently caps the ``messages`` channel (the observed bloat
    vector); structured so future channels — e.g. a ``documents`` or
    ``tool_results`` channel — can be added here without touching the
    callers.

    The metrics dict has keys::

        {
            "original_message_count": int,   # before cap, or None
            "message_count": int,            # after cap
            "messages_dropped": int,         # original - capped, >= 0
            "estimated_bytes_before": int,   # 0 if non-serializable
            "estimated_bytes_after": int,    # 0 if non-serializable
            "warn_large_state": bool,        # estimated_bytes_before above threshold
        }

    Useful for the caller to log a single structured "I pruned N
    messages, state went from X to Y bytes" line. The function itself
    only emits a logger.warning at LARGE_STATE_BYTES_WARN to avoid
    silently masking trends.
    """
    if not isinstance(state, dict):
        return state, {
            "original_message_count": None,
            "message_count": None,
            "messages_dropped": 0,
            "estimated_bytes_before": 0,
            "estimated_bytes_after": 0,
            "warn_large_state": False,
        }

    bytes_before = _estimate_json_bytes(state)
    pruned = trim_workflow_messages(state, max_messages=max_messages)
    bytes_after = _estimate_json_bytes(pruned)

    orig_msgs = state.get("messages") if isinstance(state.get("messages"), list) else None
    after_msgs = pruned.get("messages") if isinstance(pruned.get("messages"), list) else None
    orig_count = len(orig_msgs) if orig_msgs is not None else None
    after_count = len(after_msgs) if after_msgs is not None else None
    dropped = max(0, (orig_count or 0) - (after_count or 0))

    warn_large = bytes_before >= LARGE_STATE_BYTES_WARN
    if warn_large:
        logger.warning(
            "Workflow output_state estimated %.1f KB before persistence "
            "prune (messages: %s → %s). Investigate node-level state "
            "accumulation if this is recurring.",
            bytes_before / 1024,
            orig_count,
            after_count,
        )

    return pruned, {
        "original_message_count": orig_count,
        "message_count": after_count,
        "messages_dropped": dropped,
        "estimated_bytes_before": bytes_before,
        "estimated_bytes_after": bytes_after,
        "warn_large_state": warn_large,
    }
