import uuid

import pytest


def _unique_suffix() -> str:
    """Short uuid hex suffix to make per-test ecosystem/agent names unique
    across re-runs. The test database isn't fully reset between runs, so
    a name like "Routing Eco" trips ``UniqueViolation`` on the second
    invocation without this."""
    return uuid.uuid4().hex[:8]


def _make_internal_jwt(ecosystem_id: int) -> str:
    from modules.api.internal_auth import generate_internal_jwt

    return generate_internal_jwt(
        issuer="laborforge-test",
        subject="test-suite",
        ecosystem_id=ecosystem_id,
        scopes=["admin:read", "scheduler:trigger"],
        expiry_minutes=5,
    )


@pytest.mark.integration
@pytest.mark.skip(reason="Integration test requiring full infrastructure (checkpointer, LLM). Skipped in unit test runs.")
def test_internal_workflow_start_agent_conversation_creates_canonical_agent_agent_conversation(client):
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, Conversation, ConversationParticipant, Message

    db = SessionLocal()
    try:
        ecosystem = Ecosystem(name="Test Ecosystem", slug="test-eco-agent-agent", description="test", is_active=True)
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)

        a1 = Agent(slug="agent-one", name="Agent One", ecosystem_id=ecosystem.id, enabled=True)
        a2 = Agent(slug="agent-two", name="Agent Two", ecosystem_id=ecosystem.id, enabled=True)
        db.add_all([a1, a2])
        db.commit()
        db.refresh(a1)
        db.refresh(a2)

        token = _make_internal_jwt(ecosystem.id)

        r = client.post(
            "/api/internal/workflow/start-agent-conversation",
            headers={
                "Authorization": f"Bearer {token}",
                "X-Ecosystem-ID": str(ecosystem.id),
            },
            json={
                "target_agent_id": a2.id,
                "initial_message": "Hello from agent one",
                "requesting_agent_id": a1.id,
            },
        )
        assert r.status_code == 200, r.text
        payload = r.json()
        conv_id = payload.get("conversation_id")
        assert conv_id, payload

        conv = db.query(Conversation).filter(Conversation.id == conv_id).first()
        assert conv is not None
        assert conv.conversation_type == "agent-agent"
        assert conv.langgraph_thread_id
        assert isinstance(conv.participants, list)
        assert {p["id"] for p in conv.participants} == {a1.id, a2.id}

        rows = db.query(ConversationParticipant).filter(ConversationParticipant.conversation_id == conv_id).all()
        assert len(rows) == 2

        msgs = db.query(Message).filter(Message.conversation_id == conv_id).order_by(Message.created_at.asc()).all()
        assert len(msgs) == 1
        assert msgs[0].role == "user"
        assert msgs[0].sender_type == "agent"
        assert msgs[0].sender_id == a1.id
        assert msgs[0].conversation_type == "agent-agent"
    finally:
        db.close()


@pytest.mark.unit
def test_orchestrator_node_routing_parses_agent_slug(client):
    # This is a pure parsing test: given an orchestrator response like "AGENT: <slug>",
    # the node should select the participant agent ID by looking up agent.slug.
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent
    from modules.workflows.nodes.multi_agent import OrchestratorNode

    db = SessionLocal()
    try:
        suffix = _unique_suffix()
        ecosystem = Ecosystem(
            name=f"Routing Eco {suffix}",
            slug=f"routing-eco-{suffix}",
            description="test",
            is_active=True,
        )
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)

        a1 = Agent(slug=f"alpha-{suffix}", name="Alpha", ecosystem_id=ecosystem.id, enabled=True)
        a2 = Agent(slug=f"beta-{suffix}", name="Beta", ecosystem_id=ecosystem.id, enabled=True)
        db.add_all([a1, a2])
        db.commit()
        db.refresh(a1)
        db.refresh(a2)

        node = OrchestratorNode(node_id="orch", config={"conversation_type": "supervised_group"})
        participants = [
            {"id": a1.id, "type": "agent", "role": "participant"},
            {"id": a2.id, "type": "agent", "role": "participant"},
        ]

        decision = node._parse_routing_decision(
            f"AGENT: alpha-{suffix}\nREASONING: pick alpha", participants, db
        )
        assert decision["action"] == "ROUTE"
        assert decision["agent_id"] == a1.id
    finally:
        db.close()


