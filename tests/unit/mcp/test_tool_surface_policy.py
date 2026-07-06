"""Unit tests for surface-fit tool policy."""

from modules.mcp.tool_surface_policy import (
    conversation_context_of,
    filter_tools_for_surface,
    surface_provides_frontend_bridge,
    tool_requires_frontend_bridge,
)


class _Tool:
    def __init__(self, name):
        self.name = name


class _Conv:
    def __init__(self, conversation_metadata):
        self.conversation_metadata = conversation_metadata


def test_bridge_detection_by_namespaced_name():
    assert tool_requires_frontend_bridge(_Tool("mcp__ui_control__get_current_page_state")) is True
    assert tool_requires_frontend_bridge(_Tool("mcp__ui_control__highlight_element")) is True
    assert tool_requires_frontend_bridge(_Tool("mcp__content__search_content")) is False
    assert tool_requires_frontend_bridge(_Tool("save_agent_memory")) is False
    # dict-shaped tools work too
    assert tool_requires_frontend_bridge({"name": "mcp__ui_control__click"}) is True
    assert tool_requires_frontend_bridge({"name": "consult_toolbox"}) is False


def test_bridge_detection_by_server_id():
    # Recommendation-pool dicts carry a bare base name (no namespace) + server_id
    # = the MCP server *instance* id. Detection needs the bridge instance-id set.
    bridge_ids = frozenset({37})
    ui_tool = {"name": "get_current_page_state", "server_id": 37}
    other_tool = {"name": "search_content", "server_id": 12}
    # Without the bridge-id set, the bare name is undetectable → not flagged.
    assert tool_requires_frontend_bridge(ui_tool) is False
    # With the set, the ui_control instance is flagged; others are not.
    assert tool_requires_frontend_bridge(ui_tool, bridge_server_ids=bridge_ids) is True
    assert tool_requires_frontend_bridge(other_tool, bridge_server_ids=bridge_ids) is False


def test_filter_drops_bridge_dicts_by_server_id_on_public():
    bridge_ids = frozenset({37})
    tools = [
        {"name": "get_current_page_state", "server_id": 37},
        {"name": "search_content", "server_id": 12},
    ]
    kept, dropped = filter_tools_for_surface(
        tools, {"audience": "public"}, bridge_server_ids=bridge_ids
    )
    assert [t["name"] for t in kept] == ["search_content"]
    assert dropped == ["get_current_page_state"]
    # Authenticated surface keeps both.
    kept2, _ = filter_tools_for_surface(
        tools, {"audience": "authenticated"}, bridge_server_ids=bridge_ids
    )
    assert len(kept2) == 2


def test_conversation_context_of():
    assert conversation_context_of(None) is None
    assert conversation_context_of(_Conv(None)) is None
    assert conversation_context_of(_Conv({})) is None
    assert conversation_context_of(_Conv({"conversation_context": {"audience": "public"}})) == {
        "audience": "public"
    }
    # non-dict metadata / non-dict context ⇒ None (defensive)
    assert conversation_context_of(_Conv("nope")) is None
    assert conversation_context_of(_Conv({"conversation_context": "nope"})) is None


def test_surface_bridge_availability():
    assert surface_provides_frontend_bridge({"audience": "public"}) is False
    assert surface_provides_frontend_bridge({"audience": "PUBLIC"}) is False
    assert surface_provides_frontend_bridge({"audience": "authenticated"}) is True
    # unknown / missing ⇒ don't over-restrict
    assert surface_provides_frontend_bridge({}) is True
    assert surface_provides_frontend_bridge(None) is True


def test_filter_drops_bridge_tools_on_public_only():
    tools = [
        _Tool("mcp__ui_control__get_current_page_state"),
        _Tool("mcp__content__search_content"),
        _Tool("save_agent_memory"),
    ]
    kept, dropped = filter_tools_for_surface(tools, {"audience": "public"})
    assert [t.name for t in kept] == ["mcp__content__search_content", "save_agent_memory"]
    assert dropped == ["mcp__ui_control__get_current_page_state"]

    # Authenticated surface keeps everything.
    kept2, dropped2 = filter_tools_for_surface(tools, {"audience": "authenticated"})
    assert len(kept2) == 3
    assert dropped2 == []

    # Unknown context ⇒ unchanged (fail-open).
    kept3, dropped3 = filter_tools_for_surface(tools, None)
    assert len(kept3) == 3
    assert dropped3 == []
