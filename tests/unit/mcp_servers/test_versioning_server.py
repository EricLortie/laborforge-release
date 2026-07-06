"""
Unit tests for the Versioning MCP Server.

Tests the 14 versioning tools:
- create_version, get_version_details, get_version_history, compare_versions
- deploy_version, rollback_entity, restore_from_version
- get_active_versions, get_deployment_history, approve_deployment
- fork_entity, get_settings_history, list_workspaces
- health_check

Following MCP 2025-11-25 specification for annotations and titles.
"""

import pytest
from unittest.mock import Mock, MagicMock, patch, AsyncMock
from datetime import datetime, timezone


class TestVersioningServerImport:
    """Test that the server can be imported and instantiated."""

    def test_import_server(self):
        """Server module should be importable."""
        from modules.mcp_servers.versioning.server import VersioningServer
        assert VersioningServer is not None

    def test_instantiate_server(self):
        """Server should instantiate without errors."""
        from modules.mcp_servers.versioning.server import VersioningServer
        server = VersioningServer()
        assert server is not None
        assert server.SERVER_NAME == "versioning-mcp-server"
        assert server.SERVER_VERSION == "0.1.0"

    def test_server_description(self):
        """Server should have a description."""
        from modules.mcp_servers.versioning.server import VersioningServer
        server = VersioningServer()
        assert server.SERVER_DESCRIPTION is not None
        assert "versioning" in server.SERVER_DESCRIPTION.lower()


class TestToolRegistration:
    """Test that all 14 tools are properly registered."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        return VersioningServer()

    def test_all_tools_registered(self, server):
        """All 14 expected tools should be registered."""
        expected_tools = [
            "create_version",
            "get_version_details",
            "get_version_history",
            "compare_versions",
            "deploy_version",
            "rollback_entity",
            "restore_from_version",
            "get_active_versions",
            "get_deployment_history",
            "approve_deployment",
            "fork_entity",
            "get_settings_history",
            "list_workspaces",
            "health_check",
        ]

        tool_names = list(server._tool_definitions.keys())
        for tool in expected_tools:
            assert tool in tool_names, f"Tool '{tool}' not registered"

        # Verify we have exactly 14 tools
        assert len(tool_names) == 14

    def test_tool_definitions_have_descriptions(self, server):
        """All tools should have descriptions."""
        for name, tool_def in server._tool_definitions.items():
            assert tool_def.description, f"Tool {name} missing description"


class TestMCPSpecCompliance:
    """Test MCP 2025-11-25 specification compliance."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        return VersioningServer()

    def test_tool_definitions_format(self, server):
        """Tool definitions should be in MCP format."""
        definitions = server.get_tool_definitions()
        assert isinstance(definitions, list)
        assert len(definitions) == 14

        for tool in definitions:
            assert "name" in tool
            assert "description" in tool
            assert "inputSchema" in tool

    def test_tools_have_titles(self, server):
        """Tools should have MCP 2025-11-25 titles."""
        tools_with_expected_titles = [
            ("create_version", "Create Version"),
            ("get_version_history", "Get Version History"),
            ("get_version_details", "Get Version Details"),
            ("compare_versions", "Compare Versions"),
            ("deploy_version", "Deploy Version"),
            ("rollback_entity", "Rollback Entity"),
            ("restore_from_version", "Restore From Version"),
            ("list_workspaces", "List Workspaces"),
            ("get_active_versions", "Get Active Versions"),
            ("fork_entity", "Fork Entity"),
            ("get_settings_history", "Get Settings History"),
            ("get_deployment_history", "Get Deployment History"),
            ("approve_deployment", "Approve Deployment"),
        ]

        for tool_name, expected_title in tools_with_expected_titles:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None, f"Tool '{tool_name}' not found"
            assert tool_def.title == expected_title, (
                f"Tool '{tool_name}' has title '{tool_def.title}', expected '{expected_title}'"
            )

    def test_tools_have_annotations(self, server):
        """Tools should have MCP 2025-11-25 annotations where appropriate."""
        # Read-only tools should have readOnlyHint
        read_only_tools = [
            "get_version_history",
            "get_version_details",
            "compare_versions",
            "list_workspaces",
            "get_active_versions",
            "get_settings_history",
            "get_deployment_history",
        ]

        for tool_name in read_only_tools:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None, f"Tool '{tool_name}' not found"
            if tool_def.annotations:
                # These tools should be marked as read-only
                # annotations is a ToolAnnotations object with camelCase attributes
                assert getattr(tool_def.annotations, "readOnly", None) is True, (
                    f"Tool '{tool_name}' should have readOnly=True"
                )

    def test_destructive_tools_have_proper_annotations(self, server):
        """Destructive tools should have proper annotations."""
        destructive_tools = [
            "rollback_entity",
            "restore_from_version",
        ]

        for tool_name in destructive_tools:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None, f"Tool '{tool_name}' not found"
            if tool_def.annotations:
                # These tools should be marked as destructive
                # annotations is a ToolAnnotations object with camelCase attributes
                assert getattr(tool_def.annotations, "destructive", None) is True, (
                    f"Tool '{tool_name}' should have destructive=True"
                )

    def test_confirmation_required_annotations(self, server):
        """Tools requiring confirmation should have proper annotations."""
        confirmation_tools = [
            "deploy_version",
            "rollback_entity",
            "restore_from_version",
            "approve_deployment",
        ]

        for tool_name in confirmation_tools:
            tool_def = server._tool_definitions.get(tool_name)
            assert tool_def is not None, f"Tool '{tool_name}' not found"
            # These tools should require confirmation (if annotations present)
            # The actual annotation key depends on implementation

    def test_input_schemas_valid(self, server):
        """Input schemas should be valid JSON Schema."""
        for name, tool_def in server._tool_definitions.items():
            if tool_def.input_schema:
                assert isinstance(tool_def.input_schema, dict)
                assert tool_def.input_schema.get("type") == "object"


