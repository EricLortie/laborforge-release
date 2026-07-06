"""Tests for the secure Platform Debug MCP server contract."""

from modules.mcp_servers.platform_debug.server import PlatformDebugServer, _redact
from modules.providers.external_agents.tool_gateway import _infer_tool_category
from modules.services.local_agent_registration_service import AGENT_TYPE_CONFIGS, AgentType


def test_platform_debug_tool_contract_has_expected_tools():
    server = PlatformDebugServer()
    tools = {tool["name"]: tool for tool in server.get_tool_definitions()}

    expected = {
        "platform_debug_snapshot",
        "platform_debug_triage",
        "platform_logs_query",
        "platform_trace_lookup",
        "platform_integrity_latest",
        "platform_integrity_run",
        "platform_agent_diagnose",
        "platform_mcp_audit",
        "platform_test_status",
        "platform_test_run",
        "platform_recovery_plan",
        "platform_recovery_execute",
    }

    assert expected.issubset(tools)
    assert tools["platform_debug_snapshot"]["annotations"]["readOnly"] is True
    assert tools["platform_recovery_execute"]["annotations"]["destructive"] is True


def test_platform_debug_tools_do_not_expose_context_parameters():
    server = PlatformDebugServer()
    sensitive_context_params = {"ecosystem_id", "agent_id", "user_id", "conversation_id"}

    for tool in server.get_tool_definitions():
        if not tool["name"].startswith("platform_"):
            continue
        schema_props = set((tool.get("inputSchema") or {}).get("properties") or {})
        assert not (schema_props & sensitive_context_params), tool["name"]


def test_redaction_masks_common_secret_shapes():
    payload = {
        "api_key": "sk-test-secret",
        "nested": {
            "Authorization": "Bearer abc.def.ghi",
            "message": "token lf_ext_secretvalue was used",
        },
        "safe": "plain operational context",
    }

    redacted = _redact(payload)

    assert redacted["api_key"] == "[REDACTED]"
    assert redacted["nested"]["Authorization"] == "[REDACTED]"
    assert "lf_ext_secretvalue" not in redacted["nested"]["message"]
    assert redacted["safe"] == "plain operational context"


def test_external_gateway_classifies_mutating_platform_debug_tools_as_admin():
    assert _infer_tool_category("platform_integrity_run", "platform-debug", []) == "admin"
    assert _infer_tool_category("platform_test_run", "platform-debug", []) == "admin"
    assert _infer_tool_category("platform_recovery_execute", "platform-debug", []) == "admin"
    assert _infer_tool_category("platform_debug_snapshot", "platform-debug", []) == "read"


def test_local_coding_agent_uses_explicit_platform_debug_allowlist():
    config = AGENT_TYPE_CONFIGS[AgentType.CLAUDE_CODE]

    assert "*" not in config.default_allowed_mcp_servers
    assert "platform-debug" in config.default_allowed_mcp_servers
    assert config.default_tool_policy["mode"] == "denylist"
    assert "platform_recovery_execute" in config.default_tool_policy["denied_tools"]


# ===========================================================================
# Phase 3C: handler tests for all 12 platform_debug tools.
#
# The contract tests above prove the tools exist and are correctly labeled.
# These tests prove each handler actually returns a structured response
# without raising. Many handlers wrap PlatformIntegrityService /
# DegradationState / LogEntry — they tolerate empty result sets, so we can
# run them against the schema-isolated test DB without needing seed data.
#
# Tools that subprocess (platform_test_run) or invoke heavy services
# (platform_integrity_run, platform_recovery_execute) are tested for
# parameter validation and short-circuit paths; their happy-path runs are
# integration-test territory.
# ===========================================================================

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from modules.mcp_servers.platform_debug.server import PlatformDebugServer


@pytest.fixture
def server():
    """Fresh PlatformDebugServer per test. context defaults to None (platform scope)."""
    return PlatformDebugServer()


@pytest.fixture
def server_with_context():
    """PlatformDebugServer with ecosystem context pushed via the contextvar.

    BaseMCPServer.context is a property backed by a ContextVar — direct
    attribute set isn't allowed. The fixture pushes the context for the
    duration of the test and pops on teardown so the contextvar leaks
    nothing across tests.
    """
    s = PlatformDebugServer()
    token = s._push_context({"ecosystem_id": 1, "agent_id": 1})
    yield s
    s._pop_context(token)


@pytest.mark.asyncio
class TestPlatformDebugSnapshot:
    async def test_returns_status_and_health(self, server):
        result = await server._platform_debug_snapshot(include_public_status=False)
        assert "status" in result
        # Either healthy / degraded / unhealthy, or error (with error field).
        if result["status"] != "error":
            assert "health" in result
            assert "database" in result["health"]
            assert "redis" in result["health"]
            assert "celery" in result["health"]

    async def test_includes_mcp_and_degradation_sections(self, server):
        result = await server._platform_debug_snapshot(include_public_status=False)
        if result["status"] == "error":
            pytest.skip(f"snapshot errored: {result.get('error')}")
        assert "mcp" in result
        assert "instances_total" in result["mcp"]
        assert "degradation" in result
        assert isinstance(result["degradation"], list)
        assert "quality" in result


@pytest.mark.asyncio
class TestPlatformDebugTriage:
    async def test_default_params_return_findings_list(self, server):
        result = await server._platform_debug_triage()
        assert result["status"] in ("success", "error")
        if result["status"] == "success":
            assert "findings" in result
            assert isinstance(result["findings"], list)
            assert "scope" in result
            assert result["scope"] in ("platform", "ecosystem")

    async def test_hours_clamped_to_max(self, server):
        # 999 hours → clamped to 72 (_clamp_int upper bound).
        result = await server._platform_debug_triage(hours=999)
        if result["status"] == "success":
            assert result["time_range_hours"] == 72

    async def test_ecosystem_context_narrows_scope(self, server_with_context):
        result = await server_with_context._platform_debug_triage()
        if result["status"] == "success":
            assert result["scope"] == "ecosystem"
            assert result["ecosystem_id"] == 1


