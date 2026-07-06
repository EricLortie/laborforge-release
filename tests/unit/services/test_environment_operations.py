"""
Tests for Cross-Environment Operations Service

Tests agent migration, schema comparison, and config sync between
linked environments.
"""

import pytest
import json
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import (
    Agent,
    AgentMemory,
    AgentToolConfig,
    Ecosystem,
    FederatedPeer,
    MemoryLink,
    OrganizationIdentity,
)
from modules.federation.environment_operations import (
    EnvironmentOperationsService,
    AgentExportData,
    MigrationResult,
    export_agent_to_json,
    import_agent_from_json,
)


def unique_id():
    """Generate a unique suffix for test data."""
    return str(uuid.uuid4())[:8]


# =============================================================================
# Database Fixture
# =============================================================================

@pytest.fixture
def db():
    """Database session for tests."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


# =============================================================================
# Fixtures
# =============================================================================

@pytest.fixture
def admin_ecosystem(db: Session):
    """Ensure admin ecosystem exists (id=1 by convention)."""
    ADMIN_ECOSYSTEM_ID = 1  # Admin ecosystem is always ID 1

    eco = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if not eco:
        eco = Ecosystem(
            id=ADMIN_ECOSYSTEM_ID,
            name="Admin",
            slug="admin",
            description="Test admin ecosystem",
            is_active=True,
        )
        db.add(eco)
        db.commit()
    yield eco


@pytest.fixture
def test_ecosystem(db: Session):
    """Create a test ecosystem with unique name."""
    uid = unique_id()
    eco = Ecosystem(
        name=f"Test Ecosystem {uid}",
        slug=f"test-eco-{uid}",
        description="Test ecosystem for migrations",
        is_active=True,
    )
    db.add(eco)
    db.commit()
    yield eco
    db.delete(eco)
    db.commit()


@pytest.fixture
def test_agent(db: Session, test_ecosystem: Ecosystem):
    """Create a test agent with memories."""
    uid = unique_id()
    mem1_id = f"mem-001-{uid}"
    mem2_id = f"mem-002-{uid}"

    agent = Agent(
        slug=f"test-agent-{uid}",
        name=f"Test Agent {uid}",
        email=f"test-{uid}@agent.io",
        persona="A helpful test agent",
        instructions="You are a test agent.",
        model="gpt-4",
        provider="openai",
        capabilities=["chat", "code"],
        tools=["web_search"],
        confidence=0.9,
        memory_scope="all",
        enabled=True,
        ecosystem_id=test_ecosystem.id,
        listed=True,
        public_description="A test agent for migrations",
        tags=["test", "migration"],
    )
    db.add(agent)
    db.commit()

    # Add some memories
    memory1 = AgentMemory(
        ecosystem_id=test_ecosystem.id,
        entity_type="agent",
        entity_id=agent.id,
        memory_id=mem1_id,
        memory_category="facts",
        memory_type="semantic_fact",
        content="The user prefers Python for coding tasks.",
        importance_score=0.8,
    )
    memory2 = AgentMemory(
        ecosystem_id=test_ecosystem.id,
        entity_type="agent",
        entity_id=agent.id,
        memory_id=mem2_id,
        memory_category="preferences",
        memory_type="semantic_fact",
        content="The user works on a Mac.",
        importance_score=0.6,
    )
    db.add_all([memory1, memory2])

    # Add a memory link
    link = MemoryLink(
        source_memory_id=mem1_id,
        target_memory_id=mem2_id,
        link_type="related",
        strength=0.7,
    )
    db.add(link)

    # Add tool config
    tool_config = AgentToolConfig(
        agent_id=agent.id,
        tool_name="web_search",
        is_enabled=True,
        config_overrides={"max_results": 10},
    )
    db.add(tool_config)

    db.commit()
    db.refresh(agent)

    yield agent

    # Cleanup
    db.query(MemoryLink).filter(MemoryLink.source_memory_id.in_([mem1_id, mem2_id])).delete()
    db.query(AgentMemory).filter(AgentMemory.entity_id == agent.id).delete()
    db.query(AgentToolConfig).filter(AgentToolConfig.agent_id == agent.id).delete()
    db.delete(agent)
    db.commit()


@pytest.fixture
def organization(db: Session, admin_ecosystem: Ecosystem):
    """Create test organization identity."""
    uid = unique_id()
    org = OrganizationIdentity(
        org_id=f"test-org-{uid}",
        public_key_b64=f"test-public-key-{uid}",
        private_key_b64=f"test-private-key-{uid}",
        is_root_instance=True,
        our_env_role="production",
        our_env_name="Production",
    )
    db.add(org)
    db.commit()
    yield org
    db.delete(org)
    db.commit()


@pytest.fixture
def linked_peer(db: Session, organization: OrganizationIdentity):
    """Create a linked environment peer."""
    uid = unique_id()
    peer = FederatedPeer(
        instance_id=f"dev-instance-{uid}",
        base_url=f"https://dev-{uid}.example.com",
        public_key=f"dev-public-key-{uid}",
        display_name="Dev Environment",
        trust_level="trusted",
        is_linked_environment=True,
        linked_org_id=organization.org_id,
        linked_env_role="development",
        linked_env_name="Development",
        linked_allow_agent_migration=True,
        linked_allow_data_sync=True,
        linked_allow_config_push=True,
        linked_allow_schema_compare=True,
        is_reachable=True,
    )
    db.add(peer)
    db.commit()
    yield peer
    db.delete(peer)
    db.commit()


@pytest.fixture
def env_ops_service(db: Session, test_ecosystem: Ecosystem, admin_ecosystem: Ecosystem):
    """Create environment operations service.

    Note: admin_ecosystem is required because EnvironmentOperationsService
    uses PlatformInstanceService which requires admin ecosystem to exist.
    """
    return EnvironmentOperationsService(db, test_ecosystem.id)


# =============================================================================
# Agent Export Tests
# =============================================================================

class TestAgentExport:
    """Tests for agent export functionality."""

    def test_export_agent_success(self, db, test_agent, env_ops_service):
        """Test successful agent export."""
        export_data, error = env_ops_service.export_agent(
            agent_slug=test_agent.slug,
            include_memories=True,
            include_tool_configs=True,
        )

        assert error is None
        assert export_data is not None
        assert export_data.slug == test_agent.slug
        assert export_data.name == test_agent.name
        assert export_data.persona == test_agent.persona
        assert export_data.model == test_agent.model
        assert export_data.provider == test_agent.provider
        assert "chat" in export_data.capabilities
        assert len(export_data.memories) == 2
        assert len(export_data.memory_links) == 1
        assert len(export_data.tool_configs) == 1

    def test_export_agent_not_found(self, env_ops_service):
        """Test export of non-existent agent."""
        export_data, error = env_ops_service.export_agent(
            agent_slug="nonexistent-agent",
        )

        assert export_data is None
        assert "not found" in error.lower()

    def test_export_agent_without_memories(self, db, test_agent, env_ops_service):
        """Test export without memories."""
        export_data, error = env_ops_service.export_agent(
            agent_slug=test_agent.slug,
            include_memories=False,
        )

        assert error is None
        assert export_data is not None
        assert len(export_data.memories) == 0
        assert len(export_data.memory_links) == 0

    def test_export_agent_to_json(self, db, test_agent, test_ecosystem, admin_ecosystem):
        """Test JSON export function."""
        json_str, error = export_agent_to_json(
            db=db,
            ecosystem_id=test_ecosystem.id,
            agent_slug=test_agent.slug,
        )

        assert error is None
        assert json_str is not None

        # Verify JSON is valid
        data = json.loads(json_str)
        assert data["slug"] == test_agent.slug
        assert data["name"] == test_agent.name


# =============================================================================
# Agent Import Tests
# =============================================================================

class TestAgentImport:
    """Tests for agent import functionality."""

    def test_import_agent_success(self, db, test_ecosystem, env_ops_service):
        """Test successful agent import."""
        export_data = AgentExportData(
            slug="imported-agent",
            name="Imported Agent",
            persona="An imported test agent",
            instructions="You are an imported agent.",
            model="gpt-4",
            provider="openai",
            capabilities=["chat"],
            tools=[],
            exported_at=datetime.now(timezone.utc).isoformat(),
            exported_from_instance_id="source-instance",
            exported_from_ecosystem_slug="source-eco",
        )

        result = env_ops_service.import_agent(export_data)

        assert result.success is True
        assert result.created_agent_id is not None
        assert result.error is None

        # Verify agent was created
        agent = db.query(Agent).filter(Agent.slug == "imported-agent").first()
        assert agent is not None
        assert agent.name == "Imported Agent"

        # Cleanup
        db.delete(agent)
        db.commit()

    def test_import_agent_with_memories(self, db, test_ecosystem, env_ops_service):
        """Test import with memories."""
        export_data = AgentExportData(
            slug="agent-with-memories",
            name="Agent With Memories",
            exported_at=datetime.now(timezone.utc).isoformat(),
            exported_from_instance_id="source-instance",
            exported_from_ecosystem_slug="source-eco",
            memories=[
                {
                    "memory_id": "old-mem-1",
                    "memory_category": "facts",
                    "memory_type": "semantic_fact",
                    "content": "Important fact to remember.",
                    "importance_score": 0.9,
                },
            ],
        )

        result = env_ops_service.import_agent(export_data)

        assert result.success is True
        assert result.memories_migrated == 1

        # Verify memory was created
        agent = db.query(Agent).filter(Agent.slug == "agent-with-memories").first()
        memories = db.query(AgentMemory).filter(
            AgentMemory.entity_id == agent.id,
            AgentMemory.entity_type == "agent",
        ).all()
        assert len(memories) == 1
        assert memories[0].content == "Important fact to remember."

        # Cleanup
        db.query(AgentMemory).filter(AgentMemory.entity_id == agent.id).delete()
        db.delete(agent)
        db.commit()

    def test_import_agent_duplicate_slug(self, db, test_agent, env_ops_service):
        """Test import with duplicate slug fails without overwrite."""
        export_data = AgentExportData(
            slug=test_agent.slug,  # Same as existing agent
            name="Duplicate Agent",
            exported_at=datetime.now(timezone.utc).isoformat(),
            exported_from_instance_id="source-instance",
            exported_from_ecosystem_slug="source-eco",
        )

        result = env_ops_service.import_agent(export_data, overwrite_existing=False)

        assert result.success is False
        assert "already exists" in result.error

    def test_import_agent_with_suffix(self, db, test_agent, env_ops_service):
        """Test import with slug suffix."""
        export_data = AgentExportData(
            slug=test_agent.slug,
            name="Agent Copy",
            exported_at=datetime.now(timezone.utc).isoformat(),
            exported_from_instance_id="source-instance",
            exported_from_ecosystem_slug="source-eco",
        )

        result = env_ops_service.import_agent(export_data, slug_suffix="-copy")

        assert result.success is True
        assert result.agent_slug == f"{test_agent.slug}-copy"

        # Cleanup
        agent = db.query(Agent).filter(Agent.slug == f"{test_agent.slug}-copy").first()
        db.delete(agent)
        db.commit()

    def test_import_from_json(self, db, test_ecosystem, admin_ecosystem):
        """Test importing from JSON string."""
        uid = unique_id()
        json_data = json.dumps({
            "slug": f"json-import-agent-{uid}",
            "name": "JSON Import Agent",
            "persona": None,
            "instructions": None,
            "model": None,
            "provider": None,
            "capabilities": [],
            "tools": [],
            "confidence": 0.85,
            "memory_scope": "all",
            "response_format": None,
            "listed": False,
            "featured": False,
            "access_level": "inherit",
            "access_config": {},
            "chat_policy": "disabled",
            "chat_rate_limits": {"per_hour": 10, "per_day": 100},
            "fork_policy": "disabled",
            "embed_policy": "disabled",
            "public_description": None,
            "tags": [],
            "avatar_url": None,
            "avatar_config": {},
            "avatar_enabled": False,
            "settings": {},
            "tool_prompt_template": None,
            "lifecycle_enabled": False,
            "lifespan_days": None,
            "ap_federation_enabled": True,
            "ap_auto_publish_posts": True,
            "ap_auto_publish_summaries": False,
            "tool_configs": [],
            "memories": [],
            "memory_links": [],
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "exported_from_instance_id": "test",
            "exported_from_ecosystem_slug": "test",
            "export_version": "1.0",
            "email": None,
        })

        result = import_agent_from_json(db, test_ecosystem.id, json_data)

        assert result.success is True

        # Cleanup
        agent = db.query(Agent).filter(Agent.slug == f"json-import-agent-{uid}").first()
        if agent:
            db.delete(agent)
            db.commit()


# =============================================================================
# Linked Peer Validation Tests
# =============================================================================

class TestLinkedPeerValidation:
    """Tests for linked peer validation."""

    def test_get_linked_peer_success(self, db, linked_peer, organization, env_ops_service):
        """Test getting a valid linked peer."""
        peer, error = env_ops_service._get_linked_peer(linked_peer.instance_id)

        assert peer is not None
        assert error is None
        assert peer.instance_id == linked_peer.instance_id

    def test_get_linked_peer_not_found(self, env_ops_service):
        """Test peer not found."""
        peer, error = env_ops_service._get_linked_peer("nonexistent-peer")

        assert peer is None
        assert "not found" in error.lower()

    def test_get_linked_peer_not_linked(self, db, env_ops_service):
        """Test peer that is not a linked environment."""
        uid = unique_id()
        # Create non-linked peer
        peer = FederatedPeer(
            instance_id=f"unlinked-peer-{uid}",
            base_url=f"https://unlinked-{uid}.example.com",
            public_key=f"key-{uid}",
            trust_level="trusted",
            is_linked_environment=False,
        )
        db.add(peer)
        db.commit()

        result_peer, error = env_ops_service._get_linked_peer(f"unlinked-peer-{uid}")

        assert result_peer is None
        assert "not a linked environment" in error.lower()

        # Cleanup
        db.delete(peer)
        db.commit()


# =============================================================================
# Schema Comparison Tests
# =============================================================================

class TestSchemaComparison:
    """Tests for schema comparison functionality."""

    def test_get_local_schema_info(self, env_ops_service):
        """Test getting local schema information."""
        schema_info = env_ops_service.get_local_schema_info()

        assert "tables" in schema_info
        assert "table_count" in schema_info
        assert schema_info["table_count"] > 0

        # Check some expected tables exist
        assert "agents" in schema_info["tables"]
        assert "ecosystems" in schema_info["tables"]
        assert "conversations" in schema_info["tables"]

        # Check table has columns
        agent_table = schema_info["tables"]["agents"]
        assert "columns" in agent_table
        assert len(agent_table["columns"]) > 0

        # Check column structure
        col_names = [c["name"] for c in agent_table["columns"]]
        assert "id" in col_names
        assert "slug" in col_names
        assert "name" in col_names


# =============================================================================
# Integration Tests
# =============================================================================

class TestRoundTripMigration:
    """Tests for full export/import round trip."""

    def test_full_round_trip(self, db, test_agent, test_ecosystem, admin_ecosystem):
        """Test exporting and reimporting an agent."""
        service = EnvironmentOperationsService(db, test_ecosystem.id)

        # Export
        export_data, error = service.export_agent(
            agent_slug=test_agent.slug,
            include_memories=True,
            include_tool_configs=True,
        )

        assert error is None

        # Import with different slug
        result = service.import_agent(
            export_data=export_data,
            slug_suffix="-roundtrip",
        )

        assert result.success is True
        assert result.memories_migrated == 2
        assert result.memory_links_migrated == 1

        # Verify imported agent matches original
        imported = db.query(Agent).filter(
            Agent.slug == f"{test_agent.slug}-roundtrip"
        ).first()

        assert imported is not None
        assert imported.name == test_agent.name
        assert imported.persona == test_agent.persona
        assert imported.model == test_agent.model

        # Cleanup
        db.query(MemoryLink).filter(
            MemoryLink.source_memory_id.in_(
                db.query(AgentMemory.memory_id).filter(
                    AgentMemory.entity_id == imported.id
                )
            )
        ).delete(synchronize_session=False)
        db.query(AgentMemory).filter(AgentMemory.entity_id == imported.id).delete()
        db.query(AgentToolConfig).filter(AgentToolConfig.agent_id == imported.id).delete()
        db.delete(imported)
        db.commit()
