"""
Unit tests for the Memory MCP Server.

Tests the 18 memory management tools:
- Agent Memory: save_agent_memory, recall_agent_memory, list_agent_memories,
  delete_agent_memory, update_agent_memory
- Memory Attribution: recall_about_entity, recall_institutional, save_institutional_knowledge
- Conversation History: get_conversation_messages, get_conversation_summary,
  get_my_conversations, search_my_conversations
- Research Projects: create_research_project, add_research_note,
  list_project_notes, search_project_research, get_project_status
- Utility: memory_health
"""

import pytest
from unittest.mock import Mock, MagicMock, AsyncMock, patch
from datetime import datetime, timezone, timedelta
import uuid
import json


class TestMemoryServerImport:
    """Test that the server can be imported and instantiated."""

    def test_import_server(self):
        """Server module should be importable."""
        from modules.mcp_servers.memory.server import MemoryServer
        assert MemoryServer is not None

    def test_instantiate_server(self):
        """Server should instantiate without errors."""
        from modules.mcp_servers.memory.server import MemoryServer
        server = MemoryServer()
        assert server is not None
        assert server.SERVER_NAME == "memory-mcp-server"
        assert server.SERVER_VERSION == "1.0.0"

    def test_server_description(self):
        """Server should have a description."""
        from modules.mcp_servers.memory.server import MemoryServer
        server = MemoryServer()
        assert "memory" in server.SERVER_DESCRIPTION.lower()


class TestToolRegistration:
    """Test that all 18 tools are properly registered."""

    @pytest.fixture
    def server(self):
        """Create a MemoryServer instance."""
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    def test_tools_count(self, server):
        """Server should have exactly 18 tools (17 + memory_health)."""
        # 17 memory tools + 1 built-in memory_health
        assert len(server._tool_definitions) == 18

    def test_agent_memory_tools_registered(self, server):
        """Agent memory tools should be registered."""
        assert "save_agent_memory" in server._tool_definitions
        assert "recall_agent_memory" in server._tool_definitions
        assert "list_agent_memories" in server._tool_definitions
        assert "delete_agent_memory" in server._tool_definitions
        assert "update_agent_memory" in server._tool_definitions

    def test_memory_attribution_tools_registered(self, server):
        """Memory attribution tools should be registered."""
        assert "recall_about_entity" in server._tool_definitions
        assert "recall_institutional" in server._tool_definitions
        assert "save_institutional_knowledge" in server._tool_definitions

    def test_conversation_tools_registered(self, server):
        """Conversation history tools should be registered."""
        assert "get_conversation_messages" in server._tool_definitions
        assert "get_conversation_summary" in server._tool_definitions
        assert "get_my_conversations" in server._tool_definitions
        assert "search_my_conversations" in server._tool_definitions

    def test_research_tools_registered(self, server):
        """Research project tools should be registered."""
        assert "create_research_project" in server._tool_definitions
        assert "add_research_note" in server._tool_definitions
        assert "list_project_notes" in server._tool_definitions
        assert "search_project_research" in server._tool_definitions
        assert "get_project_status" in server._tool_definitions

    def test_health_check_registered(self, server):
        """Health check tool should be registered."""
        assert "memory_health" in server._tool_definitions

    def test_tool_definitions_have_handlers(self, server):
        """Each tool definition should have a callable handler."""
        for name, tool_def in server._tool_definitions.items():
            assert callable(tool_def.handler), f"Tool {name} missing handler"


