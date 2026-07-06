from types import SimpleNamespace

import pytest


class _FailingDb:
    def query(self, *_args, **_kwargs):
        raise AssertionError("unexpected DB query in focused graph factory unit test")


class _FakeMcpFactory:
    def create_tools_for_agent(self, **_kwargs):
        return [
            SimpleNamespace(
                name="mcp__social__create_post",
                tool_name="create_post",
                description="Create a social post",
                capabilities=["social.post.create"],
            ),
            SimpleNamespace(
                name="mcp__memory__save_agent_memory",
                tool_name="save_agent_memory",
                description="Save memory",
                capabilities=["memory.write"],
            ),
        ]


class _FakeLargeMcpFactory:
    def __init__(self, count=60):
        self.count = count

    def create_tools_for_agent(self, **_kwargs):
        tools = [
            SimpleNamespace(
                name=f"mcp__admin__tool_{idx}",
                tool_name=f"tool_{idx}",
                description=f"Tool {idx}",
                capabilities=["admin.test"],
            )
            for idx in range(self.count)
        ]
        tools.append(
            SimpleNamespace(
                name="mcp__remote__remote_dom_demo",
                tool_name="remote_dom_demo",
                description="Newly discovered remote DOM tool",
                capabilities=["admin.remote_dom"],
            )
        )
        return tools


@pytest.mark.unit
def test_graph_factory_uses_shared_effective_policy_for_runtime_tools(monkeypatch):
    """Regression: runtime tools must match shared effective policy additions like create_post."""

    import modules.conversations.graph_factory as graph_factory
    import modules.mcp.tool_execution as tool_execution
    import modules.tools.effective_tool_policy as effective_tool_policy

    monkeypatch.setattr(graph_factory, "get_checkpointer", lambda: None)
    monkeypatch.setattr(
        graph_factory,
        "_resolve_job_stack_tool_policy",
        lambda *_args, **_kwargs: {
            "job_always_include": [],
            "job_always_exclude": [],
            "job_max_tools_candidates": [],
            "job_fallback_to_all_overrides": [],
            "required_mcp_surfaces_missing": [],
        },
    )
    monkeypatch.setattr(
        graph_factory,
        "_should_apply_public_visitor_tool_policy",
        lambda *_args, **_kwargs: False,
    )
    monkeypatch.setattr(
        effective_tool_policy,
        "compute_effective_tool_policy",
        lambda *_args, **_kwargs: (["create_post"], False),
    )
    monkeypatch.setattr(
        tool_execution,
        "get_mcp_tool_factory",
        lambda: _FakeMcpFactory(),
    )

    agent = SimpleNamespace(
        id=54,
        name="Miss Winifred Thistlewood-Brougham",
        ecosystem_id=9,
        is_platform_agent=False,
        tools=[],
        settings={},
        lifecycle_status="active",
        lifecycle_restrictions=None,
    )
    conversation = SimpleNamespace(
        id=203,
        ecosystem_id=9,
        created_by_user_id=None,
        conversation_rules={},
        conversation_type="agent-task",
        conversation_metadata={
            "scheduled_job_work": True,
            "task_type": "job_scheduled_work",
        },
    )

    tools = graph_factory.GraphFactory(_FailingDb())._get_agent_tools(agent, conversation)
    tool_names = {getattr(tool, "tool_name", getattr(tool, "name", "")) for tool in tools}

    assert "create_post" in tool_names


@pytest.mark.unit
def test_admin_fallback_to_all_keeps_newly_discovered_tools(monkeypatch):
    """Regression: system-full-access must not be hidden by max-tool slicing."""

    import modules.conversations.graph_factory as graph_factory
    import modules.mcp.tool_execution as tool_execution
    import modules.tools.effective_tool_policy as effective_tool_policy

    monkeypatch.setattr(graph_factory, "get_checkpointer", lambda: None)
    monkeypatch.setattr(
        graph_factory,
        "_resolve_job_stack_tool_policy",
        lambda *_args, **_kwargs: {
            "job_always_include": [f"tool_{idx}" for idx in range(55)],
            "job_always_exclude": [],
            "job_max_tools_candidates": [50],
            "job_fallback_to_all_overrides": [True],
            "required_mcp_surfaces_missing": [],
        },
    )
    monkeypatch.setattr(graph_factory, "_should_apply_public_visitor_tool_policy", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(
        effective_tool_policy,
        "compute_effective_tool_policy",
        lambda *_args, **_kwargs: ([f"tool_{idx}" for idx in range(55)], True),
    )
    monkeypatch.setattr(tool_execution, "get_mcp_tool_factory", lambda: _FakeLargeMcpFactory())

    agent = SimpleNamespace(
        id=1,
        name="Admin",
        ecosystem_id=1,
        is_platform_agent=True,
        tools=[],
        settings={},
        lifecycle_status="active",
        lifecycle_restrictions=None,
    )
    conversation = SimpleNamespace(
        id=1,
        ecosystem_id=1,
        created_by_user_id=None,
        conversation_rules={},
        conversation_type="user-agent",
        conversation_metadata={},
    )

    tools = graph_factory.GraphFactory(_FailingDb())._get_agent_tools(agent, conversation)
    tool_names = {getattr(tool, "tool_name", getattr(tool, "name", "")) for tool in tools}

    assert "remote_dom_demo" in tool_names
    assert len([name for name in tool_names if name.startswith("tool_")]) == 60


@pytest.mark.unit
def test_system_agent_flag_bypasses_semantic_selection_outside_admin_ecosystem(monkeypatch):
    """System-agent tenant rows should bypass semantic truncation even outside ecosystem 1."""

    import modules.conversations.graph_factory as graph_factory
    import modules.mcp.tool_execution as tool_execution
    import modules.tools.effective_tool_policy as effective_tool_policy

    monkeypatch.setattr(graph_factory, "get_checkpointer", lambda: None)
    monkeypatch.setattr(
        graph_factory,
        "_resolve_job_stack_tool_policy",
        lambda *_args, **_kwargs: {
            "job_always_include": [],
            "job_always_exclude": [],
            "job_max_tools_candidates": [],
            "job_fallback_to_all_overrides": [],
            "required_mcp_surfaces_missing": [],
        },
    )
    monkeypatch.setattr(graph_factory, "_should_apply_public_visitor_tool_policy", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(
        effective_tool_policy,
        "compute_effective_tool_policy",
        lambda *_args, **_kwargs: ([f"tool_{idx}" for idx in range(35)], False),
    )
    monkeypatch.setattr(tool_execution, "get_mcp_tool_factory", lambda: _FakeLargeMcpFactory(count=35))

    agent = SimpleNamespace(
        id=2,
        name="Tenant System Agent",
        ecosystem_id=9,
        is_platform_agent=True,
        tools=[],
        settings={},
        lifecycle_status="active",
        lifecycle_restrictions=None,
    )
    conversation = SimpleNamespace(
        id=2,
        ecosystem_id=9,
        created_by_user_id=None,
        conversation_rules={},
        conversation_type="user-agent",
        conversation_metadata={},
    )

    tools = graph_factory.GraphFactory(_FailingDb())._get_agent_tools(agent, conversation)
    tool_names = {getattr(tool, "tool_name", getattr(tool, "name", "")) for tool in tools}

    assert "tool_34" in tool_names
    assert "search_available_tools" not in tool_names
