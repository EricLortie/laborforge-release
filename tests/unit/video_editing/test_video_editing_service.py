"""
Unit tests for VideoEditingService.

Tests cover:
- Provider lifecycle management
- Workflow execution
- Color correction application
- Render operations
- Feature capability queries
"""

import pytest
from unittest.mock import Mock, AsyncMock, patch, MagicMock
from typing import List

from modules.video_editing.types import (
    VideoEditingCapability,
    ProviderInfo,
    Project,
    Timeline,
    Clip,
    TrackType,
    Marker,
    ColorCorrection,
    RenderSettings,
    RenderJob,
    RenderStatus,
)
from modules.video_editing.base import VideoEditingProvider


class TestVideoEditingService:
    """Test VideoEditingService."""

    @pytest.fixture
    def mock_db(self):
        """Create mock database session."""
        return Mock()

    @pytest.fixture
    def mock_provider(self):
        """Create mock VideoEditingProvider."""
        provider = AsyncMock(spec=VideoEditingProvider)

        # Setup default return values
        provider.get_provider_info.return_value = ProviderInfo(
            name="mock",
            display_name="Mock Provider",
            version="1.0.0",
            is_connected=True,
            capabilities=[
                VideoEditingCapability.PROJECT_MANAGEMENT,
                VideoEditingCapability.TIMELINE_EDITING,
                VideoEditingCapability.COLOR_CORRECTION,
                VideoEditingCapability.RENDER_QUEUE,
            ],
            current_project="Test Project",
        )

        provider.get_current_timeline.return_value = Timeline(
            id="tl-1",
            name="Main Timeline",
            duration=3600.0,
            frame_rate=24.0,
        )

        provider.get_clips.return_value = [
            Clip(id="clip-1", name="Interview", track_type=TrackType.VIDEO, track_index=1, start_frame=0, end_frame=100),
            Clip(id="clip-2", name="B-Roll", track_type=TrackType.VIDEO, track_index=1, start_frame=100, end_frame=200),
            Clip(id="clip-3", name="Audio", track_type=TrackType.AUDIO, track_index=1, start_frame=0, end_frame=200),
        ]

        provider.get_markers.return_value = [
            Marker(id="m-1", timecode="00:00:10:00", name="Start", color="green"),
            Marker(id="m-2", timecode="00:00:30:00", name="End", color="green"),
        ]

        provider.apply_color_correction.return_value = True
        provider.copy_color_correction.return_value = 2
        provider.create_render_job.return_value = RenderJob(
            id="job-1",
            status=RenderStatus.PENDING,
            progress=0.0,
            output_path="/tmp/render.mp4",
        )
        provider.start_render.return_value = True
        provider.supports.return_value = False

        return provider

    @pytest.fixture
    def service(self, mock_db, mock_provider):
        """Create VideoEditingService with mocked dependencies."""
        from modules.services.video_editing_service import VideoEditingService

        svc = VideoEditingService(
            db=mock_db,
            ecosystem_id=1,
            user_id=1,
            agent_id=1,
            provider=mock_provider,
        )
        svc._connected = True
        return svc

    @pytest.mark.asyncio
    async def test_get_connection_status_connected(self, service, mock_provider):
        """Test getting connection status when connected."""
        status = await service.get_connection_status()

        assert status["connected"] is True
        assert status["provider"] == "mock"
        assert status["display_name"] == "Mock Provider"
        assert status["current_project"] == "Test Project"
        assert "PROJECT_MANAGEMENT" in status["capabilities"]

    @pytest.mark.asyncio
    async def test_get_connection_status_error(self, service, mock_provider):
        """Test connection status returns error on failure."""
        mock_provider.get_provider_info.side_effect = ConnectionError("Not connected")

        status = await service.get_connection_status()

        assert status["connected"] is False
        assert "error" in status

    @pytest.mark.asyncio
    async def test_disconnect(self, service, mock_provider):
        """Test disconnecting from provider."""
        await service.disconnect()

        mock_provider.disconnect.assert_called_once()
        assert service._connected is False

    @pytest.mark.asyncio
    async def test_execute_workflow_unknown(self, service):
        """Test executing unknown workflow returns error."""
        result = await service.execute_workflow("unknown_workflow", {})

        assert result["status"] == "error"
        assert "Unknown workflow" in result["error"]
        assert "available_workflows" in result

    @pytest.mark.asyncio
    async def test_workflow_color_match(self, service, mock_provider):
        """Test color match workflow."""
        params = {
            "reference_clip": "clip-1",
            "target_clips": ["clip-2"],
        }

        result = await service.execute_workflow("color_match", params)

        assert result["status"] == "completed"
        assert result["reference_clip"] == "clip-1"
        mock_provider.copy_color_correction.assert_called_once()

    @pytest.mark.asyncio
    async def test_workflow_color_match_no_reference(self, service):
        """Test color match workflow without reference clip."""
        result = await service.execute_workflow("color_match", {})

        assert result["status"] == "error"
        assert "reference_clip required" in result["error"]

    @pytest.mark.asyncio
    async def test_workflow_rough_cut(self, service, mock_provider):
        """Test rough cut workflow creates timeline from markers."""
        mock_provider.create_timeline.return_value = Timeline(
            id="tl-2",
            name="Rough Cut",
        )

        params = {
            "marker_color": "green",
            "timeline_name": "Rough Cut",
        }

        result = await service.execute_workflow("rough_cut", params)

        assert result["status"] == "completed"
        assert result["timeline"] == "Rough Cut"
        assert result["markers_used"] == 2

    @pytest.mark.asyncio
    async def test_workflow_rough_cut_no_markers(self, service, mock_provider):
        """Test rough cut fails when no matching markers."""
        mock_provider.get_markers.return_value = []

        result = await service.execute_workflow("rough_cut", {"marker_color": "red"})

        assert result["status"] == "error"
        assert "No red markers found" in result["error"]

    @pytest.mark.asyncio
    async def test_workflow_export_variants(self, service, mock_provider):
        """Test export variants workflow queues render jobs."""
        params = {
            "variants": ["1080p", "4k"],
            "output_dir": "/exports",
        }

        result = await service.execute_workflow("export_variants", params)

        assert result["status"] == "queued"
        assert len(result["jobs"]) == 2
        assert mock_provider.create_render_job.call_count == 2

    @pytest.mark.asyncio
    async def test_apply_color_correction(self, service, mock_provider):
        """Test applying color correction to clips."""
        correction = {
            "exposure": 0.5,
            "contrast": 10.0,
            "saturation": 1.2,
        }

        result = await service.apply_color_correction(
            clip_ids=["clip-1", "clip-2"],
            correction=correction,
        )

        assert result["status"] == "completed"
        assert result["successful"] == 2
        assert result["total"] == 2
        assert mock_provider.apply_color_correction.call_count == 2

    @pytest.mark.asyncio
    async def test_apply_color_correction_partial_failure(self, service, mock_provider):
        """Test color correction with partial failure."""
        mock_provider.apply_color_correction.side_effect = [True, Exception("Failed")]

        result = await service.apply_color_correction(
            clip_ids=["clip-1", "clip-2"],
            correction={"exposure": 0.5},
        )

        assert result["successful"] == 1
        assert result["total"] == 2
        assert any("error" in r for r in result["results"])

    @pytest.mark.asyncio
    async def test_start_render(self, service, mock_provider):
        """Test starting render."""
        result = await service.start_render()

        assert result["status"] == "rendering"
        mock_provider.start_render.assert_called_once()

    @pytest.mark.asyncio
    async def test_start_render_with_preset(self, service, mock_provider):
        """Test starting render with preset creates job first."""
        result = await service.start_render(
            preset="broadcast",
            output_path="/output/video.mp4",
        )

        assert result["status"] == "rendering"
        mock_provider.create_render_job.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_render_progress_active(self, service, mock_provider):
        """Test getting render progress for active job."""
        mock_provider.get_render_status.return_value = RenderJob(
            id="job-1",
            status=RenderStatus.RENDERING,
            progress=0.5,
            output_path="/output/video.mp4",
        )

        result = await service.get_render_progress()

        assert result["status"] == "rendering"
        assert result["progress"] == 0.5
        assert result["progress_percent"] == "50.0%"

    @pytest.mark.asyncio
    async def test_get_render_progress_idle(self, service, mock_provider):
        """Test getting render progress when no active job."""
        mock_provider.get_render_status.return_value = None

        result = await service.get_render_progress()

        assert result["status"] == "idle"
        assert "No active render" in result["message"]

    @pytest.mark.asyncio
    async def test_get_available_features(self, service, mock_provider):
        """Test getting available features based on provider capabilities."""
        features = await service.get_available_features()

        assert features["project_management"] is True
        assert features["timeline_editing"] is True
        assert features["color_correction"] is True
        assert features["render_queue"] is True
        # Not in our mock capabilities
        assert features.get("ai_smart_reframe", False) is False


