"""Unit tests for Osprey inline policy gate."""

import asyncio
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch, AsyncMock

import pytest

from modules.integrations.osprey.inline_gate import (
    InlineGate,
    GateDecision,
    GateResult,
    GATE_TIMEOUT_SECONDS,
)


def _mock_mode(mode="observe", enabled=True, fail_open=True, inline_action_types=None):
    from modules.integrations.osprey.mode_service import ResolvedMode
    return ResolvedMode(
        mode=mode,
        enabled=enabled,
        fail_open=fail_open,
        inline_action_types=inline_action_types or [],
        source="test",
    )


class TestGateDecisions:
    @pytest.mark.asyncio
    async def test_disabled_mode(self):
        db = MagicMock()
        gate = InlineGate(db)

        with patch.object(gate._mode_service, "resolve", return_value=_mock_mode(mode="disabled")):
            result = await gate.check(ecosystem_id=1, action_type="tool.call")

        assert result.decision == GateDecision.DISABLED

    @pytest.mark.asyncio
    async def test_observe_mode_allows(self):
        db = MagicMock()
        gate = InlineGate(db)

        with patch.object(gate._mode_service, "resolve", return_value=_mock_mode(mode="observe")):
            result = await gate.check(ecosystem_id=1, action_type="tool.call")

        assert result.decision == GateDecision.OBSERVE

    @pytest.mark.asyncio
    async def test_enforce_selected_allows_unscoped_action(self):
        db = MagicMock()
        gate = InlineGate(db)

        mode = _mock_mode(mode="enforce_selected", inline_action_types=["email.send"])
        with patch.object(gate._mode_service, "resolve", return_value=mode):
            result = await gate.check(ecosystem_id=1, action_type="tool.call")

        assert result.decision == GateDecision.ALLOW

    @pytest.mark.asyncio
    async def test_enforce_full_checks_verdicts(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
        gate = InlineGate(db)

        mode = _mock_mode(mode="enforce_full")
        with patch.object(gate._mode_service, "resolve", return_value=mode):
            result = await gate.check(
                ecosystem_id=1, action_type="tool.call", tool_name="browser.navigate",
            )

        assert result.decision == GateDecision.ALLOW
        assert "No pending verdict" in result.reason


class TestFailPolicy:
    @pytest.mark.asyncio
    async def test_timeout_fail_open(self):
        db = MagicMock()
        gate = InlineGate(db, timeout=0.01)

        async def slow_evaluate(**kwargs):
            await asyncio.sleep(1)
            return GateResult(decision=GateDecision.ALLOW)

        with patch.object(gate._mode_service, "resolve", return_value=_mock_mode(fail_open=True)):
            with patch.object(gate, "_evaluate", side_effect=slow_evaluate):
                result = await gate.check(ecosystem_id=1, action_type="tool.call")

        assert result.decision == GateDecision.ALLOW
        assert result.fail_policy_applied is True

    @pytest.mark.asyncio
    async def test_timeout_fail_closed(self):
        db = MagicMock()
        gate = InlineGate(db, timeout=0.01)

        async def slow_evaluate(**kwargs):
            await asyncio.sleep(1)
            return GateResult(decision=GateDecision.ALLOW)

        with patch.object(gate._mode_service, "resolve", return_value=_mock_mode(fail_open=False)):
            with patch.object(gate, "_evaluate", side_effect=slow_evaluate):
                result = await gate.check(ecosystem_id=1, action_type="tool.call")

        assert result.decision == GateDecision.REJECT
        assert result.fail_policy_applied is True

    @pytest.mark.asyncio
    async def test_error_fail_open(self):
        db = MagicMock()
        gate = InlineGate(db)

        with patch.object(gate._mode_service, "resolve", return_value=_mock_mode(fail_open=True)):
            with patch.object(gate, "_evaluate", side_effect=RuntimeError("boom")):
                result = await gate.check(ecosystem_id=1, action_type="tool.call")

        assert result.decision == GateDecision.ALLOW
        assert result.fail_policy_applied is True

    @pytest.mark.asyncio
    async def test_error_fail_closed(self):
        db = MagicMock()
        gate = InlineGate(db)

        with patch.object(gate._mode_service, "resolve", return_value=_mock_mode(fail_open=False)):
            with patch.object(gate, "_evaluate", side_effect=RuntimeError("boom")):
                result = await gate.check(ecosystem_id=1, action_type="tool.call")

        assert result.decision == GateDecision.REJECT
        assert result.fail_policy_applied is True


class TestLatencyTracking:
    @pytest.mark.asyncio
    async def test_latency_is_recorded(self):
        db = MagicMock()
        gate = InlineGate(db)

        with patch.object(gate._mode_service, "resolve", return_value=_mock_mode(mode="disabled")):
            result = await gate.check(ecosystem_id=1, action_type="tool.call")

        assert result.latency_ms >= 0
