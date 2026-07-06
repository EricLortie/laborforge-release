"""
Memory System Integration Tests

Tests for the LaborForge memory system including:
- Memory store operations (put, get, search)
- Memory consolidation service
- Memory extraction from conversations
- API endpoints for memory management
"""
import pytest
import uuid
from datetime import datetime, timezone

from modules.conversations.memory_store import LaborForgeMemoryStore, get_memory_store
from modules.services.memory_consolidation_service import MemoryConsolidationService
from modules.models import AgentMemory, Ecosystem, Agent


class TestMemoryStore:
    """Tests for LaborForgeMemoryStore operations."""

    def test_put_and_get_memory(self, db, ecosystem):
        """Test saving and retrieving a memory."""
        store = get_memory_store(db, ecosystem_id=ecosystem.id)

        # Create namespace
        namespace = (ecosystem.id, "agent", 1, "facts")
        memory_id = str(uuid.uuid4())

        # Save memory
        store.put(
            namespace,
            memory_id,
            {
                "text": "The user prefers dark mode interfaces.",
                "importance": 0.7
            }
        )

        # Retrieve memory
        result = store.get(namespace, memory_id)

        assert result is not None
        assert result["text"] == "The user prefers dark mode interfaces."
        assert result["importance"] == 0.7
        assert result["accessed_count"] == 1  # Access count incremented on get

    def test_memory_search(self, db, ecosystem):
        """Test semantic search for memories."""
        store = get_memory_store(db, ecosystem_id=ecosystem.id)
        namespace = (ecosystem.id, "agent", 1, "preferences")

        # Save multiple memories
        memories = [
            ("User enjoys Italian cuisine, especially pasta", 0.8),
            ("User works remotely from home office", 0.6),
            ("User prefers video calls over audio-only", 0.7),
        ]

        for text, importance in memories:
            store.put(
                namespace,
                str(uuid.uuid4()),
                {"text": text, "importance": importance}
            )

        # Search for food-related memories
        results = store.search(namespace, query="What food does the user like?", limit=5)

        assert len(results) > 0
        # The Italian cuisine memory should rank highest for food query
        assert "cuisine" in results[0]["text"].lower() or "pasta" in results[0]["text"].lower()

    def test_memory_with_conversation_provenance(self, db, ecosystem):
        """Test that source_conversation_id is properly tracked."""
        store = get_memory_store(db, ecosystem_id=ecosystem.id)
        namespace = (ecosystem.id, "agent", 1, "context")
        memory_id = str(uuid.uuid4())

        # Save memory with conversation context
        store.put(
            namespace,
            memory_id,
            {"text": "User mentioned project deadline is Friday", "importance": 0.9},
            source_conversation_id=123
        )

        # Verify provenance is stored
        memory = db.query(AgentMemory).filter(
            AgentMemory.memory_id == memory_id
        ).first()

        assert memory is not None
        assert memory.source_conversation_id == 123

    def test_memory_delete(self, db, ecosystem):
        """Test memory deletion."""
        store = get_memory_store(db, ecosystem_id=ecosystem.id)
        namespace = (ecosystem.id, "agent", 1, "facts")
        memory_id = str(uuid.uuid4())

        # Save and then delete
        store.put(namespace, memory_id, {"text": "Temporary memory", "importance": 0.3})
        assert store.get(namespace, memory_id) is not None

        deleted = store.delete(namespace, memory_id)

        assert deleted is True
        assert store.get(namespace, memory_id) is None

    def test_find_similar_memories(self, db, ecosystem):
        """Test finding similar/duplicate memories."""
        store = get_memory_store(db, ecosystem_id=ecosystem.id)
        namespace = (ecosystem.id, "agent", 1, "facts")

        # Save a memory
        store.put(
            namespace,
            str(uuid.uuid4()),
            {"text": "User's favorite color is blue", "importance": 0.5}
        )

        # Find similar memories
        similar = store.find_similar_memories(
            namespace,
            content="The user prefers the color blue",
            similarity_threshold=0.7
        )

        # Should find the existing memory as similar
        assert len(similar) >= 1
        assert similar[0]["similarity"] >= 0.7


