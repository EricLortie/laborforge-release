import pytest


def test_mcp_args_schema_union_array_null_is_not_forced_to_string():
    """
    Regression test:
    - FastMCP/Pydantic commonly emit Optional[List[str]] as anyOf(array,null).
    - Our adapter must not downgrade this to string|null (breaks strict tool validators).
    """
    from modules.mcp.tool_execution import MCPToolWrapper

    schema = {
        "type": "object",
        "properties": {
            "tags": {
                "anyOf": [
                    {"type": "array", "items": {"type": "string"}},
                    {"type": "null"},
                ],
                "description": "List of tags",
            }
        },
        "required": [],
    }

    ArgsModel = MCPToolWrapper._build_args_schema_from_mcp("create_post", "desc", schema)
    json_schema = ArgsModel.model_json_schema()

    # We accept array and (optionally) string for robustness; importantly: array must be allowed.
    tags_schema = (json_schema.get("properties") or {}).get("tags") or {}
    any_of = tags_schema.get("anyOf") or []
    allowed_types = {s.get("type") for s in any_of if isinstance(s, dict)}

    assert "array" in allowed_types


def test_mcp_args_schema_array_items_string_is_preserved():
    from modules.mcp.tool_execution import MCPToolWrapper

    schema = {
        "type": "object",
        "properties": {
            "tags": {
                "type": "array",
                "items": {"type": "string"},
            }
        },
        "required": [],
    }

    ArgsModel = MCPToolWrapper._build_args_schema_from_mcp("create_post", "desc", schema)
    json_schema = ArgsModel.model_json_schema()

    tags_schema = (json_schema.get("properties") or {}).get("tags") or {}
    assert tags_schema.get("type") == "array"
    items = tags_schema.get("items") or {}
    assert items.get("type") == "string"


def test_mcp_argument_coercion_array_from_string():
    """
    Tool-call hardening: if model emits a comma-separated string for an array field,
    we coerce it to a list.
    """
    from modules.mcp.tool_execution import MCPToolWrapper

    tool = MCPToolWrapper(
        name="mcp__social__create_post",
        description="desc",
        server_id=1,
        tool_name="create_post",
        mcp_input_schema={
            "type": "object",
            "properties": {"tags": {"type": "array", "items": {"type": "string"}}},
        },
    )

    out = tool._sanitize_arguments({"tags": "a, b, c"})
    assert out["tags"] == ["a", "b", "c"]