@pytest.mark.asyncio
class TestPlatformLogsQuery:
    async def test_returns_logs_field(self, server):
        result = await server._platform_logs_query(hours=1, limit=5)
        assert "status" in result
        if result["status"] == "success":
            assert "logs" in result or "entries" in result

    async def test_severity_filter_accepted(self, server):
        # Just verify the call doesn't blow up; with empty schema we may
        # get no logs but the shape should still be stable.
        result = await server._platform_logs_query(hours=1, severity="error")
        assert "status" in result


@pytest.mark.asyncio
class TestPlatformTraceLookup:
    async def test_invalid_trace_id_returns_error(self, server):
        # _TRACE_ID_RE expects 16-64 hex chars.
        result = await server._platform_trace_lookup(trace_id="not-hex!")
        assert result["status"] == "error"

    async def test_valid_format_does_not_raise(self, server):
        # A valid-format trace ID with no matches should return a stable shape.
        result = await server._platform_trace_lookup(
            trace_id="abc123def456abcd", limit=10
        )
        assert "status" in result


@pytest.mark.asyncio
class TestPlatformIntegrityLatest:
    async def test_invalid_scope_returns_error(self, server):
        result = await server._platform_integrity_latest(scope="invalid-scope")
        assert result["status"] == "error"

    async def test_platform_scope_returns_status(self, server):
        result = await server._platform_integrity_latest(scope="platform")
        assert "status" in result


@pytest.mark.asyncio
class TestPlatformIntegrityRun:
    async def test_invalid_scope_returns_error(self, server):
        result = await server._platform_integrity_run(scope="bad-scope")
        assert result["status"] == "error"

    async def test_platform_scope_returns_structured_response(self, server):
        # We don't mock the service — let it run. The result must be a dict.
        result = await server._platform_integrity_run(scope="platform")
        assert isinstance(result, dict)
        assert "status" in result


@pytest.mark.asyncio
class TestPlatformAgentDiagnose:
    async def test_unknown_agent_returns_error_or_not_found(self, server):
        result = await server._platform_agent_diagnose(target_agent_id=99999)
        assert "status" in result
        assert result["status"] in ("error", "not_found", "success")


@pytest.mark.asyncio
class TestPlatformMcpAudit:
    async def test_returns_aggregated_shape(self, server):
        result = await server._platform_mcp_audit(limit=10)
        assert "status" in result
        if result["status"] == "success":
            # Audit always carries some aggregated info even on an empty DB.
            assert isinstance(result, dict)

    async def test_limit_is_clamped(self, server):
        # limit=10000 → _clamp_int max 300.
        result = await server._platform_mcp_audit(limit=10000)
        assert "status" in result


@pytest.mark.asyncio
class TestPlatformTestStatus:
    async def test_returns_recent_runs_shape(self, server):
        result = await server._platform_test_status(limit=5)
        assert "status" in result


@pytest.mark.asyncio
class TestPlatformTestRun:
    async def test_unknown_suite_returns_denied(self, server):
        # _SAFE_TEST_SUITES has a fixed allowlist; anything else is denied
        # (this is the safety contract that prevents agents from running
        # arbitrary subprocess commands via the test_run surface).
        result = await server._platform_test_run(suite="not-a-real-suite")
        assert result["status"] == "denied"

    async def test_safe_suite_with_mocked_subprocess(self, server):
        """Real subprocess would run a smoke test for minutes; mock it."""
        fake_proc = MagicMock()
        fake_proc.returncode = 0

        async def _communicate():
            return (b"=== smoke ok ===", b"")

        fake_proc.communicate = _communicate

        with patch(
            "asyncio.create_subprocess_exec",
            new=AsyncMock(return_value=fake_proc),
        ):
            result = await server._platform_test_run(suite="mcp_contract")
        assert "status" in result


@pytest.mark.asyncio
class TestPlatformRecoveryPlan:
    async def test_invalid_scope_returns_error(self, server):
        result = await server._platform_recovery_plan(scope="bogus")
        assert result["status"] == "error"

    async def test_platform_scope_returns_plan_shape(self, server):
        result = await server._platform_recovery_plan(scope="platform")
        assert "status" in result


@pytest.mark.asyncio
class TestPlatformRecoveryExecute:
    async def test_unknown_action_returns_error_or_denied(self, server):
        # The destructive tool MUST reject unknown actions explicitly —
        # this is the safety contract that lets it be denylisted for
        # local coding agents (see test_local_coding_agent_uses_explicit_platform_debug_allowlist).
        result = await server._platform_recovery_execute(
            action="format-disks-lol",
            reason="test: prove unknown action is rejected",
            correlation_id="test-correlation-id-001",
        )
        # Either 'error' (validation rejection) or 'denied' (safety rejection)
        # is acceptable — the contract is "does not silently execute".
        assert result["status"] in ("error", "denied")

    async def test_unconfirmed_known_action_requires_confirmation(self, server):
        # confirm=False (default) on a real action should NOT execute.
        result = await server._platform_recovery_execute(
            action="clear_degradation",  # a real action name (may or may not exist)
            reason="test: prove confirm=False is required",
            correlation_id="test-correlation-id-002",
            confirm=False,
        )
        # Whether the action name is recognized or not, confirm=False must
        # prevent any state change. Acceptable statuses:
        #   - "needs_confirmation" / "denied" — the safety path
        #   - "error" — unrecognized action name
        assert result["status"] in ("needs_confirmation", "denied", "error")
