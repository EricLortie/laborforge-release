"""Tests for A2ATaskExecutor.send_message_streaming.

The previous ``/a2a/v1/stream`` endpoint was a stub that called the
blocking ``send_message`` and emitted only ``taskCreated`` + ``taskComplete``
around the completed call. These tests pin the contract of the real
streaming variant so future changes preserve the wire format federated
peers depend on.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Shape of the event stream
# ---------------------------------------------------------------------------


class TestStreamingShape:
    @pytest.mark.asyncio
    async def test_method_is_async_generator(self):
        """The method must be an async generator (yields, never returns)."""
        import inspect
        from modules.protocols.a2a.task_executor import A2ATaskExecutor

        assert inspect.isasyncgenfunction(A2ATaskExecutor.send_message_streaming)

    @pytest.mark.asyncio
    async def test_empty_message_yields_error(self):
        """A message with no text parts yields a single error event."""
        from modules.protocols.a2a.task_executor import A2ATaskExecutor

        executor = A2ATaskExecutor(db=MagicMock())
        events = []
        async for event in executor.send_message_streaming(message={"parts": []}):
            events.append(event)

        assert len(events) == 1
        assert events[0]["event"] == "error"
        assert "text part" in events[0]["data"]["error"]

    @pytest.mark.asyncio
    async def test_unresolvable_agent_yields_taskCreated_then_taskComplete(self):
        """When no agent matches, the request still produces a rejected
        task row with taskCreated + taskComplete events — so the federated
        peer sees a terminal status instead of a hung stream."""
        from modules.protocols.a2a.task_executor import A2ATaskExecutor

        executor = A2ATaskExecutor(db=MagicMock())
        executor._extract_text_from_parts = MagicMock(return_value="hello")
        executor._resolve_agent = MagicMock(return_value=(None, "No agent available"))

        events = []
        async for event in executor.send_message_streaming(
            message={"parts": [{"text": "hi"}], "messageId": "m1"}
        ):
            events.append(event)

        # Must produce taskCreated then taskComplete (rejection still goes
        # through the normal terminal-event flow).
        assert [e["event"] for e in events] == ["taskCreated", "taskComplete"]


# ---------------------------------------------------------------------------
# Wire format — keys federated peers depend on
# ---------------------------------------------------------------------------


class TestSSEWireFormat:
    @pytest.mark.asyncio
    async def test_event_dict_shape(self):
        """Every yielded dict must have exactly ``event`` and ``data`` keys.

        The HTTP layer serialises each one as
        ``event: <name>\\ndata: <json>\\n\\n`` so the keys must match
        what the SSE writer expects.
        """
        from modules.protocols.a2a.task_executor import A2ATaskExecutor

        executor = A2ATaskExecutor(db=MagicMock())
        executor._extract_text_from_parts = MagicMock(return_value="")

        async for event in executor.send_message_streaming(message={"parts": []}):
            assert set(event.keys()) == {"event", "data"}
            assert isinstance(event["event"], str)
            assert isinstance(event["data"], dict)


# ---------------------------------------------------------------------------
# Defensive: continuing an existing task falls back to blocking + emits
# both terminal events so the wire format stays consistent.
# ---------------------------------------------------------------------------


class TestExistingTaskFallback:
    @pytest.mark.asyncio
    async def test_taskId_set_falls_back_to_blocking_send_message(self):
        """When the client passes ``taskId`` (continuing a task), the
        streaming method delegates to the blocking send_message and emits
        a single taskCreated + taskComplete around it. Streaming of
        per-turn chunks for continuations is a known limitation; the
        terminal-event contract is preserved either way."""
        from modules.protocols.a2a.task_executor import A2ATaskExecutor

        executor = A2ATaskExecutor(db=MagicMock())
        executor._extract_text_from_parts = MagicMock(return_value="more text")
        executor.send_message = AsyncMock(
            return_value=({"task_id": "abc", "status": "completed"}, None)
        )

        events = []
        async for event in executor.send_message_streaming(
            message={"parts": [{"text": "more"}], "taskId": "abc"}
        ):
            events.append(event)

        assert [e["event"] for e in events] == ["taskCreated", "taskComplete"]
        # Both events carry the same task payload (the blocking call's result)
        assert events[0]["data"] == events[1]["data"]
        executor.send_message.assert_awaited_once()
