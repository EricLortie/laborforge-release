"""
Integration tests for RLHF Feedback API endpoints.

Tests cover:
- GET /api/rlhf/types - Get reaction types and issue categories
- POST /api/rlhf - Add feedback to a message
- DELETE /api/rlhf/message/{id} - Remove feedback
- GET /api/rlhf/message/{id} - Get all feedback for a message
- GET /api/rlhf/message/{id}/mine - Get user's own feedback
- GET /api/rlhf/analytics - Get feedback analytics
- POST /api/rlhf/export - Export training data (superuser only)
"""

import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.mark.integration
def test_rlhf_types_endpoint(client: TestClient):
    """
    Test that /api/rlhf/types returns all reaction types and issue categories.
    This endpoint should work without authentication.
    """
    response = client.get(
        "/api/rlhf/types",
        headers={"X-Ecosystem-ID": "1"},
    )

    assert response.status_code == 200, response.text
    data = response.json()

    # Check reaction types
    assert "reaction_types" in data
    reaction_types = data["reaction_types"]
    assert len(reaction_types) == 4

    slugs = {r["slug"] for r in reaction_types}
    assert slugs == {"helpful", "not_helpful", "accurate", "inaccurate"}

    # Check each reaction type has required fields
    for rt in reaction_types:
        assert "slug" in rt
        assert "label" in rt
        assert "icon" in rt
        assert "is_positive" in rt
        assert "category" in rt

    # Check issue categories
    assert "issue_categories" in data
    issue_categories = data["issue_categories"]
    assert len(issue_categories) == 8

    category_slugs = {c["slug"] for c in issue_categories}
    expected_categories = {
        "hallucination",
        "off_topic",
        "harmful",
        "verbose",
        "incomplete",
        "wrong_format",
        "outdated",
        "confused_context",
    }
    assert category_slugs == expected_categories

    # Check each category has severity
    for cat in issue_categories:
        assert "slug" in cat
        assert "label" in cat
        assert "severity" in cat
        assert cat["severity"] in {"low", "medium", "high", "critical"}


@pytest.mark.integration
def test_rlhf_add_feedback_requires_auth(client: TestClient):
    """
    Test that adding feedback requires authentication.
    """
    response = client.post(
        "/api/rlhf",
        headers={"X-Ecosystem-ID": "1"},
        json={
            "message_id": 999999,  # Non-existent message
            "reaction_type": "helpful",
        },
    )

    # Should fail without auth (401/403) or with message not found (404)
    # The key is it shouldn't return 200
    assert response.status_code in [401, 403, 404], response.text