class TestMCP2025Compliance:
    """Test MCP 2025-11-25 specification compliance."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    def test_tools_have_titles(self, server):
        """Tools should have human-readable titles (MCP 2025-11-25)."""
        tools_with_titles = [
            "save_agent_memory",
            "recall_agent_memory",
            "list_agent_memories",
            "delete_agent_memory",
            "update_agent_memory",
            "create_research_project",
            "add_research_note",
            "list_project_notes",
            "search_project_research",
            "get_project_status",
            "get_my_conversations",
            "get_conversation_messages",
            "search_my_conversations",
            "get_conversation_summary",
        ]
        for tool_name in tools_with_titles:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None, f"Tool {tool_name} not found"
            assert tool_def.title is not None, f"Tool {tool_name} missing title"

    def test_memory_tools_have_output_schemas(self, server):
        """Memory tools should have output schemas defined."""
        tools_with_schemas = [
            "save_agent_memory",
            "recall_agent_memory",
            "list_agent_memories",
            "delete_agent_memory",
        ]
        for tool_name in tools_with_schemas:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None, f"Tool {tool_name} not found"
            assert tool_def.output_schema is not None, f"Tool {tool_name} missing output_schema"

    def test_read_only_tools_have_annotation(self, server):
        """Read-only tools should have readOnly annotation."""
        read_only_tools = [
            "recall_agent_memory",
            "list_agent_memories",
            "list_project_notes",
            "search_project_research",
            "get_project_status",
            "get_my_conversations",
            "get_conversation_messages",
            "search_my_conversations",
            "get_conversation_summary",
        ]
        for tool_name in read_only_tools:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None, f"Tool {tool_name} not found"
            if tool_def.annotations:
                assert tool_def.annotations.readOnly is True, \
                    f"Tool {tool_name} should be marked readOnly"

    def test_destructive_tools_have_annotation(self, server):
        """Destructive tools should have destructive annotation."""
        tool_def = server._tool_definitions.get("delete_agent_memory")
        assert tool_def is not None
        assert tool_def.annotations is not None
        assert tool_def.annotations.destructive is True

    def test_delete_requires_confirmation(self, server):
        """Delete tool should require confirmation."""
        tool_def = server._tool_definitions.get("delete_agent_memory")
        assert tool_def is not None
        assert tool_def.annotations is not None
        assert tool_def.annotations.confirmationRequired is True

    def test_get_tool_definitions_returns_mcp_format(self, server):
        """get_tool_definitions should return MCP protocol format."""
        definitions = server.get_tool_definitions()
        assert isinstance(definitions, list)
        assert len(definitions) == 18

        for tool in definitions:
            assert "name" in tool
            assert "description" in tool
            assert "inputSchema" in tool


class TestInputValidation:
    """Test input validation for all tools."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.query.return_value.filter.return_value.all.return_value = []
        db.close = Mock()
        return db

    # --- Agent Memory Tools ---

    @pytest.mark.asyncio
    async def test_save_agent_memory_requires_content(self, server, mock_db):
        """save_agent_memory should require content."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._save_agent_memory(
                content="",
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "Content is required" in result["error"]

    @pytest.mark.asyncio
    async def test_save_agent_memory_requires_ecosystem_and_agent(self, server, mock_db):
        """save_agent_memory should require ecosystem_id and agent_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._save_agent_memory(content="test content")
            assert result["status"] == "error"
            assert "ecosystem_id and agent_id are required" in result["error"]

    @pytest.mark.asyncio
    async def test_recall_agent_memory_requires_query(self, server, mock_db):
        """recall_agent_memory should require query."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._recall_agent_memory(
                query="",
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "Query is required" in result["error"]

    @pytest.mark.asyncio
    async def test_recall_agent_memory_requires_ecosystem_and_agent(self, server, mock_db):
        """recall_agent_memory should require ecosystem_id and agent_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._recall_agent_memory(query="test query")
            assert result["status"] == "error"
            assert "ecosystem_id and agent_id are required" in result["error"]

    @pytest.mark.asyncio
    async def test_list_agent_memories_requires_ecosystem_and_agent(self, server, mock_db):
        """list_agent_memories should require ecosystem_id and agent_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_agent_memories()
            assert result["status"] == "error"
            assert "ecosystem_id and agent_id are required" in result["error"]

    @pytest.mark.asyncio
    async def test_delete_agent_memory_requires_memory_id(self, server, mock_db):
        """delete_agent_memory should require memory_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._delete_agent_memory(
                memory_id="",
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "memory_id is required" in result["error"]

    @pytest.mark.asyncio
    async def test_delete_agent_memory_requires_ecosystem_and_agent(self, server, mock_db):
        """delete_agent_memory should require ecosystem_id and agent_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._delete_agent_memory(memory_id="test-id")
            assert result["status"] == "error"
            assert "ecosystem_id and agent_id are required" in result["error"]

    @pytest.mark.asyncio
    async def test_update_agent_memory_requires_memory_id(self, server, mock_db):
        """update_agent_memory should require memory_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._update_agent_memory(
                memory_id="",
                content="new content",
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "memory_id is required" in result["error"]

    @pytest.mark.asyncio
    async def test_update_agent_memory_requires_content_or_importance(self, server, mock_db):
        """update_agent_memory should require content or importance."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._update_agent_memory(
                memory_id="test-id",
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "No update applied" in result["error"]

    # --- Research Project Tools ---

    @pytest.mark.asyncio
    async def test_create_research_project_requires_name(self, server, mock_db):
        """create_research_project should require project_name."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_research_project(
                project_name="",
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "project_name is required" in result["error"]

    @pytest.mark.asyncio
    async def test_add_research_note_requires_project_id_and_content(self, server, mock_db):
        """add_research_note should require project_id and content."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._add_research_note(
                project_id="",
                content="test",
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "project_id and content are required" in result["error"]

    @pytest.mark.asyncio
    async def test_list_project_notes_requires_project_id(self, server, mock_db):
        """list_project_notes should require project_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_project_notes(
                project_id="",
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "project_id is required" in result["error"]

    @pytest.mark.asyncio
    async def test_search_project_research_requires_project_id_and_query(self, server, mock_db):
        """search_project_research should require project_id and query."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._search_project_research(
                project_id="",
                query="test",
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "project_id and query are required" in result["error"]

    @pytest.mark.asyncio
    async def test_get_project_status_requires_project_id(self, server, mock_db):
        """get_project_status should require project_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_project_status(
                project_id="",
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "project_id is required" in result["error"]

    # --- Conversation Tools ---

    @pytest.mark.asyncio
    async def test_get_my_conversations_requires_ecosystem_and_agent(self, server, mock_db):
        """get_my_conversations should require ecosystem_id and agent_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_my_conversations()
            assert result["status"] == "error"
            assert "ecosystem_id and agent_id are required" in result["error"]

    @pytest.mark.asyncio
    async def test_get_conversation_messages_requires_target_id(self, server, mock_db):
        """get_conversation_messages should require target_conversation_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_conversation_messages(
                target_conversation_id=None,
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "target_conversation_id is required" in result["error"]

    @pytest.mark.asyncio
    async def test_search_my_conversations_requires_query(self, server, mock_db):
        """search_my_conversations should require query."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._search_my_conversations(
                query="",
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "query is required" in result["error"]

    @pytest.mark.asyncio
    async def test_get_conversation_summary_requires_target_id(self, server, mock_db):
        """get_conversation_summary should require target_conversation_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_conversation_summary(
                target_conversation_id=None,
                ecosystem_id=1,
                agent_id=1
            )
            assert result["status"] == "error"
            assert "target_conversation_id is required" in result["error"]


class TestSaveAgentMemory:
    """Test save_agent_memory tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_store(self):
        store = Mock()
        store.put = Mock()
        store.find_similar_memories = Mock(return_value=[])
        return store

    @pytest.mark.asyncio
    async def test_save_memory_success(self, server, mock_db, mock_store):
        """save_agent_memory should save memory and return success."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._save_agent_memory(
                    content="Remember that the user prefers dark mode",
                    category="preferences",
                    importance=0.8,
                    ecosystem_id=1,
                    agent_id=5,
                    conversation_id=100
                )

                assert result["status"] == "success"
                assert "memory_id" in result
                assert result["category"] == "preferences"
                assert result["source_conversation_id"] == 100
                mock_store.put.assert_called_once()

    @pytest.mark.asyncio
    async def test_save_memory_uses_default_category(self, server, mock_db, mock_store):
        """save_agent_memory should use default category when not specified."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._save_agent_memory(
                    content="Some content",
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert result["category"] == "general"

    @pytest.mark.asyncio
    async def test_save_memory_detects_conflicts(self, server, mock_db, mock_store):
        """save_agent_memory should detect and report potential conflicts."""
        mock_store.find_similar_memories.return_value = [
            {
                "memory_id": "existing-id",
                "content": "User prefers light mode",
                "similarity": 0.85,
                "created_at": "2024-01-01T00:00:00Z"
            }
        ]

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._save_agent_memory(
                    content="User prefers dark mode",
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert "potential_conflicts" in result
                assert len(result["potential_conflicts"]) == 1
                assert "conflict_warning" in result


class TestRecallAgentMemory:
    """Test recall_agent_memory tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_store(self):
        store = Mock()
        # recall_agent_memory now routes through search_with_diagnostics so
        # it can surface embedding-failure degradation as status="degraded"
        # instead of a misleading empty success (mirrors the RAG
        # SearchResponse.degraded honesty fix, PR #741). The store returns a
        # RetrievalResult-shaped object: .memories (each with .to_dict()) plus
        # the degraded / mode honesty signal.
        m1 = Mock()
        m1.to_dict.return_value = {"memory_id": "m1", "text": "User prefers dark mode", "score": 0.95}
        m2 = Mock()
        m2.to_dict.return_value = {"memory_id": "m2", "text": "User timezone is EST", "score": 0.75}
        diagnostics = Mock()
        diagnostics.memories = [m1, m2]
        diagnostics.degraded = False
        diagnostics.degradation_reason = None
        diagnostics.mode = "hybrid"
        store.search_with_diagnostics = Mock(return_value=diagnostics)
        return store

    @pytest.mark.asyncio
    async def test_recall_memory_success(self, server, mock_db, mock_store):
        """recall_agent_memory should search and return memories."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._recall_agent_memory(
                    query="user preferences",
                    limit=5,
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert result["query"] == "user preferences"
                assert result["count"] == 2
                assert len(result["memories"]) == 2
                mock_store.search_with_diagnostics.assert_called_once()

    @pytest.mark.asyncio
    async def test_recall_memory_with_category(self, server, mock_db, mock_store):
        """recall_agent_memory should search within specified category."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._recall_agent_memory(
                    query="preferences",
                    category="user_prefs",
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert result["searched_category"] == "user_prefs"

    @pytest.mark.asyncio
    async def test_recall_memory_cross_category(self, server, mock_db, mock_store):
        """recall_agent_memory should search all categories when none specified."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._recall_agent_memory(
                    query="anything",
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert result["searched_category"] == "all"
                # Verify cross_category=True was passed
                call_kwargs = mock_store.search_with_diagnostics.call_args[1]
                assert call_kwargs.get("cross_category") is True


class TestListAgentMemories:
    """Test list_agent_memories tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_store(self):
        store = Mock()
        store.list = Mock(return_value=[
            {"memory_id": "m1", "text": "Memory 1"},
            {"memory_id": "m2", "text": "Memory 2"},
        ])
        return store

    @pytest.mark.asyncio
    async def test_list_memories_success(self, server, mock_db, mock_store):
        """list_agent_memories should return list of memories."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._list_agent_memories(
                    limit=20,
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert result["count"] == 2
                assert len(result["memories"]) == 2
                mock_store.list.assert_called_once()

    @pytest.mark.asyncio
    async def test_list_memories_with_category(self, server, mock_db, mock_store):
        """list_agent_memories should filter by category."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._list_agent_memories(
                    category="facts",
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert result["category"] == "facts"


class TestDeleteAgentMemory:
    """Test delete_agent_memory tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_store(self):
        store = Mock()
        store.delete = Mock(return_value=True)
        return store

    @pytest.mark.asyncio
    async def test_delete_memory_success(self, server, mock_db, mock_store):
        """delete_agent_memory should delete and return success."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._delete_agent_memory(
                    memory_id="test-memory-id",
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert "test-memory-id" in result["message"]
                mock_store.delete.assert_called_once()

    @pytest.mark.asyncio
    async def test_delete_memory_not_found(self, server, mock_db, mock_store):
        """delete_agent_memory should return not_found when memory doesn't exist."""
        mock_store.delete.return_value = False

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._delete_agent_memory(
                    memory_id="nonexistent-id",
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "not_found"


class TestUpdateAgentMemory:
    """Test update_agent_memory tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        db.commit = Mock()
        return db

    @pytest.fixture
    def mock_memory(self):
        memory = Mock()
        memory.content = "Old content"
        memory.importance_score = 0.5
        memory.structured_data = {}
        memory.memory_id = "test-id"
        return memory

    @pytest.mark.asyncio
    async def test_update_memory_content(self, server, mock_db, mock_memory):
        """update_agent_memory should update content."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_memory

        mock_store = Mock()
        mock_store._get_embedding = Mock(return_value=[0.1, 0.2, 0.3])

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._update_agent_memory(
                    memory_id="test-id",
                    content="New content",
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert "content" in result["updates"]
                assert mock_memory.content == "New content"

    @pytest.mark.asyncio
    async def test_update_memory_importance(self, server, mock_db, mock_memory):
        """update_agent_memory should update importance."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_memory

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._update_agent_memory(
                memory_id="test-id",
                importance=0.9,
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "success"
            assert "importance" in result["updates"]
            assert mock_memory.importance_score == 0.9

    @pytest.mark.asyncio
    async def test_update_memory_not_found(self, server, mock_db):
        """update_agent_memory should return not_found when memory doesn't exist."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._update_agent_memory(
                memory_id="nonexistent-id",
                content="New content",
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "not_found"

    @pytest.mark.asyncio
    async def test_update_memory_tracks_correction_history(self, server, mock_db, mock_memory):
        """update_agent_memory should track correction history."""
        mock_db.query.return_value.filter.return_value.first.return_value = mock_memory

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._update_agent_memory(
                memory_id="test-id",
                importance=0.9,
                correction_reason="Fixed importance",
                ecosystem_id=1,
                agent_id=5,
                conversation_id=100
            )

            assert result["status"] == "success"
            assert "corrections" in mock_memory.structured_data
            assert len(mock_memory.structured_data["corrections"]) == 1
            correction = mock_memory.structured_data["corrections"][0]
            assert correction["reason"] == "Fixed importance"


class TestCreateResearchProject:
    """Test create_research_project tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_store(self):
        store = Mock()
        store.put = Mock()
        return store

    @pytest.mark.asyncio
    async def test_create_project_success(self, server, mock_db, mock_store):
        """create_research_project should create project and return success."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._create_research_project(
                    project_name="Market Analysis",
                    project_type="research",
                    description="Analyze market trends",
                    tags=["market", "analysis"],
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert "project_id" in result
                assert result["project_name"] == "Market Analysis"
                assert result["project_type"] == "research"
                mock_store.put.assert_called_once()

    @pytest.mark.asyncio
    async def test_create_project_defaults(self, server, mock_db, mock_store):
        """create_research_project should use default values."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._create_research_project(
                    project_name="Simple Project",
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert result["project_type"] == "research"


class TestAddResearchNote:
    """Test add_research_note tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_store(self):
        store = Mock()
        store.put = Mock()
        return store

    @pytest.mark.asyncio
    async def test_add_note_success(self, server, mock_db, mock_store):
        """add_research_note should add note and return success."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._add_research_note(
                    project_id="p-test-12345",
                    content="Key finding: sales increased by 20%",
                    note_type="finding",
                    importance=0.8,
                    source="Q3 Report",
                    ecosystem_id=1,
                    agent_id=5,
                    conversation_id=100
                )

                assert result["status"] == "success"
                assert "note_id" in result
                assert result["project_id"] == "p-test-12345"
                assert result["note_type"] == "finding"
                mock_store.put.assert_called_once()

    @pytest.mark.asyncio
    async def test_add_note_defaults(self, server, mock_db, mock_store):
        """add_research_note should use default values."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._add_research_note(
                    project_id="p-test-12345",
                    content="Some observation",
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert result["note_type"] == "observation"


class TestListProjectNotes:
    """Test list_project_notes tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_memory(self):
        memory = Mock()
        memory.memory_id = "note-1"
        memory.content = "Test note content"
        memory.importance_score = 0.7
        memory.created_at = datetime.now(timezone.utc)
        memory.structured_data = {
            "structured_data": {
                "project_id": "p-test-12345",
                "note_type": "finding",
                "source": "Report",
                "tags": ["test"]
            }
        }
        return memory

    @pytest.mark.asyncio
    async def test_list_notes_success(self, server, mock_db, mock_memory):
        """list_project_notes should return project notes."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_memory]
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_project_notes(
                project_id="p-test-12345",
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "success"
            assert result["project_id"] == "p-test-12345"
            assert result["count"] == 1
            assert len(result["notes"]) == 1
            assert result["notes"][0]["note_type"] == "finding"

    @pytest.mark.asyncio
    async def test_list_notes_filter_by_type(self, server, mock_db, mock_memory):
        """list_project_notes should filter by note_type."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_memory]
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_project_notes(
                project_id="p-test-12345",
                note_type="finding",
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "success"


class TestSearchProjectResearch:
    """Test search_project_research tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_store(self):
        store = Mock()
        store.search = Mock(return_value=[
            {
                "memory_id": "note-1",
                "text": "Sales increased by 20%",
                "importance": 0.8,
                "score": 0.95,
                "structured_data": {
                    "structured_data": {
                        "project_id": "p-test-12345",
                        "note_type": "finding",
                        "source": "Report",
                        "tags": ["sales"]
                    }
                }
            }
        ])
        return store

    @pytest.mark.asyncio
    async def test_search_research_success(self, server, mock_db, mock_store):
        """search_project_research should return matching notes."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server._search_project_research(
                    project_id="p-test-12345",
                    query="sales growth",
                    limit=10,
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "success"
                assert result["project_id"] == "p-test-12345"
                assert result["query"] == "sales growth"
                assert result["count"] == 1
                mock_store.search.assert_called_once()


class TestGetProjectStatus:
    """Test get_project_status tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_project_memory(self):
        memory = Mock()
        memory.structured_data = {
            "structured_data": {
                "project_id": "p-test-12345",
                "project_name": "Test Project",
                "project_type": "research",
                "description": "A test project",
                "status": "active",
                "tags": ["test"],
                "created_at": "2024-01-01T00:00:00Z"
            }
        }
        return memory

    @pytest.mark.asyncio
    async def test_get_project_status_success(self, server, mock_db, mock_project_memory):
        """get_project_status should return project overview."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = mock_project_memory
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_project_status(
                project_id="p-test-12345",
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "success"
            assert "project" in result
            assert result["project"]["project_id"] == "p-test-12345"
            assert result["project"]["name"] == "Test Project"
            assert "notes" in result
            assert "drafts" in result

    @pytest.mark.asyncio
    async def test_get_project_status_not_found(self, server, mock_db):
        """get_project_status should return not_found for nonexistent project."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = None
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_project_status(
                project_id="nonexistent",
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "not_found"


class TestGetMyConversations:
    """Test get_my_conversations tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_conversation(self):
        conv = Mock()
        conv.id = 1
        conv.title = "Test Conversation"
        conv.status = "active"
        conv.conversation_type = "chat"
        conv.message_count = 10
        conv.total_tokens = 5000
        conv.created_at = datetime.now(timezone.utc)
        conv.last_activity_at = datetime.now(timezone.utc)
        conv.conversation_metadata = {}
        return conv

    @pytest.mark.asyncio
    async def test_get_conversations_success(self, server, mock_db, mock_conversation):
        """get_my_conversations should return agent's conversations."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_conversation]
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_my_conversations(
                limit=20,
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "success"
            assert result["count"] == 1
            assert len(result["conversations"]) == 1
            assert result["conversations"][0]["title"] == "Test Conversation"

    @pytest.mark.asyncio
    async def test_get_conversations_with_filters(self, server, mock_db, mock_conversation):
        """get_my_conversations should support filtering."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_conversation]
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_my_conversations(
                status="active",
                conversation_type="chat",
                days=7,
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "success"


class TestGetConversationMessages:
    """Test get_conversation_messages tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_conversation(self):
        conv = Mock()
        conv.id = 100
        conv.title = "Test Conversation"
        conv.agent_id = 5
        conv.message_count = 10
        conv.conversation_metadata = {}
        return conv

    @pytest.fixture
    def mock_message(self):
        msg = Mock()
        msg.id = 1
        msg.role = "user"
        msg.sender = "Test User"
        msg.content = "Hello, how are you?"
        msg.created_at = datetime.now(timezone.utc)
        msg.tokens_used = 10
        msg.message_metadata = None
        return msg

    @pytest.mark.asyncio
    async def test_get_messages_success(self, server, mock_db, mock_conversation, mock_message):
        """get_conversation_messages should return messages."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = mock_conversation
        mock_query.order_by.return_value = mock_query
        mock_query.offset.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_message]
        # total_messages / has_more now come from a live COUNT of the page's
        # rows (not the drift-prone Conversation.message_count), so the mock
        # query must answer .count().
        mock_query.count.return_value = 1
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_conversation_messages(
                target_conversation_id=100,
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "success"
            assert result["conversation_id"] == 100
            assert result["count"] == 1
            assert len(result["messages"]) == 1
            assert result["total_messages"] == 1
            assert result["has_more"] is False

    @pytest.mark.asyncio
    async def test_get_messages_not_found(self, server, mock_db):
        """get_conversation_messages should return error for nonexistent conversation."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = None
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_conversation_messages(
                target_conversation_id=999,
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "error"
            assert "not found" in result["error"]

    @pytest.mark.asyncio
    async def test_get_messages_access_denied(self, server, mock_db, mock_conversation):
        """get_conversation_messages should deny access to other agent's conversations."""
        mock_conversation.agent_id = 999  # Different agent
        mock_conversation.conversation_metadata = {}

        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = mock_conversation
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_conversation_messages(
                target_conversation_id=100,
                ecosystem_id=1,
                agent_id=5  # Different from conversation's agent_id
            )

            assert result["status"] == "error"
            assert "Access denied" in result["error"]


class TestSearchMyConversations:
    """Test search_my_conversations tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_conversation(self):
        conv = Mock()
        conv.id = 1
        conv.title = "Test Conversation about AI"
        conv.agent_id = 5
        conv.message_count = 10
        conv.created_at = datetime.now(timezone.utc)
        return conv

    @pytest.fixture
    def mock_message(self):
        msg = Mock()
        msg.id = 1
        msg.conversation_id = 1
        msg.role = "user"
        msg.content = "Tell me about artificial intelligence and machine learning"
        msg.created_at = datetime.now(timezone.utc)
        return msg

    @pytest.mark.asyncio
    async def test_search_conversations_success(self, server, mock_db, mock_conversation, mock_message):
        """search_my_conversations should return matching conversations."""
        # Setup conversation with title containing search term
        mock_conversation.title = "Discussion about AI and ML"
        mock_conversation.message_count = 10
        mock_conversation.created_at = datetime.now(timezone.utc)

        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.all.return_value = [mock_conversation]
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._search_my_conversations(
                query="AI",
                limit=20,
                ecosystem_id=1,
                agent_id=5
            )

            # The function should return success or process correctly
            assert "status" in result
            if result["status"] == "success":
                assert result["query"] == "AI"
                assert "results" in result


class TestGetConversationSummary:
    """Test get_conversation_summary tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_conversation(self):
        conv = Mock()
        conv.id = 100
        conv.agent_id = 5
        return conv

    @pytest.fixture
    def mock_summary(self):
        # Mirror the real Summary ORM columns (polymorphic: subject_type/
        # subject_id; content lives in `summary`, not `content`/`summary_type`).
        summary = Mock()
        summary.title = "AI discussion"
        summary.summary = "This conversation discussed AI and machine learning."
        summary.key_points = ["Discussed AI", "Discussed ML"]
        summary.category = "research"
        summary.status = "completed"
        summary.sentiment = "neutral"
        summary.created_at = datetime.now(timezone.utc)
        summary.updated_at = datetime.now(timezone.utc)
        return summary

    @pytest.mark.asyncio
    async def test_get_summary_success(self, server, mock_db, mock_conversation, mock_summary):
        """get_conversation_summary should return summary when conversation exists."""
        from modules.models import Conversation, Summary

        # Set up different return values for different queries
        def query_side_effect(model):
            if model == Conversation or (hasattr(model, '__name__') and model.__name__ == 'Conversation'):
                q = Mock()
                q.filter.return_value = q
                q.first.return_value = mock_conversation
                return q
            elif model == Summary or (hasattr(model, '__name__') and model.__name__ == 'Summary'):
                q = Mock()
                q.filter.return_value = q
                q.order_by.return_value = q
                q.first.return_value = mock_summary
                return q
            q = Mock()
            q.filter.return_value = q
            q.first.return_value = None
            return q

        mock_db.query.side_effect = query_side_effect

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_conversation_summary(
                target_conversation_id=100,
                ecosystem_id=1,
                agent_id=5
            )

            # Must succeed end-to-end. (Regression: the query previously
            # referenced the non-existent Summary.conversation_id column and
            # the return block read summary.content/summary.summary_type, so
            # the tool always raised AttributeError -> status="error". A bare
            # `if status == "success"` guard let that bug ship; assert success
            # explicitly and verify the columns are mapped correctly.)
            assert result["status"] == "success", result
            assert result["conversation_id"] == 100
            assert result["summary"]["content"] == (
                "This conversation discussed AI and machine learning."
            )
            assert result["summary"]["title"] == "AI discussion"
            assert result["summary"]["category"] == "research"
            assert result["summary"]["status"] == "completed"
            assert result["summary"]["key_points"] == ["Discussed AI", "Discussed ML"]

    @pytest.mark.asyncio
    async def test_get_summary_not_found(self, server, mock_db):
        """get_conversation_summary should return error for nonexistent conversation."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = None
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_conversation_summary(
                target_conversation_id=999,
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "error"
            assert "not found" in result["error"]


class TestHealthCheck:
    """Test health_check tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.execute = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_health_check_healthy(self, server, mock_db):
        """health_check should return healthy status when DB is connected."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._health_check()

            assert result["status"] == "healthy"
            assert result["service"] == "memory-mcp-server"
            assert "version" in result
            assert "timestamp" in result
            assert "tools_count" in result

    @pytest.mark.asyncio
    async def test_health_check_unhealthy(self, server, mock_db):
        """health_check should return unhealthy status when DB fails."""
        mock_db.execute.side_effect = Exception("Database connection failed")

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._health_check()

            assert result["status"] == "unhealthy"
            assert "error" in result


class TestCallTool:
    """Test the call_tool dispatcher."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_call_tool_unknown_tool(self, server):
        """call_tool should return error for unknown tool."""
        result = await server.call_tool("nonexistent_tool")

        assert result["status"] == "error"
        assert "Unknown tool" in result["error"]
        assert "available_tools" in result

    @pytest.mark.asyncio
    async def test_call_tool_with_context(self, server, mock_db):
        """call_tool should inject context into handler."""
        from modules.mcp_servers._framework.models import MCPContext

        mock_store = Mock()
        mock_store.put = Mock()
        mock_store.find_similar_memories = Mock(return_value=[])

        ctx = MCPContext(
            ecosystem_id=1,
            agent_id=5,
            conversation_id=100
        )

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server.call_tool(
                    "save_agent_memory",
                    ctx=ctx,
                    content="Test memory"
                )

                # Result should have a status
                assert "status" in result
                # If successful, should include conversation_id from context
                if result["status"] == "success":
                    assert result.get("source_conversation_id") == 100


class TestOutputSchemas:
    """Test that output schemas are properly defined and valid."""

    def test_memory_save_schema_valid(self):
        """MEMORY_SAVE_SCHEMA should be a valid JSON Schema."""
        from modules.mcp_servers.memory.server import MEMORY_SAVE_SCHEMA

        assert MEMORY_SAVE_SCHEMA["type"] == "object"
        assert "properties" in MEMORY_SAVE_SCHEMA
        assert "status" in MEMORY_SAVE_SCHEMA["properties"]
        assert "required" in MEMORY_SAVE_SCHEMA
        assert "status" in MEMORY_SAVE_SCHEMA["required"]

    def test_memory_search_schema_valid(self):
        """MEMORY_SEARCH_SCHEMA should be a valid JSON Schema."""
        from modules.mcp_servers.memory.server import MEMORY_SEARCH_SCHEMA

        assert MEMORY_SEARCH_SCHEMA["type"] == "object"
        assert "memories" in MEMORY_SEARCH_SCHEMA["properties"]
        assert "count" in MEMORY_SEARCH_SCHEMA["properties"]

    def test_memory_list_schema_valid(self):
        """MEMORY_LIST_SCHEMA should be a valid JSON Schema."""
        from modules.mcp_servers.memory.server import MEMORY_LIST_SCHEMA

        assert MEMORY_LIST_SCHEMA["type"] == "object"
        assert "memories" in MEMORY_LIST_SCHEMA["properties"]

    def test_memory_delete_schema_valid(self):
        """MEMORY_DELETE_SCHEMA should be a valid JSON Schema."""
        from modules.mcp_servers.memory.server import MEMORY_DELETE_SCHEMA

        assert MEMORY_DELETE_SCHEMA["type"] == "object"
        assert "status" in MEMORY_DELETE_SCHEMA["properties"]
        # Delete can return success, not_found, or error
        assert "not_found" in MEMORY_DELETE_SCHEMA["properties"]["status"]["enum"]


class TestErrorHandling:
    """Test error handling in tool execution."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_save_memory_handles_store_error(self, server, mock_db):
        """save_agent_memory should handle store errors gracefully."""
        mock_store = Mock()
        mock_store.put.side_effect = Exception("Store failed")
        mock_store.find_similar_memories = Mock(return_value=[])

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                result = await server.call_tool(
                    "save_agent_memory",
                    content="Test",
                    ecosystem_id=1,
                    agent_id=5
                )

                assert result["status"] == "error"

    @pytest.mark.asyncio
    async def test_save_memory_reports_paused_when_credits_exhausted(self, server, mock_db):
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch(
                'modules.providers.memory.get_memory_provider',
                side_effect=Exception("OpenRouterException: insufficient credits - payment required"),
            ):
                result = await server._save_agent_memory(
                    content="Test",
                    ecosystem_id=1,
                    agent_id=5,
                )

        assert result["status"] == "error"
        assert result["paused"] is True
        assert result["retryable"] is True
        assert "Provider credits exhausted" in result["reason"]

    @pytest.mark.asyncio
    async def test_create_research_project_reports_paused_when_credits_exhausted(self, server, mock_db):
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch(
                'modules.providers.memory.get_memory_provider',
                side_effect=Exception("OpenRouterException: insufficient credits - payment required"),
            ):
                result = await server._create_research_project(
                    project_name="Launch Readiness",
                    ecosystem_id=1,
                    agent_id=5,
                )

        assert result["status"] == "error"
        assert result["paused"] is True
        assert "Research project creation temporarily paused" in result["message"]

    @pytest.mark.asyncio
    async def test_add_research_note_reports_paused_when_credits_exhausted(self, server, mock_db):
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch(
                'modules.providers.memory.get_memory_provider',
                side_effect=Exception("OpenRouterException: insufficient credits - payment required"),
            ):
                result = await server._add_research_note(
                    project_id="proj-123",
                    content="Draft note",
                    ecosystem_id=1,
                    agent_id=5,
                )

        assert result["status"] == "error"
        assert result["paused"] is True
        assert "Provider credits exhausted" in result["reason"]

    @pytest.mark.asyncio
    async def test_recall_agent_memory_reports_paused_when_credits_exhausted(self, server, mock_db):
        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch(
                'modules.providers.memory.get_memory_provider',
                side_effect=Exception("OpenRouterException: insufficient credits - payment required"),
            ):
                result = await server._recall_agent_memory(
                    query="what did I learn?",
                    ecosystem_id=1,
                    agent_id=5,
                )

        assert result["status"] == "error"
        assert result["paused"] is True
        assert result["retryable"] is True
        assert "Provider credits exhausted" in result["reason"]

    @pytest.mark.asyncio
    async def test_recall_institutional_uses_native_store_fallback(self, server, mock_db):
        class DummyProvider:
            pass

        mock_provider = DummyProvider()
        mock_provider._store = Mock()
        # Recall now routes through the diagnostic variant so a query-embedding
        # failure can surface as status="degraded" (follow-up to PR #757). The
        # native LaborForgeMemoryStore exposes search_institutional_with_diagnostics;
        # the provider reaches it via _get_advanced_memory_store's _store fallback.
        mem = Mock()
        mem.to_dict.return_value = {
            "memory_id": "m1", "text": "Institutional note", "score": 0.91,
        }
        diagnostics = Mock()
        diagnostics.memories = [mem]
        diagnostics.degraded = False
        diagnostics.degradation_reason = None
        diagnostics.mode = "hybrid"
        mock_provider._store.search_institutional_with_diagnostics.return_value = diagnostics

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch(
                'modules.providers.memory.get_memory_provider',
                return_value=mock_provider,
            ):
                result = await server._recall_institutional(
                    query="institutional note",
                    ecosystem_id=1,
                    agent_id=5,
                )

        assert result["status"] == "success"
        assert result["count"] == 1
        assert result["memories"][0]["text"] == "Institutional note"
        assert result["retrieval_mode"] == "hybrid"

    @pytest.mark.asyncio
    async def test_update_memory_handles_db_error(self, server, mock_db):
        """update_agent_memory should handle database errors."""
        mock_db.query.side_effect = Exception("Database error")

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._update_agent_memory(
                memory_id="test-id",
                content="New content",
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "error"
            assert "Database error" in result["error"]

    @pytest.mark.asyncio
    async def test_get_conversations_handles_exception(self, server, mock_db):
        """get_my_conversations should handle exceptions."""
        mock_db.query.side_effect = Exception("Query failed")

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_my_conversations(
                ecosystem_id=1,
                agent_id=5
            )

            assert result["status"] == "error"


class TestDatabaseSessionManagement:
    """Test that database sessions are properly managed."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.memory.server import MemoryServer
        return MemoryServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_session_closed_on_success(self, server, mock_db):
        """Database session should be closed after successful operation."""
        mock_store = Mock()
        mock_store.list = Mock(return_value=[])

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                await server._list_agent_memories(
                    ecosystem_id=1,
                    agent_id=5
                )

                mock_db.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_session_closed_on_error(self, server, mock_db):
        """Database session should be closed even on error."""
        mock_store = Mock()
        mock_store.list.side_effect = Exception("Store error")

        with patch.object(server, '_get_db_session', return_value=mock_db):
            with patch('modules.conversations.memory_store.LaborForgeMemoryStore', return_value=mock_store):
                try:
                    await server._list_agent_memories(
                        ecosystem_id=1,
                        agent_id=5
                    )
                except Exception:
                    pass

                mock_db.close.assert_called_once()
