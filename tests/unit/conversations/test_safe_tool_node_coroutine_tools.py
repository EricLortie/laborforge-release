"""Regression: ``safe_tool_node`` must execute coroutine-only StructuredTools.

`search_available_tools` and `consult_toolbox` are wired with ``coroutine=`` only
(no sync ``func=``). The previous implementation called ``ToolNode.invoke``
synchronously, which falls back to ``StructuredTool._run`` and raises
``NotImplementedError("StructuredTool does not support sync invocation.")``.
The agent saw this as a tool error and surfaced it in a reflection journal.

The fix made ``safe_tool_node`` async and uses ``ToolNode.ainvoke``. This test
locks that contract in: a coroutine-only tool routed through the safe node
returns the tool's result, not a NotImplementedError ToolMessage.
"""

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import StructuredTool

from modules.conversations.graph_factory import create_safe_tool_node


def _make_coroutine_only_tool(name: str, return_value: str) -> StructuredTool:
    async def _impl(query: str) -> str:
        return f"{return_value}:{query}"

    return StructuredTool.from_function(
        coroutine=_impl,
        name=name,
        description=f"Coroutine-only probe tool: {name}",
    )


def _call_state(tool_name: str, tool_call_id: str = "tc_1", **args) -> dict:
    return {
        "messages": [
            AIMessage(
                content="",
                tool_calls=[
                    {"id": tool_call_id, "name": tool_name, "args": args}
                ],
            )
        ]
    }


@pytest.mark.asyncio
async def test_safe_tool_node_executes_coroutine_only_tool():
    """A coroutine-only StructuredTool must execute successfully through the safe node."""
    tool = _make_coroutine_only_tool("search_available_tools", "searched")
    safe_node = create_safe_tool_node([tool])

    state = _call_state("search_available_tools", query="memory")
    result = await safe_node(state)

    messages = result["messages"]
    assert len(messages) == 1
    msg = messages[0]
    assert isinstance(msg, ToolMessage)
    assert msg.content == "searched:memory"
    # ``status`` is ``"success"`` on happy path; coroutine-only tools used to
    # produce ``status="error"`` with a NotImplementedError content.
    assert getattr(msg, "status", "success") == "success"
    assert "NotImplementedError" not in str(msg.content)


@pytest.mark.asyncio
async def test_safe_tool_node_no_messages_is_noop_not_crash():
    """Degenerate state (no messages / no tool calls) must no-op, not crash.

    safe_tool_node is only routed to after an AIMessage with tool_calls, so an
    empty state is degenerate. It must NOT be handed to ToolNode.ainvoke (current
    LangGraph raises "No message found in input"); it returns an empty messages
    update so the graph routes to END cleanly.
    """
    tool = _make_coroutine_only_tool("consult_toolbox", "consulted")
    safe_node = create_safe_tool_node([tool])

    result = await safe_node({"messages": []})
    assert result == {"messages": []}
