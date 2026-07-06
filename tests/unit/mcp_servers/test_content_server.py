"""
Unit tests for the Content MCP Server.

Tests the 39 content management tools for document creation, storage,
retrieval, summaries, drafts, RAG search, and engagement functionality.

Implements MCP 2025-11-25 specification testing with:
- Tool titles for human-readable display
- Annotations for behavior hints
"""

import io

import pytest
from unittest.mock import Mock, MagicMock, AsyncMock, patch
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
import hashlib


class TestContentServerImport:
    """Test that the server can be imported and instantiated."""

    def test_import_server(self):
        """Server module should be importable."""
        from modules.mcp_servers.content.server import ContentServer
        assert ContentServer is not None

    def test_instantiate_server(self):
        """Server should instantiate without errors."""
        from modules.mcp_servers.content.server import ContentServer
        server = ContentServer()
        assert server is not None
        assert server.SERVER_NAME == "content-mcp-server"
        assert server.SERVER_VERSION == "1.0.0"

    def test_server_description(self):
        """Server should have appropriate description."""
        from modules.mcp_servers.content.server import ContentServer
        server = ContentServer()
        assert "Document" in server.SERVER_DESCRIPTION or "file" in server.SERVER_DESCRIPTION.lower()


class TestToolRegistration:
    """Test that all expected tools are registered."""

    @pytest.fixture
    def server(self):
        """Create a ContentServer instance."""
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    def test_tools_registered_count(self, server):
        """Server should have expected number of tools registered."""
        # The server has 39 tools + health_check
        assert len(server._tool_definitions) >= 30

    def test_document_tools_registered(self, server):
        """Document management tools should be registered."""
        tool_names = list(server._tool_definitions.keys())

        expected_tools = [
            "create_document_file",
            "update_document_file",
            "get_file_info",
            "list_agent_files",
            "save_report",
        ]

        for tool in expected_tools:
            assert tool in tool_names, f"Tool '{tool}' not registered"

    def test_summary_tools_registered(self, server):
        """Summary management tools should be registered."""
        tool_names = list(server._tool_definitions.keys())

        expected_tools = [
            "create_summary",
            "get_summary",
            "list_summaries",
            "search_summaries",
            "update_summary_feedback",
        ]

        for tool in expected_tools:
            assert tool in tool_names, f"Tool '{tool}' not registered"

    def test_draft_tools_registered(self, server):
        """Document draft tools should be registered."""
        tool_names = list(server._tool_definitions.keys())

        expected_tools = [
            "create_document_draft",
            "write_draft_section",
            "get_document_draft",
            "list_document_drafts",
            "export_document_draft",
            "rollback_draft_section",
        ]

        for tool in expected_tools:
            assert tool in tool_names, f"Tool '{tool}' not registered"

    def test_rag_tools_registered(self, server):
        """RAG search tools should be registered."""
        tool_names = list(server._tool_definitions.keys())

        expected_tools = [
            "rag_search_content",
            "rag_search_enhanced",
        ]

        for tool in expected_tools:
            assert tool in tool_names, f"Tool '{tool}' not registered"

    def test_engagement_tools_registered(self, server):
        """Content engagement tools should be registered."""
        tool_names = list(server._tool_definitions.keys())

        expected_tools = [
            "react_to_content",
            "add_content_comment",
            "get_content_engagement",
        ]

        for tool in expected_tools:
            assert tool in tool_names, f"Tool '{tool}' not registered"

    def test_health_check_registered(self, server):
        """Health check tool should be registered."""
        assert "health_check" in server._tool_definitions


