import pytest

from modules.workflows.compiler import WorkflowCompiler
from modules.workflows.nodes.control_flow import ConditionalNode
from modules.workflows.state import create_initial_state


@pytest.mark.asyncio
async def test_conditional_node_legacy_config_true_route():
    node = ConditionalNode(
        node_id="save_as_content",
        config={
            "condition": "{{input.save_as_content}}",
            "true_target": "persist_content",
            "false_target": "finalize",
        },
    )
    state = create_initial_state(
        workflow_id=1,
        execution_id=1,
        ecosystem_id=1,
        input_state={"save_as_content": True},
    )

    result = await node.execute(state)

    assert result["state"]["condition_result"] is True
    assert result["state"]["next_route"] == "persist_content"


@pytest.mark.asyncio
async def test_conditional_node_legacy_config_false_route():
    node = ConditionalNode(
        node_id="save_as_content",
        config={
            "condition": "{{input.save_as_content}}",
            "true_target": "persist_content",
            "false_target": "finalize",
        },
    )
    state = create_initial_state(
        workflow_id=1,
        execution_id=2,
        ecosystem_id=1,
        input_state={"save_as_content": False},
    )

    result = await node.execute(state)

    assert result["state"]["condition_result"] is False
    assert result["state"]["next_route"] == "finalize"


def test_compiler_routing_function_handles_string_condition_without_crash():
    compiler = WorkflowCompiler({"nodes": [], "edges": []})
    route = compiler._build_routing_function("save_as_content", "save")  # pylint: disable=protected-access

    state = create_initial_state(
        workflow_id=1,
        execution_id=3,
        ecosystem_id=1,
        input_state={"condition_result": True},
    )
    assert route(state) == "end"
