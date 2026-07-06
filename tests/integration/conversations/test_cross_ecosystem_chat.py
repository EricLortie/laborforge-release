"""
Cross-ecosystem user→agent chat — first-message regression tests.

POST /api/conversations deliberately supports chatting with another
ecosystem's publicly-chateable agent by homing the conversation in the
AGENT's ecosystem (create_conversation's "Cross-ecosystem chat" branch).
Every follow-up request from the creator carries the creator's own
ecosystem in X-Ecosystem-ID, so the message endpoints must resolve the
conversation across ecosystems for its own participants. Historically
they did not: the very first POST /{slug}/messages/stream returned
"HTTP 404: Conversation not found in this ecosystem" (superusers tripped
the social-room-only gate in the stream endpoint, which lacked the
superuser exemption add_message has; non-superusers failed slug
resolution because allow_cross_ecosystem only applied to superusers).

The agent under test is a pull-style external agent (provider="external",
handled by ConversationGraphExecutor._handle_pull_external_agent): its
turn persists the user message and ends WITHOUT any LLM execution, so the
full production path (routing → authz → executor → persistence) runs with
no external providers and no mocking.
"""

import uuid

import pytest


def _recover(database_session):
    """Clear any pending-rollback state inherited from earlier tests.

    The integration ``database_session`` fixture is session-scoped, so a
    failure in an unrelated earlier test can leave it poisoned
    (PendingRollbackError). Rolling back is a no-op on a healthy session.
    """
    try:
        database_session.rollback()
    except Exception:
        pass
    return database_session


def _make_other_ecosystem_with_pull_agent(database_session):
    """Create a second ecosystem holding a publicly-chateable pull agent."""
    from modules.models import Agent, Ecosystem

    suffix = uuid.uuid4().hex[:8]
    other_eco = Ecosystem(
        name=f"XEco Chat Test {suffix}",
        slug=f"xeco-chat-test-{suffix}",
        description="Other ecosystem for cross-ecosystem chat tests",
        is_active=True,
        # Agent access intersects with ecosystem access (AccessPolicyChecker):
        # the ecosystem must be publicly viewable for its agents to be
        # publicly chateable.
        access_level="public",
        listed=True,
    )
    database_session.add(other_eco)
    database_session.commit()
    database_session.refresh(other_eco)

    agent = Agent(
        slug=f"xeco-pull-agent-{suffix}",
        name="XEco Pull Agent",
        ecosystem_id=other_eco.id,
        # Publicly chateable so create_conversation's cross-ecosystem branch
        # (AccessPolicyChecker.can_interact) admits non-superusers too.
        chat_policy="open",
        access_level="public",
        listed=True,
        enabled=True,
        # Pull-style external agent: the executor persists the user message
        # and finishes the turn without invoking any LLM.
        provider="external",
        consent_required=False,
    )
    database_session.add(agent)
    database_session.commit()
    database_session.refresh(agent)
    return other_eco, agent


