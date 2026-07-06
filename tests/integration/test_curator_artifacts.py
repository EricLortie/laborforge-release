import uuid
import asyncio

import pytest


@pytest.mark.integration
def test_enqueue_curator_artifacts_respects_ecosystem_then_agent_gate():
    """
    Deterministic:
    - Does not invoke external LLM providers (only enqueue logic)
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, Conversation, Message
    from modules.curator.enqueue import enqueue_curator_artifacts

    db = SessionLocal()
    try:
        eco = Ecosystem(name=f"Curator Gate Eco {uuid.uuid4().hex[:8]}", slug=f"cur-gate-{uuid.uuid4().hex[:8]}", is_active=False, settings={})
        db.add(eco)
        db.commit()
        db.refresh(eco)

        agent = Agent(
            name="Gate Agent",
            slug=f"gate-agent-{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            enabled=False,
            is_platform_agent=False,
            provider=None,
            model=None,
            tools=[],
            capabilities=[],
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)

        conv = Conversation(
            ecosystem_id=eco.id,
            agent_id=agent.id,
            langgraph_thread_id=str(uuid.uuid4()),
            status="active",
            visibility="private",
            conversation_type="user-agent",
            execution_paused=False,
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

        msg = Message(
            conversation_id=conv.id,
            sender="agent",
            role="assistant",
            content_type="text",
            content="Hello",
        )
        db.add(msg)
        db.commit()
        db.refresh(msg)

        # Ecosystem is inactive, so enqueue must be skipped (ecosystem gate first).
        task_id = enqueue_curator_artifacts(db, ecosystem_id=int(eco.id), conversation_id=int(conv.id), source_message_id=int(msg.id))
        assert task_id is None
    finally:
        db.close()


@pytest.mark.integration
def test_curator_task_persists_hidden_context_message(monkeypatch):
    """
    Deterministic:
    - Stubs ContextualArtifactsService so NO external LLM providers are called.
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, Conversation, Message, Task
    from modules.curator.task_runner import run_curator_artifacts_task

    db = SessionLocal()
    try:
        eco = Ecosystem(name=f"Curator Eco {uuid.uuid4().hex[:8]}", slug=f"cur-eco-{uuid.uuid4().hex[:8]}", is_active=True, settings={})
        db.add(eco)
        db.commit()
        db.refresh(eco)

        # Target conversation agent (must be enabled)
        agent = Agent(
            name="Curator Target Agent",
            slug=f"cur-target-{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            enabled=True,
            is_platform_agent=False,
            provider=None,
            model=None,
            tools=[],
            capabilities=[],
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)

        # Curator agent (for attribution)
        curator = Agent(
            name="Curator",
            slug="curator",
            ecosystem_id=eco.id,
            enabled=True,
            is_platform_agent=False,
            provider=None,
            model=None,
            tools=[],
            capabilities=[],
        )
        db.add(curator)
        db.commit()
        db.refresh(curator)

        conv = Conversation(
            ecosystem_id=eco.id,
            agent_id=agent.id,
            langgraph_thread_id=str(uuid.uuid4()),
            status="active",
            visibility="private",
            conversation_type="user-agent",
            execution_paused=False,
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

        source_msg = Message(
            conversation_id=conv.id,
            sender="agent",
            role="assistant",
            content_type="text",
            content="We updated the agent configuration and created a new workflow.",
            source_agent_id=agent.id,
            sender_id=agent.id,
            sender_type="agent",
        )
        db.add(source_msg)
        db.commit()
        db.refresh(source_msg)

        async def _fake_get_contextual_artifacts(self, **kwargs):
            return {
                "keywords": ["workflow", "agent"],
                "artifacts": [
                    {
                        "artifact_id": "def-workflow-1",
                        "display_type": "definition",
                        "title": "Workflow",
                        "content": "A structured automation graph or sequence of steps.",
                        "source": "Internal",
                        "source_url": "https://example.local/workflow",
                        "relevance_score": 0.9,
                        "metadata": {},
                    },
                    {
                        "artifact_id": "ref-agent-1",
                        "display_type": "reference",
                        "title": "Agent config reference",
                        "content": "See the agent configuration documentation.",
                        "source": "Docs",
                        "source_url": "https://example.local/agent-config",
                        "relevance_score": 0.8,
                        "metadata": {"author": "LaborForge"},
                    },
                ],
            }

        monkeypatch.setattr(
            "modules.services.contextual_artifacts_service.ContextualArtifactsService.get_contextual_artifacts",
            _fake_get_contextual_artifacts,
        )

        task = Task(
            task_id=f"curator_artifacts_test_{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            created_by="system",
            provider="internal",
            action_type="curator_artifacts",
            description="Test curator artifacts",
            task_type="curator_artifacts",
            task_category="workflow",
            function_name="curator_generate_artifacts",
            target_agent_id=curator.id,
            status="scheduled",
            scheduled_for=None,
            input_data={
                "ecosystem_id": int(eco.id),
                "conversation_id": int(conv.id),
                "source_message_id": int(source_msg.id),
                "conversation_agent_id": int(agent.id),
            },
            source_conversation_id=conv.id,
        )
        db.add(task)
        db.commit()
        db.refresh(task)

        result = asyncio.run(run_curator_artifacts_task(db, task=task))
        assert result.get("success") is True
        assert result.get("created") == 2

        # Regression: curator artifacts should not create standalone "Curator Analysis - ..." conversations.
        curator_convos = (
            db.query(Conversation)
            .filter(Conversation.ecosystem_id == eco.id, Conversation.title.like("Curator Analysis - %"))
            .all()
        )
        assert curator_convos == []

        # Verify message persisted
        curator_msg = (
            db.query(Message)
            .filter(Message.conversation_id == conv.id)
            .order_by(Message.created_at.desc())
            .first()
        )
        assert curator_msg is not None
        assert (curator_msg.message_metadata or {}).get("curator_context") is True
        assert (curator_msg.display_hints or {}).get("hide_in_transcript") is True
        assert isinstance(curator_msg.artifacts, list)
        assert len(curator_msg.artifacts) == 2
        assert curator_msg.artifacts[0].get("display_type") == "definition"
    finally:
        db.close()