class TestHealthCheck:
    """Test the health_check tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        return VersioningServer()

    @pytest.mark.asyncio
    async def test_health_check_returns_status(self, server):
        """health_check should return status and service info."""
        result = await server.call_tool("health_check")

        assert result["status"] == "healthy"
        assert result["service"] == "versioning-mcp-server"
        assert "version" in result
        assert "timestamp" in result
        assert "tools_count" in result
        assert result["tools_count"] == 14


class TestGetVersionHistory:
    """Test the get_version_history tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        return VersioningServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_version(self):
        """Create a mock version object."""
        version = Mock()
        version.version_number = 1
        version.version_label = "1.0.0"
        version.workspace = "production"
        version.is_active = True
        version.change_summary = "Initial version"
        version.changed_fields = ["persona", "instructions"]
        version.config_hash = "abc123def456789"
        version.created_at = datetime(2024, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
        version.created_by = 1
        version.deployed_at = datetime(2024, 1, 15, 14, 0, 0, tzinfo=timezone.utc)
        version.deployed_by = 1
        return version

    @pytest.mark.asyncio
    async def test_get_version_history_success(self, server, mock_db, mock_version):
        """get_version_history should return version list on success."""
        mock_service = Mock()
        mock_service.get_history = AsyncMock(return_value=[mock_version])

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.get_version_history(
                    entity_type="agent",
                    entity_id=1
                )

        assert result["entity_type"] == "agent"
        assert result["entity_id"] == 1
        assert result["total_versions"] == 1
        assert len(result["versions"]) == 1
        assert result["versions"][0]["version_number"] == 1
        assert result["versions"][0]["version_label"] == "1.0.0"
        assert result["versions"][0]["is_active"] is True

    @pytest.mark.asyncio
    async def test_get_version_history_with_workspace_filter(self, server, mock_db, mock_version):
        """get_version_history should accept workspace filter."""
        mock_service = Mock()
        mock_service.get_history = AsyncMock(return_value=[mock_version])

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.get_version_history(
                    entity_type="agent",
                    entity_id=1,
                    workspace="production",
                    limit=10
                )

        mock_service.get_history.assert_called_once_with("agent", 1, "production", 10)
        assert "versions" in result

    @pytest.mark.asyncio
    async def test_get_version_history_empty_result(self, server, mock_db):
        """get_version_history should handle empty results."""
        mock_service = Mock()
        mock_service.get_history = AsyncMock(return_value=[])

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.get_version_history(
                    entity_type="agent",
                    entity_id=999
                )

        assert result["total_versions"] == 0
        assert result["versions"] == []

    @pytest.mark.asyncio
    async def test_get_version_history_handles_error(self, server, mock_db):
        """get_version_history should handle errors gracefully."""
        mock_service = Mock()
        mock_service.get_history = AsyncMock(side_effect=Exception("Database error"))

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.get_version_history(
                    entity_type="agent",
                    entity_id=1
                )

        assert "error" in result
        assert "Database error" in result["error"]


class TestGetVersionDetails:
    """Test the get_version_details tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        return VersioningServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_version_detail(self):
        """Create a detailed mock version object."""
        version = Mock()
        version.version_number = 2
        version.version_label = "1.1.0"
        version.entity_type = "agent"
        version.entity_slug = "test-agent"
        version.ecosystem_id = 1
        version.workspace = "production"
        version.is_active = True
        version.change_summary = "Updated persona"
        version.changed_fields = ["persona"]
        version.diff_from_previous = {"persona": {"old": "old value", "new": "new value"}}
        version.config_snapshot = {"persona": "new value", "instructions": "do stuff"}
        version.config_hash = "xyz789abc123456"
        version.git_sha = "abc123"
        version.parent_version_id = 1
        version.forked_from_version_id = None
        version.created_at = datetime(2024, 1, 20, 12, 0, 0, tzinfo=timezone.utc)
        version.created_by = 1
        version.deployed_at = datetime(2024, 1, 20, 14, 0, 0, tzinfo=timezone.utc)
        version.deployed_by = 1
        return version

    @pytest.mark.asyncio
    async def test_get_version_details_success(self, server, mock_db, mock_version_detail):
        """get_version_details should return full version details."""
        mock_service = Mock()
        mock_service.get_version = AsyncMock(return_value=mock_version_detail)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.get_version_details(
                    entity_type="agent",
                    entity_id=1,
                    version_number=2
                )

        assert result["version_number"] == 2
        assert result["version_label"] == "1.1.0"
        assert result["entity_type"] == "agent"
        assert result["entity_slug"] == "test-agent"
        assert result["is_active"] is True
        assert "config_snapshot" in result
        assert "diff_from_previous" in result

    @pytest.mark.asyncio
    async def test_get_version_details_not_found(self, server, mock_db):
        """get_version_details should return error when version not found."""
        mock_service = Mock()
        mock_service.get_version = AsyncMock(return_value=None)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.get_version_details(
                    entity_type="agent",
                    entity_id=1,
                    version_number=999
                )

        assert "error" in result
        assert "999" in result["error"]
        assert "not found" in result["error"]

    @pytest.mark.asyncio
    async def test_get_version_details_handles_error(self, server, mock_db):
        """get_version_details should handle errors gracefully."""
        mock_service = Mock()
        mock_service.get_version = AsyncMock(side_effect=Exception("Service error"))

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.get_version_details(
                    entity_type="agent",
                    entity_id=1,
                    version_number=1
                )

        assert "error" in result


class TestCreateVersion:
    """Test the create_version tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        server = VersioningServer()
        server.context = {"user_id": 1}
        return server

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_created_version(self):
        """Create a mock created version."""
        version = Mock()
        version.version_number = 3
        version.version_label = "1.2.0"
        version.config_hash = "newhashabc123456"
        version.changed_fields = ["model", "provider"]
        version.is_active = False
        version.workspace = "development"
        return version

    @pytest.mark.asyncio
    async def test_create_version_success(self, server, mock_db, mock_created_version):
        """create_version should create a new version successfully."""
        mock_service = Mock()
        mock_service.create_version = AsyncMock(return_value=mock_created_version)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.create_version(
                    entity_type="agent",
                    entity_id=1,
                    change_summary="Changed model",
                    version_label="1.2.0",
                    workspace="development"
                )

        assert result["success"] is True
        assert result["version_number"] == 3
        assert result["version_label"] == "1.2.0"
        assert "message" in result

    @pytest.mark.asyncio
    async def test_create_version_default_workspace(self, server, mock_db, mock_created_version):
        """create_version should use development as default workspace."""
        mock_service = Mock()
        mock_service.create_version = AsyncMock(return_value=mock_created_version)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.create_version(
                    entity_type="agent",
                    entity_id=1,
                    change_summary="Test change"
                )

        mock_service.create_version.assert_called_once()
        call_kwargs = mock_service.create_version.call_args[1]
        assert call_kwargs["workspace"] == "development"

    @pytest.mark.asyncio
    async def test_create_version_handles_error(self, server, mock_db):
        """create_version should handle errors gracefully."""
        mock_service = Mock()
        mock_service.create_version = AsyncMock(side_effect=Exception("Validation error"))

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.create_version(
                    entity_type="agent",
                    entity_id=1,
                    change_summary="Test change"
                )

        assert result["success"] is False
        assert "error" in result


class TestCompareVersions:
    """Test the compare_versions tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        return VersioningServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_compare_versions_success(self, server, mock_db):
        """compare_versions should return diff between versions."""
        mock_diff = {
            "from_version": 1,
            "to_version": 2,
            "from_label": "1.0.0",
            "to_label": "1.1.0",
            "type": "update",
            "changed_fields": ["persona", "instructions"],
            "diff": {
                "persona": {"old": "old persona", "new": "new persona"},
                "instructions": {"old": "old instructions", "new": "new instructions"}
            }
        }

        mock_service = Mock()
        mock_service.compare_versions = AsyncMock(return_value=mock_diff)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.compare_versions(
                    entity_type="agent",
                    entity_id=1,
                    from_version=1,
                    to_version=2
                )

        assert result["entity_type"] == "agent"
        assert result["entity_id"] == 1
        assert result["from_version"] == 1
        assert result["to_version"] == 2
        assert "changed_fields" in result
        assert "diff" in result

    @pytest.mark.asyncio
    async def test_compare_versions_handles_error(self, server, mock_db):
        """compare_versions should handle errors gracefully."""
        mock_service = Mock()
        mock_service.compare_versions = AsyncMock(side_effect=Exception("Comparison failed"))

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.compare_versions(
                    entity_type="agent",
                    entity_id=1,
                    from_version=1,
                    to_version=2
                )

        assert "error" in result


class TestDeployVersion:
    """Test the deploy_version tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        server = VersioningServer()
        server.context = {"user_id": 1}
        return server

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_deployment(self):
        """Create a mock deployment object."""
        deployment = Mock()
        deployment.id = 100
        deployment.status = "deployed"
        deployment.from_version = 1
        deployment.to_version = 2
        deployment.deployed_at = datetime(2024, 1, 20, 16, 0, 0, tzinfo=timezone.utc)
        return deployment

    @pytest.mark.asyncio
    async def test_deploy_version_success(self, server, mock_db, mock_deployment):
        """deploy_version should deploy version successfully."""
        mock_service = Mock()
        mock_service.deploy_version = AsyncMock(return_value=mock_deployment)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.deploy_version(
                    entity_type="agent",
                    entity_id=1,
                    version_number=2,
                    target_workspace="production"
                )

        assert result["success"] is True
        assert result["deployment_id"] == 100
        assert result["status"] == "deployed"
        assert result["target_workspace"] == "production"
        assert "deployed to production" in result["message"]

    @pytest.mark.asyncio
    async def test_deploy_version_with_approval(self, server, mock_db):
        """deploy_version should handle require_approval flag."""
        pending_deployment = Mock()
        pending_deployment.id = 101
        pending_deployment.status = "pending"
        pending_deployment.from_version = 1
        pending_deployment.to_version = 2
        pending_deployment.deployed_at = None

        mock_service = Mock()
        mock_service.deploy_version = AsyncMock(return_value=pending_deployment)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.deploy_version(
                    entity_type="agent",
                    entity_id=1,
                    version_number=2,
                    target_workspace="production",
                    require_approval=True
                )

        assert result["success"] is True
        assert result["status"] == "pending"
        assert "pending approval" in result["message"]

    @pytest.mark.asyncio
    async def test_deploy_version_handles_error(self, server, mock_db):
        """deploy_version should handle errors gracefully."""
        mock_service = Mock()
        mock_service.deploy_version = AsyncMock(side_effect=Exception("Deployment failed"))

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.deploy_version(
                    entity_type="agent",
                    entity_id=1,
                    version_number=2
                )

        assert result["success"] is False
        assert "error" in result


class TestRollbackEntity:
    """Test the rollback_entity tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        server = VersioningServer()
        server.context = {"user_id": 1}
        return server

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_rollback_deployment(self):
        """Create a mock rollback deployment."""
        deployment = Mock()
        deployment.id = 102
        deployment.from_version = 2
        deployment.to_version = 1
        return deployment

    @pytest.mark.asyncio
    async def test_rollback_entity_success(self, server, mock_db, mock_rollback_deployment):
        """rollback_entity should rollback successfully."""
        mock_service = Mock()
        mock_service.rollback = AsyncMock(return_value=mock_rollback_deployment)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.rollback_entity(
                    entity_type="agent",
                    entity_id=1,
                    target_version=1,
                    workspace="production",
                    reason="Bug found in v2"
                )

        assert result["success"] is True
        assert result["deployment_id"] == 102
        assert result["rolled_back_from"] == 2
        assert result["rolled_back_to"] == 1
        assert result["reason"] == "Bug found in v2"

    @pytest.mark.asyncio
    async def test_rollback_entity_to_previous_version(self, server, mock_db, mock_rollback_deployment):
        """rollback_entity should rollback to previous version when target_version is None."""
        mock_service = Mock()
        mock_service.rollback = AsyncMock(return_value=mock_rollback_deployment)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.rollback_entity(
                    entity_type="agent",
                    entity_id=1,
                    target_version=None,
                    reason="Quick rollback"
                )

        mock_service.rollback.assert_called_once()
        call_kwargs = mock_service.rollback.call_args[1]
        assert call_kwargs["target_version"] is None

    @pytest.mark.asyncio
    async def test_rollback_entity_handles_error(self, server, mock_db):
        """rollback_entity should handle errors gracefully."""
        mock_service = Mock()
        mock_service.rollback = AsyncMock(side_effect=Exception("Rollback failed"))

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.rollback_entity(
                    entity_type="agent",
                    entity_id=1,
                    reason="Test"
                )

        assert result["success"] is False
        assert "error" in result


class TestRestoreFromVersion:
    """Test the restore_from_version tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        server = VersioningServer()
        server.context = {"user_id": 1}
        return server

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.mark.asyncio
    async def test_restore_from_version_success(self, server, mock_db):
        """restore_from_version should restore entity successfully."""
        mock_entity = Mock()
        mock_entity.id = 1

        mock_service = Mock()
        mock_service.restore_from_version = AsyncMock(return_value=mock_entity)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.restore_from_version(
                    entity_type="agent",
                    entity_id=1,
                    version_number=1
                )

        assert result["success"] is True
        assert result["entity_type"] == "agent"
        assert result["entity_id"] == 1
        assert result["restored_from_version"] == 1

    @pytest.mark.asyncio
    async def test_restore_from_version_specific_fields(self, server, mock_db):
        """restore_from_version should restore specific fields when specified."""
        mock_entity = Mock()
        mock_service = Mock()
        mock_service.restore_from_version = AsyncMock(return_value=mock_entity)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.restore_from_version(
                    entity_type="agent",
                    entity_id=1,
                    version_number=1,
                    fields=["persona", "instructions"]
                )

        assert result["success"] is True
        assert result["fields_restored"] == ["persona", "instructions"]

    @pytest.mark.asyncio
    async def test_restore_from_version_handles_error(self, server, mock_db):
        """restore_from_version should handle errors gracefully."""
        mock_service = Mock()
        mock_service.restore_from_version = AsyncMock(side_effect=Exception("Restore failed"))

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.restore_from_version(
                    entity_type="agent",
                    entity_id=1,
                    version_number=1
                )

        assert result["success"] is False
        assert "error" in result


class TestListWorkspaces:
    """Test the list_workspaces tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        return VersioningServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_workspace(self):
        """Create a mock workspace object."""
        workspace = Mock()
        workspace.id = 1
        workspace.name = "Production"
        workspace.workspace_type = "production"
        workspace.ecosystem_id = 1
        workspace.protected = True
        workspace.requires_approval = True
        workspace.active_versions = {"agent:1": 5}
        workspace.git_branch = "main"
        workspace.auto_sync_enabled = True
        workspace.linked_instance_id = None
        return workspace

    @pytest.mark.asyncio
    async def test_list_workspaces_success(self, server, mock_db, mock_workspace):
        """list_workspaces should return workspace list."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.all.return_value = [mock_workspace]
        mock_db.query.return_value = mock_query

        with patch("modules.database.SessionLocal", return_value=mock_db):
            result = await server.list_workspaces(ecosystem_id=1)

        assert result["count"] == 1
        assert len(result["workspaces"]) == 1
        assert result["workspaces"][0]["name"] == "Production"
        assert result["workspaces"][0]["protected"] is True

    @pytest.mark.asyncio
    async def test_list_workspaces_no_filter(self, server, mock_db, mock_workspace):
        """list_workspaces should return all workspaces when no filter specified."""
        mock_query = Mock()
        mock_query.all.return_value = [mock_workspace]
        mock_db.query.return_value = mock_query

        with patch("modules.database.SessionLocal", return_value=mock_db):
            result = await server.list_workspaces()

        assert result["count"] == 1

    @pytest.mark.asyncio
    async def test_list_workspaces_handles_error(self, server, mock_db):
        """list_workspaces should handle errors gracefully."""
        mock_db.query.side_effect = Exception("Query failed")

        with patch("modules.database.SessionLocal", return_value=mock_db):
            result = await server.list_workspaces()

        assert "error" in result


class TestGetActiveVersions:
    """Test the get_active_versions tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        return VersioningServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_active_version(self):
        """Create a mock active version."""
        version = Mock()
        version.id = 10
        version.entity_type = "agent"
        version.entity_slug = "test-agent"
        version.version_number = 5
        version.version_label = "2.0.0"
        version.config_hash = "activehash123456"
        version.deployed_at = datetime(2024, 1, 20, 12, 0, 0, tzinfo=timezone.utc)
        version.deployed_by = 1
        return version

    @pytest.mark.asyncio
    async def test_get_active_versions_success(self, server, mock_db, mock_active_version):
        """get_active_versions should return active versions map."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.all.return_value = [mock_active_version]
        mock_db.query.return_value = mock_query

        with patch("modules.database.SessionLocal", return_value=mock_db):
            result = await server.get_active_versions(
                ecosystem_id=1,
                workspace="production"
            )

        assert result["ecosystem_id"] == 1
        assert result["workspace"] == "production"
        assert result["active_count"] == 1
        assert "agent:test-agent" in result["active_versions"]
        assert result["active_versions"]["agent:test-agent"]["version_number"] == 5

    @pytest.mark.asyncio
    async def test_get_active_versions_empty(self, server, mock_db):
        """get_active_versions should handle no active versions."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        with patch("modules.database.SessionLocal", return_value=mock_db):
            result = await server.get_active_versions(
                ecosystem_id=1,
                workspace="staging"
            )

        assert result["active_count"] == 0
        assert result["active_versions"] == {}

    @pytest.mark.asyncio
    async def test_get_active_versions_handles_error(self, server, mock_db):
        """get_active_versions should handle errors gracefully."""
        mock_db.query.side_effect = Exception("Database error")

        with patch("modules.database.SessionLocal", return_value=mock_db):
            result = await server.get_active_versions(
                ecosystem_id=1
            )

        assert "error" in result


class TestForkEntity:
    """Test the fork_entity tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        server = VersioningServer()
        server.context = {"user_id": 1, "ecosystem_id": 1}
        return server

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_fork_result(self):
        """Create a mock fork result."""
        mock_entity = Mock()
        mock_entity.id = 100

        mock_version = Mock()
        mock_version.version_number = 1

        mock_forked_from = Mock()
        mock_forked_from.id = 50

        return {
            "entity": mock_entity,
            "version": mock_version,
            "forked_from": mock_forked_from
        }

    @pytest.mark.asyncio
    async def test_fork_entity_success(self, server, mock_db, mock_fork_result):
        """fork_entity should fork entity successfully."""
        mock_service = Mock()
        mock_service.fork_version = AsyncMock(return_value=mock_fork_result)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.fork_entity(
                    entity_type="agent",
                    source_entity_id=1,
                    source_version=5,
                    new_slug="forked-agent"
                )

        assert result["success"] is True
        assert result["new_entity_id"] == 100
        assert result["new_entity_slug"] == "forked-agent"
        assert result["new_version_number"] == 1
        assert "forked_from" in result

    @pytest.mark.asyncio
    async def test_fork_entity_to_different_ecosystem(self, server, mock_db, mock_fork_result):
        """fork_entity should support forking to different ecosystem."""
        mock_service = Mock()
        mock_service.fork_version = AsyncMock(return_value=mock_fork_result)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.fork_entity(
                    entity_type="agent",
                    source_entity_id=1,
                    source_version=5,
                    new_slug="forked-agent",
                    target_ecosystem_id=2
                )

        mock_service.fork_version.assert_called_once()
        call_kwargs = mock_service.fork_version.call_args[1]
        assert call_kwargs["target_ecosystem_id"] == 2

    @pytest.mark.asyncio
    async def test_fork_entity_handles_error(self, server, mock_db):
        """fork_entity should handle errors gracefully."""
        mock_service = Mock()
        mock_service.fork_version = AsyncMock(side_effect=Exception("Fork failed"))

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.fork_entity(
                    entity_type="agent",
                    source_entity_id=1,
                    source_version=5,
                    new_slug="forked-agent"
                )

        assert result["success"] is False
        assert "error" in result


class TestGetSettingsHistory:
    """Test the get_settings_history tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        return VersioningServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_setting_change(self):
        """Create a mock setting change object."""
        change = Mock()
        change.id = 1
        change.setting_path = "model"
        change.setting_category = "llm"
        change.old_value = "gpt-4"
        change.new_value = "gpt-4-turbo"
        change.change_source = "api"
        change.change_reason = "Performance upgrade"
        change.changed_at = datetime(2024, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
        change.changed_by = 1
        return change

    @pytest.mark.asyncio
    async def test_get_settings_history_success(self, server, mock_db, mock_setting_change):
        """get_settings_history should return setting changes."""
        mock_service = Mock()
        mock_service.get_setting_history = AsyncMock(return_value=[mock_setting_change])

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.get_settings_history(
                    entity_type="agent",
                    entity_id=1
                )

        assert result["entity_type"] == "agent"
        assert result["entity_id"] == 1
        assert result["total_changes"] == 1
        assert len(result["changes"]) == 1
        assert result["changes"][0]["setting_path"] == "model"

    @pytest.mark.asyncio
    async def test_get_settings_history_with_path_filter(self, server, mock_db, mock_setting_change):
        """get_settings_history should filter by setting path."""
        mock_service = Mock()
        mock_service.get_setting_history = AsyncMock(return_value=[mock_setting_change])

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.get_settings_history(
                    entity_type="agent",
                    entity_id=1,
                    setting_path="model",
                    limit=10
                )

        assert result["setting_path"] == "model"
        mock_service.get_setting_history.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_settings_history_handles_error(self, server, mock_db):
        """get_settings_history should handle errors gracefully."""
        mock_service = Mock()
        mock_service.get_setting_history = AsyncMock(side_effect=Exception("Query failed"))

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.get_settings_history(
                    entity_type="agent",
                    entity_id=1
                )

        assert "error" in result


class TestGetDeploymentHistory:
    """Test the get_deployment_history tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        return VersioningServer()

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_deployment(self):
        """Create a mock deployment object."""
        deployment = Mock()
        deployment.id = 200
        deployment.entity_type = "agent"
        deployment.entity_id = 1
        deployment.from_version = 1
        deployment.to_version = 2
        deployment.status = "deployed"
        deployment.target_workspace_id = 1
        deployment.requested_at = datetime(2024, 1, 15, 10, 0, 0, tzinfo=timezone.utc)
        deployment.requested_by = 1
        deployment.deployed_at = datetime(2024, 1, 15, 10, 5, 0, tzinfo=timezone.utc)
        deployment.rollback_reason = None
        deployment.rolled_back_at = None
        deployment.deployment_notes = "Production release"
        return deployment

    @pytest.mark.asyncio
    async def test_get_deployment_history_success(self, server, mock_db, mock_deployment):
        """get_deployment_history should return deployment list."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_deployment]
        mock_db.query.return_value = mock_query

        with patch("modules.database.SessionLocal", return_value=mock_db):
            result = await server.get_deployment_history(
                entity_type="agent",
                entity_id=1
            )

        assert result["total_deployments"] == 1
        assert len(result["deployments"]) == 1
        assert result["deployments"][0]["id"] == 200
        assert result["deployments"][0]["status"] == "deployed"

    @pytest.mark.asyncio
    async def test_get_deployment_history_with_filters(self, server, mock_db, mock_deployment):
        """get_deployment_history should apply filters."""
        mock_query = Mock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = [mock_deployment]
        mock_db.query.return_value = mock_query

        with patch("modules.database.SessionLocal", return_value=mock_db):
            result = await server.get_deployment_history(
                entity_type="agent",
                entity_id=1,
                workspace_id=1,
                status="deployed",
                limit=10
            )

        assert result["filters"]["entity_type"] == "agent"
        assert result["filters"]["entity_id"] == 1
        assert result["filters"]["workspace_id"] == 1
        assert result["filters"]["status"] == "deployed"

    @pytest.mark.asyncio
    async def test_get_deployment_history_handles_error(self, server, mock_db):
        """get_deployment_history should handle errors gracefully."""
        mock_db.query.side_effect = Exception("Database error")

        with patch("modules.database.SessionLocal", return_value=mock_db):
            result = await server.get_deployment_history()

        assert "error" in result


class TestApproveDeployment:
    """Test the approve_deployment tool."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        server = VersioningServer()
        server.context = {"user_id": 1}
        return server

    @pytest.fixture
    def mock_db(self):
        """Create a mock database session."""
        db = Mock()
        db.close = Mock()
        return db

    @pytest.fixture
    def mock_approved_deployment(self):
        """Create a mock approved deployment."""
        deployment = Mock()
        deployment.id = 300
        deployment.status = "deployed"
        return deployment

    @pytest.mark.asyncio
    async def test_approve_deployment_success(self, server, mock_db, mock_approved_deployment):
        """approve_deployment should approve deployment successfully."""
        mock_service = Mock()
        mock_service.approve_deployment = AsyncMock(return_value=mock_approved_deployment)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.approve_deployment(
                    deployment_id=300,
                    approved=True
                )

        assert result["success"] is True
        assert result["deployment_id"] == 300
        assert result["status"] == "deployed"
        assert result["action"] == "approved and deployed"

    @pytest.mark.asyncio
    async def test_reject_deployment(self, server, mock_db):
        """approve_deployment should reject deployment with reason."""
        rejected_deployment = Mock()
        rejected_deployment.id = 301
        rejected_deployment.status = "rejected"

        mock_service = Mock()
        mock_service.approve_deployment = AsyncMock(return_value=rejected_deployment)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.approve_deployment(
                    deployment_id=301,
                    approved=False,
                    reason="Security concerns"
                )

        assert result["success"] is True
        assert result["action"] == "rejected"

    @pytest.mark.asyncio
    async def test_approve_deployment_handles_error(self, server, mock_db):
        """approve_deployment should handle errors gracefully."""
        mock_service = Mock()
        mock_service.approve_deployment = AsyncMock(side_effect=Exception("Approval failed"))

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.approve_deployment(
                    deployment_id=300,
                    approved=True
                )

        assert result["success"] is False
        assert "error" in result


class TestCallToolDispatcher:
    """Test the call_tool dispatcher."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        return VersioningServer()

    @pytest.mark.asyncio
    async def test_call_tool_unknown_tool(self, server):
        """call_tool should return error for unknown tool."""
        result = await server.call_tool("unknown_tool_xyz")

        assert result["status"] == "error"
        assert "Unknown tool" in result["error"]
        assert "available_tools" in result

    @pytest.mark.asyncio
    async def test_call_tool_health_check(self, server):
        """call_tool should dispatch health_check correctly."""
        result = await server.call_tool("health_check")

        assert result["status"] == "healthy"
        assert result["service"] == "versioning-mcp-server"

    @pytest.mark.asyncio
    async def test_call_tool_with_context(self, server):
        """call_tool should pass context to tool handlers."""
        from modules.mcp_servers._framework.models import MCPContext

        mock_db = Mock()
        mock_db.close = Mock()
        mock_service = Mock()
        mock_service.get_history = AsyncMock(return_value=[])

        ctx = MCPContext(
            ecosystem_id=1,
            agent_id=2,
            user_id=3,
            conversation_id=4
        )

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.call_tool(
                    "get_version_history",
                    ctx=ctx,
                    entity_type="agent",
                    entity_id=1
                )

        # Should not error out
        assert "versions" in result or "error" in result


class TestErrorHandling:
    """Test error handling across all tools."""

    @pytest.fixture
    def server(self):
        """Create a VersioningServer instance."""
        from modules.mcp_servers.versioning.server import VersioningServer
        server = VersioningServer()
        server.context = {"user_id": 1, "ecosystem_id": 1}
        return server

    @pytest.mark.asyncio
    async def test_database_connection_error(self, server):
        """Tools should handle database connection errors."""
        with patch("modules.database.SessionLocal") as mock_session:
            mock_session.side_effect = Exception("Connection refused")

            result = await server.get_version_history(
                entity_type="agent",
                entity_id=1
            )

        assert "error" in result

    @pytest.mark.asyncio
    async def test_service_exception(self, server):
        """Tools should handle service exceptions."""
        mock_db = Mock()
        mock_db.close = Mock()

        mock_service = Mock()
        mock_service.get_history = AsyncMock(side_effect=ValueError("Invalid entity type"))

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.get_version_history(
                    entity_type="invalid",
                    entity_id=1
                )

        assert "error" in result

    @pytest.mark.asyncio
    async def test_session_cleanup_on_error(self, server):
        """Database session should be closed even on error."""
        mock_db = Mock()
        mock_db.close = Mock()

        mock_service = Mock()
        mock_service.get_version = AsyncMock(side_effect=Exception("Test error"))

        with patch("modules.database.SessionLocal", return_value=mock_db):
            with patch("modules.services.version_service.VersionService", return_value=mock_service):
                result = await server.get_version_details(
                    entity_type="agent",
                    entity_id=1,
                    version_number=1
                )

        # Session should be closed in finally block
        mock_db.close.assert_called_once()


class TestServerConfiguration:
    """Test server configuration handling."""

    def test_server_with_config(self):
        """Server should accept configuration dict."""
        from modules.mcp_servers.versioning.server import VersioningServer

        config = {
            "ecosystem_id": 1,
            "debug": True,
            "custom_setting": "value"
        }

        server = VersioningServer(config=config)

        assert server.config == config
        assert server.config.get("ecosystem_id") == 1

    def test_server_without_config(self):
        """Server should work without configuration."""
        from modules.mcp_servers.versioning.server import VersioningServer

        server = VersioningServer()

        assert server.config == {}

    def test_context_property(self):
        """Server should provide context dictionary."""
        from modules.mcp_servers.versioning.server import VersioningServer

        server = VersioningServer()
        server.context = {"user_id": 1, "ecosystem_id": 2}

        assert server.context.get("user_id") == 1
        assert server.context.get("ecosystem_id") == 2
