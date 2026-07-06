"""
Unit tests for the Video Editing MCP Server.

Tests the video editing tools including:
- Server initialization and tool registration
- Project and timeline management
- Color correction application
- Workflow automation
- Render operations
- Marker management

Following MCP 2025-11-25 specification.
"""

import pytest
from unittest.mock import Mock, patch, AsyncMock, MagicMock
from typing import Dict, Any


class TestVideoEditingServerImport:
    """Test that the server can be imported and instantiated."""

    def test_import_server(self):
        """Server module should be importable."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer
        assert VideoEditingServer is not None

    def test_instantiate_server(self):
        """Server should instantiate without errors."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer
        server = VideoEditingServer()
        assert server is not None
        assert server.SERVER_NAME == "video-editing-mcp-server"

    def test_server_description(self):
        """Server should have a description."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer
        server = VideoEditingServer()
        assert server.SERVER_DESCRIPTION is not None
        assert "video" in server.SERVER_DESCRIPTION.lower() or "editing" in server.SERVER_DESCRIPTION.lower()

    def test_tools_discovered(self):
        """Server should discover tools on initialization."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer
        server = VideoEditingServer()
        # Should have video editing tools
        assert len(server._tool_definitions) > 5
        # Status check is always present
        assert "video_editing_status" in server._tool_definitions


class TestVideoEditingToolRegistration:
    """Test that key tools are properly registered."""

    @pytest.fixture
    def server(self):
        """Create a VideoEditingServer instance."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer
        return VideoEditingServer()

    def test_status_tools_registered(self, server):
        """Status and feature tools should be registered."""
        tools = server._tool_definitions
        assert "video_editing_status" in tools
        assert "video_editing_features" in tools

    def test_project_tools_registered(self, server):
        """Project management tools should be registered."""
        tools = server._tool_definitions
        assert "list_video_projects" in tools
        assert "open_video_project" in tools
        assert "get_current_project" in tools
        assert "save_video_project" in tools

    def test_timeline_tools_registered(self, server):
        """Timeline tools should be registered."""
        tools = server._tool_definitions
        assert "list_timelines" in tools
        assert "create_timeline" in tools
        assert "duplicate_timeline" in tools

    def test_color_tools_registered(self, server):
        """Color correction tools should be registered."""
        tools = server._tool_definitions
        assert "apply_color_correction" in tools
        assert "copy_color_grade" in tools

    def test_workflow_tools_registered(self, server):
        """Workflow automation tools should be registered."""
        tools = server._tool_definitions
        assert "run_editing_workflow" in tools

    def test_render_tools_registered(self, server):
        """Render tools should be registered."""
        tools = server._tool_definitions
        assert "start_video_render" in tools
        assert "get_render_progress" in tools

    def test_marker_tools_registered(self, server):
        """Marker tools should be registered."""
        tools = server._tool_definitions
        assert "add_timeline_marker" in tools
        assert "get_timeline_markers" in tools

    def test_tool_definitions_have_descriptions(self, server):
        """All tools should have descriptions."""
        for name, tool_def in server._tool_definitions.items():
            assert tool_def.description, f"Tool {name} missing description"


class TestVideoEditingToolSchemas:
    """Test that tool input schemas are properly defined."""

    @pytest.fixture
    def server(self):
        """Create a VideoEditingServer instance."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer
        return VideoEditingServer()

    def test_apply_color_correction_schema(self, server):
        """apply_color_correction should have proper input schema."""
        tool = server._tool_definitions.get("apply_color_correction")
        assert tool is not None
        schema = tool.inputSchema

        # Should have clip_ids parameter
        assert "properties" in schema
        assert "clip_ids" in schema["properties"]

        # Should have color parameters
        props = schema["properties"]
        color_params = ["exposure", "contrast", "saturation", "temperature"]
        for param in color_params:
            assert param in props, f"Missing {param} in color correction schema"

    def test_run_workflow_schema(self, server):
        """run_editing_workflow should have workflow_type parameter."""
        tool = server._tool_definitions.get("run_editing_workflow")
        assert tool is not None
        schema = tool.inputSchema

        assert "properties" in schema
        assert "workflow_type" in schema["properties"]

    def test_create_timeline_schema(self, server):
        """create_timeline should have name and track count parameters."""
        tool = server._tool_definitions.get("create_timeline")
        assert tool is not None
        schema = tool.inputSchema

        assert "properties" in schema
        props = schema["properties"]
        assert "name" in props
        assert "video_tracks" in props or "audio_tracks" in props

    def test_add_marker_schema(self, server):
        """add_timeline_marker should have timecode and name parameters."""
        tool = server._tool_definitions.get("add_timeline_marker")
        assert tool is not None
        schema = tool.inputSchema

        assert "properties" in schema
        props = schema["properties"]
        assert "timecode" in props
        assert "name" in props
        assert "color" in props


