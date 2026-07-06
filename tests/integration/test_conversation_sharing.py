import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from runtime.api import app
from modules.database import SessionLocal
from modules.models import (
    Ecosystem,
    Agent,
    User,
    UserEcosystemMembership,
    Conversation,
    Message
)
from modules.api.auth import pwd_context


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def ecosystem(db: Session):
    eco = Ecosystem(
        name="Share Test Ecosystem",
        slug="share-test",
        description="Ecosystem for conversation sharing tests",
        visibility="interactive",
        discoverable=True,
        is_active=True
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


@pytest.fixture
def agent(db: Session, ecosystem: Ecosystem):
    ag = Agent(
        name="Share Agent",
        slug="share-agent",
        ecosystem_id=ecosystem.id,
        provider="openai",
        model="test-model",
        persona="A test agent for sharing",
        visibility="interactive",
        chat_enabled=True
    )
    db.add(ag)
    db.commit()
    db.refresh(ag)
    return ag


@pytest.fixture
def user(db: Session, ecosystem: Ecosystem):
    test_user = User(
        email="share@test.com",
        username="shareuser",
        hashed_password=pwd_context.hash("password"),
        is_active=True
    )
    db.add(test_user)
    db.commit()
    db.refresh(test_user)

    membership = UserEcosystemMembership(
        user_id=test_user.id,
        ecosystem_id=ecosystem.id,
        role="admin"
    )
    db.add(membership)
    db.commit()

    return test_user


@pytest.fixture
def conversation(db: Session, agent: Agent, user: User):
    convo = Conversation(
        agent_id=agent.id,
        ecosystem_id=agent.ecosystem_id,
        created_by_user_id=user.id,
        langgraph_thread_id=str(uuid.uuid4()),
        status="active",
        visibility="private",
        conversation_type="user-agent"
    )
    db.add(convo)
    db.commit()
    db.refresh(convo)

    user_message = Message(
        conversation_id=convo.id,
        sender="user",
        role="user",
        content="Hello there"
    )
    agent_message = Message(
        conversation_id=convo.id,
        sender="agent",
        role="assistant",
        content="General Kenobi"
    )
    db.add_all([user_message, agent_message])
    db.commit()

    return convo


def authenticate(client: TestClient) -> dict:
    response = client.post("/auth/login", json={"email": "share@test.com", "password": "password"})
    assert response.status_code == 200
    data = response.json()
    return {
        "Authorization": f"Bearer {data['access_token']}",
    }


class TestConversationSharing:
    def test_public_share_flow(self, client: TestClient, conversation: Conversation, agent: Agent, user: User):
        headers = authenticate(client)
        headers["X-Ecosystem-ID"] = str(agent.ecosystem_id)

        share_response = client.post(
            f"/api/conversations/{conversation.id}/share",
            json={"visibility": "public"},
            headers=headers
        )
        assert share_response.status_code == 200
        share_data = share_response.json()
        assert share_data["share_token"]

        public_response = client.get(f"/api/public/conversations/{share_data['share_token']}")
        assert public_response.status_code == 200
        payload = public_response.json()
        assert payload["visibility"] == "public"
        assert len(payload["messages"]) == 2
        assert payload["messages"][0]["content"] == "Hello there"

    def test_password_protected_share(self, client: TestClient, conversation: Conversation, agent: Agent, user: User):
        headers = authenticate(client)
        headers["X-Ecosystem-ID"] = str(agent.ecosystem_id)

        share_response = client.post(
            f"/api/conversations/{conversation.id}/share",
            json={"visibility": "unlisted", "password": "secret"},
            headers=headers
        )
        assert share_response.status_code == 200
        share_token = share_response.json()["share_token"]

        no_password = client.get(f"/api/public/conversations/{share_token}")
        assert no_password.status_code == 401

        with_password = client.get(f"/api/public/conversations/{share_token}", params={"password": "secret"})
        assert with_password.status_code == 200
        payload = with_password.json()
        assert payload["requires_password"] is True

    def test_revoke_share(self, client: TestClient, conversation: Conversation, agent: Agent, user: User):
        headers = authenticate(client)
        headers["X-Ecosystem-ID"] = str(agent.ecosystem_id)

        share_response = client.post(
            f"/api/conversations/{conversation.id}/share",
            json={"visibility": "public"},
            headers=headers
        )
        share_token = share_response.json()["share_token"]

        revoke_response = client.delete(f"/api/conversations/{conversation.id}/share", headers=headers)
        assert revoke_response.status_code == 204

        public_response = client.get(f"/api/public/conversations/{share_token}")
        assert public_response.status_code in (404, 403)

    def test_public_directory_slug_access(self, client: TestClient, conversation: Conversation, agent: Agent, user: User, db: Session):
        headers = authenticate(client)
        headers["X-Ecosystem-ID"] = str(agent.ecosystem_id)

        share_response = client.post(
            f"/api/conversations/{conversation.id}/share",
            json={"visibility": "public"},
            headers=headers,
        )
        assert share_response.status_code == 200

        conversation.slug = "directory-share-slug"
        conversation.public_directory_listed = True
        conversation.access_level = "public"
        db.add(conversation)
        db.commit()

        slug_response = client.get("/api/public/conversations/directory-share-slug")
        assert slug_response.status_code == 200
        payload = slug_response.json()
        assert payload["visibility"] == "public"
        assert len(payload["messages"]) == 2
