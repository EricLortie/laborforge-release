from types import SimpleNamespace

from modules.conversations.graph_factory import _apply_public_anonymous_tool_policy


def _tool(name: str, tool_name: str | None = None, capabilities: list[str] | None = None):
    return SimpleNamespace(
        name=name,
        tool_name=tool_name or name,
        capabilities=capabilities if capabilities is not None else [],
        metadata={},
    )


def test_public_anonymous_policy_defaults_to_allowlist_and_blocks_unclassified() -> None:
    tools = [
        _tool("web_search", capabilities=["knowledge.web_search"]),
        _tool("create_document_file", capabilities=["content.write"]),
        _tool("list_available_tools", capabilities=[]),  # unclassified must be blocked
    ]

    filtered = _apply_public_anonymous_tool_policy(
        tools=tools,
        policy_mode="allowlist",
        allow_list=[],
        deny_list=[],
    )

    names = {t.name for t in filtered}
    assert "web_search" in names
    assert "create_document_file" not in names
    assert "list_available_tools" not in names


def test_public_anonymous_policy_respects_explicit_allowlist() -> None:
    tools = [
        _tool("custom_read_tool", capabilities=["content.read"]),
        _tool("create_document_file", capabilities=["content.write"]),
    ]

    filtered = _apply_public_anonymous_tool_policy(
        tools=tools,
        policy_mode="allowlist",
        allow_list=["custom_read_tool"],
        deny_list=[],
    )

    names = {t.name for t in filtered}
    assert "custom_read_tool" in names
    assert "create_document_file" not in names


def test_public_anonymous_policy_blocks_memory_tools_by_default() -> None:
    tools = [
        _tool("recall_agent_memory", capabilities=["memory.recall"]),
        _tool("list_agent_memories", capabilities=["memory.list"]),
        _tool("rag_search_content", capabilities=["content.search"]),
    ]

    filtered = _apply_public_anonymous_tool_policy(
        tools=tools,
        policy_mode="allowlist",
        allow_list=[],
        deny_list=[],
    )

    names = {t.name for t in filtered}
    assert "rag_search_content" in names
    assert "recall_agent_memory" not in names
    assert "list_agent_memories" not in names
