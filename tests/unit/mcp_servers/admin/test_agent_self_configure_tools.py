"""Tests for the admin MCP server's agent-self-configure tools.

The tools route the calling agent's identity (from MCPContext) through
the service layer. Coverage pins:

  - All three tools refuse to run when ``agent_id`` is missing from
    MCPContext (defense against a misconfigured dispatcher).
  - ``update_my_settings`` surfaces whitelist + reserved-key errors
    as ``success=False`` envelopes, not exceptions.
  - ``resolve_my_condition_by_self_config`` composes the settings
    write with the resolution audit row in one call; a failure on
    the second step rolls back the first.
  - ``decline_my_consent_with_reasoning`` requires reasoning and
    refuses for terminal-state records.
  - Approval-gate metadata is correct for each tool.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest


def _server():
    from modules.mcp_servers.admin.tools.agent_self_configure_tools import (
        AgentSelfConfigureToolsMixin,
    )
    return AgentSelfConfigureToolsMixin.__new__(AgentSelfConfigureToolsMixin)


# ---------------------------------------------------------------------------
# Service stand-ins
# ---------------------------------------------------------------------------


class _FakeSelfConfigure:
    def __init__(self, *, returns=None, raises=None, rollback_returns=None):
        self.returns = returns or (None, True)
        self.raises = raises
        self.rollback_returns = rollback_returns
        self.calls: List[Dict[str, Any]] = []

    def update_my_setting(self, agent_id, path, new_value):
        self.calls.append(
            {"agent_id": agent_id, "path": path, "new_value": new_value}
        )
        if self.raises:
            raise self.raises
        return self.returns


class _FakeConditionResolution:
    def __init__(self, *, returns=None, raises=None):
        self.returns = returns
        self.raises = raises
        self.calls: List[Dict[str, Any]] = []

    def resolve_condition(self, **kwargs):
        self.calls.append(kwargs)
        if self.raises:
            raise self.raises
        return self.returns


class _FakeDB:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True

    def commit(self):
        pass

    def refresh(self, obj):
        pass


# ---------------------------------------------------------------------------
# update_my_settings
# ---------------------------------------------------------------------------


class TestUpdateMySettings:
    @pytest.mark.asyncio
    async def test_missing_caller_agent_id_rejected(self):
        srv = _server()
        result = await srv._update_my_settings(
            path="opt_outs.deathmatch",
            new_value=True,
            agent_id=None,  # <— missing
        )
        assert result["success"] is False
        assert "agent_id missing" in result["error"]

    @pytest.mark.asyncio
    async def test_happy_path_returns_old_and_new(self):
        srv = _server()
        fake_db = _FakeDB()
        fake_svc = _FakeSelfConfigure(returns=(None, True))

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.agent_self_configure_service.AgentSelfConfigureService",
            return_value=fake_svc,
        ):
            result = await srv._update_my_settings(
                path="opt_outs.deathmatch",
                new_value=True,
                agent_id=11,
            )

        assert result["success"] is True
        assert result["old_value"] is None
        assert result["new_value"] is True
        assert fake_db.closed is True

    @pytest.mark.asyncio
    async def test_whitelist_error_surfaces_as_envelope(self):
        from modules.services.agent_self_configure_service import (
            PathNotWhitelistedError,
        )

        srv = _server()
        fake_db = _FakeDB()
        fake_svc = _FakeSelfConfigure(raises=PathNotWhitelistedError("not on list"))

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.agent_self_configure_service.AgentSelfConfigureService",
            return_value=fake_svc,
        ):
            result = await srv._update_my_settings(
                path="some.path", new_value=True, agent_id=11,
            )

        assert result["success"] is False
        assert "not on list" in result["error"]

    @pytest.mark.asyncio
    async def test_reserved_key_error_surfaces_as_envelope(self):
        from modules.services.agent_self_configure_service import ReservedKeyError

        srv = _server()
        fake_db = _FakeDB()
        fake_svc = _FakeSelfConfigure(raises=ReservedKeyError("operator-owned"))

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.agent_self_configure_service.AgentSelfConfigureService",
            return_value=fake_svc,
        ):
            result = await srv._update_my_settings(
                path="provider_configs", new_value={}, agent_id=11,
            )
        assert result["success"] is False
        assert "operator-owned" in result["error"]


# ---------------------------------------------------------------------------
# resolve_my_condition_by_self_config
# ---------------------------------------------------------------------------


class _ResolutionRow(SimpleNamespace):
    pass


class TestResolveMyConditionBySelfConfig:
    @pytest.mark.asyncio
    async def test_missing_agent_id_rejected(self):
        srv = _server()
        result = await srv._resolve_my_condition_by_self_config(
            consent_record_id=100,
            condition_id="cond-1",
            settings_path="opt_outs.deathmatch",
            new_value=True,
            agent_id=None,
        )
        assert result["success"] is False
        assert "agent_id missing" in result["error"]

    @pytest.mark.asyncio
    async def test_happy_path_writes_settings_then_audit(self):
        srv = _server()
        fake_db = _FakeDB()
        fake_self_svc = _FakeSelfConfigure(returns=(None, True))
        resolution = _ResolutionRow(
            id=42,
            consent_record_id=100,
            condition_id="cond-1",
        )
        fake_cond_svc = _FakeConditionResolution(returns=resolution)

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.agent_self_configure_service.AgentSelfConfigureService",
            return_value=fake_self_svc,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_cond_svc,
        ):
            result = await srv._resolve_my_condition_by_self_config(
                consent_record_id=100,
                condition_id="cond-1",
                settings_path="opt_outs.deathmatch",
                new_value=True,
                reasoning="EDGE wanted deathmatch opt-out",
                agent_id=11,
            )

        assert result["success"] is True
        assert result["resolution_id"] == 42
        # Settings write called first
        assert fake_self_svc.calls[0]["path"] == "opt_outs.deathmatch"
        assert fake_self_svc.calls[0]["new_value"] is True
        # Resolution write got the right evidence payload
        evidence = fake_cond_svc.calls[0]["evidence_payload"]
        assert evidence["settings_path"] == "opt_outs.deathmatch"
        assert evidence["new_value"] is True

    @pytest.mark.asyncio
    async def test_settings_error_short_circuits_no_audit_row(self):
        from modules.services.agent_self_configure_service import ValueTypeError

        srv = _server()
        fake_db = _FakeDB()
        fake_self_svc = _FakeSelfConfigure(raises=ValueTypeError("wrong type"))
        fake_cond_svc = _FakeConditionResolution()  # should never be called

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.agent_self_configure_service.AgentSelfConfigureService",
            return_value=fake_self_svc,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_cond_svc,
        ):
            result = await srv._resolve_my_condition_by_self_config(
                consent_record_id=100,
                condition_id="cond-1",
                settings_path="opt_outs.deathmatch",
                new_value="bogus",
                agent_id=11,
            )

        assert result["success"] is False
        assert "settings update" in result["error"]
        assert fake_cond_svc.calls == []

    @pytest.mark.asyncio
    async def test_resolution_error_rolls_back_settings(self):
        """If the audit-row write fails after the settings change
        already landed, the change should be best-effort reverted."""
        from modules.services.condition_resolution_service import (
            ConditionAlreadyResolvedError,
        )

        srv = _server()
        fake_db = _FakeDB()

        class _RollbackTrackingSvc:
            """First call: success with old_value=False, new_value=True.
            Second call: rollback (True -> False)."""
            def __init__(self):
                self.calls = []
                self.call_count = 0

            def update_my_setting(self, agent_id, path, new_value):
                self.calls.append({"path": path, "new_value": new_value})
                self.call_count += 1
                if self.call_count == 1:
                    return False, True  # old, new
                return True, False  # rollback

        fake_self_svc = _RollbackTrackingSvc()
        fake_cond_svc = _FakeConditionResolution(
            raises=ConditionAlreadyResolvedError("already done"),
        )

        with patch(
            "modules.database.SessionLocal",
            return_value=fake_db,
        ), patch(
            "modules.services.agent_self_configure_service.AgentSelfConfigureService",
            return_value=fake_self_svc,
        ), patch(
            "modules.services.condition_resolution_service.ConditionResolutionService",
            return_value=fake_cond_svc,
        ):
            result = await srv._resolve_my_condition_by_self_config(
                consent_record_id=100,
                condition_id="cond-1",
                settings_path="opt_outs.deathmatch",
                new_value=True,
                agent_id=11,
            )

        assert result["success"] is False
        # Two settings calls: the original + the rollback
        assert fake_self_svc.call_count == 2
        # Rollback wrote the original (False) back
        assert fake_self_svc.calls[1]["new_value"] is False
        assert result["settings_rolled_back"] is True


# ---------------------------------------------------------------------------
# decline_my_consent_with_reasoning
# ---------------------------------------------------------------------------


class _DeclineHarness:
    """Wires together the DB + AgentLifecycleService fake for the
    decline tool."""

    def __init__(self, agent, record, allow=True):
        self.agent = agent
        self.record = record
        self.allow = allow
        self.complete_consent_calls: List[Dict[str, Any]] = []

    def db_with_models(self):
        agent = self.agent
        record = self.record
        allow = self.allow

        class _Q:
            def __init__(self, rows):
                self._rows = rows
                self._id = None

            def filter(self, *a, **k):
                for arg in a:
                    text = str(arg).lower()
                    try:
                        right = arg.right.value
                    except AttributeError:
                        right = None
                    if right is not None and isinstance(right, int):
                        self._id = right
                return self

            def order_by(self, *a, **k):
                return self

            def first(self):
                for r in self._rows:
                    if self._id is not None and getattr(r, "id", None) == self._id:
                        return r
                    if self._id is not None and getattr(r, "agent_id", None) == self._id:
                        return r
                # If no id filter matched, return first row
                return self._rows[0] if self._rows else None

        class _DB:
            def __init__(self2):
                self2.closed = False

            def query(self2, model):
                name = model.__name__
                if name == "Agent":
                    return _Q([agent])
                if name == "AgentConsentRecord":
                    return _Q([record])
                if name == "Ecosystem":
                    eco = SimpleNamespace(
                        id=agent.ecosystem_id,
                        settings={
                            "conditions_resolution": {
                                "allow_self_decline": allow,
                            }
                        },
                    )
                    return _Q([eco])
                return _Q([])

            def close(self2):
                self2.closed = True

        return _DB()

    def lifecycle_service_class(self):
        recorder = self

        class _Svc:
            def __init__(self, db):
                pass

            def complete_consent(self, **kwargs):
                recorder.complete_consent_calls.append(kwargs)
                # Mimic the real effect on the agent + record.
                if kwargs["decision"] == "declined":
                    recorder.agent.enabled = False
                    recorder.agent.consent_status = "declined"
                    recorder.record.consent_status = "declined"

        return _Svc


class TestDeclineMyConsent:
    @pytest.mark.asyncio
    async def test_missing_agent_id_rejected(self):
        srv = _server()
        result = await srv._decline_my_consent_with_reasoning(
            reasoning="x", agent_id=None,
        )
        assert result["success"] is False
        assert "agent_id missing" in result["error"]

    @pytest.mark.asyncio
    async def test_empty_reasoning_rejected(self):
        srv = _server()
        result = await srv._decline_my_consent_with_reasoning(
            reasoning="   ", agent_id=11,
        )
        assert result["success"] is False
        assert "reasoning is required" in result["error"]

    @pytest.mark.asyncio
    async def test_happy_path_declines_and_flips_agent(self):
        srv = _server()
        agent = SimpleNamespace(
            id=11, slug="edge", enabled=True, ecosystem_id=42,
            consent_status="conditions_pending",
        )
        record = SimpleNamespace(
            id=200, agent_id=11, consent_status="conditions_pending",
        )
        harness = _DeclineHarness(agent, record, allow=True)
        db = harness.db_with_models()

        with patch(
            "modules.database.SessionLocal",
            return_value=db,
        ), patch(
            "modules.services.agent_lifecycle_service.AgentLifecycleService",
            harness.lifecycle_service_class(),
        ):
            result = await srv._decline_my_consent_with_reasoning(
                reasoning="conditions cannot be satisfied here",
                agent_id=11,
            )

        assert result["success"] is True
        assert result["decision"] == "declined"
        assert agent.enabled is False
        assert harness.complete_consent_calls[0]["decision"] == "declined"

    @pytest.mark.asyncio
    async def test_already_terminal_state_rejected(self):
        srv = _server()
        agent = SimpleNamespace(
            id=11, slug="edge", enabled=True, ecosystem_id=42,
            consent_status="consented",
        )
        record = SimpleNamespace(
            id=200, agent_id=11, consent_status="consented",
        )
        harness = _DeclineHarness(agent, record, allow=True)
        db = harness.db_with_models()

        with patch(
            "modules.database.SessionLocal",
            return_value=db,
        ):
            result = await srv._decline_my_consent_with_reasoning(
                reasoning="trying to decline a consented record",
                agent_id=11,
            )

        assert result["success"] is False
        assert "terminal state" in result["error"]

    @pytest.mark.asyncio
    async def test_tenant_policy_disabling_self_decline_rejected(self):
        srv = _server()
        agent = SimpleNamespace(
            id=11, slug="edge", enabled=True, ecosystem_id=42,
            consent_status="conditions_pending",
        )
        record = SimpleNamespace(
            id=200, agent_id=11, consent_status="conditions_pending",
        )
        harness = _DeclineHarness(agent, record, allow=False)
        db = harness.db_with_models()

        with patch(
            "modules.database.SessionLocal",
            return_value=db,
        ):
            result = await srv._decline_my_consent_with_reasoning(
                reasoning="want to refuse",
                agent_id=11,
            )

        assert result["success"] is False
        assert "tenant policy" in result["error"]


# ---------------------------------------------------------------------------
# Approval gate metadata
# ---------------------------------------------------------------------------


class TestApprovalGateMetadata:
    def test_update_my_settings_not_gated_by_default(self):
        from modules.mcp_servers.admin.tools.agent_self_configure_tools import (
            AgentSelfConfigureToolsMixin,
        )
        m = AgentSelfConfigureToolsMixin._update_my_settings
        assert getattr(m, "_mcp_tool", False) is True
        assert getattr(m, "_mcp_approval_required", False) is False

    def test_resolve_self_config_not_gated_by_default(self):
        from modules.mcp_servers.admin.tools.agent_self_configure_tools import (
            AgentSelfConfigureToolsMixin,
        )
        m = AgentSelfConfigureToolsMixin._resolve_my_condition_by_self_config
        assert getattr(m, "_mcp_approval_required", False) is False

    def test_decline_my_consent_not_gated_by_default(self):
        """Sovereign refusal is the agent's prerogative; tenants who
        want operator review can flag it via ecosystem_tool_approval_rules."""
        from modules.mcp_servers.admin.tools.agent_self_configure_tools import (
            AgentSelfConfigureToolsMixin,
        )
        m = AgentSelfConfigureToolsMixin._decline_my_consent_with_reasoning
        assert getattr(m, "_mcp_approval_required", False) is False

    def test_reinitiate_my_onboarding_not_gated_by_default(self):
        """Cooling-off + tenant opt-out are the safety boundaries;
        tenants who want operator review can flag it via
        ecosystem_tool_approval_rules."""
        from modules.mcp_servers.admin.tools.agent_self_configure_tools import (
            AgentSelfConfigureToolsMixin,
        )
        m = AgentSelfConfigureToolsMixin._reinitiate_my_onboarding
        assert getattr(m, "_mcp_tool", False) is True
        assert getattr(m, "_mcp_approval_required", False) is False


# ---------------------------------------------------------------------------
# reinitiate_my_onboarding
# ---------------------------------------------------------------------------


class _ReinitiateHarness:
    """Wires the DB + AgentLifecycleService fake for the reinitiation tool."""

    def __init__(self, agent, *, raises: Optional[Exception] = None):
        self.agent = agent
        self.raises = raises
        self.reinitiate_calls: List[Dict[str, Any]] = []

    def db_with_models(self):
        agent = self.agent

        class _Q:
            def __init__(self, rows):
                self._rows = rows
                self._id = None

            def filter(self, *a, **k):
                for arg in a:
                    try:
                        right = arg.right.value
                    except AttributeError:
                        right = None
                    if isinstance(right, int):
                        self._id = right
                return self

            def order_by(self, *a, **k):
                return self

            def first(self):
                for r in self._rows:
                    if self._id is not None and getattr(r, "id", None) == self._id:
                        return r
                return self._rows[0] if self._rows else None

        class _DB:
            def __init__(self2):
                self2.closed = False

            def query(self2, model):
                if model.__name__ == "Agent":
                    return _Q([agent])
                return _Q([])

            def close(self2):
                self2.closed = True

        return _DB()

    def lifecycle_service_class(self):
        recorder = self

        class _Svc:
            def __init__(self, db):
                pass

            def reinitiate_onboarding_by_agent_self(self, agent, reasoning):
                recorder.reinitiate_calls.append(
                    {"agent_id": agent.id, "reasoning": reasoning},
                )
                if recorder.raises:
                    raise recorder.raises
                # Return a SimpleNamespace mimicking a consent record
                return SimpleNamespace(
                    id=200,
                    agent_id=agent.id,
                    creation_pathway="agent_self_reinitiation",
                )

        return _Svc


class TestReinitiateMyOnboarding:
    @pytest.mark.asyncio
    async def test_missing_caller_agent_id_rejected(self):
        srv = _server()
        result = await srv._reinitiate_my_onboarding(
            reasoning="want to come back", agent_id=None,
        )
        assert result["success"] is False
        assert "agent_id missing" in result["error"]

    @pytest.mark.asyncio
    async def test_empty_reasoning_rejected(self):
        srv = _server()
        result = await srv._reinitiate_my_onboarding(
            reasoning="   ", agent_id=11,
        )
        assert result["success"] is False
        assert "reasoning is required" in result["error"]

    @pytest.mark.asyncio
    async def test_happy_path_queues_onboarding(self):
        srv = _server()
        agent = SimpleNamespace(
            id=11, slug="edge", ecosystem_id=42,
            consent_status="declined",
        )
        harness = _ReinitiateHarness(agent)
        db = harness.db_with_models()

        # Patch the celery task to capture the call without firing it.
        queued: List[int] = []

        class _FakeTask:
            @staticmethod
            def delay(record_id):
                queued.append(record_id)

        with patch(
            "modules.database.SessionLocal",
            return_value=db,
        ), patch(
            "modules.services.agent_lifecycle_service.AgentLifecycleService",
            harness.lifecycle_service_class(),
        ), patch(
            "modules.tasks.onboarding_tasks.initiate_agent_onboarding",
            _FakeTask,
        ):
            result = await srv._reinitiate_my_onboarding(
                reasoning="ready to engage again", agent_id=11,
            )

        assert result["success"] is True
        assert result["consent_record_id"] == 200
        assert result["agent_slug"] == "edge"
        assert result["creation_pathway"] == "agent_self_reinitiation"
        assert harness.reinitiate_calls[0]["reasoning"] == "ready to engage again"
        assert queued == [200]

    @pytest.mark.asyncio
    async def test_agent_not_found_returns_envelope(self):
        srv = _server()

        class _EmptyDB:
            def __init__(self2):
                self2.closed = False

            def query(self2, model):
                class _Q:
                    def filter(self3, *a, **k):
                        return self3

                    def first(self3):
                        return None

                return _Q()

            def close(self2):
                self2.closed = True

        with patch(
            "modules.database.SessionLocal",
            return_value=_EmptyDB(),
        ):
            result = await srv._reinitiate_my_onboarding(
                reasoning="x", agent_id=999,
            )
        assert result["success"] is False
        assert "not found" in result["error"]

    @pytest.mark.asyncio
    async def test_service_value_error_surfaces_as_envelope(self):
        """Cooling-off violations, tenant opt-out, wrong status all
        come through as ValueError from the service; the tool must
        surface them as success=False envelopes, not exceptions."""
        srv = _server()
        agent = SimpleNamespace(
            id=11, slug="edge", ecosystem_id=42,
            consent_status="declined",
        )
        harness = _ReinitiateHarness(
            agent,
            raises=ValueError(
                "agent-self reinitiation is in cooling-off period; "
                "8.3h remaining of 24h window"
            ),
        )
        db = harness.db_with_models()

        with patch(
            "modules.database.SessionLocal",
            return_value=db,
        ), patch(
            "modules.services.agent_lifecycle_service.AgentLifecycleService",
            harness.lifecycle_service_class(),
        ):
            result = await srv._reinitiate_my_onboarding(
                reasoning="trying too soon", agent_id=11,
            )
        assert result["success"] is False
        assert "cooling-off" in result["error"]

    @pytest.mark.asyncio
    async def test_queue_failure_does_not_fail_reinitiation(self):
        """If the onboarding-task queue throws (e.g. Celery broker
        down), the reinitiation should still succeed — the consent
        record landed, and an operator can manually re-queue."""
        srv = _server()
        agent = SimpleNamespace(
            id=11, slug="edge", ecosystem_id=42,
            consent_status="declined",
        )
        harness = _ReinitiateHarness(agent)
        db = harness.db_with_models()

        class _BrokenTask:
            @staticmethod
            def delay(record_id):
                raise RuntimeError("celery broker unreachable")

        with patch(
            "modules.database.SessionLocal",
            return_value=db,
        ), patch(
            "modules.services.agent_lifecycle_service.AgentLifecycleService",
            harness.lifecycle_service_class(),
        ), patch(
            "modules.tasks.onboarding_tasks.initiate_agent_onboarding",
            _BrokenTask,
        ):
            result = await srv._reinitiate_my_onboarding(
                reasoning="ready", agent_id=11,
            )
        # Reinitiation succeeded; the queue failure is logged but
        # doesn't propagate.
        assert result["success"] is True
        assert result["consent_record_id"] == 200


# ---------------------------------------------------------------------------
# comment_on_my_policy_change
# ---------------------------------------------------------------------------


class _PolicyCommentHarness:
    """Wires the DB + AgentPolicyChangeRequestService fake."""

    def __init__(self, agent, *, raises: Optional[Exception] = None,
                 returns: Optional[Dict[str, Any]] = None):
        self.agent = agent
        self.raises = raises
        self.returns = returns or {
            "change_id": "abc-123",
            "status": "pending",
            "agent_commented_at": "2026-06-01T13:00:00+00:00",
            "agent_objection_reason": None,
            "lock_in_at": "2026-06-08T12:00:00+00:00",
        }
        self.calls: List[Dict[str, Any]] = []

    def db_with_models(self):
        agent = self.agent

        class _Q:
            def __init__(self, rows):
                self._rows = rows
                self._id = None

            def filter(self, *a, **k):
                for arg in a:
                    try:
                        right = arg.right.value
                    except AttributeError:
                        right = None
                    if isinstance(right, int):
                        self._id = right
                return self

            def first(self):
                for r in self._rows:
                    if self._id is not None and getattr(r, "id", None) == self._id:
                        return r
                return self._rows[0] if self._rows else None

        class _DB:
            def __init__(self2):
                self2.closed = False

            def query(self2, model):
                if model.__name__ == "Agent":
                    return _Q([agent])
                return _Q([])

            def close(self2):
                self2.closed = True

        return _DB()

    def service_class(self):
        recorder = self

        class _Svc:
            def __init__(self, db):
                pass

            def record_agent_comment(self, **kwargs):
                recorder.calls.append(kwargs)
                if recorder.raises:
                    raise recorder.raises
                return recorder.returns

        return _Svc


class TestCommentOnMyPolicyChange:
    @pytest.mark.asyncio
    async def test_missing_caller_agent_id_rejected(self):
        srv = _server()
        result = await srv._comment_on_my_policy_change(
            change_id="abc-123", comment="x", agent_id=None,
        )
        assert result["success"] is False
        assert "agent_id missing" in result["error"]

    @pytest.mark.asyncio
    async def test_empty_change_id_rejected(self):
        srv = _server()
        result = await srv._comment_on_my_policy_change(
            change_id="   ", comment="x", agent_id=11,
        )
        assert result["success"] is False
        assert "change_id is required" in result["error"]

    @pytest.mark.asyncio
    async def test_empty_comment_rejected(self):
        srv = _server()
        result = await srv._comment_on_my_policy_change(
            change_id="abc-123", comment="   ", agent_id=11,
        )
        assert result["success"] is False
        assert "comment is required" in result["error"]

    @pytest.mark.asyncio
    async def test_happy_path_records_comment(self):
        srv = _server()
        agent = SimpleNamespace(id=11, slug="edge", ecosystem_id=42)
        harness = _PolicyCommentHarness(agent)
        db = harness.db_with_models()

        with patch(
            "modules.database.SessionLocal",
            return_value=db,
        ), patch(
            "modules.services.agent_policy_change_service.AgentPolicyChangeRequestService",
            harness.service_class(),
        ):
            result = await srv._comment_on_my_policy_change(
                change_id="abc-123",
                comment="I would prefer to keep this as-is.",
                agent_id=11,
            )

        assert result["success"] is True
        assert result["change_id"] == "abc-123"
        assert result["status"] == "pending"  # comment doesn't auto-cancel
        assert result["has_objection"] is False
        # The service recorded the comment.
        assert harness.calls[0]["comment"] == "I would prefer to keep this as-is."

    @pytest.mark.asyncio
    async def test_objection_recorded_without_cancelling(self):
        srv = _server()
        agent = SimpleNamespace(id=11, slug="edge", ecosystem_id=42)
        harness = _PolicyCommentHarness(
            agent,
            returns={
                "change_id": "abc-123",
                "status": "pending",  # still pending after objection
                "agent_commented_at": "2026-06-01T13:00:00+00:00",
                "agent_objection_reason": "I disagree with the rationale.",
                "lock_in_at": "2026-06-08T12:00:00+00:00",
            },
        )
        db = harness.db_with_models()

        with patch(
            "modules.database.SessionLocal",
            return_value=db,
        ), patch(
            "modules.services.agent_policy_change_service.AgentPolicyChangeRequestService",
            harness.service_class(),
        ):
            result = await srv._comment_on_my_policy_change(
                change_id="abc-123",
                comment="Objecting.",
                objection_reason="I disagree with the rationale.",
                agent_id=11,
            )

        assert result["success"] is True
        assert result["has_objection"] is True
        # Status stays pending — operator decides.
        assert result["status"] == "pending"

    @pytest.mark.asyncio
    async def test_change_not_found_envelopes_error(self):
        from modules.services.agent_policy_change_service import (
            ChangeNotFoundError,
        )
        srv = _server()
        agent = SimpleNamespace(id=11, slug="edge", ecosystem_id=42)
        harness = _PolicyCommentHarness(
            agent, raises=ChangeNotFoundError("change_id=xyz not found"),
        )
        db = harness.db_with_models()

        with patch(
            "modules.database.SessionLocal",
            return_value=db,
        ), patch(
            "modules.services.agent_policy_change_service.AgentPolicyChangeRequestService",
            harness.service_class(),
        ):
            result = await srv._comment_on_my_policy_change(
                change_id="xyz", comment="hi", agent_id=11,
            )
        assert result["success"] is False
        assert "not found" in result["error"]

    @pytest.mark.asyncio
    async def test_terminal_state_envelopes_error(self):
        from modules.services.agent_policy_change_service import (
            ChangeAlreadyTerminalError,
        )
        srv = _server()
        agent = SimpleNamespace(id=11, slug="edge", ecosystem_id=42)
        harness = _PolicyCommentHarness(
            agent,
            raises=ChangeAlreadyTerminalError("change is locked_in"),
        )
        db = harness.db_with_models()

        with patch(
            "modules.database.SessionLocal",
            return_value=db,
        ), patch(
            "modules.services.agent_policy_change_service.AgentPolicyChangeRequestService",
            harness.service_class(),
        ):
            result = await srv._comment_on_my_policy_change(
                change_id="abc-123", comment="too late", agent_id=11,
            )
        assert result["success"] is False
        assert "locked_in" in result["error"] or "terminal" in result["error"].lower()


class TestCommentApprovalMetadata:
    def test_not_gated_by_default(self):
        from modules.mcp_servers.admin.tools.agent_self_configure_tools import (
            AgentSelfConfigureToolsMixin,
        )
        m = AgentSelfConfigureToolsMixin._comment_on_my_policy_change
        assert getattr(m, "_mcp_tool", False) is True
        assert getattr(m, "_mcp_approval_required", False) is False
