"""Unit tests for the AEP oversight dispatch adapter (Phase 1 chokepoint).

Pure-Python: DB is a MagicMock; the policy resolver is exercised through
its real code path with patched config (same harness as
``test_oversight_policy_service.py``).
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.services.oversight_dispatch import (
    BLOCKING_LEVELS,
    UNTAGGED_CAPABILITY,
    oversight_blocks_call,
    oversight_error_payload,
    resolve_tool_oversight,
)
from modules.services.oversight_policy_service import (
    ENFORCEMENT_ENFORCED,
    ENFORCEMENT_LOG_ONLY,
    LEVEL_AGENT_REVIEW,
    LEVEL_AUTONOMOUS,
    LEVEL_DUAL_CONTROL,
    LEVEL_FORBIDDEN,
    LEVEL_HUMAN_APPROVAL,
    LEVEL_NOTIFY,
    LEVEL_OBSERVED,
    OVERSIGHT_LEVEL_RANKS,
    OversightDecision,
)

POLICY_MOD = "modules.services.oversight_policy_service"


def _resolve(merged, *, capabilities=None, tool_record=None, manager_raises=False):
    """Run resolve_tool_oversight with the policy surfaces patched."""
    db = MagicMock()
    # First .query() chain serves MCPDiscoveredTool lookup, later ones the
    # Agent + residency lookups — a single permissive chain covers all.
    db.query.return_value.filter.return_value.first.side_effect = [
        tool_record,  # MCPDiscoveredTool (only consulted when caps not given)
        None,         # Agent
        None,         # residency row
        None, None, None,  # slack for per-capability residency lookups
    ]

    manager = MagicMock()
    if manager_raises:
        manager.return_value.get_oversight_config.side_effect = RuntimeError("boom")
    else:
        manager.return_value.get_oversight_config.return_value = (
            merged, "ecosystem", False,
        )

    with patch(f"{POLICY_MOD}._load_platform_yaml", return_value=merged), \
         patch(f"{POLICY_MOD}.CascadingConfigManager", manager), \
         patch(f"{POLICY_MOD}.get_current_environment", return_value="dev"):
        return resolve_tool_oversight(
            db,
            ecosystem_id=7,
            agent_id=None,
            tool_name="some_tool",
            server_name="some-server",
            server_instance_id=11,
            capabilities=capabilities,
        )


def _decision(level, enforcement=ENFORCEMENT_ENFORCED):
    return OversightDecision(
        level=level,
        rank=OVERSIGHT_LEVEL_RANKS[level],
        enforcement=enforcement,
        capability="x.y",
        source="policy:x.*",
        reason="r",
    )


# ---------------------------------------------------------------------------
# resolve_tool_oversight
# ---------------------------------------------------------------------------


class TestResolve:
    def test_most_cautious_capability_wins(self):
        merged = {
            "capabilities": {
                "content.*": "autonomous",
                "admin.*": "dual_control",
            }
        }
        d = _resolve(merged, capabilities=["content.create", "admin.diagnostics"])
        assert d.level == LEVEL_DUAL_CONTROL
        assert d.capability == "admin.diagnostics"

    def test_falls_back_to_discovered_tool_capabilities(self):
        merged = {"capabilities": {"terminal.*": "agent_review"}}
        record = SimpleNamespace(capabilities=["terminal.execute"])
        d = _resolve(merged, capabilities=None, tool_record=record)
        assert d.level == LEVEL_AGENT_REVIEW

    def test_untagged_tool_gets_default_level(self):
        merged = {
            "capabilities": {"content.*": "forbidden"},
            "defaults": {"level": "observed"},
        }
        d = _resolve(merged, capabilities=None, tool_record=None)
        assert d.level == LEVEL_OBSERVED
        assert d.capability == UNTAGGED_CAPABILITY

    def test_never_raises_fails_closed(self):
        d = _resolve({"capabilities": {}}, capabilities=["content.create"],
                     manager_raises=True)
        # The policy service itself fails closed per-decide; either way the
        # surfaced decision must be human_approval.
        assert d.level == LEVEL_HUMAN_APPROVAL

    def test_helper_failure_fails_closed(self):
        # Blow up before the policy service is even reached.
        db = MagicMock()
        db.query.side_effect = RuntimeError("db down")
        with patch(f"{POLICY_MOD}._load_platform_yaml", return_value={}):
            d = resolve_tool_oversight(
                db, ecosystem_id=7, agent_id=3, tool_name="t",
                server_instance_id=1, capabilities=None,
            )
        assert d.level == LEVEL_HUMAN_APPROVAL
        assert d.source == "dispatch_resolver_error"


# ---------------------------------------------------------------------------
# oversight_blocks_call — the truth table
# ---------------------------------------------------------------------------


class TestBlocks:
    def test_log_only_never_blocks(self):
        for level in OVERSIGHT_LEVEL_RANKS:
            assert not oversight_blocks_call(
                _decision(level, enforcement=ENFORCEMENT_LOG_ONLY)
            )

    def test_enforced_blocks_exactly_the_blocking_levels(self):
        expected_blocking = {
            LEVEL_AGENT_REVIEW, LEVEL_HUMAN_APPROVAL,
            LEVEL_DUAL_CONTROL, LEVEL_FORBIDDEN,
        }
        assert BLOCKING_LEVELS == frozenset(expected_blocking)
        for level in OVERSIGHT_LEVEL_RANKS:
            blocked = oversight_blocks_call(_decision(level))
            assert blocked == (level in expected_blocking), level

    def test_notify_is_non_blocking_even_enforced(self):
        assert not oversight_blocks_call(_decision(LEVEL_NOTIFY))

    def test_autonomous_and_observed_never_block(self):
        assert not oversight_blocks_call(_decision(LEVEL_AUTONOMOUS))
        assert not oversight_blocks_call(_decision(LEVEL_OBSERVED))


# ---------------------------------------------------------------------------
# oversight_error_payload — agent legibility
# ---------------------------------------------------------------------------


class TestNotifyExecutor:
    """L3: act + inform, never block; log_only stays side-effect-free."""

    def _decision(self, enforcement):
        return OversightDecision(
            level=LEVEL_NOTIFY,
            rank=OVERSIGHT_LEVEL_RANKS[LEVEL_NOTIFY],
            enforcement=enforcement,
            capability="communication.send",
            source="policy:communication.*",
            reason="r",
        )

    @pytest.mark.asyncio
    async def test_enforced_notify_sends_and_proceeds(self):
        from modules.services.oversight_dispatch import apply_oversight

        with patch(
            "modules.services.oversight_dispatch._dispatch_notify"
        ) as notify:
            error = await apply_oversight(
                MagicMock(), self._decision(ENFORCEMENT_ENFORCED),
                tool_name="t", server_name="s", agent_id=3, ecosystem_id=7,
            )
        assert error is None  # notify never blocks
        notify.assert_called_once()

    @pytest.mark.asyncio
    async def test_log_only_notify_is_side_effect_free(self):
        from modules.services.oversight_dispatch import apply_oversight

        with patch(
            "modules.services.oversight_dispatch._dispatch_notify"
        ) as notify:
            error = await apply_oversight(
                MagicMock(), self._decision(ENFORCEMENT_LOG_ONLY),
                tool_name="t", server_name="s", agent_id=3, ecosystem_id=7,
            )
        assert error is None
        notify.assert_not_called()

    @pytest.mark.asyncio
    async def test_notification_failure_never_blocks(self):
        from modules.services.oversight_dispatch import _dispatch_notify, apply_oversight

        db = MagicMock()
        db.query.side_effect = RuntimeError("db down")
        # Helper swallows and reports False...
        assert _dispatch_notify(
            db, self._decision(ENFORCEMENT_ENFORCED),
            tool_name="t", server_name="s", agent_id=3, ecosystem_id=7,
        ) is False
        # ...and the dispatcher still lets the call proceed.
        error = await apply_oversight(
            db, self._decision(ENFORCEMENT_ENFORCED),
            tool_name="t", server_name="s", agent_id=3, ecosystem_id=7,
        )
        assert error is None

    def test_no_recipient_degrades_gracefully(self):
        from modules.services.oversight_dispatch import _dispatch_notify

        db = MagicMock()
        db.query.return_value.join.return_value.filter.return_value.first.return_value = None
        db.query.return_value.filter.return_value.first.return_value = None
        assert _dispatch_notify(
            db, self._decision(ENFORCEMENT_ENFORCED),
            tool_name="t", server_name="s", agent_id=3, ecosystem_id=7,
        ) is False

    def test_sends_via_notification_service(self):
        from modules.services.oversight_dispatch import _dispatch_notify

        db = MagicMock()
        recipient = SimpleNamespace(id=42)
        db.query.return_value.join.return_value.filter.return_value.first.return_value = recipient
        with patch(
            "modules.services.notification_service.NotificationService"
        ) as NS:
            ok = _dispatch_notify(
                db, self._decision(ENFORCEMENT_ENFORCED),
                tool_name="publish_content", server_name="content-mcp-server",
                agent_id=3, ecosystem_id=7,
            )
        assert ok is True
        _, kwargs = NS.return_value.send_notification.call_args
        assert kwargs["user_id"] == 42
        assert kwargs["ecosystem_id"] == 7
        assert "publish_content" in kwargs["subject"]
        assert "already proceeded" in kwargs["message"]
        assert kwargs["metadata"]["kind"] == "oversight_notify"


class TestErrorPayload:
    def test_payload_is_conventional_and_legible(self):
        payload = oversight_error_payload(
            _decision(LEVEL_HUMAN_APPROVAL), tool_name="publish_content",
        )
        assert payload["success"] is False
        assert "publish_content" in payload["error"]
        assert payload["oversight_status"] == "blocked"
        assert payload["oversight"]["level"] == LEVEL_HUMAN_APPROVAL
        assert "request_approval" in payload["next_steps"]

    def test_forbidden_says_do_not_retry(self):
        payload = oversight_error_payload(
            _decision(LEVEL_FORBIDDEN), tool_name="t",
        )
        assert "Do not retry" in payload["next_steps"]

    def test_agent_review_points_at_reviewer_agents(self):
        payload = oversight_error_payload(
            _decision(LEVEL_AGENT_REVIEW), tool_name="t",
        )
        assert "escalate_issue" in payload["next_steps"]
