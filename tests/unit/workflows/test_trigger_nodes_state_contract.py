"""Regression tests for the trigger nodes' workflow-state contract.

WebhookTriggerNode and EventTriggerNode read their injected payload from
``state.get("data", {}).get(<key>)`` -- a key that never exists in WorkflowState
-- so they always emitted an empty payload. ManualTriggerNode and
ScheduleTriggerNode returned their output under a ``{"data": ...}`` envelope,
which only survived by accident through the base wrapper's return-side shim.

ScheduleTriggerNode additionally shadowed the imported ``datetime.timezone``
with the configured tz-name string, so ``datetime.now(timezone.utc)`` would have
raised ``AttributeError`` on the enabled path.

The fix aligns every trigger with the convention used elsewhere: read injected
payloads from the dynamic ``state.state`` dict (via ``_get_input_value``) and
return outputs under ``{"state": ...}``.
"""

import pytest

from modules.workflows.nodes.triggers import (
    ManualTriggerNode,
    WebhookTriggerNode,
    EventTriggerNode,
    ScheduleTriggerNode,
)
from modules.workflows.state import create_initial_state, merge_state_updates


def _state(input_state):
    return create_initial_state(
        workflow_id=1, execution_id=1, ecosystem_id=1, input_state=input_state
    )


@pytest.mark.asyncio
async def test_manual_trigger_returns_under_state_with_context_and_initial_data():
    node = ManualTriggerNode(node_id="trigger_1", config={"initial_data": {"topic": "AI"}})
    state = _state({"triggered_by_user_id": 42})

    result = await node.execute(state)

    assert "state" in result
    assert "data" not in result
    assert result["state"]["trigger_type"] == "manual"
    assert result["state"]["triggered_by_user_id"] == 42
    assert result["state"]["topic"] == "AI"


@pytest.mark.asyncio
async def test_webhook_trigger_reads_payload_from_state_and_extracts_fields():
    node = WebhookTriggerNode(node_id="wh", config={"extract_fields": ["user.id"]})
    state = _state({"webhook_payload": {"user": {"id": 7}}})

    result = await node.execute(state)

    assert "data" not in result
    # Regression: payload resolved from state.state, not the empty "data" key.
    assert result["state"]["webhook_payload"] == {"user": {"id": 7}}
    assert result["state"]["extracted_data"] == {"id": 7}


@pytest.mark.asyncio
async def test_event_trigger_reads_event_data_from_state():
    node = EventTriggerNode(node_id="ev", config={"event_type": "agent.consent.initiated"})
    state = _state({"event_data": {"consent_record_id": 99}})

    result = await node.execute(state)

    assert "data" not in result
    assert result["state"]["event_type"] == "agent.consent.initiated"
    assert result["state"]["event_data"] == {"consent_record_id": 99}


@pytest.mark.asyncio
async def test_schedule_trigger_enabled_returns_under_state_without_timezone_crash():
    """The enabled path must not crash on the (previously shadowed) timezone."""
    node = ScheduleTriggerNode(
        node_id="sch", config={"cron": "0 2 * * *", "timezone": "UTC"}
    )

    result = await node.execute(_state({}))

    assert "data" not in result
    assert result["state"]["trigger_type"] == "scheduled"
    assert result["state"]["cron_expression"] == "0 2 * * *"
    assert result["state"]["timezone"] == "UTC"
    # triggered_at is a real ISO timestamp, proving datetime.now(timezone.utc) ran.
    assert "triggered_at" in result["state"]


@pytest.mark.asyncio
async def test_schedule_trigger_disabled_returns_under_state():
    node = ScheduleTriggerNode(
        node_id="sch", config={"cron": "* * * * *", "enabled": False}
    )

    result = await node.execute(_state({}))

    assert "data" not in result
    assert result["state"]["trigger_skipped"] is True


@pytest.mark.asyncio
async def test_trigger_output_merges_into_state_state():
    """End-to-end: the trigger patch merges into state.state via the reducer."""
    node = EventTriggerNode(node_id="ev", config={"event_type": "task.completed"})
    state = _state({"event_data": {"task_id": 1}})

    merged = merge_state_updates(state, await node.execute(state))

    assert merged.state["event_type"] == "task.completed"
    assert merged.state["event_data"] == {"task_id": 1}
