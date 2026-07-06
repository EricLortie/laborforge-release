"""Tests for the approval-gate dispatch helper + decorator metadata.

This is the bridge between the ``@mcp_tool(approval_required=True)``
decorator and the ApprovalGateService. The tests here pin three
contracts:

1. The decorator stores ``_mcp_approval_required`` /
   ``_mcp_approval_context`` / ``_mcp_approval_tags`` on the
   decorated function, mirrored onto its wrapper.
2. ``extract_tool_metadata`` reads those attributes safely (default
   values for undecorated callables).
3. ``gate_tool_call`` returns passthrough for unflagged tools (cheap
   hot path), opens an approval request for flagged tools, and
   surfaces approval outcomes / errors as ``ApprovalOutcome``.
"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any, Dict
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.mcp_servers._framework import mcp_tool
from modules.services.approval_gate import (
    ToolMetadata,
    extract_tool_metadata,
    gate_tool_call,
)
from modules.services.approval_gate_service import (
    ApprovalGateError,
    ApprovalOutcome,
)


# ---------------------------------------------------------------------------
# Decorator metadata storage
# ---------------------------------------------------------------------------

class TestDecoratorMetadata:

    def test_default_is_not_approval_required(self):
        @mcp_tool(name="vanilla")
        async def _vanilla(self):
            return "ok"
        assert _vanilla._mcp_approval_required is False
        assert _vanilla._mcp_approval_context is None
        assert _vanilla._mcp_approval_tags == []

    def test_approval_required_stored(self):
        @mcp_tool(
            name="gated",
            approval_required=True,
            approval_context="Publish to live newsletter",
            approval_tags=["publish", "destructive"],
        )
        async def _gated(self):
            return "ok"
        assert _gated._mcp_approval_required is True
        assert _gated._mcp_approval_context == "Publish to live newsletter"
        assert _gated._mcp_approval_tags == ["publish", "destructive"]

    def test_metadata_mirrored_to_wrapper(self):
        """``@wraps`` returns a wrapper; the metadata must be visible
        on the wrapper too because that's what the framework
        registers."""
        @mcp_tool(
            name="gated2",
            approval_required=True,
            approval_context="ctx",
        )
        async def _gated2(self):
            return "ok"
        # The decorator returns a wrapper; check both.
        assert getattr(_gated2, "_mcp_approval_required", False) is True
        assert getattr(_gated2, "_mcp_approval_context", None) == "ctx"


# ---------------------------------------------------------------------------
# extract_tool_metadata
# ---------------------------------------------------------------------------

class TestExtractToolMetadata:

    def test_reads_decorated_function(self):
        @mcp_tool(
            name="publish_post",
            approval_required=True,
            approval_context="ctx",
            approval_tags=["a", "b"],
        )
        async def _publish(self):
            return "ok"
        md = extract_tool_metadata(_publish, server_name="social")
        assert md.tool_name == "publish_post"
        assert md.server_name == "social"
        assert md.approval_required is True
        assert md.approval_context == "ctx"
        assert md.approval_tags == ["a", "b"]

    def test_undecorated_callable_yields_defaults(self):
        """An ordinary function (no decorator) should not crash —
        defaults to non-flagged tool with the function's own __name__."""
        def plain_function():
            return "ok"
        md = extract_tool_metadata(plain_function)
        assert md.tool_name == "plain_function"
        assert md.approval_required is False
        assert md.approval_context is None
        assert md.approval_tags == []

    def test_handles_partial_metadata(self):
        """A tool decorated with approval_required but no context
        should still extract cleanly."""
        @mcp_tool(name="x", approval_required=True)
        async def _t(self):
            return "ok"
        md = extract_tool_metadata(_t)
        assert md.approval_required is True
        assert md.approval_context is None


# ---------------------------------------------------------------------------
# gate_tool_call — passthrough (hot path)
# ---------------------------------------------------------------------------

class TestGateToolCallPassthrough:

    @pytest.mark.asyncio
    async def test_unflagged_tool_returns_passthrough(self):
        @mcp_tool(name="vanilla")
        async def _vanilla(self):
            return "ok"

        # Passthrough must not even touch the DB / service.
        with patch("modules.services.approval_gate.ApprovalGateService") as svc_cls:
            outcome = await gate_tool_call(
                db=None,  # would crash if used
                ecosystem_id=42,
                agent_id=10,
                tool_callable=_vanilla,
                tool_args={"x": 1},
            )
            svc_cls.assert_not_called()

        assert outcome.allowed is True
        assert outcome.status == "passthrough"
        assert outcome.request_id is None


# ---------------------------------------------------------------------------
# gate_tool_call — flagged tools
# ---------------------------------------------------------------------------

class _FakeService:
    """Lightweight ApprovalGateService stand-in for gate_tool_call tests.

    The real service is exercised separately in
    test_approval_gate_service.py; here we want to test the helper's
    *integration* with it (does it call create_request with the right
    args, does it propagate the outcome) without re-mocking SQLAlchemy.
    """

    def __init__(
        self,
        *,
        create_outcome: SimpleNamespace,
        await_outcome: ApprovalOutcome,
        create_raises: Exception = None,
        await_raises: Exception = None,
    ):
        self._create_outcome = create_outcome
        self._await_outcome = await_outcome
        self._create_raises = create_raises
        self._await_raises = await_raises
        self.create_calls = []
        self.await_calls = []

    def create_request(self, **kwargs):
        self.create_calls.append(kwargs)
        if self._create_raises:
            raise self._create_raises
        return self._create_outcome

    async def await_decision(self, request_id, **kwargs):
        self.await_calls.append((request_id, kwargs))
        if self._await_raises:
            raise self._await_raises
        return self._await_outcome