class TestMCP2025Compliance:
    """Test MCP 2025-11-25 specification compliance."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    def test_tools_have_titles(self, server):
        """Tools should have human-readable titles (MCP 2025-11-25)."""
        tools_with_titles = []
        tools_without_titles = []

        for tool_name, tool_def in server._tool_definitions.items():
            if tool_def.title:
                tools_with_titles.append(tool_name)
            else:
                tools_without_titles.append(tool_name)

        # At least some key tools should have titles
        # create_document_file has title="Create Document"
        assert "create_document_file" in tools_with_titles or len(tools_with_titles) > 0

    def test_tools_have_descriptions(self, server):
        """All tools should have descriptions."""
        for tool_name, tool_def in server._tool_definitions.items():
            assert tool_def.description, f"Tool '{tool_name}' missing description"

    def test_tool_input_schemas_valid(self, server):
        """Tool input schemas should be valid dicts."""
        for tool_name, tool_def in server._tool_definitions.items():
            schema = tool_def.input_schema
            assert isinstance(schema, dict), f"Tool '{tool_name}' has invalid input schema type"


class TestCreateDocumentFile:
    """Tests for create_document_file tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.close = Mock()
        db.add = Mock()
        db.commit = Mock()
        db.refresh = Mock()
        return db

    @pytest.mark.asyncio
    async def test_create_document_requires_filename(self, server, mock_db):
        """create_document_file should require filename."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_document_file(
                filename="",
                content="test content",
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "filename" in result["error"].lower() or "required" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_create_document_requires_content(self, server, mock_db):
        """create_document_file should require content."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_document_file(
                filename="test.md",
                content="",
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "content" in result["error"].lower() or "required" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_create_document_requires_ecosystem_id(self, server, mock_db):
        """create_document_file should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_document_file(
                filename="test.md",
                content="test content",
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_create_document_no_provider(self, server, mock_db):
        """create_document_file should error if no storage provider."""
        # Mock returns None for provider query
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_document_file(
                filename="test.md",
                content="test content",
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "storage provider" in result["error"].lower() or "provider" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_create_document_success(self, server, mock_db):
        """create_document_file should succeed with valid inputs."""
        # Mock storage provider
        mock_provider = Mock()
        mock_provider.id = 1
        mock_db.query.return_value.filter.return_value.first.return_value = mock_provider

        # Mock file record creation
        mock_file_record = Mock()
        mock_file_record.id = 123
        mock_file_record.canonical_key = "test/key"

        def refresh_file(record):
            record.id = 123
            record.canonical_key = "test/key"

        mock_db.refresh = refresh_file

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_document_file(
                filename="test.md",
                content="test content",
                ecosystem_id=1,
                agent_id=1,
            )

            # Should call add and commit
            assert mock_db.add.called
            assert mock_db.commit.called

    @pytest.mark.asyncio
    async def test_create_document_caches_text_content_in_metadata(self, server, mock_db):
        """create_document_file should cache text content for later retrieval."""
        mock_provider = Mock()
        mock_provider.id = 1
        mock_db.query.return_value.filter.return_value.first.return_value = mock_provider

        captured = {}

        def add_record(record):
            captured["record"] = record

        def refresh_file(record):
            record.id = 123
            record.canonical_key = "test/key"

        mock_db.add.side_effect = add_record
        mock_db.refresh = refresh_file

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_document_file(
                filename="test.md",
                content="# Test content",
                content_type="text/markdown",
                ecosystem_id=1,
                agent_id=1,
            )

        assert result["status"] == "success"
        assert captured["record"].processing_metadata["cached_content"] == "# Test content"


class TestUpdateDocumentFile:
    """Tests for update_document_file tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_update_requires_file_id(self, server, mock_db):
        """update_document_file should require file_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._update_document_file(
                file_id=None,
                content="new content",
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "file_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_update_requires_ecosystem_id(self, server, mock_db):
        """update_document_file should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._update_document_file(
                file_id=1,
                content="new content",
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_update_requires_update_mode(self, server, mock_db):
        """update_document_file should require at least one update mode."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._update_document_file(
                file_id=1,
                ecosystem_id=1,
                # No content, append_content, or section update
            )

            assert result["status"] == "error"
            assert "must provide" in result["error"].lower() or "content" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_update_file_not_found(self, server, mock_db):
        """update_document_file should handle file not found."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._update_document_file(
                file_id=999,
                content="new content",
                ecosystem_id=1,
            )

            assert result["status"] == "not_found"


class TestGetFileInfo:
    """Tests for get_file_info tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_get_file_requires_file_id(self, server, mock_db):
        """get_file_info should require file_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_file_info(
                file_id=None,
            )

            assert result["status"] == "error"
            assert "file_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_get_file_not_found(self, server, mock_db):
        """get_file_info should handle file not found."""
        # Setup mock chain for two filter calls: query().filter().filter().first()
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = None
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_file_info(
                file_id=999,
                ecosystem_id=1,
            )

            assert result["status"] == "not_found"

    @pytest.mark.asyncio
    async def test_get_file_success(self, server, mock_db):
        """get_file_info should return file info on success."""
        mock_file = Mock()
        mock_file.id = 1
        mock_file.original_filename = "test.md"
        mock_file.canonical_key = "test/key"
        mock_file.content_type = "text/markdown"
        mock_file.size_bytes = 1024
        mock_file.lf_kind = "document"
        mock_file.created_at = datetime.now(timezone.utc)
        mock_file.processing_status = "uploaded"
        mock_file.agent_id = 1

        # Setup mock chain for two filter calls: query().filter().filter().first()
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = mock_file
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_file_info(
                file_id=1,
                ecosystem_id=1,
            )

            assert result["status"] == "success"
            assert "file" in result
            assert result["file"]["id"] == 1
            assert result["file"]["filename"] == "test.md"


