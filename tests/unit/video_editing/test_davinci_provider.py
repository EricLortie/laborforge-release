"""
Unit tests for DaVinci Resolve provider adapter.

Tests cover:
- Provider initialization
- MCP tool mapping
- Color correction translation
- Capability detection
"""

import pytest
from unittest.mock import Mock, AsyncMock, patch, MagicMock

from modules.video_editing.davinci_provider import DaVinciResolveProvider
from modules.video_editing.types import (
    VideoEditingCapability,
    ColorCorrection,
    RenderSettings,
    Timeline,
    Project,
    TrackType,
)


class TestDaVinciResolveProvider:
    """Test DaVinciResolveProvider."""

    @pytest.fixture
    def mock_mcp_client(self):
        """Create mock MCP client manager."""
        client = AsyncMock()
        client.call_tool = AsyncMock()
        return client

    @pytest.fixture
    def provider(self, mock_mcp_client):
        """Create provider with mocked MCP client."""
        with patch(
            "modules.video_editing.davinci_provider.DaVinciResolveProvider._get_mcp_client",
            return_value=mock_mcp_client,
        ):
            provider = DaVinciResolveProvider()
            provider._mcp_client = mock_mcp_client
            return provider

    @pytest.mark.asyncio
    async def test_connect_success(self, provider, mock_mcp_client):
        """Test successful connection to DaVinci Resolve."""
        mock_mcp_client.call_tool.return_value = {
            "connected": True,
            "version": "18.6.3",
        }

        result = await provider.connect()

        assert result is True
        mock_mcp_client.call_tool.assert_called_with(
            "davinci-resolve",
            "get_resolve_status",
            {},
        )

    @pytest.mark.asyncio
    async def test_connect_failure(self, provider, mock_mcp_client):
        """Test connection failure handling."""
        mock_mcp_client.call_tool.side_effect = ConnectionError("Not running")

        result = await provider.connect()

        assert result is False

    @pytest.mark.asyncio
    async def test_get_provider_info(self, provider, mock_mcp_client):
        """Test getting provider info."""
        mock_mcp_client.call_tool.side_effect = [
            {"connected": True, "version": "18.6.3"},
            {"name": "Test Project"},
        ]

        info = await provider.get_provider_info()

        assert info.name == "davinci_resolve"
        assert info.display_name == "DaVinci Resolve Studio"
        assert info.version == "18.6.3"
        assert VideoEditingCapability.COLOR_GRADING_ADVANCED in info.capabilities

    @pytest.mark.asyncio
    async def test_list_projects(self, provider, mock_mcp_client):
        """Test listing projects."""
        mock_mcp_client.call_tool.return_value = {
            "projects": [
                {"name": "Project 1"},
                {"name": "Project 2"},
            ]
        }

        projects = await provider.list_projects()

        assert len(projects) == 2
        assert projects[0].name == "Project 1"

    @pytest.mark.asyncio
    async def test_get_current_project(self, provider, mock_mcp_client):
        """Test getting current project."""
        mock_mcp_client.call_tool.return_value = {
            "name": "Active Project",
            "path": "/projects/active",
        }

        project = await provider.get_current_project()

        assert project.name == "Active Project"
        mock_mcp_client.call_tool.assert_called_with(
            "davinci-resolve",
            "get_current_project",
            {},
        )

    @pytest.mark.asyncio
    async def test_list_timelines(self, provider, mock_mcp_client):
        """Test listing timelines."""
        mock_mcp_client.call_tool.return_value = {
            "timelines": [
                {"name": "Timeline 1", "index": 0},
                {"name": "Timeline 2", "index": 1},
            ]
        }

        timelines = await provider.list_timelines()

        assert len(timelines) == 2

    @pytest.mark.asyncio
    async def test_create_timeline(self, provider, mock_mcp_client):
        """Test creating timeline."""
        mock_mcp_client.call_tool.return_value = {
            "name": "New Timeline",
            "index": 0,
        }

        timeline = await provider.create_timeline("New Timeline")

        assert timeline.name == "New Timeline"
        mock_mcp_client.call_tool.assert_called_with(
            "davinci-resolve",
            "create_empty_timeline",
            {"name": "New Timeline"},
        )

    @pytest.mark.asyncio
    async def test_apply_color_correction(self, provider, mock_mcp_client):
        """Test applying color correction translates to DaVinci params."""
        mock_mcp_client.call_tool.return_value = {"success": True}

        correction = ColorCorrection(
            exposure=0.5,
            contrast=10.0,
            saturation=1.2,
            temperature=5500.0,
        )

        result = await provider.apply_color_correction("clip-1", correction)

        assert result is True
        # Should call add_color_node then set_node_parameters
        assert mock_mcp_client.call_tool.call_count >= 2

    @pytest.mark.asyncio
    async def test_apply_color_correction_lift_gamma_gain(self, provider, mock_mcp_client):
        """Test lift/gamma/gain are mapped correctly."""
        mock_mcp_client.call_tool.return_value = {"success": True}

        correction = ColorCorrection(
            lift=(0.1, 0.1, 0.1),
            gamma=(1.0, 1.0, 1.0),
            gain=(1.2, 1.2, 1.2),
        )

        await provider.apply_color_correction("clip-1", correction)

        # Verify set_node_parameters was called with mapped values
        calls = mock_mcp_client.call_tool.call_args_list
        param_call = [c for c in calls if c[0][1] == "set_node_parameters"]
        assert len(param_call) > 0

    @pytest.mark.asyncio
    async def test_add_marker(self, provider, mock_mcp_client):
        """Test adding marker."""
        mock_mcp_client.call_tool.return_value = {
            "id": "marker-1",
            "timecode": "00:01:00:00",
        }

        marker = await provider.add_marker(
            timecode="00:01:00:00",
            name="Scene Start",
            color="blue",
            note="Important scene",
        )

        mock_mcp_client.call_tool.assert_called_with(
            "davinci-resolve",
            "add_marker",
            {
                "timecode": "00:01:00:00",
                "name": "Scene Start",
                "color": "blue",
                "note": "Important scene",
            },
        )

    @pytest.mark.asyncio
    async def test_create_render_job(self, provider, mock_mcp_client):
        """Test creating render job."""
        mock_mcp_client.call_tool.return_value = {
            "job_id": "job-1",
            "status": "queued",
        }

        settings = RenderSettings(
            output_path="/output/video.mp4",
            format="mp4",
            codec="h264",
            resolution=(1920, 1080),
        )

        job = await provider.create_render_job(settings)

        assert job.id == "job-1"
        mock_mcp_client.call_tool.assert_called()

    @pytest.mark.asyncio
    async def test_start_render(self, provider, mock_mcp_client):
        """Test starting render queue."""
        mock_mcp_client.call_tool.return_value = {"success": True}

        result = await provider.start_render()

        assert result is True
        mock_mcp_client.call_tool.assert_called_with(
            "davinci-resolve",
            "start_render",
            {},
        )

    @pytest.mark.asyncio
    async def test_supports_capability(self, provider):
        """Test capability checking."""
        # DaVinci supports these
        assert provider.supports(VideoEditingCapability.COLOR_GRADING_ADVANCED)
        assert provider.supports(VideoEditingCapability.COMPOSITING)
        assert provider.supports(VideoEditingCapability.AI_SMART_REFRAME)

    @pytest.mark.asyncio
    async def test_execute_python_script(self, provider, mock_mcp_client):
        """Test executing Python script via DaVinci."""
        mock_mcp_client.call_tool.return_value = {
            "result": "success",
            "output": "Script completed",
        }

        result = await provider.execute_script("print('hello')", language="python")

        assert result["output"] == "Script completed"
        mock_mcp_client.call_tool.assert_called_with(
            "davinci-resolve",
            "execute_python",
            {"code": "print('hello')"},
        )

    @pytest.mark.asyncio
    async def test_execute_lua_script(self, provider, mock_mcp_client):
        """Test executing Lua script via Fusion."""
        mock_mcp_client.call_tool.return_value = {"result": "success"}

        await provider.execute_script("Print('hello')", language="lua")

        mock_mcp_client.call_tool.assert_called_with(
            "davinci-resolve",
            "execute_lua",
            {"script": "Print('hello')"},
        )


