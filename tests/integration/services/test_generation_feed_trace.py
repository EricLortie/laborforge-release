"""Integration tests for generation_feed.trace_related_activity.

Covers the Generation Calls "expand" action's data source: given one call's
trace_id, return the sibling provider calls and MCP tool calls that share the
same turn.

ProviderCallAttempt.message_id is essentially always NULL in real data — the
attempt row is created before the LLM call, before the assistant Message
exists, so the cost callback can't stamp it. The real, populated correlation
path is ProviderCallAttempt.cost_record_id -> UnifiedCostRecord.message_id ->
Message.trace_id (see generation_feed._trace_ids_by_cost_record's docstring
for the full story and the live-data numbers that proved it). This fixture
builds that real path, not the message_id shortcut.
"""
import uuid

import pytest

from modules.services.generation_feed import recent_generation_calls, trace_related_activity


@pytest.fixture
def trace_fixture(database_session, test_ecosystem):
    """One trace_id with a sibling ProviderCallAttempt (linked via
    cost_record_id -> UnifiedCostRecord.message_id, the real join path) and
    one MCPToolCallLog, plus a call excluded by exclude_call_id."""
    from modules.models import (
        Agent,
        Conversation,
        MCPServerInstance,
        MCPToolCallLog,
        Message,
        ProviderCallAttempt,
        UnifiedCostRecord,
    )

    trace_id = f"test-trace-{uuid.uuid4().hex[:12]}"
    db = database_session

    agent = Agent(
        name="Trace Test Agent",
        slug=f"trace-test-agent-{uuid.uuid4().hex[:8]}",
        ecosystem_id=test_ecosystem.id,
        enabled=True,
    )
    db.add(agent)
    db.flush()

    conversation = Conversation(
        ecosystem_id=test_ecosystem.id,
        agent_id=agent.id,
        session_type="chat",
        status="active",
    )
    db.add(conversation)
    db.flush()

    message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content="test message for trace expansion",
        trace_id=trace_id,
    )
    db.add(message)
    db.flush()

    # The backfilled ledger: UnifiedCostRecord.message_id set post-save, same
    # as graph_executor.py's real backfill does after the assistant message
    # is persisted.
    primary_cost = UnifiedCostRecord(
        provider="test-provider", model_name="test-model", modality="llm",
        ecosystem_id=test_ecosystem.id, message_id=message.id,
    )
    sibling_cost = UnifiedCostRecord(
        provider="test-provider", model_name="test-embed-model", modality="embedding",
        ecosystem_id=test_ecosystem.id, message_id=message.id,
    )
    db.add_all([primary_cost, sibling_cost])
    db.flush()

    primary_call = ProviderCallAttempt(
        provider="test-provider",
        model_name="test-model",
        modality="llm",
        ecosystem_id=test_ecosystem.id,
        agent_id=agent.id,
        cost_record_id=primary_cost.id,
        status="succeeded",
    )
    sibling_call = ProviderCallAttempt(
        provider="test-provider",
        model_name="test-embed-model",
        modality="embedding",
        ecosystem_id=test_ecosystem.id,
        agent_id=agent.id,
        cost_record_id=sibling_cost.id,
        status="succeeded",
    )
    db.add_all([primary_call, sibling_call])
    db.flush()

    mcp_instance = (
        db.query(MCPServerInstance)
        .filter(MCPServerInstance.ecosystem_id == test_ecosystem.id)
        .first()
    )
    tool_call = None
    if mcp_instance is not None:
        tool_call = MCPToolCallLog(
            agent_id=agent.id,
            ecosystem_id=test_ecosystem.id,
            mcp_instance_id=mcp_instance.id,
            conversation_id=conversation.id,
            tool_name="test_tool_for_trace",
            success=True,
            duration_ms=42,
            trace_id=trace_id,
        )
        db.add(tool_call)
        db.flush()

    db.commit()

    yield {
        "trace_id": trace_id,
        "primary_call_id": primary_call.id,
        "sibling_call_id": sibling_call.id,
        "tool_call_id": tool_call.id if tool_call else None,
    }

    # Cleanup — leave the shared test_ecosystem/agent pool untouched otherwise.
    if tool_call is not None:
        db.query(MCPToolCallLog).filter(MCPToolCallLog.id == tool_call.id).delete()
    db.query(ProviderCallAttempt).filter(
        ProviderCallAttempt.id.in_([primary_call.id, sibling_call.id])
    ).delete(synchronize_session=False)
    db.query(UnifiedCostRecord).filter(
        UnifiedCostRecord.id.in_([primary_cost.id, sibling_cost.id])
    ).delete(synchronize_session=False)
    db.query(Message).filter(Message.id == message.id).delete()
    db.query(Conversation).filter(Conversation.id == conversation.id).delete()
    db.query(Agent).filter(Agent.id == agent.id).delete()
    db.commit()


def test_trace_related_activity_finds_sibling_call_and_tool_call(database_session, trace_fixture):
    result = trace_related_activity(
        database_session,
        trace_fixture["trace_id"],
        exclude_call_id=trace_fixture["primary_call_id"],
    )

    assert result["traceId"] == trace_fixture["trace_id"]
    related_ids = [c["id"] for c in result["relatedCalls"]]
    assert trace_fixture["sibling_call_id"] in related_ids
    assert trace_fixture["primary_call_id"] not in related_ids  # excluded

    if trace_fixture["tool_call_id"] is not None:
        tool_ids = [t["id"] for t in result["toolCalls"]]
        assert trace_fixture["tool_call_id"] in tool_ids
        matched = next(t for t in result["toolCalls"] if t["id"] == trace_fixture["tool_call_id"])
        assert matched["toolName"] == "test_tool_for_trace"
        assert matched["success"] is True


def test_recent_generation_calls_resolves_trace_id_via_cost_record(database_session, trace_fixture):
    """Regression guard: traceId must resolve for a call whose ProviderCallAttempt.message_id
    is NULL (the real-world case) as long as cost_record_id -> UnifiedCostRecord.message_id
    is set — the bug this fixes was resolving traceId via the always-NULL column instead."""
    calls = recent_generation_calls(database_session, limit=200)
    matched = next(c for c in calls if c["id"] == trace_fixture["primary_call_id"])
    assert matched["traceId"] == trace_fixture["trace_id"]


def test_trace_related_activity_empty_trace_id_returns_empty_shape(database_session):
    result = trace_related_activity(database_session, "")
    assert result == {"traceId": None, "toolCalls": [], "relatedCalls": []}


def test_trace_related_activity_unknown_trace_id_returns_empty_lists(database_session):
    result = trace_related_activity(database_session, "no-such-trace-id-at-all")
    assert result["traceId"] == "no-such-trace-id-at-all"
    assert result["toolCalls"] == []
    assert result["relatedCalls"] == []
