"""
Bug Report Opening Service.

Runs the assistant-first opening turn for a public bug-report conversation.
Uses the shared ``run_synthetic_user_turn`` helper so the opening flows
through the same ConversationGraphExecutor, prompt builder, and tool
bindings as any other turn — just without persisting a user message.

Idempotency key: ``bug_report_opening`` on ``conversation_metadata``.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional

from sqlalchemy.orm import Session

from modules.models import Agent, BugReport, Conversation, Message, User
from modules.services.synthetic_turn import (
    already_completed,
    run_synthetic_user_turn,
)

logger = logging.getLogger(__name__)

BUG_REPORT_OPENING_KEY = "bug_report_opening"


def _derive_page_path(conversation: Conversation) -> Optional[str]:
    metadata = (
        conversation.conversation_metadata
        if isinstance(conversation.conversation_metadata, dict)
        else {}
    )
    ctx = metadata.get("conversation_context") if isinstance(metadata.get("conversation_context"), dict) else {}
    extra = ctx.get("extra") if isinstance(ctx.get("extra"), dict) else {}
    page = extra.get("page_path")
    if isinstance(page, str) and page.strip():
        return page[:120]
    return None


def _derive_reference_code(bug_report: Optional[BugReport]) -> Optional[str]:
    if not bug_report:
        return None
    code = getattr(bug_report, "reference_code", None)
    if isinstance(code, str) and code.strip():
        return code
    return None


def build_opening_prompt(
    *,
    conversation: Conversation,
    bug_report: Optional[BugReport],
) -> str:
    """
    Build the internal (non-persisted) prompt sent to the agent.

    Keep this lean. Tone/persona belongs in the intake agent's system
    prompt — not here. We just state facts and ask for the opener.
    """
    reference = _derive_reference_code(bug_report)
    page_path = _derive_page_path(conversation)

    parts = [
        "A user just opened a public bug-report chat.",
        "This is your first turn. The user has not spoken yet.",
    ]
    if reference:
        parts.append(f"Their reference code is {reference} — surface it in your reply.")

    submitted_summary: Optional[str] = None
    if bug_report and isinstance(bug_report.what_happened, str):
        wh = bug_report.what_happened.strip()
        if wh and not wh.startswith("[pending]"):
            submitted_summary = wh[:500]

    if submitted_summary:
        parts.append(
            "They already submitted a written report before opening chat. "
            f"Summary: {submitted_summary}"
        )
        if bug_report and isinstance(bug_report.expected_behavior, str):
            eb = bug_report.expected_behavior.strip()
            if eb:
                parts.append(f"Expected behavior: {eb[:300]}")
        parts.append(
            "Acknowledge what they wrote, confirm the reference code, and ask ONE "
            "follow-up question to fill the biggest gap — do not re-ask for the full story."
        )
    else:
        if page_path:
            parts.append(f"They came from the page: {page_path}.")
        parts.append(
            "Greet them briefly, acknowledge you're here to triage the issue, and "
            "ask the SINGLE most useful first question to understand what went wrong. "
            "Do not list options; ask one question."
        )

    parts.append(
        "Do NOT call any tools on this first turn. Wait for the user's reply "
        "before searching for duplicates or proposing triage."
    )
    return " ".join(parts)


class BugReportOpeningService:
    """Coordinates the assistant-first opening for bug-report conversations."""

    def __init__(self, db: Session):
        self.db = db

    def should_run(self, conversation: Conversation) -> bool:
        return not already_completed(conversation, BUG_REPORT_OPENING_KEY)

    async def run_opening(
        self,
        *,
        conversation: Conversation,
        agent: Agent,
        bug_report: Optional[BugReport] = None,
        user: Optional[User] = None,
        chunk_sink: Optional[Callable[[Dict[str, Any]], Any]] = None,
    ) -> Optional[Message]:
        """
        Execute the opening turn. Idempotent.

        Args:
            conversation: The freshly created bug-report conversation.
            agent: The resolved bug-intake agent.
            bug_report: The linked BugReport row, if one was created.
            user: Authenticated user (None for guests).
            chunk_sink: Optional callable for forwarding SSE chunks to an
                in-flight HTTP connection.

        Returns:
            The persisted assistant Message, or None if the opener was
            skipped (already completed) or the executor produced nothing.
        """
        if already_completed(conversation, BUG_REPORT_OPENING_KEY):
            logger.info(
                "Bug-report opening already completed for conversation %s; skipping",
                conversation.id,
            )
            return None

        prompt = build_opening_prompt(conversation=conversation, bug_report=bug_report)

        metadata: Dict[str, Any] = {
            "bug_report_opening": True,
            "content_type": "text",
            "modality": "text",
            "surface": "public_bug_report",
        }
        if bug_report is not None:
            metadata["bug_report_id"] = bug_report.id
            if bug_report.reference_code:
                metadata["bug_report_reference_code"] = bug_report.reference_code

        message = await run_synthetic_user_turn(
            db=self.db,
            conversation=conversation,
            agent=agent,
            user=user,
            internal_user_content=prompt,
            metadata=metadata,
            idempotency_key=BUG_REPORT_OPENING_KEY,
            chunk_sink=chunk_sink,
        )

        if message is None:
            logger.warning(
                "Bug-report opening produced no assistant message (conversation=%s)",
                conversation.id,
            )
        else:
            logger.info(
                "Bug-report opening persisted message %s on conversation %s",
                message.id,
                conversation.id,
            )

        return message


__all__ = ["BugReportOpeningService", "BUG_REPORT_OPENING_KEY", "build_opening_prompt"]
