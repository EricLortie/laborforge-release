"""
Integration Tests for Structured Output Database Constraints

Tests the database-level constraints, indexes, and computed columns that
ensure data integrity and performance for structured output at scale.

Test Coverage:
- Schema version tracking
- Artifacts byte size computation
- 4MB size limit enforcement
- GIN index performance
- Artifact manifest table functionality
- Cascade deletes

Note: These tests require a PostgreSQL database with the Phase 1.3 migration applied.
"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, DataError
import json

from modules.database import SessionLocal
from modules.models import Message, Conversation, Agent, Ecosystem, User, ArtifactManifest
from modules.conversations.response_schemas import AgentResponse, create_table_artifact


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture
def db():
    """Database session for testing"""
    session = SessionLocal()
    yield session
    session.rollback()
    session.close()


@pytest.fixture
def test_ecosystem(db):
    """Create test ecosystem"""
    ecosystem = db.query(Ecosystem).filter_by(slug="admin").first()
    if not ecosystem:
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
def test_user(db, test_ecosystem):
    """Create test user"""
    user = User(
        username="test_user",
        email="test@example.com",
        full_name="Test User",
        password_hash="dummy_hash"
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@pytest.fixture
def test_agent(db, test_ecosystem):
    """Create test agent"""
    agent = Agent(
        ecosystem_id=test_ecosystem.id,
        name="Test Agent",
        description="Test agent for constraints",
        provider=None,
        model=None,
        settings={}
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


@pytest.fixture
def test_conversation(db, test_ecosystem, test_user, test_agent):
    """Create test conversation"""
    conversation = Conversation(
        ecosystem_id=test_ecosystem.id,
        agent_id=test_agent.id,
        created_by_user_id=test_user.id,
        title="Test Conversation"
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation


# ============================================================================
# SCHEMA VERSION TESTS
# ============================================================================

def test_schema_version_field_exists(db, test_conversation):
    """Test that schema_version field exists and can be set"""
    message = Message(
        conversation_id=test_conversation.id,
        sender="agent",
        role="assistant",
        content="Test",
        response_type="AgentResponse:1.0",
        schema_version="1.0"
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    
    assert message.schema_version == "1.0"


def test_schema_version_nullable(db, test_conversation):
    """Test that schema_version can be null for backward compat"""
    message = Message(
        conversation_id=test_conversation.id,
        sender="agent",
        role="assistant",
        content="Test",
        schema_version=None  # Explicitly null
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    
    assert message.schema_version is None


# ============================================================================
# ARTIFACTS_BYTES COMPUTED COLUMN TESTS
# ============================================================================

def test_artifacts_bytes_computed_on_insert(db, test_conversation):
    """Test that artifacts_bytes is automatically computed on insert"""
    artifacts_json = [
        {
            "artifact_id": "test-1",
            "display_type": "table",
            "version": "1.0",
            "title": "Test",
            "data": {"headers": ["A"], "rows": [["1"]]}
        }
    ]
    
    message = Message(
        conversation_id=test_conversation.id,
        sender="agent",
        role="assistant",
        content="Test",
        response_type="AgentResponse:1.0",
        artifacts=artifacts_json
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    
    # artifacts_bytes should be computed automatically
    assert message.artifacts_bytes is not None
    assert message.artifacts_bytes > 0
    
    # Should be roughly the size of the JSON string
    expected_size = len(json.dumps(artifacts_json))
    assert message.artifacts_bytes == expected_size


def test_artifacts_bytes_zero_for_null_artifacts(db, test_conversation):
    """Test that artifacts_bytes is 0 when artifacts is null"""
    message = Message(
        conversation_id=test_conversation.id,
        sender="agent",
        role="assistant",
        content="Test",
        artifacts=None
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    
    assert message.artifacts_bytes == 0


def test_artifacts_bytes_updates_on_update(db, test_conversation):
    """Test that artifacts_bytes updates when artifacts change"""
    # Create with small artifacts
    small_artifacts = [{"artifact_id": "small", "display_type": "code", "version": "1.0", "title": "S", "data": {"code": "x=1"}}]
    message = Message(
        conversation_id=test_conversation.id,
        sender="agent",
        role="assistant",
        content="Test",
        artifacts=small_artifacts
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    
    initial_size = message.artifacts_bytes
    assert initial_size > 0
    
    # Update with larger artifacts
    large_artifacts = [
        {
            "artifact_id": f"large-{i}",
            "display_type": "table",
            "version": "1.0",
            "title": "Large Table",
            "data": {"headers": ["Col1", "Col2"], "rows": [[f"R{i}", f"V{i}"] for i in range(100)]}
        }
        for i in range(5)
    ]
    
    message.artifacts = large_artifacts
    db.commit()
    db.refresh(message)
    
    # Size should have increased significantly
    assert message.artifacts_bytes > initial_size
    assert message.artifacts_bytes > 1000  # Should be at least 1KB


# ============================================================================
# 4MB SIZE LIMIT TESTS
# ============================================================================

def test_artifacts_size_limit_enforced(db, test_conversation):
    """Test that 4MB limit is enforced via CHECK constraint"""
    # Create artifacts that exceed 4MB
    # Each row is ~100 bytes, so 50,000 rows = ~5MB
    huge_artifacts = [
        {
            "artifact_id": "huge-1",
            "display_type": "table",
            "version": "1.0",
            "title": "Huge Table",
            "data": {
                "headers": ["Column1", "Column2", "Column3"],
                "rows": [[f"Value{i}", f"Data{i}", f"Info{i}"] for i in range(50000)]
            }
        }
    ]
    
    message = Message(
        conversation_id=test_conversation.id,
        sender="agent",
        role="assistant",
        content="Test",
        response_type="AgentResponse:1.0",
        artifacts=huge_artifacts
    )
    db.add(message)
    
    # Should raise IntegrityError due to CHECK constraint violation
    with pytest.raises((IntegrityError, DataError)) as exc_info:
        db.commit()
    
    # Error message should mention the constraint
    assert "chk_artifacts_size_limit" in str(exc_info.value).lower() or "check constraint" in str(exc_info.value).lower()
    
    db.rollback()


def test_artifacts_under_4mb_allowed(db, test_conversation):
    """Test that artifacts under 4MB are allowed"""
    # Create ~3MB of artifacts (should be within limit)
    large_but_ok_artifacts = [
        {
            "artifact_id": f"large-{i}",
            "display_type": "table",
            "version": "1.0",
            "title": f"Table {i}",
            "data": {
                "headers": ["A", "B", "C"],
                "rows": [[f"V{j}", f"D{j}", f"I{j}"] for j in range(1000)]
            }
        }
        for i in range(20)  # 20 tables with 1000 rows each
    ]
    
    message = Message(
        conversation_id=test_conversation.id,
        sender="agent",
        role="assistant",
        content="Test",
        response_type="AgentResponse:1.0",
        artifacts=large_but_ok_artifacts
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    
    # Should succeed
    assert message.id is not None
    assert message.artifacts_bytes < 4 * 1024 * 1024  # Under 4MB


# ============================================================================
# GIN INDEX TESTS
# ============================================================================

def test_gin_index_exists(db):
    """Test that GIN index on artifacts exists"""
    result = db.execute(text("""
        SELECT indexname 
        FROM pg_indexes 
        WHERE tablename = 'messages' 
        AND indexname = 'ix_messages_artifacts_gin';
    """))
    
    index = result.fetchone()
    assert index is not None
    assert 'ix_messages_artifacts_gin' in index


def test_gin_index_query_performance(db, test_conversation):
    """Test that GIN index improves JSONB query performance"""
    # Create multiple messages with different artifact types
    for i in range(10):
        message = Message(
            conversation_id=test_conversation.id,
            sender="agent",
            role="assistant",
            content=f"Test {i}",
            response_type="AgentResponse:1.0",
            artifacts=[
                {
                    "artifact_id": f"artifact-{i}",
                    "display_type": "table" if i % 2 == 0 else "chart",
                    "version": "1.0",
                    "title": f"Artifact {i}",
                    "data": {}
                }
            ]
        )
        db.add(message)
    db.commit()
    
    # Query using JSONB containment operator (should use GIN index)
    result = db.query(Message).filter(
        Message.artifacts.op('@>')(text('[{"display_type": "table"}]'))
    ).all()
    
    # Should find 5 messages with table artifacts
    assert len(result) >= 5


# ============================================================================
# ARTIFACT_MANIFESTS TABLE TESTS
# ============================================================================

def test_artifact_manifest_table_exists(db):
    """Test that artifact_manifests table exists"""
    result = db.execute(text("""
        SELECT tablename 
        FROM pg_tables 
        WHERE tablename = 'artifact_manifests';
    """))
    
    table = result.fetchone()
    assert table is not None


def test_artifact_manifest_creation(db, test_conversation):
    """Test creating artifact manifest entries"""
    # Create message with artifacts
    message = Message(
        conversation_id=test_conversation.id,
        sender="agent",
        role="assistant",
        content="Test",
        response_type="AgentResponse:1.0",
        artifacts=[
            {
                "artifact_id": "test-table-1",
                "display_type": "table",
                "version": "1.0",
                "title": "Test Table",
                "data": {"headers": ["A"], "rows": [["1"]]}
            }
        ]
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    
    # Manually create manifest entry (in production, this would be automated)
    manifest = ArtifactManifest(
        message_id=message.id,
        artifact_id="test-table-1",
        display_type="table",
        version="1.0",
        title="Test Table",
        size_bytes=len(json.dumps(message.artifacts[0])),
        priority=0
    )
    db.add(manifest)
    db.commit()
    db.refresh(manifest)
    
    # Verify manifest was created
    assert manifest.id is not None
    assert manifest.message_id == message.id
    assert manifest.display_type == "table"


def test_artifact_manifest_cascade_delete(db, test_conversation):
    """Test that manifest entries are deleted when message is deleted"""
    # Create message with manifest
    message = Message(
        conversation_id=test_conversation.id,
        sender="agent",
        role="assistant",
        content="Test",
        artifacts=[{"artifact_id": "a1", "display_type": "table", "version": "1.0", "title": "T", "data": {}}]
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    
    manifest = ArtifactManifest(
        message_id=message.id,
        artifact_id="a1",
        display_type="table",
        version="1.0",
        title="T"
    )
    db.add(manifest)
    db.commit()
    
    manifest_id = manifest.id
    message_id = message.id
    
    # Delete message
    db.delete(message)
    db.commit()
    
    # Manifest should be cascade deleted
    deleted_manifest = db.query(ArtifactManifest).filter_by(id=manifest_id).first()
    assert deleted_manifest is None


def test_artifact_manifest_indexes(db):
    """Test that artifact_manifests indexes exist"""
    expected_indexes = [
        'ix_artifact_manifests_message_id',
        'ix_artifact_manifests_display_type',
        'ix_artifact_manifests_artifact_id',
        'ix_artifact_manifests_version',
        'ix_artifact_manifests_display_type_version'
    ]
    
    for index_name in expected_indexes:
        result = db.execute(text(f"""
            SELECT indexname 
            FROM pg_indexes 
            WHERE tablename = 'artifact_manifests' 
            AND indexname = '{index_name}';
        """))
        
        index = result.fetchone()
        assert index is not None, f"Index {index_name} not found"


# ============================================================================
# QUERY PERFORMANCE TESTS
# ============================================================================

def test_query_artifacts_by_display_type(db, test_conversation):
    """Test querying artifacts by display_type via manifest"""
    # Create messages with different artifact types
    for display_type in ["table", "chart", "code"]:
        message = Message(
            conversation_id=test_conversation.id,
            sender="agent",
            role="assistant",
            content=f"Test {display_type}",
            artifacts=[
                {
                    "artifact_id": f"{display_type}-1",
                    "display_type": display_type,
                    "version": "1.0",
                    "title": f"{display_type.title()} Artifact",
                    "data": {}
                }
            ]
        )
        db.add(message)
        db.commit()
        
        # Create manifest
        manifest = ArtifactManifest(
            message_id=message.id,
            artifact_id=f"{display_type}-1",
            display_type=display_type,
            version="1.0",
            title=f"{display_type.title()} Artifact"
        )
        db.add(manifest)
    db.commit()
    
    # Query by display_type (should use index)
    table_manifests = db.query(ArtifactManifest).filter_by(display_type="table").all()
    chart_manifests = db.query(ArtifactManifest).filter_by(display_type="chart").all()
    
    assert len(table_manifests) >= 1
    assert len(chart_manifests) >= 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