class TestDaVinciProviderCapabilities:
    """Test DaVinci provider capability set."""

    def test_davinci_capabilities_complete(self):
        """Test that DaVinci declares all expected capabilities."""
        expected_capabilities = [
            VideoEditingCapability.PROJECT_MANAGEMENT,
            VideoEditingCapability.TIMELINE_EDITING,
            VideoEditingCapability.COLOR_CORRECTION,
            VideoEditingCapability.COLOR_GRADING_ADVANCED,
            VideoEditingCapability.EFFECTS,
            VideoEditingCapability.TRANSITIONS,
            VideoEditingCapability.AUDIO_MIXING,
            VideoEditingCapability.AUDIO_ADVANCED,
            VideoEditingCapability.MARKERS,
            VideoEditingCapability.TITLES,
            VideoEditingCapability.COMPOSITING,
            VideoEditingCapability.RENDER_QUEUE,
            VideoEditingCapability.AI_SCENE_DETECTION,
            VideoEditingCapability.AI_SMART_REFRAME,
            VideoEditingCapability.AI_VOICE_ISOLATION,
            VideoEditingCapability.AI_OBJECT_TRACKING,
            VideoEditingCapability.AI_FACE_RECOGNITION,
            VideoEditingCapability.SCRIPTING,
        ]

        davinci_caps = DaVinciResolveProvider.SUPPORTED_CAPABILITIES

        for cap in expected_capabilities:
            assert cap in davinci_caps, f"Missing capability: {cap}"
