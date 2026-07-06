from modules.mcp.tool_execution import validate_mcp_tool_permission


def test_validate_mcp_tool_permission_denies_missing_context_by_default(monkeypatch) -> None:
    monkeypatch.delenv("MCP_PERMISSION_ALLOW_MISSING_CONTEXT", raising=False)
    allowed, reason = validate_mcp_tool_permission(
        agent_id=0,
        server_id=0,
        tool_name="test_tool",
        ecosystem_id=None,
    )
    assert allowed is False
    assert reason == "Missing agent/server permission context"


def test_validate_mcp_tool_permission_allows_missing_context_when_flag_enabled(monkeypatch) -> None:
    monkeypatch.setenv("MCP_PERMISSION_ALLOW_MISSING_CONTEXT", "true")
    allowed, reason = validate_mcp_tool_permission(
        agent_id=0,
        server_id=0,
        tool_name="test_tool",
        ecosystem_id=None,
    )
    assert allowed is True
    assert reason is None
