"""Regression tests for the transformation nodes' workflow-state contract.

JSONTransformNode, TextProcessNode, DataMergeNode and TemplateRenderNode all
read their inputs from ``state.get("data", {}).get(<key>)`` and returned their
output under a ``{"data": ...}`` envelope. No ``"data"`` key exists in the
workflow state model or the reducer (``merge_state_updates`` only merges
state/node_outputs/logs/errors), so every read resolved to ``None``/``{}`` --
raising "key not found" or silently emitting empty/garbage output -- and every
output was dropped on the merge path. This is the same antipattern that broke
LoopNode (PR #980).

In addition, JSONTransformNode's config schema disagreed with the live YAML:
the node required ``input_key``/``operations`` while the content-creation
workflow's ``store_expansion`` node passes ``transform:`` (a Jinja2 template
rendered to JSON) + ``output_key:``. The node now supports that canonical
template contract and still honours the legacy operations contract.

And TemplateRenderNode rendered against its own hand-rolled context built from
the phantom ``data`` key, so templates referencing ``{{input.x}}``,
``{{state.x}}`` or bare top-level keys (as all 8+ pattern workflows do) saw an
empty context. It now renders against the shared ``_build_template_context``.

The fix aligns every node with the convention used elsewhere: read from the
dynamic ``state.state`` dict (via ``_get_input_value``) and return outputs under
``{"state": ...}``.
"""

import pytest

from modules.workflows.nodes.base import NodeExecutionError
from modules.workflows.nodes.transformations import (
    JSONTransformNode,
    TextProcessNode,
    DataMergeNode,
    TemplateRenderNode,
)
from modules.workflows.state import create_initial_state, merge_state_updates


def _state(input_state):
    return create_initial_state(
        workflow_id=1, execution_id=1, ecosystem_id=1, input_state=input_state
    )


# ---------------------------------------------------------------------------
# JSONTransformNode -- canonical `transform:` template contract
# ---------------------------------------------------------------------------

# Mirrors content-creation-workflow.yaml's `store_expansion` node verbatim.
STORE_EXPANSION_TRANSFORM = (
    "{\n"
    '  "index": {{ current_section.index }},\n'
    '  "title": "{{ current_section.title }}",\n'
    '  "content": {{ expanded_section.response | default(expanded_section) | tojson }},\n'
    '  "level": {{ current_section.level | default(1) }}\n'
    "}\n"
)


@pytest.mark.asyncio
async def test_json_transform_template_renders_against_state_and_returns_under_state():
    """The `transform` template reads state.state keys and yields a parsed dict."""
    node = JSONTransformNode(
        node_id="store_expansion",
        config={"transform": STORE_EXPANSION_TRANSFORM, "output_key": "updated_section"},
    )
    state = _state(
        {
            "current_section": {"index": 2, "title": "Body", "level": 1},
            "expanded_section": {"response": "Full body text."},
        }
    )

    result = await node.execute(state)

    # Regression: outputs land under "state", never the phantom "data" key.
    assert "state" in result
    assert "data" not in result

    # Rendered JSON parsed back into a native dict for downstream nodes.
    assert result["state"]["updated_section"] == {
        "index": 2,
        "title": "Body",
        "content": "Full body text.",
        "level": 1,
    }


@pytest.mark.asyncio
async def test_json_transform_template_output_merges_into_state_state():
    """End-to-end: the returned patch merges into state.state via the reducer."""
    node = JSONTransformNode(
        node_id="store_expansion",
        config={"transform": '{"value": {{ n }}}', "output_key": "out"},
    )
    state = _state({"n": 41})

    merged = merge_state_updates(state, await node.execute(state))

    assert merged.state["out"] == {"value": 41}


# ---------------------------------------------------------------------------
# JSONTransformNode -- legacy operations contract
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_json_transform_legacy_operations_read_from_state():
    """The legacy input_key/operations path reads input from state.state."""
    node = JSONTransformNode(
        node_id="jt",
        config={
            "input_key": "payload",
            "operations": [{"type": "extract", "path": "user.name"}],
            "output_key": "extracted",
        },
    )
    state = _state({"payload": {"user": {"name": "Ada"}}})

    result = await node.execute(state)

    assert "data" not in result
    assert result["state"]["extracted"] == "Ada"


@pytest.mark.asyncio
async def test_json_transform_legacy_missing_input_key_raises():
    """A genuinely absent input_key still raises -- because it is absent, not
    because the read hit the phantom "data" key."""
    node = JSONTransformNode(
        node_id="jt", config={"input_key": "missing", "operations": []}
    )

    with pytest.raises(NodeExecutionError):
        await node.execute(_state({}))


# ---------------------------------------------------------------------------
# TextProcessNode
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_text_process_reads_from_state_and_returns_under_state():
    node = TextProcessNode(
        node_id="tp",
        config={
            "input_key": "raw",
            "operations": [{"type": "uppercase"}, {"type": "trim"}],
            "output_key": "out",
        },
    )
    state = _state({"raw": "  hello  "})

    result = await node.execute(state)

    assert "data" not in result
    assert result["state"]["out"] == "HELLO"


@pytest.mark.asyncio
async def test_text_process_missing_input_key_raises():
    node = TextProcessNode(
        node_id="tp", config={"input_key": "absent", "operations": []}
    )

    with pytest.raises(NodeExecutionError):
        await node.execute(_state({}))


# ---------------------------------------------------------------------------
# DataMergeNode
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_data_merge_reads_sources_from_state_and_returns_under_state():
    node = DataMergeNode(
        node_id="dm",
        config={
            "input_keys": ["a", "b"],
            "merge_strategy": "shallow",
            "output_key": "merged",
        },
    )
    state = _state({"a": {"x": 1}, "b": {"y": 2}})

    result = await node.execute(state)

    assert "data" not in result
    assert result["state"]["merged"] == {"x": 1, "y": 2}


@pytest.mark.asyncio
async def test_data_merge_none_of_keys_present_raises():
    node = DataMergeNode(
        node_id="dm", config={"input_keys": ["a", "b"], "output_key": "merged"}
    )

    with pytest.raises(NodeExecutionError):
        await node.execute(_state({}))


# ---------------------------------------------------------------------------
# TemplateRenderNode
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_template_render_uses_full_context_and_returns_under_state():
    """Templates referencing input.*, state.* and bare top-level keys resolve --
    the node must render against the shared rich context, not an empty dict."""
    node = TemplateRenderNode(
        node_id="fmt",
        config={
            "template": (
                "Mode: {{input.evaluation_mode}} | "
                "Items: {{state.prepared.results | length}} | "
                "Grade: {{aggregate.grade}}"
            ),
            "output_key": "report",
        },
    )
    state = _state(
        {
            "evaluation_mode": "strict",
            "prepared": {"results": [1, 2, 3]},
            "aggregate": {"grade": "A"},
        }
    )

    result = await node.execute(state)

    assert "data" not in result
    assert result["state"]["report"] == "Mode: strict | Items: 3 | Grade: A"


@pytest.mark.asyncio
async def test_template_render_output_merges_into_state_state():
    node = TemplateRenderNode(
        node_id="fmt",
        config={"template": "Hello {{input.name}}", "output_key": "greeting"},
    )
    state = _state({"name": "world"})

    merged = merge_state_updates(state, await node.execute(state))

    assert merged.state["greeting"] == "Hello world"