class TestMemoryConsolidation:
    """Tests for memory consolidation service."""

    def test_find_duplicate_groups(self, db, ecosystem):
        """Test finding groups of duplicate memories."""
        store = get_memory_store(db, ecosystem_id=ecosystem.id)
        namespace = (ecosystem.id, "agent", 1, "facts")

        # Save near-duplicate memories
        store.put(
            namespace,
            str(uuid.uuid4()),
            {"text": "User likes coffee in the morning", "importance": 0.6}
        )
        store.put(
            namespace,
            str(uuid.uuid4()),
            {"text": "User enjoys morning coffee", "importance": 0.5}
        )
        store.put(
            namespace,
            str(uuid.uuid4()),
            {"text": "User prefers tea in the afternoon", "importance": 0.6}
        )

        service = MemoryConsolidationService(db)
        groups = service.find_duplicate_groups(
            ecosystem_id=ecosystem.id,
            entity_type="agent",
            entity_id=1,
            category="facts",
            similarity_threshold=0.75
        )

        # Should find at least one group of similar coffee memories
        assert len(groups) >= 1

    def test_merge_memory_group(self, db, ecosystem):
        """Test merging a group of similar memories."""
        store = get_memory_store(db, ecosystem_id=ecosystem.id)
        namespace = (ecosystem.id, "agent", 2, "facts")

        # Save memories to merge
        id1 = str(uuid.uuid4())
        id2 = str(uuid.uuid4())

        store.put(namespace, id1, {"text": "Memory one", "importance": 0.5})
        store.put(namespace, id2, {"text": "Memory two (similar)", "importance": 0.8})

        group = [
            {"memory_id": id1, "content": "Memory one", "importance": 0.5,
             "created_at": datetime.now(timezone.utc).isoformat(), "is_primary": True},
            {"memory_id": id2, "content": "Memory two (similar)", "importance": 0.8,
             "created_at": datetime.now(timezone.utc).isoformat(), "is_primary": False}
        ]

        service = MemoryConsolidationService(db)
        result = service.merge_memory_group(group, strategy="keep_highest_importance")

        assert result["merged"] == 1
        assert result["deleted"] == 1
        # The kept memory should have the highest importance
        assert result["new_importance"] == 0.8

    def test_prune_old_low_importance(self, db, ecosystem):
        """Test pruning old low-importance memories."""
        # Create an old low-importance memory directly
        old_memory = AgentMemory(
            ecosystem_id=ecosystem.id,
            entity_type="agent",
            entity_id=3,
            memory_category="facts",
            memory_id=str(uuid.uuid4()),
            content="Old unimportant memory",
            importance_score=0.1,  # Very low importance
            embedding="[]",
        )
        old_memory.created_at = datetime(2020, 1, 1, tzinfo=timezone.utc)  # Old
        db.add(old_memory)
        db.commit()

        service = MemoryConsolidationService(db)
        result = service.prune_old_low_importance(
            ecosystem_id=ecosystem.id,
            entity_type="agent",
            entity_id=3
        )

        assert result["deleted"] >= 1


class TestMemoryAPI:
    """Tests for memory API endpoints."""

    def test_list_memories_endpoint(self, client, ecosystem, auth_headers):
        """Test listing memories via API."""
        response = client.get(
            "/api/memories",
            headers={**auth_headers, "X-Ecosystem-ID": str(ecosystem.id)}
        )

        assert response.status_code == 200
        assert isinstance(response.json(), list)

    def test_create_memory_endpoint(self, client, ecosystem, auth_headers, db):
        """Test creating a memory via API."""
        # First create an agent for the memory
        agent = db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem.id
        ).first()

        if not agent:
            pytest.skip("No agent available for test")

        response = client.post(
            "/api/memories",
            headers={**auth_headers, "X-Ecosystem-ID": str(ecosystem.id)},
            json={
                "entity_type": "agent",
                "entity_id": agent.id,
                "category": "facts",
                "content": "Test memory from API",
                "importance": 0.7
            }
        )

        assert response.status_code == 201
        data = response.json()
        assert data["content"] == "Test memory from API"
        assert data["importance_score"] == 0.7

    def test_search_memories_endpoint(self, client, ecosystem, auth_headers, db):
        """Test semantic search via API."""
        agent = db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem.id
        ).first()

        if not agent:
            pytest.skip("No agent available for test")

        response = client.post(
            "/api/memories/search",
            headers={**auth_headers, "X-Ecosystem-ID": str(ecosystem.id)},
            json={
                "query": "test search query",
                "entity_type": "agent",
                "entity_id": agent.id,
                "category": "facts",
                "limit": 5
            }
        )

        assert response.status_code == 200
        assert isinstance(response.json(), list)

    def test_memory_stats_endpoint(self, client, ecosystem, auth_headers):
        """Test memory statistics endpoint."""
        response = client.get(
            "/api/memories/stats",
            headers={**auth_headers, "X-Ecosystem-ID": str(ecosystem.id)}
        )

        assert response.status_code == 200
        data = response.json()
        assert "total_memories" in data
        assert "by_category" in data

    def test_filter_by_conversation_id(self, client, ecosystem, auth_headers):
        """Test filtering memories by source_conversation_id."""
        response = client.get(
            "/api/memories?source_conversation_id=999",
            headers={**auth_headers, "X-Ecosystem-ID": str(ecosystem.id)}
        )

        assert response.status_code == 200
        # Should return empty list (no memories with that conversation ID)
        assert isinstance(response.json(), list)
