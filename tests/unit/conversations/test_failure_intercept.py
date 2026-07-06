"""Unit tests for ConversationGraphExecutor._intercept_failure_message.

The intercept is the choke point at the message-persistence boundary that
prevents platform-emitted failure debris from being stored as agent thought
in `messages.content`. It must:

- For internal conversations (journal, agent-task, agent-agent): drop the
  message entirely, increment consecutive_errors, record last_execution_error.
- For user-facing conversations: preserve the row (the SSE stream already
  flushed text to the client) but tag message_metadata so downstream filters
  can hide it.
- Always tag metadata regardless of route, for observability.
- Return False for legitimate content so the executor persists normally.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


def _executor():
    """Construct a bare ConversationGraphExecutor without going through __init__.

    The intercept method only touches `self.db.add` and the args we pass it.
    Everything else on the executor (LLM client, checkpointer, etc.) is
    irrelevant to this method.
    """
    from modules.conversations.graph_executor import ConversationGraphExecutor

    inst = ConversationGraphExecutor.__new__(ConversationGraphExecutor)
    inst.db = MagicMock()
    return inst


def _conv(conversation_type: str, *, consecutive_errors: int = 0):
    return SimpleNamespace(
        id=42,
        conversation_type=conversation_type,
        consecutive_errors=consecutive_errors,
        last_execution_error=None,
    )


def _agent(slug="test-agent"):
    return SimpleNamespace(id=7, slug=slug, name="Test Agent")


# ---------------------------------------------------------------------------
# Internal conversations — failure debris must NOT persist
# ---------------------------------------------------------------------------

class TestInternalConversationDrop:
    @pytest.mark.parametrize("conv_type", ["journal", "agent-task", "agent-agent"])
    def test_all_providers_failed_dropped(self, conv_type):
        executor = _executor()
        conversation = _conv(conv_type)
        agent = _agent()
        message_data = {
            "content": "[ALL PROVIDERS FAILED]\nTried 3 attempt(s).",
            "message_metadata": {},
        }

        intercepted = executor._intercept_failure_message(
            message_data=message_data,
            conversation=conversation,
            agent=agent,
        )

        assert intercepted is True
        # Counter incremented; existing 3-error cooldown kicks in on recurrence.
        assert conversation.consecutive_errors == 1
        # Diagnostic trail captured on the conversation row.
        assert conversation.last_execution_error is not None
        assert "[ALL PROVIDERS FAILED]" in conversation.last_execution_error

    def test_message_generation_failed_dropped(self):
        executor = _executor()
        conversation = _conv("journal", consecutive_errors=2)
        message_data = {
            "content": "[Message generation failed: ConnectionError]",
            "message_metadata": {},
        }

        intercepted = executor._intercept_failure_message(
            message_data=message_data,
            conversation=conversation,
            agent=_agent(),
        )

        assert intercepted is True
        # Increments preserve the existing counter; doesn't reset.
        assert conversation.consecutive_errors == 3

    def test_empty_content_dropped_in_internal_conversation(self):
        executor = _executor()
        conversation = _conv("agent-task")
        message_data = {"content": "", "message_metadata": {}}

        intercepted = executor._intercept_failure_message(
            message_data=message_data,
            conversation=conversation,
            agent=_agent(),
        )

        assert intercepted is True
        assert conversation.consecutive_errors == 1


# ---------------------------------------------------------------------------
# User-facing conversations — keep but tag
# ---------------------------------------------------------------------------

class TestUserFacingConversationTag:
    @pytest.mark.parametrize(
        "conv_type", ["user-agent", "mixed-group", "supervised-group", "network-group"]
    )
    def test_failure_text_kept_but_tagged(self, conv_type):
        executor = _executor()
        conversation = _conv(conv_type)
        message_data = {
            "content": "[ALL PROVIDERS FAILED]\nDetails here. Retry after 30s.",
            "message_metadata": {},
        }

        intercepted = executor._intercept_failure_message(
            message_data=message_data,
            conversation=conversation,
            agent=_agent(),
        )

        # Caller still persists — the SSE stream already flushed this content.
        assert intercepted is False
        # Metadata is tagged for downstream filtering / observability.
        meta = message_data["message_metadata"]
        assert meta["failure_intercepted"] is True
        assert meta["failure_class"] == "all_providers_failed"
        assert meta["retry_after_s"] == 30.0
        assert meta["failure_sentinel_prefix"] == "[ALL PROVIDERS FAILED]"
        # Counter NOT incremented for user-facing — that path tracks errors
        # via the explicit error-handling branch upstream.
        assert conversation.consecutive_errors == 0


# ---------------------------------------------------------------------------
# Negative cases — real content must pass through untouched
# ---------------------------------------------------------------------------

class TestPassThrough:
    @pytest.mark.parametrize(
        "conv_type",
        ["journal", "agent-task", "agent-agent", "user-agent", "supervised-group"],
    )
    def test_real_content_not_intercepted(self, conv_type):
        executor = _executor()
        conversation = _conv(conv_type)
        message_data = {
            "content": (
                "## Outcome\nPosted bootstrap status to qa-triage room. "
                "Three issues filed. ## Verification\nConfirmed via "
                "get_room_messages."
            ),
            "message_metadata": {"existing_key": "preserved"},
        }

        intercepted = executor._intercept_failure_message(
            message_data=message_data,
            conversation=conversation,
            agent=_agent(),
        )

        assert intercepted is False
        # Existing metadata not clobbered.
        assert message_data["message_metadata"]["existing_key"] == "preserved"
        # No failure tags added.
        assert "failure_intercepted" not in message_data["message_metadata"]
        # Conversation counters untouched.
        assert conversation.consecutive_errors == 0
        assert conversation.last_execution_error is None


# ---------------------------------------------------------------------------
# Robustness — message_metadata may be None or missing
# ---------------------------------------------------------------------------

class TestMetadataRobustness:
    def test_none_metadata_replaced_with_dict(self):
        executor = _executor()
        conversation = _conv("user-agent")
        message_data = {
            "content": "[ALL PROVIDERS FAILED]\nDetails.",
            "message_metadata": None,
        }

        intercepted = executor._intercept_failure_message(
            message_data=message_data,
            conversation=conversation,
            agent=_agent(),
        )

        assert intercepted is False
        assert isinstance(message_data["message_metadata"], dict)
        assert message_data["message_metadata"]["failure_intercepted"] is True

    def test_missing_metadata_key_added(self):
        executor = _executor()
        conversation = _conv("user-agent")
        message_data = {"content": "[ALL PROVIDERS FAILED]\nDetails."}

        intercepted = executor._intercept_failure_message(
            message_data=message_data,
            conversation=conversation,
            agent=_agent(),
        )

        assert intercepted is False
        assert "message_metadata" in message_data
        assert message_data["message_metadata"]["failure_intercepted"] is True

    def test_non_dict_metadata_replaced(self):
        executor = _executor()
        conversation = _conv("journal")
        message_data = {
            "content": "[ALL PROVIDERS FAILED]\n",
            "message_metadata": "this should never happen but must not crash",
        }

        intercepted = executor._intercept_failure_message(
            message_data=message_data,
            conversation=conversation,
            agent=_agent(),
        )

        assert intercepted is True
        assert isinstance(message_data["message_metadata"], dict)
