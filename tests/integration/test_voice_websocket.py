import json
import uuid
from datetime import timezone, datetime

import pytest


@pytest.mark.integration
def test_voice_ws_requires_ecosystem_param(client, test_ecosystem):
    """
    Voice WebSocket requires ecosystem context in the query string.

    This is a WebSocket transport limitation (headers are unreliable); it is not related to models/LLMs.
    """
    # conversation_id doesn't matter here because the handler short-circuits first
    with client.websocket_connect("/api/voice/ws/123") as ws:
        msg = ws.receive_text()
        data = json.loads(msg)
        assert data.get("type") == "error"
        assert "ecosystem" in (data.get("message") or "").lower()


@pytest.mark.integration
def test_voice_ws_requires_token_when_not_public(client, test_ecosystem):
    """
    Non-public-mode voice websocket requires a token.

    NOTE: This does not exercise any external voice providers. It only validates the auth gate.
    """
    eco_id = int(test_ecosystem.id)
    with client.websocket_connect(f"/api/voice/ws/123?ecosystem={eco_id}") as ws:
        msg = ws.receive_text()
        data = json.loads(msg)
        assert data.get("type") == "error"
        assert "token" in (data.get("message") or "").lower()


@pytest.mark.integration
def test_voice_ws_public_allows_anonymous_for_public_conversation(client, database_session, test_ecosystem):
    """
    Public-mode voice websocket allows anonymous users ONLY for public conversations and
    agents that permit public chat.

    IMPORTANT: This test does not send audio or invoke real voice providers. It only asserts that
    the websocket accepts and emits the initial 'initialized' message.
    """
    from modules.models import Agent, Conversation

    eco_id = int(test_ecosystem.id)

    agent = Agent(
        slug=f"voice-ws-agent-{uuid.uuid4().hex[:8]}",
        name="Voice WS Agent",
        ecosystem_id=eco_id,
        chat_policy="open",
        access_level="public",
        listed=True,
        enabled=True,
    )
    database_session.add(agent)
    database_session.commit()
    database_session.refresh(agent)

    conv = Conversation(
        agent_id=agent.id,
        ecosystem_id=eco_id,
        title="Public voice conversation",
        status="active",
        access_level="public",
        langgraph_thread_id=str(uuid.uuid4()),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    database_session.add(conv)
    database_session.commit()
    database_session.refresh(conv)

    with client.websocket_connect(f"/api/voice/ws/{conv.id}?ecosystem={eco_id}&public=true") as ws:
        msg = ws.receive_text()
        data = json.loads(msg)
        assert data.get("type") == "initialized"
        assert data.get("conversation_id") == conv.id
        assert data.get("status") == "ready"


@pytest.mark.integration
def test_voice_ws_public_rejects_non_public_conversation(client, database_session, test_ecosystem):
    """
    Public-mode voice websocket must reject non-public conversations for anonymous users.

    NOTE: No external voice/STT/TTS providers are invoked here.
    """
    from modules.models import Agent, Conversation

    eco_id = int(test_ecosystem.id)

    agent = Agent(
        slug=f"voice-ws-agent-private-{uuid.uuid4().hex[:8]}",
        name="Voice WS Agent Private",
        ecosystem_id=eco_id,
        chat_policy="open",
        access_level="public",
        listed=True,
        enabled=True,
    )
    database_session.add(agent)
    database_session.commit()
    database_session.refresh(agent)

    conv = Conversation(
        agent_id=agent.id,
        ecosystem_id=eco_id,
        title="Private voice conversation",
        status="active",
        access_level="private",
        langgraph_thread_id=str(uuid.uuid4()),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    database_session.add(conv)
    database_session.commit()
    database_session.refresh(conv)

    with client.websocket_connect(f"/api/voice/ws/{conv.id}?ecosystem={eco_id}&public=true") as ws:
        msg = ws.receive_text()
        data = json.loads(msg)
        assert data.get("type") == "error"
        assert "public" in (data.get("message") or "").lower()