@pytest.mark.asyncio
async def test_flagged_tool_routes_through_service_and_returns_outcome():
    @mcp_tool(
        name="publish_post",
        approval_required=True,
        approval_context="Publish to substack",
        approval_tags=["publish"],
    )
    async def _publish(self):
        return "ok"

    request_info = SimpleNamespace(request_id="req-xyz")
    expected_outcome = ApprovalOutcome(
        allowed=True, status="approved",
        request_id="req-xyz", reason="ok",
        approver_user_id=5, decided_at_iso="2026-05-22T12:00:00+00:00",
    )
    svc = _FakeService(create_outcome=request_info, await_outcome=expected_outcome)

    outcome = await gate_tool_call(
        db=MagicMock(),
        ecosystem_id=42,
        agent_id=10,
        tool_callable=_publish,
        tool_args={"draft_id": 99},
        server_name="social-mcp-server",
        conversation_id=100,
        service=svc,
    )

    # create_request was called with the right args projected from decorator metadata.
    assert len(svc.create_calls) == 1
    call = svc.create_calls[0]
    assert call["tool_name"] == "publish_post"
    assert call["server_name"] == "social-mcp-server"
    assert call["tool_args"] == {"draft_id": 99}
    assert call["approval_context"] == "Publish to substack"
    assert call["tags"] == ["publish"]
    assert call["conversation_id"] == 100
    assert call["agent_id"] == 10

    # await_decision was called with the new request id.
    assert svc.await_calls[0][0] == "req-xyz"

    # Outcome propagated verbatim.
    assert outcome == expected_outcome


@pytest.mark.asyncio
async def test_denied_outcome_propagates():
    @mcp_tool(name="publish_post", approval_required=True)
    async def _publish(self):
        return "ok"

    request_info = SimpleNamespace(request_id="req-deny")
    denied = ApprovalOutcome(
        allowed=False, status="denied",
        request_id="req-deny", reason="not safe yet",
        approver_user_id=5, decided_at_iso=None,
    )
    svc = _FakeService(create_outcome=request_info, await_outcome=denied)
    outcome = await gate_tool_call(
        db=MagicMock(), ecosystem_id=42, agent_id=10,
        tool_callable=_publish, tool_args={},
        service=svc,
    )
    assert outcome.allowed is False
    assert outcome.status == "denied"


@pytest.mark.asyncio
async def test_create_request_failure_fails_closed():
    """If the service refuses to open the request (missing agent,
    bad input), the gate must return allowed=False, not silently
    fall through to 'no gate, proceed.'"""
    @mcp_tool(name="publish_post", approval_required=True)
    async def _publish(self):
        return "ok"

    svc = _FakeService(
        create_outcome=None,
        await_outcome=None,
        create_raises=ApprovalGateError("Agent 10 not found"),
    )
    outcome = await gate_tool_call(
        db=MagicMock(), ecosystem_id=42, agent_id=10,
        tool_callable=_publish, tool_args={},
        service=svc,
    )
    assert outcome.allowed is False
    assert outcome.status == "errored"
    assert "Agent 10 not found" in outcome.reason


@pytest.mark.asyncio
async def test_unexpected_exception_in_create_fails_closed():
    """Random RuntimeError out of create_request must still produce
    a clean errored outcome, not a stack trace into the tool dispatcher."""
    @mcp_tool(name="publish_post", approval_required=True)
    async def _publish(self):
        return "ok"

    svc = _FakeService(
        create_outcome=None, await_outcome=None,
        create_raises=RuntimeError("DB connection lost"),
    )
    outcome = await gate_tool_call(
        db=MagicMock(), ecosystem_id=42, agent_id=10,
        tool_callable=_publish, tool_args={}, service=svc,
    )
    assert outcome.allowed is False
    assert outcome.status == "errored"


@pytest.mark.asyncio
async def test_await_decision_failure_fails_closed():
    @mcp_tool(name="publish_post", approval_required=True)
    async def _publish(self):
        return "ok"

    request_info = SimpleNamespace(request_id="req-x")
    svc = _FakeService(
        create_outcome=request_info, await_outcome=None,
        await_raises=RuntimeError("poll failed"),
    )
    outcome = await gate_tool_call(
        db=MagicMock(), ecosystem_id=42, agent_id=10,
        tool_callable=_publish, tool_args={}, service=svc,
    )
    assert outcome.allowed is False
    assert outcome.status == "errored"
    assert outcome.request_id == "req-x"  # we know which row to look at


@pytest.mark.asyncio
async def test_redactor_applied_before_persistence():
    """When a redactor is supplied, the redacted view is what lands in
    the audit row. The original ``tool_args`` dict is NOT mutated."""
    @mcp_tool(name="publish_post", approval_required=True)
    async def _publish(self):
        return "ok"

    original_args = {"password": "hunter2", "title": "draft"}
    def _redact(args):
        return {k: ("[REDACTED]" if k == "password" else v) for k, v in args.items()}

    request_info = SimpleNamespace(request_id="req-r")
    outcome_obj = ApprovalOutcome(
        allowed=True, status="approved", request_id="req-r",
        reason=None, approver_user_id=5, decided_at_iso=None,
    )
    svc = _FakeService(create_outcome=request_info, await_outcome=outcome_obj)
    await gate_tool_call(
        db=MagicMock(), ecosystem_id=42, agent_id=10,
        tool_callable=_publish, tool_args=original_args,
        redactor=_redact, service=svc,
    )
    persisted = svc.create_calls[0]["tool_args"]
    assert persisted["password"] == "[REDACTED]"
    assert persisted["title"] == "draft"
    # Original was not mutated.
    assert original_args["password"] == "hunter2"
