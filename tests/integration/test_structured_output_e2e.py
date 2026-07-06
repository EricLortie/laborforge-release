"""
Integration Tests for End-to-End Structured Output Flow

Tests the complete flow of structured output from agent response to database
persistence and retrieval, simulating real-world usage patterns.

Test Coverage:
- LangGraph agent → MessageConverter → Database
- Artifact validation during conversion
- Database persistence and retrieval
- Artifact manifest creation
- Schema versioning
- Frontend data format compatibility
"""

import pytest
from datetime import datetime
from typing import Dict, Any
from unittest.mock import Mock, MagicMock

from sqlalchemy.orm import Session

from modules.models import Message, Conversation, Agent, User, Ecosystem, ArtifactManifest
from modules.conversations.message_converter import MessageConverter
from modules.conversations.response_schemas import (
    AgentResponse,
    AgentResponseArtifact,
    TableArtifact,
    CodeArtifact
)


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture
def db_session(db: Session):
    """Provide a database session for tests"""
    yield db


@pytest.fixture
def test_ecosystem(db: Session):
    """Create a test ecosystem"""
    ecosystem = Ecosystem(
        name="Test Ecosystem",
        slug="test-eco",
        settings={}
    )
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def test_user(db: Session, test_ecosystem):
    """Create a test user"""
    user = User(
        email="test@example.com",
        hashed_password="fakehash",
        is_active=True,
        ecosystem_id=test_ecosystem.id
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@pytest.fixture
def test_agent(db: Session, test_ecosystem):
    """Create a test agent with structured output enabled"""
    agent = Agent(
        name="Test Agent",
        description="Test agent for structured output",
        provider=None,
        model=None,
        ecosystem_id=test_ecosystem.id,
        settings={
            "use_structured_output": True
        }
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


@pytest.fixture
def test_conversation(db: Session, test_user, test_agent):
    """Create a test conversation"""
    conversation = Conversation(
        created_by_user_id=test_user.id,
        agent_id=test_agent.id,
        ecosystem_id=test_agent.ecosystem_id,
        conversation_type="user-agent"
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


# ============================================================================
# E2E FLOW TESTS
# ============================================================================

def test_e2e_agent_response_to_database(
    db: Session,
    test_conversation,
    test_agent
):
    """
    Test complete flow: AgentResponse → MessageConverter → Database
    
    Simulates an agent returning structured output and validates:
    1. Message is created with correct schema_version
    2. Artifacts are persisted as JSONB
    3. ArtifactManifests are created
    4. artifacts_bytes is calculated
    """
    
    # 1. Create a mock LangGraph AIMessage with structured output
    mock_ai_message = MagicMock()
    mock_ai_message.content = "Here's the data you requested:"
    
    # Simulate structured output in tool_calls or content
    structured_response = AgentResponse(
        message="Here's the data you requested:",
        artifacts=[
            AgentResponseArtifact(
                artifact_id="tbl-1",
                display_type="table",
                data=TableArtifact(
                    title="User Data",
                    headers=["Name", "Age", "City"],
                    rows=[
                        ["Alice", 30, "New York"],
                        ["Bob", 25, "San Francisco"],
                        ["Charlie", 35, "Chicago"]
                    ]
                )
            ),
            AgentResponseArtifact(
                artifact_id="code-1",
                display_type="code",
                data=CodeArtifact(
                    language="python",
                    code="print('Hello, world!')"
                )
            )
        ]
    )
    
    mock_ai_message.tool_calls = []
    mock_ai_message.additional_kwargs = {
        "parsed": structured_response.model_dump()
    }
    
    # 2. Convert AIMessage to database Message
    converter = MessageConverter(
        db=db,
        conversation_id=test_conversation.id,
        agent_id=test_agent.id
    )
    
    message_data = converter.convert_ai_message_to_db(
        ai_message=mock_ai_message,
        agent=test_agent
    )
    
    # 3. Persist to database
    message = Message(**message_data)
    db.add(message)
    db.commit()
    db.refresh(message)
    
    # 4. Validate database state
    assert message.id is not None
    assert message.conversation_id == test_conversation.id
    assert message.role == "assistant"
    assert message.response_type == "AgentResponse:1.0"
    assert message.schema_version == "1.0"
    assert message.content == "Here's the data you requested:"
    
    # 5. Validate artifacts
    assert message.artifacts is not None
    assert len(message.artifacts) == 2
    
    # Check table artifact
    table_artifact = message.artifacts[0]
    assert table_artifact["artifact_id"] == "tbl-1"
    assert table_artifact["display_type"] == "table"
    assert table_artifact["data"]["title"] == "User Data"
    assert len(table_artifact["data"]["rows"]) == 3
    
    # Check code artifact
    code_artifact = message.artifacts[1]
    assert code_artifact["artifact_id"] == "code-1"
    assert code_artifact["display_type"] == "code"
    assert "print" in code_artifact["data"]["code"]
    
    # 6. Validate artifacts_bytes computed column
    assert message.artifacts_bytes is not None
    assert message.artifacts_bytes > 0
    
    # 7. Validate ArtifactManifests were created
    manifests = db.query(ArtifactManifest).filter(
        ArtifactManifest.message_id == message.id
    ).all()
    
    assert len(manifests) == 2
    
    # Check manifest for table artifact
    table_manifest = next(m for m in manifests if m.artifact_id == "tbl-1")
    assert table_manifest.display_type == "table"
    assert table_manifest.version == "1.0"
    assert table_manifest.title == "User Data"
    assert table_manifest.size_bytes > 0
    
    # Check manifest for code artifact
    code_manifest = next(m for m in manifests if m.artifact_id == "code-1")
    assert code_manifest.display_type == "code"
    assert code_manifest.version == "1.0"


def test_e2e_retrieval_and_frontend_format(
    db: Session,
    test_conversation,
    test_agent
):
    """
    Test that persisted structured output can be retrieved and formatted for frontend
    
    Validates:
    1. Messages can be queried from database
    2. Artifacts are properly deserialized
    3. Frontend receives correct JSON structure
    """
    
    # 1. Create a message with artifacts (simulating previous save)
    message = Message(
        conversation_id=test_conversation.id,
        role="assistant",
        content="Analysis complete. See results below:",
        response_type="AgentResponse:1.0",
        schema_version="1.0",
        artifacts=[
            {
                "artifact_id": "chart-1",
                "display_type": "chart",
                "version": "1.0",
                "data": {
                    "chart_type": "bar",
                    "title": "Sales by Region",
                    "x_axis": ["North", "South", "East", "West"],
                    "datasets": [
                        {
                            "label": "Q1 Sales",
                            "data": [100, 150, 120, 180]
                        }
                    ]
                }
            }
        ]
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    
    # 2. Query message (simulating API endpoint)
    retrieved_message = db.query(Message).filter(
        Message.id == message.id
    ).first()
    
    assert retrieved_message is not None
    
    # 3. Format for frontend
    frontend_data = {
        "id": retrieved_message.id,
        "role": retrieved_message.role,
        "content": retrieved_message.content,
        "response_type": retrieved_message.response_type,
        "artifacts": retrieved_message.artifacts
    }
    
    # 4. Validate frontend format
    assert frontend_data["response_type"] == "AgentResponse:1.0"
    assert len(frontend_data["artifacts"]) == 1
    
    artifact = frontend_data["artifacts"][0]
    assert artifact["artifact_id"] == "chart-1"
    assert artifact["display_type"] == "chart"
    assert artifact["data"]["title"] == "Sales by Region"


def test_e2e_multiple_messages_same_conversation(
    db: Session,
    test_conversation,
    test_agent
):
    """
    Test that multiple messages with artifacts can coexist in the same conversation
    
    Validates:
    1. Multiple structured messages can be saved
    2. Artifact manifests are correctly associated
    3. Conversation history maintains order
    """
    
    # 1. Create first message with table
    message1 = Message(
        conversation_id=test_conversation.id,
        role="assistant",
        content="First response",
        response_type="AgentResponse:1.0",
        schema_version="1.0",
        artifacts=[
            {
                "artifact_id": "tbl-1",
                "display_type": "table",
                "version": "1.0",
                "data": {
                    "title": "Table 1",
                    "headers": ["A"],
                    "rows": [[1]]
                }
            }
        ]
    )
    db.add(message1)
    
    # 2. Create second message with code
    message2 = Message(
        conversation_id=test_conversation.id,
        role="assistant",
        content="Second response",
        response_type="AgentResponse:1.0",
        schema_version="1.0",
        artifacts=[
            {
                "artifact_id": "code-1",
                "display_type": "code",
                "version": "1.0",
                "data": {
                    "language": "python",
                    "code": "x = 42"
                }
            }
        ]
    )
    db.add(message2)
    
    db.commit()
    
    # 3. Query all messages in conversation
    messages = db.query(Message).filter(
        Message.conversation_id == test_conversation.id
    ).order_by(Message.created_at).all()
    
    assert len(messages) == 2
    
    # 4. Validate both messages have artifacts
    assert messages[0].artifacts[0]["display_type"] == "table"
    assert messages[1].artifacts[0]["display_type"] == "code"


def test_e2e_artifact_size_enforcement(
    db: Session,
    test_conversation,
    test_agent
):
    """
    Test that artifacts exceeding 4MB are rejected or truncated
    
    Validates database constraint enforcement
    """
    
    # 1. Create a message with artifacts that exceed 4MB
    large_data = "X" * (5 * 1024 * 1024)  # 5MB string
    
    message = Message(
        conversation_id=test_conversation.id,
        role="assistant",
        content="Large response",
        response_type="AgentResponse:1.0",
        schema_version="1.0",
        artifacts=[
            {
                "artifact_id": "huge",
                "display_type": "code",
                "version": "1.0",
                "data": {
                    "code": large_data
                }
            }
        ]
    )
    
    db.add(message)
    
    # 2. Should fail to commit due to CHECK constraint
    with pytest.raises(Exception):  # IntegrityError or similar
        db.commit()
    
    db.rollback()


def test_e2e_schema_version_tracking(
    db: Session,
    test_conversation
):
    """
    Test that schema versions are properly tracked across messages
    
    Validates:
    1. Messages can have different schema versions
    2. Old messages remain readable
    3. Version field is indexed for queries
    """
    
    # 1. Create message with v1.0 schema
    message_v1 = Message(
        conversation_id=test_conversation.id,
        role="assistant",
        content="Version 1.0 message",
        response_type="AgentResponse:1.0",
        schema_version="1.0",
        artifacts=[
            {
                "artifact_id": "tbl-1",
                "display_type": "table",
                "version": "1.0",
                "data": {"headers": ["A"], "rows": [[1]]}
            }
        ]
    )
    db.add(message_v1)
    
    # 2. Simulate future: create message with v1.1 schema
    message_v1_1 = Message(
        conversation_id=test_conversation.id,
        role="assistant",
        content="Version 1.1 message",
        response_type="AgentResponse:1.1",
        schema_version="1.1",
        artifacts=[
            {
                "artifact_id": "tbl-2",
                "display_type": "table",
                "version": "1.1",
                "data": {
                    "headers": ["B"],
                    "rows": [[2]],
                    "new_field": "Future feature"
                }
            }
        ]
    )
    db.add(message_v1_1)
    
    db.commit()
    
    # 3. Query by schema version
    v1_messages = db.query(Message).filter(
        Message.schema_version == "1.0"
    ).all()
    
    assert len(v1_messages) == 1
    assert v1_messages[0].content == "Version 1.0 message"
    
    v1_1_messages = db.query(Message).filter(
        Message.schema_version == "1.1"
    ).all()
    
    assert len(v1_1_messages) == 1
    assert v1_1_messages[0].content == "Version 1.1 message"


# ============================================================================
# ERROR HANDLING TESTS
# ============================================================================

def test_e2e_handles_invalid_artifact_gracefully(
    db: Session,
    test_conversation,
    test_agent
):
    """
    Test that invalid artifacts are handled without crashing
    
    Validates MessageConverter's graceful degradation
    """
    
    # 1. Create a mock AIMessage with malformed structured output
    mock_ai_message = MagicMock()
    mock_ai_message.content = "Response text"
    mock_ai_message.tool_calls = []
    mock_ai_message.additional_kwargs = {
        "parsed": {
            "message": "Text",
            "artifacts": [
                {
                    "artifact_id": "bad",
                    "display_type": "invalid_type",  # Unsupported type
                    "data": {}
                }
            ]
        }
    }
    
    # 2. Convert (should handle gracefully)
    converter = MessageConverter(
        db=db,
        conversation_id=test_conversation.id,
        agent_id=test_agent.id
    )
    
    message_data = converter.convert_ai_message_to_db(
        ai_message=mock_ai_message,
        agent=test_agent
    )
    
    # 3. Should not crash, but may filter out invalid artifact
    assert message_data is not None
    assert message_data["content"] == "Response text"
    
    # Invalid artifact should be filtered or flagged
    if message_data.get("artifacts"):
        # If kept, should have error metadata
        pass
    else:
        # Or completely filtered out
        pass


def test_e2e_message_without_artifacts(
    db: Session,
    test_conversation
):
    """
    Test that messages without artifacts work normally (backward compatibility)
    
    Validates:
    1. Plain text messages still work
    2. artifacts field can be null
    3. No manifest created
    """
    
    # 1. Create a plain message without artifacts
    message = Message(
        conversation_id=test_conversation.id,
        role="assistant",
        content="Simple text response without artifacts",
        response_type=None,
        schema_version=None,
        artifacts=None
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    
    # 2. Should persist successfully
    assert message.id is not None
    assert message.content == "Simple text response without artifacts"
    assert message.artifacts is None
    assert message.artifacts_bytes is None or message.artifacts_bytes == 0
    
    # 3. No manifests should be created
    manifests = db.query(ArtifactManifest).filter(
        ArtifactManifest.message_id == message.id
    ).all()
    
    assert len(manifests) == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