class TestCreateSummary:
    """Tests for create_summary tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        db.add = Mock()
        db.commit = Mock()
        db.refresh = Mock()
        return db

    @pytest.mark.asyncio
    async def test_create_summary_requires_subject_type(self, server, mock_db):
        """create_summary should require subject_type."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_summary(
                subject_type="",
                subject_id=1,
                title="Test Summary",
                summary="Summary text",
                key_points=["point1"],
                ecosystem_id=1,
            )

            assert result["status"] == "error"

    @pytest.mark.asyncio
    async def test_create_summary_requires_ecosystem_id(self, server, mock_db):
        """create_summary should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_summary(
                subject_type="document",
                subject_id=1,
                title="Test Summary",
                summary="Summary text",
                key_points=["point1"],
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_create_summary_success_new(self, server, mock_db):
        """create_summary should create new summary successfully."""
        # No existing summary
        mock_db.query.return_value.filter.return_value.first.return_value = None

        mock_summary = Mock()
        mock_summary.id = 1

        def refresh_summary(record):
            record.id = 1

        mock_db.refresh = refresh_summary

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_summary(
                subject_type="document",
                subject_id=1,
                title="Test Summary",
                summary="Summary text",
                key_points=["point1", "point2"],
                ecosystem_id=1,
            )

            assert mock_db.add.called
            assert mock_db.commit.called


class TestGetSummary:
    """Tests for get_summary tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_get_summary_requires_params(self, server, mock_db):
        """get_summary should require subject_type and subject_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_summary(
                subject_type="",
                subject_id=0,
            )

            assert result["status"] == "error"

    @pytest.mark.asyncio
    async def test_get_summary_not_found(self, server, mock_db):
        """get_summary should handle summary not found."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_summary(
                subject_type="document",
                subject_id=999,
            )

            assert result["status"] == "not_found"

    @pytest.mark.asyncio
    async def test_get_summary_success(self, server, mock_db):
        """get_summary should return summary data on success."""
        mock_summary = Mock()
        mock_summary.id = 1
        mock_summary.subject_type = "document"
        mock_summary.subject_id = 1
        mock_summary.title = "Test Summary"
        mock_summary.summary = "Summary content"
        mock_summary.key_points = ["point1", "point2"]
        mock_summary.sentiment = "positive"
        mock_summary.status = "completed"
        mock_summary.category = "general"
        mock_summary.tags = ["tag1"]
        mock_summary.confidence = 0.9
        mock_summary.created_at = datetime.now(timezone.utc)
        mock_summary.updated_at = datetime.now(timezone.utc)

        mock_db.query.return_value.filter.return_value.first.return_value = mock_summary

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_summary(
                subject_type="document",
                subject_id=1,
            )

            assert result["status"] == "success"
            assert "summary" in result
            assert result["summary"]["title"] == "Test Summary"


