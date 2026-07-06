import json
from datetime import datetime
from unittest.mock import patch

import pytest


@pytest.mark.unit
@pytest.mark.mcp
@pytest.mark.asyncio
async def test_mcp_tool_wrapper_formats_structured_content_as_stable_json():
    """
    When the MCP client returns structured_content, the MCP tool wrapper should return
    stable JSON (not Python dict repr) so agents can parse it reliably.
    """
    from modules.mcp.tool_execution import MCPToolWrapper

    class DummyClientManager:
        async def call_tool(self, **kwargs):
            return {"success": True, "structured_content": {"a": 1, "b": "two"}, "content": []}

    tool = MCPToolWrapper(
        name="mcp__dummy__example",
        description="dummy tool",
        server_id=123,
        tool_name="example",
        mcp_input_schema={"type": "object", "properties": {}},
        agent_id=1,
        ecosystem_id=1,
        client_manager=DummyClientManager(),
    )

    # Mock permission validation and activity control to allow tool execution
    with patch("modules.mcp.tool_execution.validate_mcp_tool_permission", return_value=(True, None)):
        with patch("modules.mcp.tool_execution.SessionLocal"):
            out = await tool._arun()
    # Ensure it's valid JSON and matches expected payload
    parsed = json.loads(out)
    assert parsed == {"a": 1, "b": "two"}


@pytest.mark.unit
@pytest.mark.mcp
@pytest.mark.asyncio
async def test_mcp_tool_wrapper_structured_content_uses_default_str_for_non_json_types():
    """
    Structured content may include values that aren't JSON-serializable; we should not crash.
    """
    from modules.mcp.tool_execution import MCPToolWrapper

    dt = datetime(2025, 1, 2, 3, 4, 5)

    class DummyClientManager:
        async def call_tool(self, **kwargs):
            return {"success": True, "structured_content": {"when": dt}, "content": []}

    tool = MCPToolWrapper(
        name="mcp__dummy__example",
        description="dummy tool",
        server_id=123,
        tool_name="example",
        mcp_input_schema={"type": "object", "properties": {}},
        agent_id=1,
        ecosystem_id=1,
        client_manager=DummyClientManager(),
    )

    # Mock permission validation and activity control to allow tool execution
    with patch("modules.mcp.tool_execution.validate_mcp_tool_permission", return_value=(True, None)):
        with patch("modules.mcp.tool_execution.SessionLocal"):
            out = await tool._arun()
    parsed = json.loads(out)
    assert parsed["when"] == str(dt)


