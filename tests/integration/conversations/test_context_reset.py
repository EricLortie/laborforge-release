import uuid

import pytest


@pytest.mark.integration
@pytest.mark.asyncio
async def test_context_reset_generates_running_summary_and_visible_message(
    monkeypatch, database_session, test_ecosystem
):
    """
    Verify the context reset summarization path:
    - emits summarization_started/completed events
    - upserts a running Summary under subject_type="conversation_context"
    - inserts a visible system Message with context_reset_summary metadata

    NOTE: This test does NOT call external LLM providers. We monkeypatch the LLM client factory.
    Uses the existing Bot agent from admin ecosystem to avoid creating test artifacts.
    """
    from langchain_core.messages import HumanMessage, AIMessage, SystemMessage

    from modules.models import Agent, Conversation, Message, Summary
    from modules.conversations.context_reset import (
        ContextResetConfig,
        CONTEXT_RESET_SUMMARY_SUBJECT_TYPE,
        perform_context_reset_if_needed,
    )

    # Try to use existing Bot agent, or create a minimal test agent if not available
    # (schema isolation in tests may prevent access to seeded agents)
    agent = database_session.query(Agent).filter(Agent.slug == "bot").first()

    test_agent_created = False
    if not agent:
        # Create a minimal test agent - use openai provider which is stubbed in TEST_MODE
        agent = Agent(
            slug=f"test-context-reset-{uuid.uuid4().hex[:8]}",
            name="Test Context Reset Agent",
            ecosystem_id=test_ecosystem.id,
            enabled=True,
            provider="openai",  # Stubbed in TEST_MODE
            model="gpt-4o",
        )
        database_session.add(agent)
        database_session.commit()
        database_session.refresh(agent)
        test_agent_created = True

    eco_id = int(agent.ecosystem_id)

    conv = Conversation(
        agent_id=int(agent.id),
        ecosystem_id=eco_id,
        langgraph_thread_id=f"test_thread_{uuid.uuid4().hex}",
        conversation_type="user-agent",
    )
    database_session.add(conv)
    database_session.commit()
    database_session.refresh(conv)

    class _FakeLLM:
        def chat(self, messages):
            # Return JSON payload as requested by the context reset prompt.
            return (
                '{'
                '"title":"Running summary",'
                '"summary":"This is a compact running summary of the conversation so far.",'
                '"key_points":["Point one","Point two","Point three"]'
                '}'
            )

    # Patch provider client creation to avoid network calls.
    monkeypatch.setattr("modules.providers.factory.get_llm_client", lambda *args, **kwargs: _FakeLLM())

    # Patch PromptBudgetManager/TokenCounter so we deterministically trigger a reset without huge inputs.
    class _FakePBM:
        def __init__(self, provider, model, total_budget=None, context_window=None, ecosystem_id=None, custom_config=None):
            self.context_window = 200
            self.total_budget = 100

            class _Cfg:
                total = 100

            self.config = _Cfg()

    class _FakeTC:
        def __init__(self, provider, model):
            pass

        def count_tokens(self, text):
            # Simple length-based proxy; good enough for deterministic trigger.
            return len(text or "")

    monkeypatch.setattr("modules.conversations.context_reset.PromptBudgetManager", _FakePBM)
    monkeypatch.setattr("modules.conversations.context_reset.TokenCounter", _FakeTC)

    history = []
    for i in range(10):
        history.append(HumanMessage(content=f"User says {i}"))
        history.append(AIMessage(content=f"Assistant replies {i}"))

    cfg = ContextResetConfig(enabled=True, threshold_pct=0.85, tail_turns=2, max_transcript_chars=10000)
    new_history, events = await perform_context_reset_if_needed(
        db=database_session,
        conversation=conv,
        agent=agent,
        history=history,
        incoming_user_message="New user message that triggers reset",
        cfg=cfg,
    )

    event_types = [e.get("type") for e in events]
    assert "summarization_started" in event_types
    assert "summarization_completed" in event_types

    # Summary row exists under the dedicated subject_type (does not collide with analysis summaries).
    s = (
        database_session.query(Summary)
        .filter(
            Summary.subject_type == CONTEXT_RESET_SUMMARY_SUBJECT_TYPE,
            Summary.subject_id == int(conv.id),
            Summary.ecosystem_id == eco_id,
        )
        .first()
    )
    assert s is not None
    assert s.category == "context_reset"
    assert "context_reset" in (s.tags or [])

    # Visible system message exists
    msg = (
        database_session.query(Message)
        .filter(Message.conversation_id == int(conv.id), Message.role == "system")
        .order_by(Message.created_at.desc())
        .first()
    )
    assert msg is not None
    assert isinstance(msg.message_metadata, dict)
    assert msg.message_metadata.get("context_reset_summary") is True

    # Returned history begins with a SystemMessage summary and includes only tail
    assert len(new_history) >= 1
    assert isinstance(new_history[0], SystemMessage)

    # Cleanup: remove test conversation and related data
    # This prevents accumulation of test artifacts in the database
    try:
        database_session.query(Message).filter(Message.conversation_id == conv.id).delete()
        database_session.query(Summary).filter(
            Summary.subject_id == conv.id,
            Summary.subject_type == CONTEXT_RESET_SUMMARY_SUBJECT_TYPE
        ).delete()
        database_session.delete(conv)
        # If we created a test agent, clean it up too
        if test_agent_created:
            database_session.delete(agent)
        database_session.commit()
    except Exception:
        database_session.rollback()  # Best effort cleanup