class TestVideoEditingServiceSocialReformat:
    """Test social reformat workflow in detail."""

    @pytest.fixture
    def mock_provider_with_ai(self):
        """Create mock provider with AI capabilities."""
        provider = AsyncMock(spec=VideoEditingProvider)

        provider.get_provider_info.return_value = ProviderInfo(
            name="davinci",
            display_name="DaVinci Resolve",
            version="18.0",
            is_connected=True,
            capabilities=[
                VideoEditingCapability.PROJECT_MANAGEMENT,
                VideoEditingCapability.TIMELINE_EDITING,
                VideoEditingCapability.AI_SMART_REFRAME,
            ],
        )

        provider.get_current_timeline.return_value = Timeline(
            id="tl-1",
            name="Main",
        )

        provider.duplicate_timeline.return_value = Timeline(
            id="tl-2",
            name="Main_9x16",
        )

        provider.get_clips.return_value = [
            Clip(id="clip-1", name="Video", track_type=TrackType.VIDEO, track_index=1, start_frame=0, end_frame=100),
        ]

        provider.supports.return_value = True
        provider.smart_reframe.return_value = True

        return provider

    @pytest.fixture
    def service_with_ai(self, mock_provider_with_ai):
        """Create service with AI-capable provider."""
        from modules.services.video_editing_service import VideoEditingService

        svc = VideoEditingService(
            db=Mock(),
            ecosystem_id=1,
            provider=mock_provider_with_ai,
        )
        svc._connected = True
        return svc

    @pytest.mark.asyncio
    async def test_social_reformat_with_ai(self, service_with_ai, mock_provider_with_ai):
        """Test social reformat uses AI when available."""
        result = await service_with_ai.execute_workflow(
            "social_reformat",
            {"aspect_ratio": "9:16"},
        )

        assert result["status"] == "completed"
        assert result["method"] == "ai_smart_reframe"
        assert result["clips_reframed"] == 1
        mock_provider_with_ai.smart_reframe.assert_called_once()

    @pytest.mark.asyncio
    async def test_social_reformat_fallback(self, service_with_ai, mock_provider_with_ai):
        """Test social reformat falls back when AI unavailable."""
        mock_provider_with_ai.supports.return_value = False

        result = await service_with_ai.execute_workflow(
            "social_reformat",
            {"aspect_ratio": "9:16"},
        )

        assert result["status"] == "completed"
        assert result["method"] == "manual_reframe_required"
        mock_provider_with_ai.add_marker.assert_called_once()