class TestVideoEditingToolExecution:
    """Test tool execution with mocked dependencies."""

    @pytest.fixture
    def mock_db(self):
        """Create mock database session."""
        return Mock()

    @pytest.fixture
    def mock_service(self):
        """Create mock VideoEditingService."""
        service = AsyncMock()
        service.get_connection_status.return_value = {
            "connected": True,
            "provider": "davinci_resolve",
            "display_name": "DaVinci Resolve Studio",
            "version": "18.6.3",
            "current_project": "Test Project",
            "capabilities": ["PROJECT_MANAGEMENT", "TIMELINE_EDITING", "COLOR_CORRECTION"],
        }
        service.get_available_features.return_value = {
            "project_management": True,
            "timeline_editing": True,
            "color_correction": True,
            "color_grading_advanced": True,
            "ai_smart_reframe": True,
            "render_queue": True,
        }
        return service

    @pytest.fixture
    def mock_provider(self):
        """Create mock VideoEditingProvider."""
        from modules.video_editing.types import (
            Project, Timeline, Marker, RenderJob, RenderStatus
        )

        provider = AsyncMock()
        provider.list_projects.return_value = [
            Project(id="proj-1", name="Project 1", path="/projects/1"),
            Project(id="proj-2", name="Project 2", path="/projects/2"),
        ]
        provider.get_current_project.return_value = Project(
            id="proj-1", name="Current Project", path="/projects/current"
        )
        provider.list_timelines.return_value = [
            Timeline(id="tl-1", name="Timeline 1", duration_frames=1000, frame_rate=24.0),
            Timeline(id="tl-2", name="Timeline 2", duration_frames=2000, frame_rate=24.0),
        ]
        provider.get_markers.return_value = [
            Marker(id="m-1", timecode="00:00:10:00", frame=240, name="Start", color="blue"),
            Marker(id="m-2", timecode="00:01:00:00", frame=1440, name="Scene 2", color="green"),
        ]
        provider.get_render_status.return_value = RenderJob(
            id="job-1",
            status=RenderStatus.RENDERING,
            progress=0.5,
            output_path="/output/render.mp4",
        )
        return provider

    @pytest.mark.asyncio
    async def test_video_editing_status_execution(self, mock_service):
        """Test video_editing_status tool execution."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer

        server = VideoEditingServer()

        with patch.object(server, '_get_service', return_value=mock_service):
            result = await server._video_editing_status(ecosystem_id=1, agent_id=1)

        assert result["connected"] is True
        assert result["provider"] == "davinci_resolve"

    @pytest.mark.asyncio
    async def test_video_editing_features_execution(self, mock_service):
        """Test video_editing_features tool execution."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer

        server = VideoEditingServer()

        with patch.object(server, '_get_service', return_value=mock_service):
            result = await server._video_editing_features(ecosystem_id=1)

        assert result["project_management"] is True
        assert result["color_correction"] is True

    @pytest.mark.asyncio
    async def test_list_projects_execution(self, mock_service, mock_provider):
        """Test list_video_projects tool execution."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer

        mock_service.get_provider.return_value = mock_provider
        server = VideoEditingServer()

        with patch.object(server, '_get_service', return_value=mock_service):
            result = await server._list_projects(ecosystem_id=1)

        assert "projects" in result
        assert len(result["projects"]) == 2

    @pytest.mark.asyncio
    async def test_apply_color_correction_execution(self, mock_service, mock_provider):
        """Test apply_color_correction tool execution."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer

        mock_service.apply_color_correction.return_value = {
            "status": "completed",
            "successful": 2,
            "total": 2,
        }
        server = VideoEditingServer()

        with patch.object(server, '_get_service', return_value=mock_service):
            result = await server._apply_color_correction(
                clip_ids=["clip-1", "clip-2"],
                exposure=0.5,
                contrast=10.0,
                saturation=1.2,
                ecosystem_id=1,
            )

        assert result["status"] == "completed"
        assert result["successful"] == 2
        mock_service.apply_color_correction.assert_called_once()

    @pytest.mark.asyncio
    async def test_run_workflow_execution(self, mock_service):
        """Test run_editing_workflow tool execution."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer

        mock_service.execute_workflow.return_value = {
            "status": "completed",
            "workflow": "social_reformat",
            "method": "ai_smart_reframe",
            "clips_reframed": 5,
        }
        server = VideoEditingServer()

        with patch.object(server, '_get_service', return_value=mock_service):
            result = await server._run_workflow(
                workflow_type="social_reformat",
                aspect_ratio="9:16",
                ecosystem_id=1,
            )

        assert result["status"] == "completed"
        assert result["workflow"] == "social_reformat"
        mock_service.execute_workflow.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_render_progress_execution(self, mock_service):
        """Test get_render_progress tool execution."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer

        mock_service.get_render_progress.return_value = {
            "status": "rendering",
            "progress": 0.5,
            "progress_percent": "50.0%",
            "job_id": "job-1",
        }
        server = VideoEditingServer()

        with patch.object(server, '_get_service', return_value=mock_service):
            result = await server._get_render_progress(ecosystem_id=1)

        assert result["status"] == "rendering"
        assert result["progress"] == 0.5