@pytest.mark.integration
def test_rlhf_add_feedback_validates_reaction_type(client: TestClient):
    """
    Test that adding feedback validates the reaction type.
    Note: The API validates message existence before reaction type,
    so with a non-existent message, it returns 404 first.
    This test verifies the 400 error for invalid reaction types
    when a valid message exists.
    """
    from modules.database import SessionLocal
    from modules.models import User, Ecosystem, Agent, Conversation, Message
    from modules.api.auth import pwd_context

    user_email = f"rlhf-validate-{uuid.uuid4().hex[:8]}@test.local"
    password = "testpassword"

    db = SessionLocal()
    try:
        # Get or create ecosystem
        eco = db.query(Ecosystem).filter(Ecosystem.slug == "rlhf-test-eco").first()
        if not eco:
            eco = Ecosystem(
                name="RLHF Test Ecosystem",
                slug="rlhf-test-eco",
                is_active=True,
            )
            db.add(eco)
            db.commit()
            db.refresh(eco)

        # Create agent
        agent = Agent(
            name="RLHF Validate Agent",
            slug=f"rlhf-validate-agent-{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            enabled=True,
            tools=[],
            capabilities=[],
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)

        # Create user
        user = User(
            email=user_email,
            username=f"rlhf_validate_{uuid.uuid4().hex[:8]}",
            hashed_password=pwd_context.hash(password),
            is_active=True,
            is_superuser=False,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        # Create conversation
        conversation = Conversation(
            slug=uuid.uuid4().hex[:24],
            agent_id=agent.id,
            ecosystem_id=eco.id,
            created_by_user_id=user.id,
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)

        # Create assistant message
        message = Message(
            conversation_id=conversation.id,
            role="assistant",
            content="Test response for validation.",
        )
        db.add(message)
        db.commit()
        db.refresh(message)

        message_id = message.id
        ecosystem_id = eco.id
    finally:
        db.close()

    # Login
    login = client.post(
        "/api/auth/login",
        json={"email": user_email, "password": password},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Ecosystem-ID": str(ecosystem_id),
    }

    # Try invalid reaction type with a valid message
    response = client.post(
        "/api/rlhf",
        headers=headers,
        json={
            "message_id": message_id,
            "reaction_type": "invalid_type",
        },
    )

    assert response.status_code == 400, response.text
    assert "Invalid reaction_type" in response.json().get("detail", "")


@pytest.mark.integration
def test_rlhf_full_workflow(client: TestClient):
    """
    Test the full RLHF feedback workflow:
    1. Create user and conversation
    2. Add feedback
    3. Get user's feedback
    4. Remove feedback
    """
    from modules.database import SessionLocal
    from modules.models import User, Ecosystem, Agent, Conversation, Message
    from modules.api.auth import pwd_context

    user_email = f"rlhf-workflow-{uuid.uuid4().hex[:8]}@test.local"
    password = "testpassword"

    db = SessionLocal()
    try:
        # Create or get ecosystem
        eco = db.query(Ecosystem).filter(Ecosystem.slug == "rlhf-test-eco").first()
        if not eco:
            eco = Ecosystem(
                name="RLHF Test Ecosystem",
                slug="rlhf-test-eco",
                is_active=True,
            )
            db.add(eco)
            db.commit()
            db.refresh(eco)

        # Create agent
        agent = Agent(
            name="RLHF Test Agent",
            slug=f"rlhf-test-agent-{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            enabled=True,
            tools=[],
            capabilities=[],
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)

        # Create user
        user = User(
            email=user_email,
            username=f"rlhf_workflow_{uuid.uuid4().hex[:8]}",
            hashed_password=pwd_context.hash(password),
            is_active=True,
            is_superuser=False,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        # Create conversation
        conversation = Conversation(
            slug=uuid.uuid4().hex[:24],
            agent_id=agent.id,
            ecosystem_id=eco.id,
            created_by_user_id=user.id,
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)

        # Create assistant message
        message = Message(
            conversation_id=conversation.id,
            role="assistant",
            content="This is a test response from the assistant.",
            model_used="test-model",
            provider_used="test-provider",
        )
        db.add(message)
        db.commit()
        db.refresh(message)

        message_id = message.id
        ecosystem_id = eco.id
    finally:
        db.close()

    # Login
    login = client.post(
        "/api/auth/login",
        json={"email": user_email, "password": password},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Ecosystem-ID": str(ecosystem_id),
    }

    # Step 1: Add helpful feedback
    add_response = client.post(
        "/api/rlhf",
        headers=headers,
        json={
            "message_id": message_id,
            "reaction_type": "helpful",
        },
    )
    assert add_response.status_code == 200, add_response.text
    add_data = add_response.json()
    assert add_data["success"] is True
    assert add_data["reaction_type"] == "helpful"
    assert add_data["is_new"] is True

    # Step 2: Get user's own feedback
    mine_response = client.get(
        f"/api/rlhf/message/{message_id}/mine",
        headers=headers,
    )
    assert mine_response.status_code == 200, mine_response.text
    mine_data = mine_response.json()
    assert mine_data["reaction_type"] == "helpful"
    assert mine_data["is_positive"] is True

    # Step 3: Update feedback (add not_helpful instead)
    update_response = client.post(
        "/api/rlhf",
        headers=headers,
        json={
            "message_id": message_id,
            "reaction_type": "not_helpful",
            "issue_categories": ["verbose"],
            "feedback_text": "The response was too long.",
        },
    )
    assert update_response.status_code == 200, update_response.text
    update_data = update_response.json()
    assert update_data["success"] is True
    assert update_data["reaction_type"] == "not_helpful"
    assert update_data["is_update"] is True

    # Step 4: Verify the update
    mine_response2 = client.get(
        f"/api/rlhf/message/{message_id}/mine",
        headers=headers,
    )
    assert mine_response2.status_code == 200, mine_response2.text
    mine_data2 = mine_response2.json()
    assert mine_data2["reaction_type"] == "not_helpful"
    assert mine_data2["is_positive"] is False

    # Step 5: Get all feedback for message
    all_response = client.get(
        f"/api/rlhf/message/{message_id}",
        headers=headers,
    )
    assert all_response.status_code == 200, all_response.text
    all_data = all_response.json()
    assert len(all_data) >= 1
    assert any(f["reaction_type"] == "not_helpful" for f in all_data)

    # Step 6: Remove feedback
    remove_response = client.delete(
        f"/api/rlhf/message/{message_id}",
        headers=headers,
    )
    assert remove_response.status_code == 200, remove_response.text
    remove_data = remove_response.json()
    assert remove_data["success"] is True

    # Step 7: Verify removal
    mine_response3 = client.get(
        f"/api/rlhf/message/{message_id}/mine",
        headers=headers,
    )
    assert mine_response3.status_code == 200, mine_response3.text
    # Should return None/null when no feedback exists
    mine_data3 = mine_response3.json()
    assert mine_data3 is None


@pytest.mark.integration
def test_rlhf_analytics_endpoint(client: TestClient):
    """
    Test the analytics endpoint returns aggregated data.
    """
    from modules.database import SessionLocal
    from modules.models import User
    from modules.api.auth import pwd_context

    user_email = f"rlhf-analytics-{uuid.uuid4().hex[:8]}@test.local"
    password = "testpassword"

    db = SessionLocal()
    try:
        user = User(
            email=user_email,
            username=f"rlhf_analytics_{uuid.uuid4().hex[:8]}",
            hashed_password=pwd_context.hash(password),
            is_active=True,
            is_superuser=False,
        )
        db.add(user)
        db.commit()
    finally:
        db.close()

    # Login
    login = client.post(
        "/api/auth/login",
        json={"email": user_email, "password": password},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": "1"}

    # Get analytics
    response = client.get(
        "/api/rlhf/analytics",
        headers=headers,
    )

    assert response.status_code == 200, response.text
    data = response.json()

    # Check response structure
    assert "total_feedback" in data
    assert "positive_count" in data
    assert "negative_count" in data
    assert "positive_rate" in data
    assert "issue_distribution" in data
    assert "model_performance" in data
    assert "feedback_by_date" in data


@pytest.mark.integration
def test_rlhf_export_requires_superuser(client: TestClient):
    """
    Test that exporting training data requires superuser access.
    """
    from modules.database import SessionLocal
    from modules.models import User
    from modules.api.auth import pwd_context

    user_email = f"rlhf-export-{uuid.uuid4().hex[:8]}@test.local"
    password = "testpassword"

    db = SessionLocal()
    try:
        # Regular user (not superuser)
        user = User(
            email=user_email,
            username=f"rlhf_export_{uuid.uuid4().hex[:8]}",
            hashed_password=pwd_context.hash(password),
            is_active=True,
            is_superuser=False,
        )
        db.add(user)
        db.commit()
    finally:
        db.close()

    # Login
    login = client.post(
        "/api/auth/login",
        json={"email": user_email, "password": password},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": "1"}

    # Try to export
    response = client.post(
        "/api/rlhf/export",
        headers=headers,
        json={},
    )

    # Should fail for non-superuser
    assert response.status_code == 403, response.text
    assert "superuser" in response.json().get("detail", "").lower()


@pytest.mark.integration
def test_rlhf_export_superuser_success(client: TestClient):
    """
    Test that superusers can export training data.
    """
    from modules.database import SessionLocal
    from modules.models import User
    from modules.api.auth import pwd_context

    user_email = f"rlhf-superuser-{uuid.uuid4().hex[:8]}@test.local"
    password = "testpassword"

    db = SessionLocal()
    try:
        # Superuser
        user = User(
            email=user_email,
            username=f"rlhf_superuser_{uuid.uuid4().hex[:8]}",
            hashed_password=pwd_context.hash(password),
            is_active=True,
            is_superuser=True,
        )
        db.add(user)
        db.commit()
    finally:
        db.close()

    # Login
    login = client.post(
        "/api/auth/login",
        json={"email": user_email, "password": password},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": "1"}

    # Export
    response = client.post(
        "/api/rlhf/export",
        headers=headers,
        json={"limit": 100},
    )

    assert response.status_code == 200, response.text
    data = response.json()
    # Should return a list (possibly empty)
    assert isinstance(data, list)


@pytest.mark.integration
def test_rlhf_feedback_on_user_message_fails(client: TestClient):
    """
    Test that adding feedback to a user message fails.
    """
    from modules.database import SessionLocal
    from modules.models import User, Ecosystem, Agent, Conversation, Message
    from modules.api.auth import pwd_context

    user_email = f"rlhf-user-msg-{uuid.uuid4().hex[:8]}@test.local"
    password = "testpassword"

    db = SessionLocal()
    try:
        # Get or create ecosystem
        eco = db.query(Ecosystem).filter(Ecosystem.slug == "rlhf-test-eco").first()
        if not eco:
            eco = Ecosystem(
                name="RLHF Test Ecosystem",
                slug="rlhf-test-eco",
                is_active=True,
            )
            db.add(eco)
            db.commit()
            db.refresh(eco)

        # Create agent
        agent = Agent(
            name="RLHF Test Agent",
            slug=f"rlhf-test-agent-{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            enabled=True,
            tools=[],
            capabilities=[],
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)

        # Create user
        user = User(
            email=user_email,
            username=f"rlhf_user_msg_{uuid.uuid4().hex[:8]}",
            hashed_password=pwd_context.hash(password),
            is_active=True,
            is_superuser=False,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        # Create conversation
        conversation = Conversation(
            slug=uuid.uuid4().hex[:24],
            agent_id=agent.id,
            ecosystem_id=eco.id,
            created_by_user_id=user.id,
        )
        db.add(conversation)
        db.commit()
        db.refresh(conversation)

        # Create USER message (not assistant)
        message = Message(
            conversation_id=conversation.id,
            role="user",  # This is a user message
            content="Hello, can you help me?",
        )
        db.add(message)
        db.commit()
        db.refresh(message)

        message_id = message.id
        ecosystem_id = eco.id
    finally:
        db.close()

    # Login
    login = client.post(
        "/api/auth/login",
        json={"email": user_email, "password": password},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Ecosystem-ID": str(ecosystem_id),
    }

    # Try to add feedback to user message
    response = client.post(
        "/api/rlhf",
        headers=headers,
        json={
            "message_id": message_id,
            "reaction_type": "helpful",
        },
    )

    # Should fail because RLHF feedback is only for assistant messages
    assert response.status_code == 400, response.text
    assert "assistant" in response.json().get("detail", "").lower()
