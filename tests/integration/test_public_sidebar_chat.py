import uuid

import pytest


@pytest.mark.integration
def test_public_chat_initiation_creates_conversation_for_guest(client, database_session, test_ecosystem):
    """
    Public sidebar chat uses the public chat initiation endpoint:
    POST /api/public/agents/{agent_id}/chat

    Uses the authenticated integration client (same as typical in-app sidebar after login).

    NOTE: This test does NOT execute agent turns and does NOT use external LLM/voice providers.
    """
    from modules.models import Agent, Conversation

    eco_id = int(test_ecosystem.id)
    agent = Agent(
        slug=f"public-chat-agent-{uuid.uuid4().hex[:8]}",
        name="Public Chat Agent",
        ecosystem_id=eco_id,
        chat_policy="open",
        access_level="public",
        listed=True,
        enabled=True,
    )
    database_session.add(agent)
    database_session.commit()
    database_session.refresh(agent)

    resp = client.post(
        f"/api/public/agents/{agent.id}/chat",
        json={
            "source": "discover_page",
            "source_component": "test_public_sidebar_chat",
            "source_description": "integration test",
            "origin": "user_initiated",
            "extra": {"ui_surface": "sidebar"},
        },
    )
    assert resp.status_code in (200, 201), resp.text
    data = resp.json()
    assert isinstance(data.get("conversation_id"), int)
    assert data.get("agent_id") == agent.id
    assert data.get("ecosystem_id") == eco_id
    assert isinstance(data.get("websocket_url"), str)
    assert f"/api/voice/ws/{data['conversation_id']}?ecosystem={eco_id}" in data["websocket_url"]

    conv = database_session.query(Conversation).filter(Conversation.id == int(data["conversation_id"])).first()
    assert conv is not None
    assert conv.agent_id == agent.id
    audit = (conv.conversation_metadata or {}).get("audit", {})
    assert audit.get("enabled") is True
    assert audit.get("status") == "active"
    assert audit.get("trigger_source") == "public_entrypoint"
    assert "auditor" in (audit.get("resource_refs") or {})
    assert "guard" in (audit.get("resource_refs") or {})


@pytest.mark.integration
def test_public_chat_initiation_respects_authenticated_only_policy_for_guest(anonymous_client, database_session, test_ecosystem):
    """
    If an agent requires authentication for chat, guests must be rejected.

    NOTE: This test does NOT execute any agent work or tool calls.
    """
    from modules.models import Agent

    eco_id = int(test_ecosystem.id)
    agent = Agent(
        slug=f"public-chat-auth-agent-{uuid.uuid4().hex[:8]}",
        name="Public Chat Auth Agent",
        ecosystem_id=eco_id,
        chat_policy="authenticated",
        access_level="public",
        listed=True,
        enabled=True,
    )
    database_session.add(agent)
    database_session.commit()
    database_session.refresh(agent)

    resp = anonymous_client.post(
        f"/api/public/agents/{agent.id}/chat",
        json={"source": "discover_page", "source_component": "test_public_sidebar_chat"},
    )
    assert resp.status_code == 403, resp.text


@pytest.mark.integration
def test_public_stream_tier0_block_updates_conversation_audit_state(
    client,
    database_session,
    test_ecosystem,
    monkeypatch,
):
    """Tier0 blocked input should still persist audit escalation metadata."""
    from modules.models import Agent, Conversation
    from modules.security.chat_gate import ChatSecurityBlockedError

    eco_id = int(test_ecosystem.id)
    agent = Agent(
        slug=f"public-chat-blocked-agent-{uuid.uuid4().hex[:8]}",
        name="Public Chat Blocked Agent",
        ecosystem_id=eco_id,
        chat_policy="open",
        access_level="public",
        listed=True,
        enabled=True,
    )
    database_session.add(agent)
    database_session.commit()
    database_session.refresh(agent)

    start_resp = client.post(
        f"/api/public/agents/{agent.id}/chat",
        json={
            "source": "discover_page",
            "source_component": "test_public_sidebar_chat",
            "source_description": "integration test blocked flow",
            "origin": "user_initiated",
        },
    )
    assert start_resp.status_code in (200, 201), start_resp.text
    conversation_id = int(start_resp.json()["conversation_id"])

    def _blocked_gate(**kwargs):
        raise ChatSecurityBlockedError("blocked for test")

    monkeypatch.setattr("modules.api.public.chat.run_tier0_gate", _blocked_gate)

    blocked_resp = client.post(
        f"/api/public/conversations/{conversation_id}/messages/stream",
        json={"content": "blocked payload", "content_type": "text", "role": "user"},
    )
    assert blocked_resp.status_code == 400, blocked_resp.text

    conv = database_session.query(Conversation).filter(Conversation.id == conversation_id).first()
    assert conv is not None
    audit = (conv.conversation_metadata or {}).get("audit", {})
    assert audit.get("enabled") is True
    assert int(audit.get("flag_count_total") or 0) >= 1
    assert audit.get("status") in {"monitoring", "restricted"}


@pytest.mark.integration
def test_public_stream_forwards_audit_status_sse_event(
    client,
    database_session,
    test_ecosystem,
    monkeypatch,
):
    """Public stream should forward audit_status chunks from executor."""
    from modules.models import Agent

    eco_id = int(test_ecosystem.id)
    agent = Agent(
        slug=f"public-chat-audit-sse-agent-{uuid.uuid4().hex[:8]}",
        name="Public Chat Audit SSE Agent",
        ecosystem_id=eco_id,
        chat_policy="open",
        access_level="public",
        listed=True,
        enabled=True,
    )
    database_session.add(agent)
    database_session.commit()
    database_session.refresh(agent)

    start_resp = client.post(
        f"/api/public/agents/{agent.id}/chat",
        json={
            "source": "discover_page",
            "source_component": "test_public_sidebar_chat",
            "source_description": "integration test audit stream",
            "origin": "user_initiated",
        },
    )
    assert start_resp.status_code in (200, 201), start_resp.text
    conversation_id = int(start_resp.json()["conversation_id"])

    monkeypatch.setattr("modules.api.public.chat.run_tier0_gate", lambda **kwargs: None)

    async def _fake_execute_turn(self, **kwargs):
        conv = kwargs["conversation"]
        yield {
            "type": "audit_status",
            "conversation_id": conv.id,
            "audit": {
                "enabled": True,
                "status": "monitoring",
                "resource_refs": {
                    "auditor": {
                        "type": "agent",
                        "id": "auditor",
                        "slug": "auditor",
                        "displayName": "Auditor",
                        "urlPath": "/discover/agent/auditor",
                    }
                },
            },
            "changed": True,
        }
        yield {
            "type": "streaming_complete",
            "message_id": 999,
            "success": True,
            "conversation_id": conv.id,
        }

    monkeypatch.setattr(
        "modules.conversations.graph_executor.ConversationGraphExecutor.execute_turn",
        _fake_execute_turn,
    )

    stream_resp = client.post(
        f"/api/public/conversations/{conversation_id}/messages/stream",
        json={"content": "hello", "content_type": "text", "role": "user"},
    )
    assert stream_resp.status_code == 200, stream_resp.text
    assert stream_resp.headers.get("content-type", "").startswith("text/event-stream")
    assert '"type": "audit_status"' in stream_resp.text
    assert '"status": "monitoring"' in stream_resp.text