@pytest.mark.unit
def test_agent_outreach_executor_creates_langgraph_thread_and_participant_rows(client):
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, ConversationParticipant
    from modules.tasks.agent_outreach_executor import find_or_create_agent_conversation

    db = SessionLocal()
    try:
        suffix = _unique_suffix()
        ecosystem = Ecosystem(
            name=f"Outreach Eco {suffix}",
            slug=f"outreach-eco-{suffix}",
            description="test",
            is_active=True,
        )
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)

        a1 = Agent(slug=f"outreach-admin-{suffix}", name="Outreach Admin", ecosystem_id=ecosystem.id, enabled=True)
        a2 = Agent(slug=f"outreach-target-{suffix}", name="Outreach Target", ecosystem_id=ecosystem.id, enabled=True)
        db.add_all([a1, a2])
        db.commit()
        db.refresh(a1)
        db.refresh(a2)

        conv = find_or_create_agent_conversation(
            db=db,
            agent1_id=a1.id,
            agent2_id=a2.id,
            ecosystem_id=ecosystem.id,
            target_agent_name=a2.name,
        )

        assert conv.conversation_type == "agent-agent"
        assert conv.langgraph_thread_id
        assert conv.participants and len(conv.participants) == 2

        rows = db.query(ConversationParticipant).filter(ConversationParticipant.conversation_id == conv.id).all()
        assert len(rows) == 2
    finally:
        db.close()


@pytest.mark.integration
@pytest.mark.conversations
@pytest.mark.skip(reason="Integration test requiring full infrastructure (checkpointer, LLM). Skipped in unit test runs.")
def test_mention_auto_reply_creates_agent_message_without_creating_user_message(client):
    """
    When a user message contains @mentions, the mentioned agent should auto-reply
    into the SAME conversation. The synthetic prompt used to drive the reply
    must NOT create an extra user message row.
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, User, Agent, Conversation, Message

    db = SessionLocal()
    try:
        eco = Ecosystem(name="Mention Eco", slug="mention-eco", description="test", is_active=True)
        db.add(eco)
        db.commit()
        db.refresh(eco)

        user = User(email="mention@test.com", username="mention_user", is_active=True, is_superuser=True)
        db.add(user)
        db.commit()
        db.refresh(user)

        primary = Agent(slug="primary-agent", name="Primary", ecosystem_id=eco.id, enabled=True)
        tagged = Agent(slug="tagged-agent", name="Tagged", ecosystem_id=eco.id, enabled=True)
        db.add_all([primary, tagged])
        db.commit()
        db.refresh(primary)
        db.refresh(tagged)

        conv = Conversation(
            ecosystem_id=eco.id,
            agent_id=primary.id,
            title="Mention test",
            conversation_type="user-agent",
            langgraph_thread_id="thread-mention-test",
            created_by_user_id=user.id,
            status="active",
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

        # Create a persisted user message that mentions the tagged agent.
        user_msg = Message(
            conversation_id=conv.id,
            role="user",
            content=f"Hi @{tagged.slug} please help",
            sender="user",
            sender_type="user",
            sender_id=user.id,
            mentioned_agents=[{"agent_id": tagged.id, "agent_slug": tagged.slug, "agent_name": tagged.name}],
        )
        db.add(user_msg)
        db.commit()
        db.refresh(user_msg)

        # Add participants (what the API normally does via ConversationUpgradeService)
        conv.participants = [
            {"id": primary.id, "type": "agent", "role": "primary"},
            {"id": user.id, "type": "user", "role": "participant"},
            {"id": tagged.id, "type": "agent", "role": "tagged"},
        ]
        db.commit()

        # Trigger mention notification + auto-reply (runs inline in TEST_MODE)
        from modules.services.agent_mention_notification import AgentMentionNotificationService
        import asyncio

        asyncio.run(
            AgentMentionNotificationService.notify_mentioned_agents(
                mentions=[{"agent_id": tagged.id, "agent_slug": tagged.slug}],
                conversation=conv,
                message=user_msg,
                db=db,
            )
        )

        # Verify: a new assistant message from the TAGGED agent exists
        assistant_msgs = (
            db.query(Message)
            .filter(Message.conversation_id == conv.id, Message.role == "assistant", Message.sender_type == "agent")
            .order_by(Message.created_at.asc())
            .all()
        )
        assert any(m.sender_id == tagged.id for m in assistant_msgs), "Expected auto-reply from mentioned agent"

        # Verify: no NEW user message was created by the synthetic prompt
        user_msgs = db.query(Message).filter(Message.conversation_id == conv.id, Message.role == "user").all()
        assert len(user_msgs) == 1, "Expected no additional user message rows for mention auto-reply"
    finally:
        db.close()


