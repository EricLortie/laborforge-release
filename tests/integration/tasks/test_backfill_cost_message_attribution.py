"""Integration test for the cost/attempt message_id backfill safety-net sweep.

See modules/tasks/dashboard_tasks.py:backfill_cost_message_attribution for the
full story: LiteLLM dispatches the cost callback via a background logging
worker that isn't awaited before the turn's response returns, so
graph_executor.py's immediate post-save backfill can lose the race under
load. This sweep is the periodic catch-up — this test proves it actually
links a row the immediate fast path missed.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from modules.tasks.dashboard_tasks import backfill_cost_message_attribution


@pytest.fixture
def unlinked_row_fixture(database_session, test_ecosystem):
    """One UnifiedCostRecord + ProviderCallAttempt pair left unlinked (as if
    the immediate fast-path backfill lost the race), plus the assistant
    Message the sweep should find and link them to."""
    from modules.models import Agent, Conversation, Message, ProviderCallAttempt, UnifiedCostRecord

    db = database_session

    agent = Agent(
        name="Backfill Sweep Test Agent",
        slug=f"backfill-sweep-agent-{uuid.uuid4().hex[:8]}",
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

    now = datetime.now(timezone.utc)

    # The assistant message a real turn would have saved right after the LLM call.
    message = Message(
        conversation_id=conversation.id,
        role="assistant",
        content="reply produced by the racing turn",
        created_at=now,
    )
    db.add(message)
    db.flush()

    # The cost record + attempt: written by the deferred LiteLLM logging worker
    # a few seconds AFTER the message was saved — the exact race this sweep
    # exists for. message_id/cost_record_id left unlinked, as if the immediate
    # fast-path check ran (and found nothing) before this write landed.
    cost_record = UnifiedCostRecord(
        provider="test-provider", model_name="test-model", modality="llm",
        ecosystem_id=test_ecosystem.id, conversation_id=conversation.id,
        created_at=now + timedelta(seconds=4),
    )
    db.add(cost_record)
    db.flush()

    attempt = ProviderCallAttempt(
        provider="test-provider", model_name="test-model", modality="llm",
        ecosystem_id=test_ecosystem.id, agent_id=agent.id,
        conversation_id=conversation.id, cost_record_id=cost_record.id,
        status="succeeded",
    )
    db.add(attempt)
    db.commit()

    yield {"cost_record_id": cost_record.id, "attempt_id": attempt.id, "message_id": message.id}

    db.query(ProviderCallAttempt).filter(ProviderCallAttempt.id == attempt.id).delete()
    db.query(UnifiedCostRecord).filter(UnifiedCostRecord.id == cost_record.id).delete()
    db.query(Message).filter(Message.id == message.id).delete()
    db.query(Conversation).filter(Conversation.id == conversation.id).delete()
    db.query(Agent).filter(Agent.id == agent.id).delete()
    db.commit()


def test_sweep_links_a_row_the_fast_path_missed(database_session, unlinked_row_fixture):
    from modules.models import ProviderCallAttempt, UnifiedCostRecord

    result = backfill_cost_message_attribution(lookback_hours=1, limit=100)

    assert result["linked_cost_records"] >= 1
    assert result["linked_attempts"] >= 1

    cost_record = (
        database_session.query(UnifiedCostRecord)
        .filter(UnifiedCostRecord.id == unlinked_row_fixture["cost_record_id"])
        .first()
    )
    attempt = (
        database_session.query(ProviderCallAttempt)
        .filter(ProviderCallAttempt.id == unlinked_row_fixture["attempt_id"])
        .first()
    )
    assert cost_record.message_id == unlinked_row_fixture["message_id"]
    assert attempt.message_id == unlinked_row_fixture["message_id"]


def test_sweep_ignores_rows_outside_the_lookback_window(database_session, test_ecosystem):
    """A row older than lookback_hours must not be linked — guards against
    grabbing a long-abandoned unattributed row into an unrelated later turn."""
    from modules.models import Agent, Conversation, Message, ProviderCallAttempt, UnifiedCostRecord

    db = database_session
    agent = Agent(
        name="Old Row Test Agent",
        slug=f"old-row-agent-{uuid.uuid4().hex[:8]}",
        ecosystem_id=test_ecosystem.id,
        enabled=True,
    )
    db.add(agent)
    db.flush()
    conversation = Conversation(
        ecosystem_id=test_ecosystem.id, agent_id=agent.id, session_type="chat", status="active",
    )
    db.add(conversation)
    db.flush()

    old_time = datetime.now(timezone.utc) - timedelta(hours=48)
    message = Message(
        conversation_id=conversation.id, role="assistant", content="old reply", created_at=old_time,
    )
    db.add(message)
    db.flush()
    cost_record = UnifiedCostRecord(
        provider="test-provider", model_name="test-model", modality="llm",
        ecosystem_id=test_ecosystem.id, conversation_id=conversation.id,
        created_at=old_time + timedelta(seconds=4),
    )
    db.add(cost_record)
    db.commit()

    try:
        backfill_cost_message_attribution(lookback_hours=1, limit=100)
        db.refresh(cost_record)
        assert cost_record.message_id is None
    finally:
        db.query(UnifiedCostRecord).filter(UnifiedCostRecord.id == cost_record.id).delete()
        db.query(Message).filter(Message.id == message.id).delete()
        db.query(Conversation).filter(Conversation.id == conversation.id).delete()
        db.query(Agent).filter(Agent.id == agent.id).delete()
        db.commit()
