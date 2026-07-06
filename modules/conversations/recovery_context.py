"""Recovery context for resuming agents.

Capability B (resume-after-bug) of the agent-modes/resumption initiative — see
``docs/architecture/AGENT_MODES_AND_RESUMPTION_KEYSTONE.md`` (Part IV).

B1a surfaces a passive "Resumption Context" section in the prompt. This module is
the *structured, pull* counterpart: ``build_recovery_context`` assembles the same
recovery signal as a dict, exposed to agents on demand via the
``get_recovery_context`` tool (registered in ``graph_factory._get_agent_tools``).
It reads the error fields ``graph_executor`` already records on the conversation
(``consecutive_errors`` / ``last_execution_error``; cleared on success by
``_reset_consecutive_errors``) plus the account-wide LLM backbone health, so an
agent can decide whether to retry, change approach, or escalate.

Pure + duck-typed + fail-safe: never raises on a missing field or an unavailable
health probe (callers run inside tool assembly, which must never break a turn).
"""

from __future__ import annotations

import logging
from typing import Any, Dict

logger = logging.getLogger(__name__)


def build_recovery_context(conversation: Any, db: Any = None) -> Dict[str, Any]:
    """Build a structured resume/recovery status for ``conversation``.

    Args:
        conversation: the current Conversation (duck-typed; ``None`` tolerated).
        db: a DB session for the LLM-backbone health probe. If ``None`` the probe
            is skipped and ``backbone_healthy`` defaults to ``True``.

    Returns a JSON-serialisable dict: ``success``, ``conversation_id``,
    ``resuming``, ``consecutive_errors``, ``last_error``, ``backbone_healthy``,
    ``backbone_status``, ``guidance``.
    """
    consecutive = 0
    last_error = None
    conversation_id = None
    if conversation is not None:
        consecutive = int(getattr(conversation, "consecutive_errors", 0) or 0)
        last_error = getattr(conversation, "last_execution_error", None) or None
        conversation_id = getattr(conversation, "id", None)
    resuming = consecutive > 0

    backbone_healthy = True
    backbone_status = None
    if db is not None:
        try:
            from modules.tasks._llm_gate import llm_backbone_blocked

            blocked, reason = llm_backbone_blocked(db=db)
            backbone_healthy = not blocked
            backbone_status = (reason or None) if blocked else None
        except Exception as exc:  # best-effort probe — never break the caller
            logger.debug("recovery_context backbone probe failed: %s", exc)

    return {
        "success": True,
        "conversation_id": int(conversation_id) if conversation_id else None,
        "resuming": resuming,
        "consecutive_errors": consecutive,
        "last_error": last_error,
        "backbone_healthy": backbone_healthy,
        "backbone_status": backbone_status,
        "guidance": (
            "You are resuming after an interrupted attempt. Continue from the progress "
            "already shown in your context instead of restarting; if the same step keeps "
            "failing, change approach or escalate rather than retrying it identically."
            if resuming
            else "No interrupted attempt on record for this conversation — proceed normally."
        ),
    }
