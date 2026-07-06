"""Tests for the MCP-dispatcher entry point gate_tool_call.

This is the variant living in ``modules.services.approval_gate_service``
(distinct from the in-process callable-based variant in
``modules.services.approval_gate``). It takes a tool name + server
instance id, looks up the discovered-tool record, runs the cascading
policy resolver, then either short-circuits or opens a gate request.

Coverage matrix:

    enforcement     ungated?    expected behavior
    --------------- ----------- --------------------------------------
    disabled        any         passthrough, no row
    log_only        gated       allowed=True, status=log_only_passthrough
                                logged but no row
    enforced        not gated   passthrough, no row
    enforced        auto_approve  row created + decision recorded auto
    enforced        auto_deny     row created + decision recorded auto
    enforced        require_human row created, await loop runs
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.services.approval_gate_service import (
    ApprovalGateService,
    ApprovalOutcome,
    gate_tool_call,
)
from modules.services.approval_policy_service import (
    ACTION_AUTO_APPROVE,
    ACTION_AUTO_DENY,
    ACTION_REQUIRE_HUMAN,
    ENFORCEMENT_DISABLED,
    ENFORCEMENT_ENFORCED,
    ENFORCEMENT_LOG_ONLY,
    PolicyDecision,
)


# ---------------------------------------------------------------------------
# Fixtures + helpers
# ---------------------------------------------------------------------------


def _patch_policy(decision: PolicyDecision):
    """Force ApprovalPolicyService.evaluate to return `decision`."""
    return patch(
        "modules.services.approval_policy_service.ApprovalPolicyService.evaluate",
        return_value=decision,
    )


def _patch_tool_record(record: Optional[Any]):
    """Force the discovered-tool lookup to return ``record``."""
    fake_query = MagicMock()
    fake_query.filter.return_value = fake_query
    fake_query.first.return_value = record
    return fake_query


def _fake_db() -> MagicMock:
    """A SessionLocal stand-in.

    The function under test queries Agent, Conversation, and
    MCPDiscoveredTool. The simplest pattern is to return a fresh
    MagicMock for each query so callers can configure them per-test.
    """
    db = MagicMock()
    db.close = MagicMock()
    return db


def _decision(
    *,
    needs_approval: bool,
    action: str = ACTION_REQUIRE_HUMAN,
    enforcement: str = ENFORCEMENT_ENFORCED,
    source: str = "test",
    reason: Optional[str] = None,
    tags: Optional[List[str]] = None,
    timeout: Optional[timedelta] = None,
) -> PolicyDecision:
    return PolicyDecision(
        needs_approval=needs_approval,
        action=action,
        enforcement=enforcement,
        source=source,
        reason=reason,
        tags=tuple(tags or ()),
        timeout=timeout,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_passthrough_when_not_gated():
    db = _fake_db()
    db.query.return_value = _patch_tool_record(None)
    with _patch_policy(
        _decision(needs_approval=False, enforcement=ENFORCEMENT_ENFORCED, source="ungated")
    ):
        outcome = await gate_tool_call(
            db,
            ecosystem_id=1,
            agent_id=2,
            tool_name="t",
            server_name="s",
            server_instance_id=10,
        )
    assert outcome.allowed is True
    assert outcome.status == "passthrough"
    assert outcome.request_id is None


@pytest.mark.asyncio
async def test_passthrough_when_enforcement_disabled():
    db = _fake_db()
    db.query.return_value = _patch_tool_record(None)
    with _patch_policy(
        _decision(needs_approval=True, enforcement=ENFORCEMENT_DISABLED)
    ):
        outcome = await gate_tool_call(
            db,
            ecosystem_id=1,
            agent_id=2,
            tool_name="t",
            server_name="s",
            server_instance_id=10,
        )
    assert outcome.allowed is True
    assert outcome.status == "passthrough"


@pytest.mark.asyncio
async def test_log_only_mode_passes_through_and_records_nothing():
    db = _fake_db()
    db.query.return_value = _patch_tool_record(None)
    # Patch the service to make sure create_request is NOT called in log_only.
    with _patch_policy(
        _decision(
            needs_approval=True,
            enforcement=ENFORCEMENT_LOG_ONLY,
            action=ACTION_REQUIRE_HUMAN,
            source="platform_default",
            reason="would have gated",
        )
    ), patch.object(
        ApprovalGateService, "create_request", side_effect=AssertionError("should not be called")
    ):
        outcome = await gate_tool_call(
            db,
            ecosystem_id=1,
            agent_id=2,
            tool_name="t",
            server_name="s",
            server_instance_id=10,
        )
    assert outcome.allowed is True
    assert outcome.status == "log_only_passthrough"
    assert outcome.request_id is None
    assert outcome.reason == "would have gated"


@pytest.mark.asyncio
async def test_enforced_auto_approve_writes_row_and_records_decision():
    db = _fake_db()
    db.query.return_value = _patch_tool_record(None)
    fake_info = SimpleNamespace(request_id="req-aa")
    with _patch_policy(
        _decision(
            needs_approval=True,
            enforcement=ENFORCEMENT_ENFORCED,
            action=ACTION_AUTO_APPROVE,
            source="ecosystem_rule:1",
            reason="auto by rule",
        )
    ), patch.object(
        ApprovalGateService, "create_request", return_value=fake_info
    ) as create_req, patch.object(
        ApprovalGateService, "record_decision", return_value=None
    ) as record_dec:
        outcome = await gate_tool_call(
            db,
            ecosystem_id=1,
            agent_id=2,
            tool_name="t",
            server_name="s",
            server_instance_id=10,
        )
    assert outcome.allowed is True
    assert outcome.status == "auto_approved"
    assert outcome.request_id == "req-aa"
    create_req.assert_called_once()
    # The synthetic decision must be recorded with source=auto_rule.
    record_dec.assert_called_once()
    assert record_dec.call_args.kwargs["decision_source"] == "auto_rule"
    assert record_dec.call_args.kwargs["decision"] == "approved"


@pytest.mark.asyncio
async def test_enforced_auto_deny_writes_row_and_returns_denied():
    db = _fake_db()
    db.query.return_value = _patch_tool_record(None)
    fake_info = SimpleNamespace(request_id="req-ad")
    with _patch_policy(
        _decision(
            needs_approval=True,
            enforcement=ENFORCEMENT_ENFORCED,
            action=ACTION_AUTO_DENY,
            source="ecosystem_rule:5",
            reason="auto-denied by rule",
        )
    ), patch.object(
        ApprovalGateService, "create_request", return_value=fake_info
    ), patch.object(
        ApprovalGateService, "record_decision", return_value=None
    ) as record_dec:
        outcome = await gate_tool_call(
            db,
            ecosystem_id=1,
            agent_id=2,
            tool_name="t",
            server_name="s",
            server_instance_id=10,
        )
    assert outcome.allowed is False
    assert outcome.status == "denied"
    assert record_dec.call_args.kwargs["decision"] == "denied"


@pytest.mark.asyncio
async def test_enforced_require_human_creates_row_and_awaits_decision():
    db = _fake_db()
    db.query.return_value = _patch_tool_record(None)
    fake_info = SimpleNamespace(request_id="req-rh")
    fake_outcome = ApprovalOutcome(
        allowed=True,
        status="approved",
        request_id="req-rh",
        reason="operator said ok",
        approver_user_id=99,
        decided_at_iso="2026-05-29T00:00:00+00:00",
    )
    with _patch_policy(
        _decision(
            needs_approval=True,
            enforcement=ENFORCEMENT_ENFORCED,
            action=ACTION_REQUIRE_HUMAN,
            source="platform_default",
            timeout=timedelta(seconds=42),
        )
    ), patch.object(
        ApprovalGateService, "create_request", return_value=fake_info
    ) as create_req, patch.object(
        ApprovalGateService, "await_decision", new_callable=AsyncMock,
        return_value=fake_outcome,
    ) as await_dec:
        outcome = await gate_tool_call(
            db,
            ecosystem_id=1,
            agent_id=2,
            tool_name="t",
            server_name="s",
            server_instance_id=10,
        )
    assert outcome is fake_outcome
    create_req.assert_called_once()
    await_dec.assert_awaited_once()
    # The timeout from the policy decision flows into await_decision.
    assert await_dec.call_args.kwargs.get("timeout") == timedelta(seconds=42)


@pytest.mark.asyncio
async def test_unknown_action_falls_back_to_require_human():
    """An ecosystem rule with a bogus action value must not silently
    short-circuit to approve/deny. The policy layer treats unknown
    actions as fall-through; we re-confirm gate_tool_call honors that."""
    db = _fake_db()
    db.query.return_value = _patch_tool_record(None)
    fake_info = SimpleNamespace(request_id="req-fb")
    fake_outcome = ApprovalOutcome(
        allowed=False, status="timed_out", request_id="req-fb",
        reason=None, approver_user_id=None, decided_at_iso=None,
    )
    with _patch_policy(
        _decision(
            needs_approval=True,
            enforcement=ENFORCEMENT_ENFORCED,
            # Anything not in {auto_approve, auto_deny} falls into the
            # require_human branch in gate_tool_call.
            action="quietly_proceed",
            source="ecosystem_rule:1",
        )
    ), patch.object(
        ApprovalGateService, "create_request", return_value=fake_info
    ), patch.object(
        ApprovalGateService, "await_decision", new_callable=AsyncMock,
        return_value=fake_outcome,
    ) as await_dec:
        outcome = await gate_tool_call(
            db,
            ecosystem_id=1,
            agent_id=2,
            tool_name="t",
            server_name="s",
            server_instance_id=10,
        )
    assert outcome is fake_outcome
    await_dec.assert_awaited_once()