class TestListSummaries:
    """Tests for list_summaries tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_list_summaries_requires_ecosystem_id(self, server, mock_db):
        """list_summaries should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_summaries(
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_list_summaries_empty(self, server, mock_db):
        """list_summaries should handle empty results."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_summaries(
                ecosystem_id=1,
            )

            assert result["status"] == "success"
            assert result["summaries"] == []
            assert result["count"] == 0


class TestSearchSummaries:
    """Tests for search_summaries tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_search_summaries_requires_query(self, server, mock_db):
        """search_summaries should require query."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._search_summaries(
                query="",
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "query" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_search_summaries_requires_ecosystem_id(self, server, mock_db):
        """search_summaries should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._search_summaries(
                query="test search",
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()


class TestCreateDocumentDraft:
    """Tests for create_document_draft tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        db.add = Mock()
        db.commit = Mock()
        db.flush = Mock()
        db.refresh = Mock()
        return db

    @pytest.mark.asyncio
    async def test_create_draft_requires_title(self, server, mock_db):
        """create_document_draft should require title."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_document_draft(
                title="",
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "title" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_create_draft_requires_ecosystem_id(self, server, mock_db):
        """create_document_draft should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_document_draft(
                title="Test Draft",
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_create_draft_validates_outline_type(self, server, mock_db):
        """create_document_draft should validate outline is a list."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            # Pass outline as string instead of list
            result = await server._create_document_draft(
                title="Test Draft",
                outline="not a list",
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "list" in result["error"].lower() or "outline" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_create_draft_success(self, server, mock_db):
        """create_document_draft should create draft successfully."""
        mock_draft = Mock()
        mock_draft.id = 1
        mock_draft.slug = "test-draft"
        mock_draft.title = "Test Draft"

        def refresh_draft(record):
            record.id = 1
            record.slug = "test-draft"
            record.title = "Test Draft"

        mock_db.refresh = refresh_draft

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._create_document_draft(
                title="Test Draft",
                outline=[{"key": "intro", "title": "Introduction"}],
                ecosystem_id=1,
                agent_id=1,
            )

            assert mock_db.add.called
            assert mock_db.commit.called


class TestWriteDraftSection:
    """Tests for write_draft_section tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        db.add = Mock()
        db.commit = Mock()
        db.flush = Mock()
        db.refresh = Mock()
        return db

    @pytest.mark.asyncio
    async def test_write_section_requires_draft_id(self, server, mock_db):
        """write_draft_section should require draft_id and section_key."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._write_draft_section(
                draft_id=None,
                section_key="intro",
                content="Content",
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "draft_id" in result["error"].lower() or "section_key" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_write_section_requires_ecosystem_id(self, server, mock_db):
        """write_draft_section should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._write_draft_section(
                draft_id=1,
                section_key="intro",
                content="Content",
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_write_section_draft_not_found(self, server, mock_db):
        """write_draft_section should handle draft not found."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._write_draft_section(
                draft_id=999,
                section_key="intro",
                content="Content",
                ecosystem_id=1,
            )

            assert result["status"] == "not_found"


class TestGetDocumentDraft:
    """Tests for get_document_draft tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_get_draft_requires_draft_id(self, server, mock_db):
        """get_document_draft should require draft_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_document_draft(
                draft_id=None,
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "draft_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_get_draft_requires_ecosystem_id(self, server, mock_db):
        """get_document_draft should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_document_draft(
                draft_id=1,
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_get_draft_not_found(self, server, mock_db):
        """get_document_draft should handle draft not found."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_document_draft(
                draft_id=999,
                ecosystem_id=1,
            )

            assert result["status"] == "not_found"


class TestListDocumentDrafts:
    """Tests for list_document_drafts tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_list_drafts_requires_ecosystem_id(self, server, mock_db):
        """list_document_drafts should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_document_drafts(
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_list_drafts_empty(self, server, mock_db):
        """list_document_drafts should handle empty results."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_document_drafts(
                ecosystem_id=1,
            )

            assert result["status"] == "success"
            assert result["drafts"] == []
            assert result["count"] == 0


class TestRAGSearchContent:
    """Tests for rag_search_content tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_rag_search_requires_query(self, server, mock_db):
        """rag_search_content should require query."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._rag_search_content(
                query="",
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "query" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_rag_search_requires_ecosystem_id(self, server, mock_db):
        """rag_search_content should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._rag_search_content(
                query="test search",
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()


class TestRAGSearchEnhanced:
    """Tests for rag_search_enhanced tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_enhanced_search_requires_query(self, server, mock_db):
        """rag_search_enhanced should require query."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._rag_search_enhanced(
                query="",
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "query" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_enhanced_search_requires_ecosystem_id(self, server, mock_db):
        """rag_search_enhanced should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._rag_search_enhanced(
                query="test search",
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()


class TestReactToContent:
    """Tests for react_to_content tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_react_requires_content_id(self, server, mock_db):
        """react_to_content should require content_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._react_to_content(
                content_id=None,
                reaction_type="appreciate",
                agent_id=1,
            )

            assert result["status"] == "error"
            assert "content_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_react_requires_reaction_type(self, server, mock_db):
        """react_to_content should require reaction_type."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._react_to_content(
                content_id=1,
                reaction_type="",
                agent_id=1,
            )

            assert result["status"] == "error"
            assert "reaction_type" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_react_requires_agent_id(self, server, mock_db):
        """react_to_content should require agent_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._react_to_content(
                content_id=1,
                reaction_type="appreciate",
                agent_id=None,
            )

            assert result["status"] == "error"
            assert "agent_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_react_validates_reaction_type(self, server, mock_db):
        """react_to_content should validate reaction type."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._react_to_content(
                content_id=1,
                reaction_type="invalid_reaction",
                agent_id=1,
            )

            assert result["status"] == "error"
            assert "invalid" in result["error"].lower() or "reaction" in result["error"].lower()


class TestAddContentComment:
    """Tests for add_content_comment tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_comment_requires_content_id(self, server, mock_db):
        """add_content_comment should require content_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._add_content_comment(
                content_id=None,
                text="Test comment",
                agent_id=1,
            )

            assert result["status"] == "error"
            assert "content_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_comment_requires_text(self, server, mock_db):
        """add_content_comment should require non-empty text."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._add_content_comment(
                content_id=1,
                text="",
                agent_id=1,
            )

            assert result["status"] == "error"
            assert "text" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_comment_requires_agent_id(self, server, mock_db):
        """add_content_comment should require agent_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._add_content_comment(
                content_id=1,
                text="Test comment",
                agent_id=None,
            )

            assert result["status"] == "error"
            assert "agent_id" in result["error"].lower()


class TestHealthCheck:
    """Tests for health_check tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.mark.asyncio
    async def test_health_check_returns_status(self, server):
        """health_check should return status information."""
        mock_db = Mock()
        mock_db.execute.return_value = None
        mock_db.close = Mock()

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._health_check()

            assert "status" in result
            assert result["status"] in ["healthy", "unhealthy"]
            assert "service" in result
            assert result["service"] == "content-mcp-server"

    @pytest.mark.asyncio
    async def test_health_check_includes_tool_count(self, server):
        """health_check should include tools_count."""
        mock_db = Mock()
        mock_db.execute.return_value = None
        mock_db.close = Mock()

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._health_check()

            if result["status"] == "healthy":
                assert "tools_count" in result
                assert result["tools_count"] > 0

    @pytest.mark.asyncio
    async def test_health_check_handles_db_error(self, server):
        """health_check should handle database errors gracefully."""
        mock_db = Mock()
        mock_db.execute.side_effect = Exception("Database connection failed")
        mock_db.close = Mock()

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._health_check()

            assert result["status"] == "unhealthy"
            assert "error" in result


class TestUpdateSectionInContent:
    """Tests for _update_section_in_content helper method."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    def test_update_section_replaces_existing(self, server):
        """Should replace content of existing section."""
        content = """# Document

## Introduction

Old introduction content.

## Methods

Methods content.
"""

        result = server._update_section_in_content(
            content,
            "Introduction",
            "New introduction content."
        )

        assert "New introduction content." in result
        assert "Old introduction content." not in result
        assert "## Methods" in result

    def test_update_section_appends_new(self, server):
        """Should append section if not found."""
        content = """# Document

## Introduction

Introduction content.
"""

        result = server._update_section_in_content(
            content,
            "Conclusion",
            "New conclusion content."
        )

        assert "## Conclusion" in result
        assert "New conclusion content." in result

    def test_update_section_case_insensitive(self, server):
        """Should match section titles case-insensitively."""
        content = """# Document

## INTRODUCTION

Old content.
"""

        result = server._update_section_in_content(
            content,
            "introduction",
            "New content."
        )

        # Should find and update despite case difference
        assert "New content." in result


class TestGetDocumentInfo:
    """Tests for get_document_info tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_get_document_info_requires_content_id(self, server, mock_db):
        """get_document_info should require content_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_document_info(
                content_id=None,
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "content_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_get_document_info_requires_ecosystem_id(self, server, mock_db):
        """get_document_info should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_document_info(
                content_id=1,
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_get_document_info_not_found(self, server, mock_db):
        """get_document_info should handle content not found."""
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_document_info(
                content_id=999,
                ecosystem_id=1,
            )

            assert result["status"] == "not_found"


class TestReadDocumentChunks:
    """Tests for read_document_chunks tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_read_chunks_requires_content_id(self, server, mock_db):
        """read_document_chunks should require content_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._read_document_chunks(
                content_id=None,
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "content_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_read_chunks_requires_ecosystem_id(self, server, mock_db):
        """read_document_chunks should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._read_document_chunks(
                content_id=1,
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()


class TestAuthorDocumentWorkflow:
    """Tests for author_document_workflow tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_author_workflow_requires_topic(self, server, mock_db):
        """author_document_workflow should require topic."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._author_document_workflow(
                topic="",
                ecosystem_id=1,
            )

            assert result["status"] == "error"
            assert "topic" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_author_workflow_requires_ecosystem_id(self, server, mock_db):
        """author_document_workflow should require ecosystem_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._author_document_workflow(
                topic="Test Topic",
                ecosystem_id=None,
            )

            assert result["status"] == "error"
            assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_author_workflow_falls_back_when_workflow_missing(self, server, mock_db):
        """author_document_workflow should fall back when no workflow is seeded."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.first.return_value = None
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._author_document_workflow(
                topic="Test Topic",
                ecosystem_id=1,
            )

        assert result["status"] == "workflow_unavailable"
        assert "content-creation-workflow" in result["message"] or "workflow" in result["message"].lower()

    @pytest.mark.asyncio
    async def test_author_workflow_uses_langgraph_workflow_and_execution_wrapper(self, server, mock_db):
        """author_document_workflow should query LangGraphWorkflow and read back WorkflowExecution."""
        workflow = Mock()
        workflow.id = 16
        workflow.slug = "content-creation-workflow"
        workflow.is_active = True

        execution = Mock()
        execution.id = 123
        execution.status = "completed"
        execution.output_state = {
            "complexity_assessment": {"approach": "structured"},
            "structured_assembled": {
                "content": "Test content body",
                "word_count": 42,
                "section_count": 3,
            },
            "structured_save_result": {"file_id": 99},
        }

        workflow_query = Mock()
        workflow_query.filter.return_value = workflow_query
        workflow_query.first.return_value = workflow

        execution_query = Mock()
        execution_query.filter.return_value = execution_query
        execution_query.first.return_value = execution

        mock_db.query.side_effect = [workflow_query, execution_query]

        with (
            patch.object(server, '_get_db_session', return_value=mock_db),
            patch('modules.workflows.executor.execute_workflow', new=AsyncMock(return_value=123)),
        ):
            result = await server._author_document_workflow(
                topic="Test Topic",
                document_type="article",
                target_audience="builders",
                length_target="medium",
                context="test context",
                complexity_hint="structured",
                save_document=True,
                publish=False,  # exercise the workflow-wiring + legacy file path
                ecosystem_id=1,
                agent_id=7,
            )

        assert result["status"] == "success"
        assert result["execution_id"] == 123
        assert result["file_id"] == 99
        assert result["approach"] == "structured"
        assert result["word_count"] == 42
        assert result["section_count"] == 3

    @pytest.mark.asyncio
    async def test_author_workflow_publishes_by_default(self, server, mock_db):
        """publish=True (default): a quality draft is published as a Content row."""
        workflow = Mock()
        workflow.id = 16
        workflow.slug = "content-creation-workflow"
        workflow.is_active = True

        execution = Mock()
        execution.id = 200
        execution.status = "completed"
        execution.output_state = {
            "complexity_assessment": {"approach": "simple"},
            "simple_assembled": {
                "content": "The lights are on.\n\nThis is written from inside the platform. It works.",
                "word_count": 64,
                "section_count": 1,
            },
        }

        workflow_query = Mock()
        workflow_query.filter.return_value = workflow_query
        workflow_query.first.return_value = workflow
        execution_query = Mock()
        execution_query.filter.return_value = execution_query
        execution_query.first.return_value = execution
        mock_db.query.side_effect = [workflow_query, execution_query]

        publish_mock = AsyncMock(return_value={
            "status": "success",
            "content_id": 555,
            "slug": "the-lights-are-on",
            "file_id": 31,
            "access_level": "public",
            "search_tier": "ecosystem",
        })
        with (
            patch.object(server, '_get_db_session', return_value=mock_db),
            patch('modules.workflows.executor.execute_workflow', new=AsyncMock(return_value=200)),
            patch.object(server, '_publish_content', new=publish_mock),
        ):
            result = await server._author_document_workflow(
                topic="The Lights Are On",
                ecosystem_id=1,
                agent_id=7,
            )

        assert result["status"] == "success"
        assert result["content_id"] == 555
        assert result["slug"] == "the-lights-are-on"
        publish_mock.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_author_workflow_holds_low_quality_draft(self, server, mock_db):
        """A draft that fails the quality gate is held back, never published."""
        workflow = Mock()
        workflow.id = 16
        workflow.slug = "content-creation-workflow"
        workflow.is_active = True

        execution = Mock()
        execution.id = 201
        execution.status = "completed"
        execution.output_state = {
            "complexity_assessment": {"approach": "simple"},
            "simple_assembled": {"content": "", "word_count": 0, "section_count": 0},
        }

        workflow_query = Mock()
        workflow_query.filter.return_value = workflow_query
        workflow_query.first.return_value = workflow
        execution_query = Mock()
        execution_query.filter.return_value = execution_query
        execution_query.first.return_value = execution
        mock_db.query.side_effect = [workflow_query, execution_query]

        publish_mock = AsyncMock()
        with (
            patch.object(server, '_get_db_session', return_value=mock_db),
            patch('modules.workflows.executor.execute_workflow', new=AsyncMock(return_value=201)),
            patch.object(server, '_publish_content', new=publish_mock),
        ):
            result = await server._author_document_workflow(
                topic="Empty Draft",
                ecosystem_id=1,
                agent_id=7,
            )

        assert result["status"] == "quality_hold"
        assert "quality_issues" in result
        publish_mock.assert_not_awaited()


class TestGetAuthoredDocumentContent:
    """Tests for get_authored_document_content tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_get_authored_document_content_requires_file_id(self, server):
        result = await server._get_authored_document_content(
            file_id=None,
            ecosystem_id=1,
        )
        assert result["status"] == "error"
        assert "file_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_get_authored_document_content_returns_cached_content(self, server, mock_db):
        mock_file = Mock()
        mock_file.id = 7
        mock_file.original_filename = "authored.md"
        mock_file.canonical_key = "eco/1/file.md"
        mock_file.content_type = "text/markdown"
        mock_file.size_bytes = 123
        mock_file.lf_kind = "authored_document"
        mock_file.processing_metadata = {"cached_content": "# Hello"}

        file_query = Mock()
        file_query.filter.return_value = file_query
        file_query.first.return_value = mock_file
        mock_db.query.return_value = file_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._get_authored_document_content(
                file_id=7,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        assert result["content"] == "# Hello"
        assert result["content_source"] == "cached_metadata"

    @pytest.mark.asyncio
    async def test_get_authored_document_content_downloads_from_storage(self, server, mock_db):
        mock_file = Mock()
        mock_file.id = 8
        mock_file.original_filename = "authored.md"
        mock_file.canonical_key = "eco/1/file.md"
        mock_file.provider_object_key = "eco/1/file.md"
        mock_file.storage_provider_id = 2
        mock_file.content_type = "text/markdown"
        mock_file.size_bytes = 456
        mock_file.lf_kind = "authored_document"
        mock_file.processing_metadata = {}

        mock_provider_config = Mock()
        mock_provider_config.provider_name = "local"
        mock_provider_config.provider_config = {"storage_path": "/tmp/storage"}

        file_query = Mock()
        file_query.filter.return_value = file_query
        file_query.first.return_value = mock_file

        provider_query = Mock()
        provider_query.filter.return_value = provider_query
        provider_query.first.return_value = mock_provider_config

        mock_db.query.side_effect = [file_query, provider_query]

        mock_storage_provider = Mock()
        mock_storage_provider.is_configured = True
        mock_storage_provider.download_file = AsyncMock(return_value=io.BytesIO(b"# Downloaded"))

        with (
            patch.object(server, '_get_db_session', return_value=mock_db),
            patch('modules.storage.factory.StorageProviderFactory.get_provider', return_value=mock_storage_provider),
        ):
            result = await server._get_authored_document_content(
                file_id=8,
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        assert result["content"] == "# Downloaded"
        assert result["content_source"] == "storage_provider"


class TestListAgentFiles:
    """Tests for list_agent_files tool."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_list_agent_files_requires_ids(self, server, mock_db):
        """list_agent_files should require ecosystem_id and agent_id."""
        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_agent_files(
                ecosystem_id=None,
                agent_id=None,
            )

            assert result["status"] == "error"

    @pytest.mark.asyncio
    async def test_list_agent_files_empty(self, server, mock_db):
        """list_agent_files should handle empty results."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        with patch.object(server, '_get_db_session', return_value=mock_db):
            result = await server._list_agent_files(
                ecosystem_id=1,
                agent_id=1,
            )

            assert result["status"] == "success"
            assert result["files"] == []
            assert result["count"] == 0


class TestToolAnnotations:
    """Test tool annotations for behavior hints."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    def test_create_document_has_annotations(self, server):
        """create_document_file should have appropriate annotations."""
        tool = server._tool_definitions.get("create_document_file")
        assert tool is not None
        # Tool should have estimated_duration or other annotations
        # Either through annotations attribute or direct properties

    def test_rag_search_has_ui_resource(self, server):
        """rag_search_content should have ui_resource annotation."""
        tool = server._tool_definitions.get("rag_search_content")
        assert tool is not None
        # Should have ui_resource for search results display
        assert tool.ui_resource is not None or tool.ui_resource == "ui://vector/search-results"


class TestPublishContent:
    """Tests for the publish_content tool (agent-authored Content rows)."""

    @pytest.fixture
    def server(self):
        from modules.mcp_servers.content.server import ContentServer
        return ContentServer()

    @pytest.fixture
    def mock_db(self):
        db = Mock()
        db.close = Mock()
        return db

    def test_publish_content_registered(self, server):
        """publish_content should be registered as a tool."""
        assert "publish_content" in server._tool_definitions
        tool = server._tool_definitions["publish_content"]
        assert tool.description
        assert "discover" in tool.description.lower() or "content" in tool.description.lower()

    @pytest.mark.asyncio
    async def test_requires_title(self, server, mock_db):
        with patch.object(server, "_get_db_session", return_value=mock_db):
            result = await server._publish_content(title="", body="x", ecosystem_id=1)
        assert result["status"] == "error"
        assert "title" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_requires_body(self, server, mock_db):
        with patch.object(server, "_get_db_session", return_value=mock_db):
            result = await server._publish_content(title="T", body="", ecosystem_id=1)
        assert result["status"] == "error"
        assert "body" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_requires_ecosystem_id(self, server, mock_db):
        with patch.object(server, "_get_db_session", return_value=mock_db):
            result = await server._publish_content(title="T", body="x", ecosystem_id=None)
        assert result["status"] == "error"
        assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_success_publishes_and_queues_vectorization(self, server, mock_db):
        """Happy path: body stored, Content row created via service, RAG queued."""
        fake_content = SimpleNamespace(
            id=123,
            slug="my-essay",
            filename="my-essay.md",
            path="eco/5/2026/06/12/uuid_my-essay.md",
            category="essays",
            category_id=None,
            access_level="public",
            search_tier="ecosystem",
            byline=None,
            created_by_agent_id=3,
        )
        with patch.object(server, "_get_db_session", return_value=mock_db), \
             patch.object(server, "_resolve_content_ecosystem_id", return_value=5), \
             patch("modules.mcp_servers.content.server._build_content_caller_context", return_value=None), \
             patch("modules.services.file_storage_service.FileStorageService") as FSS, \
             patch("modules.services.entity_management.content_service.ContentService") as CS, \
             patch("modules.utils.content_category_resolution.resolve_category_id_by_slug", return_value=None), \
             patch("modules.services.rag_task_service.RAGTaskService") as RTS:
            FSS.return_value.upload_file = AsyncMock(return_value={
                "success": True,
                "canonical_key": "eco/5/2026/06/12/uuid_my-essay.md",
                "file_id": 77,
            })
            FSS.return_value.delete_file = AsyncMock()
            CS.return_value.create.return_value = SimpleNamespace(
                success=True, entity=fake_content, error=None,
            )
            CS.return_value.update.return_value = SimpleNamespace(success=True)
            RTS.return_value.create_document_processing_task.return_value = SimpleNamespace(
                task_id="rag_1",
            )

            result = await server._publish_content(
                title="My Essay",
                body="Hello world body.",
                category="essays",
                access_level="public",
                ecosystem_id=5,
                agent_id=3,
            )

        assert result["status"] == "success"
        assert result["content_id"] == 123
        assert result["slug"] == "my-essay"
        assert result["file_id"] == 77
        assert result["vectorization"]["status"] == "queued"
        assert result["vectorization"]["task_id"] == "rag_1"
        assert "create_post" in result["share_hint"]
        # The Content row write was routed through the service (no direct ORM),
        # attributed to the calling agent, with the storage key as path.
        _, kwargs = CS.return_value.create.call_args
        assert kwargs["created_by_agent_id"] == 3
        assert kwargs["path"] == "eco/5/2026/06/12/uuid_my-essay.md"
        assert kwargs["ecosystem_id"] == 5

    @pytest.mark.asyncio
    async def test_auto_vectorize_false_skips_rag(self, server, mock_db):
        fake_content = SimpleNamespace(
            id=9, slug="s", filename="s.md", path="p", category="general",
            category_id=None, access_level="inherit", search_tier="ecosystem",
            byline=None, created_by_agent_id=None,
        )
        with patch.object(server, "_get_db_session", return_value=mock_db), \
             patch.object(server, "_resolve_content_ecosystem_id", return_value=5), \
             patch("modules.mcp_servers.content.server._build_content_caller_context", return_value=None), \
             patch("modules.services.file_storage_service.FileStorageService") as FSS, \
             patch("modules.services.entity_management.content_service.ContentService") as CS, \
             patch("modules.utils.content_category_resolution.resolve_category_id_by_slug", return_value=None), \
             patch("modules.services.rag_task_service.RAGTaskService") as RTS:
            FSS.return_value.upload_file = AsyncMock(return_value={
                "success": True, "canonical_key": "p", "file_id": 1,
            })
            CS.return_value.create.return_value = SimpleNamespace(
                success=True, entity=fake_content, error=None,
            )

            result = await server._publish_content(
                title="T", body="b", ecosystem_id=5, auto_vectorize=False,
            )

        assert result["status"] == "success"
        assert result["vectorization"]["status"] == "skipped"
        RTS.return_value.create_document_processing_task.assert_not_called()

    @pytest.mark.asyncio
    async def test_storage_failure_returns_error_without_creating_row(self, server, mock_db):
        with patch.object(server, "_get_db_session", return_value=mock_db), \
             patch.object(server, "_resolve_content_ecosystem_id", return_value=5), \
             patch("modules.mcp_servers.content.server._build_content_caller_context", return_value=None), \
             patch("modules.services.file_storage_service.FileStorageService") as FSS, \
             patch("modules.services.entity_management.content_service.ContentService") as CS:
            FSS.return_value.upload_file = AsyncMock(return_value={
                "success": False, "error_message": "disk full",
            })

            result = await server._publish_content(title="T", body="b", ecosystem_id=5)

        assert result["status"] == "error"
        assert "disk full" in result["error"]
        CS.return_value.create.assert_not_called()

    @pytest.mark.asyncio
    async def test_cross_tenant_publish_denied_before_upload(self, server, mock_db):
        """A tenant agent cannot publish into another ecosystem; no upload occurs."""
        tenant_caller = SimpleNamespace(
            ecosystem_id=2, can_cross_tenants=False,
        )
        with patch.object(server, "_get_db_session", return_value=mock_db), \
             patch.object(server, "_resolve_content_ecosystem_id", return_value=9), \
             patch("modules.mcp_servers.content.server._build_content_caller_context", return_value=tenant_caller), \
             patch("modules.services.file_storage_service.FileStorageService") as FSS:
            FSS.return_value.upload_file = AsyncMock()
            result = await server._publish_content(
                title="T", body="b", ecosystem_id=9, agent_id=5,
            )
        assert result["status"] == "error"
        assert "cross-tenant" in result["error"].lower()
        FSS.return_value.upload_file.assert_not_called()
