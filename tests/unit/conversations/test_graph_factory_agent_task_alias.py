from types import SimpleNamespace


def test_graph_factory_treats_agent_task_as_user_agent(monkeypatch):
    """
    Regression test:
    `agent_task` is used for system-initiated single-agent conversations (scheduled check-ins, etc.).
    It must build the same graph as `user-agent` instead of raising "Unknown conversation type".

    After the Gold Standard refactoring, all single-agent conversation types route to
    `_build_unified_single_agent_graph`.
    """

    # Avoid initializing real checkpointer / DB dependencies
    monkeypatch.setattr("modules.conversations.graph_factory.get_checkpointer", lambda: None)

    from modules.conversations.graph_factory import GraphFactory

    factory = GraphFactory(db=object())
    sentinel = object()
    # After refactoring, all single-agent types use the unified path
    monkeypatch.setattr(factory, "_build_unified_single_agent_graph", lambda _conv, enable_scratchpad=True: sentinel)

    conv = SimpleNamespace(
        id=123,
        conversation_type="agent_task",
        langgraph_thread_id="thread-1",
        agent_id=1,
    )

    result = factory.build_graph(conv, enable_scratchpad=True)
    assert result is sentinel


def test_graph_factory_agent_task_alias_respects_no_scratchpad(monkeypatch):
    """
    When scratchpad is disabled, agent_task should still route to the unified single-agent graph.

    After the Gold Standard refactoring, all single-agent conversation types route to
    `_build_unified_single_agent_graph` regardless of scratchpad setting.
    """

    monkeypatch.setattr("modules.conversations.graph_factory.get_checkpointer", lambda: None)

    from modules.conversations.graph_factory import GraphFactory

    factory = GraphFactory(db=object())
    sentinel = object()
    # After refactoring, all single-agent types use the unified path
    monkeypatch.setattr(factory, "_build_unified_single_agent_graph", lambda _conv, enable_scratchpad=True: sentinel)

    conv = SimpleNamespace(
        id=124,
        conversation_type="agent_task",
        langgraph_thread_id="thread-2",
        agent_id=1,
    )

    result = factory.build_graph(conv, enable_scratchpad=False)
    assert result is sentinel




