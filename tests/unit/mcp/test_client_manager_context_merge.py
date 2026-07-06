"""Regression: gateway and stdio must both inject tenant context into MCP tool args."""

from unittest.mock import MagicMock

from modules.mcp.client_manager import _merge_internal_mcp_context_into_arguments


def test_merge_injects_ids_for_internal_server():
    server = MagicMock()
    server.instance_name = "social-mcp"
    definition = MagicMock()
    definition.is_internal = True
    out = _merge_internal_mcp_context_into_arguments(
        {"query": "rooms", "ecosystem_id": 9999},
        definition=definition,
        server=server,
        ecosystem_id=42,
        agent_id=7,
        user_id=3,
        conversation_id=100,
        tool_name="list_social_rooms",
    )
    assert out["query"] == "rooms"
    assert out["ecosystem_id"] == 42
    assert out["agent_id"] == 7
    assert out["user_id"] == 3
    assert out["conversation_id"] == 100


def test_merge_does_not_inject_for_external_server():
    server = MagicMock()
    server.instance_name = "unity"
    definition = MagicMock()
    definition.is_internal = False
    out = _merge_internal_mcp_context_into_arguments(
        {"x": 1},
        definition=definition,
        server=server,
        ecosystem_id=42,
        agent_id=7,
        user_id=None,
        conversation_id=None,
        tool_name="external_tool",
    )
    assert out == {"x": 1}