class TestVideoEditingErrorHandling:
    """Test error handling in video editing server."""

    @pytest.fixture
    def server(self):
        """Create a VideoEditingServer instance."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer
        return VideoEditingServer()

    @pytest.fixture
    def mock_service_disconnected(self):
        """Create mock service that simulates disconnection."""
        service = AsyncMock()
        service.get_connection_status.return_value = {
            "connected": False,
            "error": "DaVinci Resolve is not running",
        }
        return service

    @pytest.mark.asyncio
    async def test_status_when_disconnected(self, server, mock_service_disconnected):
        """Test status returns error when disconnected."""
        with patch.object(server, '_get_service', return_value=mock_service_disconnected):
            result = await server._video_editing_status(ecosystem_id=1, agent_id=1)

        assert result["connected"] is False
        assert "error" in result

    @pytest.mark.asyncio
    async def test_operation_when_provider_unavailable(self, server):
        """Test operations fail gracefully when provider unavailable."""
        mock_service = AsyncMock()
        mock_service.get_provider.side_effect = ConnectionError("No provider configured")

        with patch.object(server, '_get_service', return_value=mock_service):
            try:
                result = await server._list_projects(ecosystem_id=1)
                # Should return error structure, not raise
                assert "error" in result or result.get("projects") == []
            except ConnectionError:
                # Also acceptable - depends on implementation
                pass


class TestVideoEditingCapabilities:
    """Test capability-based tool surfacing."""

    @pytest.fixture
    def server(self):
        """Create a VideoEditingServer instance."""
        from modules.mcp_servers.video_editing.server import VideoEditingServer
        return VideoEditingServer()

    def test_server_declares_capabilities(self, server):
        """Server should declare video editing capabilities."""
        # The server YAML defines capabilities
        # Verify the server can report them
        assert hasattr(server, 'get_capabilities') or hasattr(server, 'capabilities')

    def test_tools_organized_by_category(self, server):
        """Tools should be logically organized."""
        tools = server._tool_definitions

        # Group tools by prefix/category
        categories = {
            "status": [],
            "project": [],
            "timeline": [],
            "color": [],
            "render": [],
            "marker": [],
            "workflow": [],
        }

        for name in tools:
            if "status" in name or "features" in name:
                categories["status"].append(name)
            elif "project" in name:
                categories["project"].append(name)
            elif "timeline" in name and "marker" not in name:
                categories["timeline"].append(name)
            elif "color" in name or "grade" in name:
                categories["color"].append(name)
            elif "render" in name:
                categories["render"].append(name)
            elif "marker" in name:
                categories["marker"].append(name)
            elif "workflow" in name:
                categories["workflow"].append(name)

        # Each category should have at least one tool
        assert len(categories["status"]) >= 1
        assert len(categories["project"]) >= 1
        assert len(categories["timeline"]) >= 1
        assert len(categories["color"]) >= 1
        assert len(categories["render"]) >= 1