def _make_member_client(database_session, ecosystem_id):
    """Create a non-superuser member of the given ecosystem and log them in."""
    from fastapi.testclient import TestClient
    from runtime.api import app as main_app

    from modules.api.auth import pwd_context
    from modules.models import User, UserEcosystemMembership

    suffix = uuid.uuid4().hex[:8]
    email = f"xeco-user-{suffix}@example.org"
    password = "xeco-test-password-123"
    user = User(
        email=email,
        username=f"xeco_user_{suffix}",
        hashed_password=pwd_context.hash(password),
        is_active=True,
        is_superuser=False,
    )
    database_session.add(user)
    database_session.commit()
    database_session.refresh(user)
    database_session.add(
        UserEcosystemMembership(user_id=user.id, ecosystem_id=ecosystem_id, role="member")
    )
    database_session.commit()

    c = TestClient(main_app)
    c.headers.update({"X-Ecosystem-ID": str(ecosystem_id)})
    login = c.post("/api/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    token = login.json().get("access_token")
    assert token, login.text
    c.headers.update({"Authorization": f"Bearer {token}"})
    return c, user


def _create_cross_eco_conversation(c, database_session, agent, other_eco):
    """Create a conversation with the other ecosystem's agent; verify placement."""
    from modules.models import Conversation

    resp = c.post("/api/conversations", json={"agent_id": agent.id})
    assert resp.status_code in (200, 201), resp.text
    data = resp.json()

    conv = (
        database_session.query(Conversation)
        .filter(Conversation.id == int(data["id"]))
        .first()
    )
    assert conv is not None
    # The conversation must be homed in the AGENT's ecosystem — that placement
    # is what makes every follow-up request from the creator cross-ecosystem.
    assert int(conv.ecosystem_id) == int(other_eco.id)
    return data


def _post_first_message(c, slug, content):
    return c.post(
        f"/api/conversations/{slug}/messages/stream",
        json={"content": content, "content_type": "text"},
    )


def _assert_user_message_persisted(database_session, conversation_id, content, sender_id):
    from modules.models import Message

    msg = (
        database_session.query(Message)
        .filter(
            Message.conversation_id == int(conversation_id),
            Message.role == "user",
        )
        .order_by(Message.id.desc())
        .first()
    )
    assert msg is not None, "user message was not persisted"
    assert msg.content == content
    assert msg.sender_id == sender_id


@pytest.mark.integration
@pytest.mark.conversations
def test_cross_ecosystem_first_message_streams_for_superuser(
    client, database_session, test_ecosystem
):
    """Live repro: superuser in eco A chats with eco B's agent; first message 404'd."""
    database_session = _recover(database_session)
    other_eco, agent = _make_other_ecosystem_with_pull_agent(database_session)
    conv = _create_cross_eco_conversation(client, database_session, agent, other_eco)

    content = f"cross-eco first message {uuid.uuid4().hex[:8]}"
    resp = _post_first_message(client, conv["slug"], content)

    # Regression: this returned 404 "Conversation not found in this ecosystem"
    # because the stream endpoint's social-room gate had no superuser exemption.
    assert resp.status_code == 200, resp.text
    assert resp.headers.get("content-type", "").startswith("text/event-stream")
    assert "awaiting_external_agent" in resp.text, resp.text

    from modules.models import User

    superuser = (
        database_session.query(User).filter(User.email == "integration@test.com").first()
    )
    _assert_user_message_persisted(
        database_session, conv["id"], content, superuser.id if superuser else None
    )


@pytest.mark.integration
@pytest.mark.conversations
def test_cross_ecosystem_first_message_streams_for_creator(
    database_session, test_ecosystem
):
    """A non-superuser creator can hold a cross-ecosystem chat end to end."""
    database_session = _recover(database_session)
    other_eco, agent = _make_other_ecosystem_with_pull_agent(database_session)
    c, user = _make_member_client(database_session, int(test_ecosystem.id))

    conv = _create_cross_eco_conversation(c, database_session, agent, other_eco)
    slug = conv["slug"]

    content = f"cross-eco first message {uuid.uuid4().hex[:8]}"
    resp = _post_first_message(c, slug, content)

    # Regression: slug resolution filtered on the caller's X-Ecosystem-ID for
    # non-superusers, so the creator's own conversation 404'd on first post.
    assert resp.status_code == 200, resp.text
    assert "awaiting_external_agent" in resp.text, resp.text
    _assert_user_message_persisted(database_session, conv["id"], content, user.id)

    # The rest of the chat surface must resolve the conversation too.
    cc = c.get(f"/api/conversations/{slug}/can-continue")
    assert cc.status_code == 200, cc.text
    assert cc.json().get("can_continue") is True, cc.text

    msgs = c.get(f"/api/conversations/{slug}/messages")
    assert msgs.status_code == 200, msgs.text
    assert any(m.get("content") == content for m in msgs.json()), msgs.text

    window = c.get(f"/api/conversations/{slug}/messages/window")
    assert window.status_code == 200, window.text


@pytest.mark.integration
@pytest.mark.conversations
def test_cross_ecosystem_conversation_hidden_from_non_participants(
    database_session, test_ecosystem
):
    """Social-room-only policy still applies to users who aren't participants."""
    database_session = _recover(database_session)
    other_eco, agent = _make_other_ecosystem_with_pull_agent(database_session)
    creator_client, _creator = _make_member_client(database_session, int(test_ecosystem.id))
    conv = _create_cross_eco_conversation(creator_client, database_session, agent, other_eco)

    # A different non-superuser (member of the same home ecosystem) is not a
    # participant of this conversation and it is not a social room: the
    # cross-ecosystem conversation must stay invisible to them.
    stranger_client, _stranger = _make_member_client(database_session, int(test_ecosystem.id))
    resp = _post_first_message(stranger_client, conv["slug"], "should not land")
    assert resp.status_code == 404, resp.text
