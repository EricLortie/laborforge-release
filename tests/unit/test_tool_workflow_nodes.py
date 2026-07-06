import types


def test_tool_workflow_nodes_maps_raw_string_to_prompt(monkeypatch):
    """
    Regression: workflow tool execution used to wrap raw strings as {"query": ...},
    which breaks tools like generate_image that expect {"prompt": ...}.
    """
    from modules.tools.workflow_nodes import ToolWorkflowNodes

    captured = {}

    class DummyTool:
        name = "mcp__media__generate_image"
        tool_name = "generate_image"
        # Mimic unified MCP schema
        mcp_input_schema = {
            "type": "object",
            "properties": {"prompt": {"type": "string"}},
            "required": ["prompt"],
        }

        def invoke(self, payload):
            captured["payload"] = payload
            return {"ok": True}

    class DummyFactory:
        def create_tools_for_agent(self, agent_id, ecosystem_id):
            return [DummyTool()]

    # Monkeypatch the factory getter to avoid DB/MCP dependencies
    monkeypatch.setattr(
        "modules.mcp.tool_execution.get_mcp_tool_factory",
        lambda: DummyFactory(),
        raising=True,
    )

    nodes = ToolWorkflowNodes(ecosystem_id=1)
    out = nodes._execute_tool("generate_image", "a neon sign that says hello")

    assert "ok" in out  # stringified dict
    assert captured["payload"] == {"prompt": "a neon sign that says hello"}


def test_tool_workflow_nodes_maps_raw_string_to_single_required_field(monkeypatch):
    """
    If the schema has a single required field (and isn't prompt/query/text),
    map raw string input to that field.
    """
    from modules.tools.workflow_nodes import ToolWorkflowNodes

    captured = {}

    class DummyTool:
        name = "mcp__example__do_thing"
        tool_name = "do_thing"
        mcp_input_schema = {
            "type": "object",
            "properties": {"topic": {"type": "string"}},
            "required": ["topic"],
        }

        def invoke(self, payload):
            captured["payload"] = payload
            return {"ok": True}

    class DummyFactory:
        def create_tools_for_agent(self, agent_id, ecosystem_id):
            return [DummyTool()]

    monkeypatch.setattr(
        "modules.mcp.tool_execution.get_mcp_tool_factory",
        lambda: DummyFactory(),
        raising=True,
    )

    nodes = ToolWorkflowNodes(ecosystem_id=1)
    nodes._execute_tool("do_thing", "robots")
    assert captured["payload"] == {"topic": "robots"}


